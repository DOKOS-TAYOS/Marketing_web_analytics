"""Bounded, local operational events. Never store prompts or response bodies."""

import json
import logging
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock
from uuid import uuid4

from ._sqlite import connect_untrusted

MAX_EVENTS = 20_000
REQUEST_ID: ContextVar[str | None] = ContextVar("mwa_request_id", default=None)
JOB_ID: ContextVar[str | None] = ContextVar("mwa_job_id", default=None)
AGENT_ID: ContextVar[str | None] = ContextVar("mwa_agent_id", default=None)
AGENT_STEP: ContextVar[int | None] = ContextVar("mwa_agent_step", default=None)
_LOG = logging.getLogger("uvicorn.error")
_FIELDS = {
    "compositional_failed": {"outcome", "stage", "reason"},
    "agent_started": {"provider", "model", "revision", "prompt_revision"},
    "agent_finished": {
        "provider",
        "model",
        "revision",
        "prompt_revision",
        "outcome",
        "elapsed_ms",
    },
    "agent_step": {"tool", "outcome", "error", "elapsed_ms", "result_bytes"},
    "http": {"method", "route", "status", "elapsed_ms"},
    "service": {"outcome"},
    "job": {"outcome", "task", "elapsed_ms", "error", "done", "total"},
    "ai_started": {
        "attempt_id",
        "provider",
        "model",
        "revision",
        "task",
        "reservation_id",
        "reserved_nanos",
        "input_rate",
        "output_rate",
        "cached_input_rate",
        "request_bytes",
    },
    "ai_finished": {
        "attempt_id",
        "provider",
        "model",
        "revision",
        "task",
        "reservation_id",
        "outcome",
        "error",
        "elapsed_ms",
        "input_tokens",
        "output_tokens",
        "cached_input_tokens",
        "cost_nanos",
        "reserved_nanos",
        "provider_called",
        "http_status",
        "provider_ms",
        "provider_reason",
    },
}


@contextmanager
def correlation(
    *, request_id: str | None = None, job_id: str | None = None
) -> Iterator[None]:
    request_token = REQUEST_ID.set(request_id)
    job_token = JOB_ID.set(job_id)
    try:
        yield
    finally:
        JOB_ID.reset(job_token)
        REQUEST_ID.reset(request_token)


