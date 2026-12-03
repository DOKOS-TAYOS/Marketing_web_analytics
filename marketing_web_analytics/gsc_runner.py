"""Bounded sequential range collection with atomic daily checkpoints."""
import logging
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from time import monotonic, sleep

from .analytics import store_day
from .gsc import Query, collect_day, validate_property


_LOG = logging.getLogger(__name__)

MAX_COLLECTION_DAYS = 500


class GscError(ValueError):
    """Sanitized collection error; never include remote response bodies."""


@dataclass(frozen=True)
class CollectionRun:
    requested_days: int
    stored_days: int
    capped_days: int
    requests: int
    stop_reason: str
    reused_days: int = 0


def validate_range(property_id: str, start: date, end: date, max_requests: int,
                   row_limit: int, delay: float) -> None:
    validate_property(property_id)
    if type(start) is not date or type(end) is not date or not 0 <= (end-start).days < MAX_COLLECTION_DAYS:
        raise ValueError(f"Collect at most {MAX_COLLECTION_DAYS} consecutive days")
    if type(max_requests) is not int or not 1 <= max_requests <= 1000:
        raise ValueError("Invalid request budget")
    if type(row_limit) is not int or not 500 <= row_limit <= 25000:
        raise ValueError("Invalid page size")
    if type(delay) not in (int, float) or not 0.1 <= delay <= 60:
        raise ValueError("Invalid pacing")


def plan_range(database: Path, property_id: str, start: date,
               end: date) -> tuple[tuple[date, str], ...]:
    """Inspect daily checkpoints without creating a database or contacting Google."""
    validate_range(property_id, start, end, 200, 25000, 0.5)
    days = tuple(start + timedelta(days=offset)
                 for offset in range((end-start).days+1))
    try:
        database.stat()
    except FileNotFoundError:
        return tuple((day, "missing") for day in days)
    uri = database.resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as connection:
        connection.execute("PRAGMA trusted_schema=OFF")
        connection.execute("PRAGMA query_only=ON")
        deadline = monotonic() + 5.0
        connection.set_progress_handler(lambda: int(monotonic() >= deadline), 10000)
        if connection.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise ValueError("Unsupported analytics schema version")
        rows = connection.execute(
            "SELECT day, coverage FROM collection WHERE property=? AND day BETWEEN ? AND ?",
            (property_id, start.isoformat(), end.isoformat()),
        ).fetchall()
    statuses: dict[str, str] = {}
    valid_days = {day.isoformat() for day in days}
    for raw_day, status in rows:
        if raw_day not in valid_days or status not in ("visible_exhausted", "row_cap"):
            raise ValueError("Invalid collection checkpoint")
        if raw_day in statuses:
            raise ValueError("Duplicate collection checkpoint")
        statuses[raw_day] = status
    return tuple((day, statuses.get(day.isoformat(), "missing")) for day in days)


def collect_range(query: Query, database: Path, property_id: str, start: date,
                  end: date, *, max_requests: int = 200, row_limit: int = 25000,
                  delay: float = 0.5, resume: bool = False) -> CollectionRun:
    validate_range(property_id, start, end, max_requests, row_limit, delay)
    requested = (end-start).days + 1
    if type(resume) is not bool:
        raise ValueError("Invalid resume mode")
    plan = plan_range(database, property_id, start, end) if resume else tuple(
        (start + timedelta(days=offset), "missing") for offset in range(requested))
    attempts = stored = capped = reused = 0

    def bounded_query(prop: str, body: dict) -> dict:
        nonlocal attempts
        if attempts >= max_requests:
            raise GscError("request_budget")
        if attempts:
            sleep(delay)
        attempts += 1
        started = monotonic()
        _LOG.debug("HTTP request %d/%d; day %s; offset %d; limit %d",
                   attempts, max_requests, body["startDate"], body["startRow"], body["rowLimit"])
        result = query(prop, body)
        rows = result.get("rows", []) if isinstance(result, dict) else None
        _LOG.debug("HTTP request %d returned %s rows in %.2fs", attempts,
                   len(rows) if isinstance(rows, list) else "invalid", monotonic() - started)
        return result

    for target, status in plan:
        if resume and status == "visible_exhausted":
            reused += 1
            _LOG.info("Day %s reused (%d/%d finished)", target, stored + reused, requested)
            continue
        _LOG.info("Collecting day %s (%d/%d)", target, stored + reused + 1, requested)
        try:
            day = collect_day(bounded_query, property_id, target,
                              row_limit=row_limit)
            _LOG.debug("Validated %d rows; committing day atomically", len(day.rows))
            store_day(database, day)
        except GscError as exc:
            reason = str(exc)
            if reason not in ("request_budget", "quota_or_permission", "authorization_failed",
                              "transport_error", "invalid_response", "http_error"):
                reason = "collection_error"
            return CollectionRun(requested, stored, capped, attempts, reason, reused)
        except ValueError:
            return CollectionRun(requested, stored, capped, attempts, "invalid_or_rejected_day", reused)
        stored += 1
        capped += day.coverage == "row_cap"
        _LOG.info("Day %s saved: %d rows, %s (%d/%d finished)",
                  target, len(day.rows), day.coverage, stored + reused, requested)
    return CollectionRun(requested, stored, capped, attempts, "finished", reused)
