"""Durable USD budget reservations. Amounts are integer nano-US dollars.

No network calls are made here. Unknown outcomes keep their reservation.
A reservation is an application estimate, not a provider billing guarantee.
"""

import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

MAX_NANOS = 10**15
_SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_reservation (
    id TEXT PRIMARY KEY,
    month TEXT NOT NULL,
    created_at TEXT NOT NULL,
    reserved INTEGER NOT NULL CHECK(reserved > 0),
    actual INTEGER CHECK(actual >= 0),
    state TEXT NOT NULL CHECK(state IN ('pending', 'unknown', 'settled')),
    CHECK((state = 'settled') = (actual IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS ai_reservation_month ON ai_reservation(month);
"""


class BudgetExceeded(RuntimeError):
    """The configured budget cannot accommodate a new request."""


def _amount(value: int, *, positive: bool = False) -> int:
    if type(value) is not int or not int(positive) <= value <= MAX_NANOS:
        raise ValueError("Invalid USD nano amount")
    return value


def _month(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", value):
        raise ValueError("Expected UTC billing month YYYY-MM")
    return value


@dataclass(frozen=True)
class Rates:
    """USD nanos per token; rate 100 = USD 0.10 per million tokens."""

    input: int
    output: int
    cached_input: int | None = None

    def __post_init__(self) -> None:
        _amount(self.input)
        _amount(self.output)
        if self.cached_input is not None:
            _amount(self.cached_input)
            if self.cached_input > self.input:
                raise ValueError("Cached rate exceeds regular input rate")

    def cost(self, input_tokens: int | None, output_tokens: int | None,
             cached_tokens: int | None = None) -> int | None:
        """Charge regular input when the cached count is unavailable."""
        if input_tokens is None or output_tokens is None:
            return None
        _amount(input_tokens)
        _amount(output_tokens)
        cached = 0 if cached_tokens is None else _amount(cached_tokens)
        if cached > input_tokens:
            raise ValueError("Cached token count exceeds input tokens")
        rate = self.input if self.cached_input is None else self.cached_input
        return _amount((input_tokens - cached) * self.input
                       + cached * rate + output_tokens * self.output)


class UsageLedger:
    """Separate application-owned SQLite database, never the source analytics DB."""

    def __init__(self, path: Path) -> None:
        self.path = path
        with closing(self._connect()) as connection:
            connection.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=5.0)
        connection.execute("PRAGMA trusted_schema=OFF")
        return connection

    @staticmethod
    def _totals(connection: sqlite3.Connection, month: str) -> dict:
        row = connection.execute(
            "SELECT COALESCE(SUM(CASE WHEN state='settled' THEN actual ELSE 0 END),0), "
            "COALESCE(SUM(CASE WHEN state!='settled' THEN reserved ELSE 0 END),0), "
            "COUNT(*) FROM ai_reservation WHERE month=?", (month,)
        ).fetchone()
        return {"settled_nanos": row[0], "held_nanos": row[1],
                "requests": row[2], "committed_nanos": row[0] + row[1]}

    def reserve(self, amount: int, *, monthly_limit: int, per_call_limit: int) -> str:
        """Atomically reserve an estimate before issuing a chargeable request."""
        _amount(amount, positive=True)
        _amount(monthly_limit)
        _amount(per_call_limit)
        now = datetime.now(timezone.utc)
        month = now.strftime("%Y-%m")
        identifier = uuid4().hex
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            totals = self._totals(connection, month)
            if amount > per_call_limit or totals["committed_nanos"] + amount > monthly_limit:
                raise BudgetExceeded("AI budget exhausted")
            connection.execute(
                "INSERT INTO ai_reservation VALUES(?,?,?,?,NULL,'pending')",
                (identifier, month, now.isoformat(), amount),
            )
        return identifier

    def settle(self, identifier: str, actual: int | None) -> None:
        """Record known usage or retain funds for an uncertain billed attempt.

        The operator may later reconcile an unknown amount. A known settlement
        is immutable; repeating it with the same amount is idempotent.
        """
        if actual is not None:
            _amount(actual)
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT state,actual FROM ai_reservation WHERE id=?", (identifier,)
            ).fetchone()
            if row is None:
                raise ValueError("Unknown budget reservation")
            if row[0] == "settled":
                if actual == row[1]:
                    return
                raise ValueError("Reservation already settled")
            if actual is None:
                connection.execute(
                    "UPDATE ai_reservation SET state='unknown' WHERE id=?", (identifier,)
                )
            else:
                connection.execute(
                    "UPDATE ai_reservation SET state='settled',actual=? WHERE id=?",
                    (actual, identifier),
                )

    def summary(self, month: str | None = None) -> dict:
        period = _month(month) if month is not None else datetime.now(timezone.utc).strftime("%Y-%m")
        with closing(self._connect()) as connection:
            return {"month": period, **self._totals(connection, period)}


    def diagnostics(self, month: str | None = None) -> dict:
        """Break down unsettled reservations without changing budget calculations."""
        period = _month(month) if month is not None else datetime.now(timezone.utc).strftime("%Y-%m")
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT state, COUNT(*), SUM(reserved), SUM(actual) FROM ai_reservation "
                "WHERE month=? GROUP BY state", (period,)).fetchall()
        return {"month": period, "states": [
            {"state": state, "count": count, "reserved_nanos": reserved, "actual_nanos": actual}
            for state, count, reserved, actual in rows]}

    def history(self, limit: int = 12) -> list[dict]:
        """Actual recorded months; no invented zero months."""
        if type(limit) is not int or not 1 <= limit <= 24:
            raise ValueError("Invalid history limit")
        with closing(self._connect()) as connection:
            rows = connection.execute(
                "SELECT month, COALESCE(SUM(actual),0), "
                "COALESCE(SUM(CASE WHEN state!='settled' THEN reserved ELSE 0 END),0), "
                "COUNT(*), COALESCE(SUM(state='unknown'),0), COALESCE(SUM(state='pending'),0) "
                "FROM ai_reservation GROUP BY month ORDER BY month DESC LIMIT ?", (limit,)).fetchall()
        return [{"month": month, "settled_nanos": settled, "held_nanos": held,
                 "requests": requests, "unknown": unknown, "pending": pending}
                for month, settled, held, requests, unknown, pending in rows]
