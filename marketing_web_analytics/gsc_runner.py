"""Bounded sequential range collection with atomic daily checkpoints."""
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from time import sleep

from .analytics import store_day
from .gsc import Query, collect_day, validate_property


class GscError(ValueError):
    """Sanitized collection error; never include remote response bodies."""


@dataclass(frozen=True)
class CollectionRun:
    requested_days: int
    stored_days: int
    capped_days: int
    requests: int
    stop_reason: str


def validate_range(property_id: str, start: date, end: date, max_requests: int,
                   row_limit: int, delay: float) -> None:
    validate_property(property_id)
    if type(start) is not date or type(end) is not date or not 0 <= (end-start).days < 31:
        raise ValueError("Collect at most 31 consecutive days")
    if type(max_requests) is not int or not 1 <= max_requests <= 1000:
        raise ValueError("Invalid request budget")
    if type(row_limit) is not int or not 500 <= row_limit <= 25000:
        raise ValueError("Invalid page size")
    if type(delay) not in (int, float) or not 0.1 <= delay <= 60:
        raise ValueError("Invalid pacing")


def collect_range(query: Query, database: Path, property_id: str, start: date,
                  end: date, *, max_requests: int = 200, row_limit: int = 25000,
                  delay: float = 0.5) -> CollectionRun:
    validate_range(property_id, start, end, max_requests, row_limit, delay)
    requested = (end-start).days + 1
    attempts = stored = capped = 0

    def bounded_query(prop: str, body: dict) -> dict:
        nonlocal attempts
        if attempts >= max_requests:
            raise GscError("request_budget")
        if attempts:
            sleep(delay)
        attempts += 1
        return query(prop, body)

    for offset in range(requested):
        try:
            day = collect_day(bounded_query, property_id, start + timedelta(days=offset),
                              row_limit=row_limit)
            store_day(database, day)
        except GscError as exc:
            reason = str(exc)
            if reason not in ("request_budget", "quota_or_permission", "authorization_failed",
                              "transport_error", "invalid_response", "http_error"):
                reason = "collection_error"
            return CollectionRun(requested, stored, capped, attempts, reason)
        except ValueError:
            return CollectionRun(requested, stored, capped, attempts, "invalid_or_rejected_day")
        stored += 1
        capped += day.coverage == "row_cap"
    return CollectionRun(requested, stored, capped, attempts, "finished")