class Telemetry:
    def __init__(
        self, path: Path | None = None, *, max_events: int = MAX_EVENTS
    ) -> None:
        if not 1 <= max_events <= MAX_EVENTS:
            raise ValueError("Invalid telemetry retention")
        self.path = path
        self.max_events = max_events
        self.instance = uuid4().hex
        self.lock = Lock()
        self.failures = 0
        self.memory: list[dict] = []
        if path is not None:
            with closing(self.connect()) as db, db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS operational_event ("
                    "seq INTEGER PRIMARY KEY AUTOINCREMENT, payload TEXT NOT NULL)"
                )

    def connect(self) -> sqlite3.Connection:
        if self.path is None:
            raise ValueError("Persistent telemetry disabled")
        return connect_untrusted(self.path, timeout=0.25)

    def emit(self, kind: str, **fields: object) -> None:
        """Best effort; telemetry must not affect the budget or operation."""
        try:
            if kind not in _FIELDS or not fields.keys() <= _FIELDS[kind]:
                raise ValueError("Unsupported telemetry fields")
            # Only explicit metadata supplied by trusted internal call sites.
            if any(
                not isinstance(value, (str, int, float, bool, type(None)))
                or (isinstance(value, str) and len(value) > 256)
                for value in fields.values()
            ):
                raise ValueError("Invalid telemetry value")
            outcome = fields.get("outcome")
            status = fields.get("status", 0)
            warning = (isinstance(status, int) and status >= 400) or outcome in {
                "failed",
                "interrupted",
                "provider_error",
                "validation_error",
                "budget_denied",
                "error",
                "unknown",
                "rejected",
                "deadline",
                "context_limit",
                "step_limit",
                "repair_limit",
            }
            severity = "warning" if warning else "info"
            event = {
                "timestamp": datetime.now(UTC).isoformat(),
                "severity": severity,
                "instance": self.instance,
                "event": kind,
                "request_id": REQUEST_ID.get(),
                "job_id": JOB_ID.get(),
                **fields,
            }
            if AGENT_ID.get() is not None:
                event.update(agent_id=AGENT_ID.get(), agent_step=AGENT_STEP.get())
            raw = json.dumps(
                event, ensure_ascii=True, allow_nan=False, separators=(",", ":")
            )
            _LOG.log(logging.WARNING if warning else logging.INFO, "mwa_event %s", raw)
            if self.path is None:
                with self.lock:
                    self.memory.append(event)
                    if len(self.memory) > min(self.max_events, 1000):
                        del self.memory[0]
                return
            with closing(self.connect()) as db, db:
                cursor = db.execute(
                    "INSERT INTO operational_event(payload) VALUES(?)", (raw,)
                )
                db.execute(
                    "DELETE FROM operational_event WHERE seq<=?",
                    (cursor.lastrowid - self.max_events,),
                )
        except (OSError, sqlite3.Error, ValueError, TypeError):
            with self.lock:
                self.failures += 1
            _LOG.warning("mwa_telemetry_write_failed")

    def recent(self, limit: int = 100, *, identifier: str | None = None) -> list[dict]:
        if not 1 <= limit <= self.max_events:
            raise ValueError("Invalid event limit")
        if identifier is not None and (
            len(identifier) != 32
            or any(c not in "0123456789abcdef" for c in identifier)
        ):
            raise ValueError("Invalid correlation identifier")
        scan_limit = self.max_events if identifier else limit
        if self.path is None:
            with self.lock:
                events = list(reversed(self.memory[-scan_limit:]))
        else:
            with closing(self.connect()) as db:
                if identifier is not None:
                    # Filter only the retained window; deserialize matching rows
                    # in Python rather than materializing every event.
                    try:
                        rows = db.execute(
                            "SELECT payload FROM (SELECT seq,payload FROM operational_event "
                            "ORDER BY seq DESC LIMIT ?) WHERE ? IN ("
                            "json_extract(payload,'$.request_id'),json_extract(payload,'$.job_id'),"
                            "json_extract(payload,'$.attempt_id'),json_extract(payload,'$.reservation_id'),"
                            "json_extract(payload,'$.agent_id')) "
                            "ORDER BY seq DESC LIMIT ?",
                            (scan_limit, identifier, limit),
                        ).fetchall()
                    except sqlite3.OperationalError as exc:
                        # JSON support can be omitted from older/custom SQLite builds.
                        if "no such function: json_extract" not in str(exc):
                            raise
                    else:
                        return [json.loads(row[0]) for row in rows]
                rows = db.execute(
                    "SELECT payload FROM operational_event ORDER BY seq DESC LIMIT ?",
                    (scan_limit,),
                ).fetchall()
            events = [json.loads(row[0]) for row in rows]
        if identifier is not None:
            events = [
                event
                for event in events
                if identifier
                in (
                    event.get("request_id"),
                    event.get("job_id"),
                    event.get("attempt_id"),
                    event.get("reservation_id"),
                    event.get("agent_id"),
                )
            ]
        return events[:limit]

    def summary(self) -> dict:
        events = self.recent(self.max_events)
        groups: dict[tuple, dict] = {}
        started = set()
        finished = set()
        days: dict[str, dict] = {}
        outcomes: dict[str, int] = {}
        jobs: dict[str, int] = {}
        agent_tools: dict[str, dict] = {}
        agent_runs: dict[tuple, dict] = {}
        agent_started: set[str] = set()
        agent_finished: set[str] = set()
        for event in events:
            if event["event"] == "agent_started":
                agent_started.add(event["agent_id"])
            if event["event"] == "agent_step":
                tool = event["tool"]
                row = agent_tools.setdefault(
                    tool,
                    {
                        "tool": tool,
                        "steps": 0,
                        "failures": 0,
                        "elapsed_ms": 0.0,
                        "errors": {},
                    },
                )
                row["steps"] += 1
                row["elapsed_ms"] += event.get("elapsed_ms", 0)
                if event["outcome"] != "success":
                    row["failures"] += 1
                    error = event.get("error") or "unknown"
                    row["errors"][error] = row["errors"].get(error, 0) + 1
            if event["event"] == "agent_finished":
                agent_finished.add(event["agent_id"])
                key = tuple(
                    event[k]
                    for k in ("provider", "model", "revision", "prompt_revision")
                )
                if key not in agent_runs and len(agent_runs) >= 100:
                    key = ("other", "other", "other", "other")
                row = agent_runs.setdefault(
                    key,
                    {
                        "provider": key[0],
                        "model": key[1],
                        "revision": key[2],
                        "prompt_revision": key[3],
                        "runs": 0,
                        "elapsed_ms": 0.0,
                        "outcomes": {},
                    },
                )
                row["runs"] += 1
                row["elapsed_ms"] += event.get("elapsed_ms", 0)
                outcome = event["outcome"]
                row["outcomes"][outcome] = row["outcomes"].get(outcome, 0) + 1
            if event["event"] == "job":
                state = event["outcome"]
                jobs[state] = jobs.get(state, 0) + 1
            if event["event"] == "ai_started":
                started.add(event["attempt_id"])
            if event["event"] != "ai_finished":
                continue
            finished.add(event["attempt_id"])
            key = (event["provider"], event["model"], event["revision"], event["task"])
            if key not in groups and len(groups) >= 100:
                key = ("other", "other", "other", "other")
            row = groups.setdefault(
                key,
                {
                    "provider": key[0],
                    "model": key[1],
                    "revision": key[2],
                    "task": key[3],
                    "requests": 0,
                    "provider_calls": 0,
                    "cache_hits": 0,
                    "failures": 0,
                    "budget_denied": 0,
                    "unknown_cost_calls": 0,
                    "unknown_usage_calls": 0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "cached_input_tokens": 0,
                    "known_cost_nanos": 0,
                    "known_cost_calls": 0,
                    "elapsed_ms": 0.0,
                    "provider_elapsed_ms": 0.0,
                    "provider_timed_calls": 0,
                },
            )
            row["requests"] += 1
            called = bool(event.get("provider_called"))
            row["provider_calls"] += int(called)
            outcome = event["outcome"]
            outcomes[outcome] = outcomes.get(outcome, 0) + 1
            if called:
                day = event["timestamp"][:10]
                daily = days.setdefault(
                    day,
                    {
                        "day": day,
                        "provider_calls": 0,
                        "openai_calls": 0,
                        "openai_known_cost_nanos": 0,
                        "openai_unknown_cost_calls": 0,
                    },
                )
                daily["provider_calls"] += 1
                if event["provider"] == "openai":
                    daily["openai_calls"] += 1
                    daily["openai_known_cost_nanos"] += event.get("cost_nanos") or 0
                    daily["openai_unknown_cost_calls"] += int(
                        event.get("cost_nanos") is None
                    )
            row["cache_hits"] += int(outcome == "cache_hit")
            row["budget_denied"] += int(outcome == "budget_denied")
            row["failures"] += int(
                outcome not in {"success", "cache_hit", "budget_denied"}
            )
            row["unknown_cost_calls"] += int(called and event.get("cost_nanos") is None)
            row["unknown_usage_calls"] += int(
                called
                and (
                    event.get("input_tokens") is None
                    or event.get("output_tokens") is None
                )
            )
            for field in ("input_tokens", "output_tokens", "cached_input_tokens"):
                row[field] += event.get(field) or 0
            row["known_cost_nanos"] += event.get("cost_nanos") or 0
            row["elapsed_ms"] += event.get("elapsed_ms", 0)
            if called:
                row["known_cost_calls"] += int(event.get("cost_nanos") is not None)
                if event.get("provider_ms") is not None:
                    row["provider_elapsed_ms"] += event["provider_ms"]
                    row["provider_timed_calls"] += 1
        for row in groups.values():
            row["mean_ms"] = round(row.pop("elapsed_ms") / row["requests"], 2)
            elapsed = row.pop("provider_elapsed_ms")
            row["mean_provider_operation_ms"] = (
                round(elapsed / row["provider_timed_calls"], 2)
                if row["provider_timed_calls"]
                else None
            )
            row["mean_known_cost_nanos"] = (
                round(row["known_cost_nanos"] / row["known_cost_calls"])
                if row["known_cost_calls"]
                else None
            )
        with self.lock:
            failures = self.failures
        return {
            "persistent": self.path is not None,
            "retained_events": len(events),
            "event_limit": self.max_events if self.path else min(self.max_events, 1000),
            "oldest_timestamp": events[-1]["timestamp"] if events else None,
            "newest_timestamp": events[0]["timestamp"] if events else None,
            "write_failures_current_process": failures,
            "unmatched_ai_starts_in_retained_window": len(started - finished),
            "ai": list(groups.values()),
            "ai_outcomes": outcomes,
            "job_events_by_state": jobs,
            "daily": sorted(days.values(), key=lambda row: row["day"]),
            "agent_tools": list(agent_tools.values()),
            "agent_runs": list(agent_runs.values()),
            "unmatched_agent_starts_in_retained_window": len(
                agent_started - agent_finished
            ),
            "scope": "retained_events",
        }
