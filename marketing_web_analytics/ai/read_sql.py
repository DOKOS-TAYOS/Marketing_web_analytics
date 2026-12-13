"""Isolated, bounded SQLite analytics over the authorized property and dates.

Generated SQL never sees the source connection, files, or other properties.
A small scoped database is materialized lazily, once per chat turn.
"""

import json
import math
import sqlite3
from contextlib import closing
from datetime import date
from functools import lru_cache
from time import monotonic
from typing import Self

from ..gsc import parse_row
from ..server.data import (
    _analytics_source, _coverage_counts, _range, _read_connection, dataset_page_identity,
)
from ..server.settings import Dataset

MAX_ROWS = 100_000
MAX_TEXT = 16 * 1024**2
MAX_RESULT_ROWS = 500
MAX_RESULT_BYTES = 64 * 1024
_FUNCTIONS = frozenset({
    "abs", "avg", "cast", "coalesce", "count", "date", "datetime", "dense_rank",
    "first_value", "glob", "ifnull", "instr", "lag", "last_value", "lead", "length",
    "like", "lower", "ltrim", "max", "min", "nth_value", "nullif", "ntile",
    "percent_rank", "rank", "replace", "round", "row_number", "rtrim", "strftime",
    "substr", "sum", "total", "trim", "upper", "cume_dist",
})
_COLUMNS = {
    "observations": frozenset({"day", "page", "query", "clicks", "impressions", "position", ""}),
    "coverage": frozenset({"day", "status", "row_count", ""}),
}


def _authorize(action: int, arg1: str | None, arg2: str | None,
               database: str | None, source: str | None) -> int:
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if (action == sqlite3.SQLITE_READ and database in {"main", None}
            and arg1 in _COLUMNS and arg2 in _COLUMNS[arg1]):
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION and arg2 in _FUNCTIONS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _scalar(value: object) -> str | int | float | None:
    if value is None or type(value) is str and len(value.encode("utf-8")) <= 8192:
        return value
    if type(value) is int and abs(value) <= 2**53 - 1:
        return value
    if type(value) is float and math.isfinite(value) and abs(value) <= 1e100:
        return value
    raise ValueError("Unsupported or oversized SQL result value")


class SQLRejected(ValueError):
    """Sanitized classification for the agent; never expose SQLite's message."""

    def __init__(self, code: str) -> None:
        super().__init__("SQL rejected, invalid, or exceeded execution limits")
        self.code = code


class ScopedSQL:
    """No model-generated SQL is ever run against the original database."""

    def __init__(self, dataset: Dataset, start: date, end: date, *,
                 deadline: float | None = None) -> None:
        self.dataset, self.start, self.end = dataset, start, end
        self.deadline = deadline
        self.connection: sqlite3.Connection | None = None
        self.coverage: list[tuple[str, str, int]] = []

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        if self.connection is not None:
            self.connection.close()
            self.connection = None

    def _deadline(self, seconds: float) -> float:
        limit = monotonic() + seconds
        return limit if self.deadline is None else min(limit, self.deadline)

    def _open(self) -> sqlite3.Connection:
        if self.deadline is not None and monotonic() >= self.deadline:
            raise SQLRejected("deadline")
        if self.connection is not None:
            return self.connection
        _range(self.start, self.end)
        uri, prop = _analytics_source(self.dataset)
        args = (prop, self.start.isoformat(), self.end.isoformat())
        resolve = lru_cache(maxsize=16_384)(dataset_page_identity(self.dataset).resolve)
        memory = sqlite3.connect(":memory:")
        try:
            memory.execute("PRAGMA trusted_schema=OFF")
            memory.execute("PRAGMA temp_store=MEMORY")
            memory.executescript(
                "CREATE TABLE observations(day TEXT,page TEXT,query TEXT,clicks INTEGER,"
                "impressions INTEGER,position REAL);"
                "CREATE TABLE coverage(day TEXT,status TEXT,row_count INTEGER);"
            )
            deadline = self._deadline(10)
            with _read_connection(uri, deadline_seconds=max(0.001, deadline - monotonic())) as db:
                db.execute("BEGIN")
                coverage = db.execute(
                    "SELECT day,coverage,row_count FROM collection "
                    "WHERE property=? AND day BETWEEN ? AND ? ORDER BY day", args).fetchall()
                counts = _coverage_counts(coverage)
                if sum(counts.values()) > MAX_ROWS:
                    raise SQLRejected("sql_scope_limit")
                actual: dict[str, int] = {}
                size = 0
                for total, (day, page, query, clicks, impressions, position) in enumerate(db.execute(
                    "SELECT day,page,query,clicks,impressions,position FROM observation "
                    "WHERE property=? AND day BETWEEN ? AND ? LIMIT 100001", args
                )):
                    if day not in counts or total >= MAX_ROWS:
                        raise ValueError("Invalid or excessive scoped observations")
                    row = parse_row({"keys": [page, query], "clicks": clicks,
                                     "impressions": impressions, "position": position})
                    logical = resolve(row.page)
                    size += max(len(page.encode("utf-8")), len(logical.encode("utf-8"))) + len(query.encode("utf-8"))
                    if size > MAX_TEXT or monotonic() >= deadline:
                        raise SQLRejected("sql_scope_limit")
                    actual[day] = actual.get(day, 0) + 1
                    memory.execute("INSERT INTO observations VALUES (?,?,?,?,?,?)",
                                   (day, logical, row.query, row.clicks, row.impressions, row.position))
                if any(actual.get(day, 0) != n for day, n in counts.items()):
                    raise ValueError("Inconsistent stored observations")
            memory.executemany("INSERT INTO coverage VALUES (?,?,?)", coverage)
            memory.execute("CREATE INDEX obs_day ON observations(day)")
            memory.execute("CREATE INDEX obs_page ON observations(page)")
            memory.execute("CREATE INDEX obs_query ON observations(query)")
            memory.commit()
            memory.execute("PRAGMA query_only=ON")
            memory.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 256 * 1024)
            memory.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 8192)
            memory.setlimit(sqlite3.SQLITE_LIMIT_COLUMN, 24)
            memory.setlimit(sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 50)
            memory.setlimit(sqlite3.SQLITE_LIMIT_COMPOUND_SELECT, 8)
            memory.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
            memory.setlimit(sqlite3.SQLITE_LIMIT_VDBE_OP, 25_000)
            memory.set_authorizer(_authorize)
            self.coverage = coverage
            self.connection = memory
            return memory
        except BaseException:
            memory.close()
            raise

    def query(self, sql: str) -> dict:
        if not isinstance(sql, str) or not 1 <= len(sql.encode("utf-8")) <= 8192:
            raise SQLRejected("sql_length")
        db = self._open()
        deadline = self._deadline(2)
        steps = 0

        def progress() -> int:
            nonlocal steps
            steps += 1
            return int(steps > 2000 or monotonic() >= deadline)

        db.set_progress_handler(progress, 1000)
        try:
            with closing(db.execute(sql)) as cursor:
                if cursor.description is None:
                    raise ValueError("Expected a query")
                columns = [item[0] for item in cursor.description]
                if (len(set(columns)) != len(columns)
                        or any(not c or len(c) > 100 for c in columns)):
                    raise ValueError("Use unique short column aliases")
                rows = []
                size = 0
                for row in cursor:
                    if len(rows) >= MAX_RESULT_ROWS:
                        raise SQLRejected("sql_result_limit")
                    values = [_scalar(v) for v in row]
                    size += len(json.dumps(values, ensure_ascii=False, allow_nan=False).encode())
                    if size > MAX_RESULT_BYTES:
                        raise SQLRejected("sql_result_limit")
                    rows.append(values)
            return {"columns": columns, "rows": rows,
                    "coverage": [list(r) for r in self.coverage],
                    "requested_days": (self.end - self.start).days + 1}
        except sqlite3.Error as exc:
            code = getattr(exc, "sqlite_errorcode", None)
            category = ("sql_denied" if code == sqlite3.SQLITE_AUTH else
                        "sql_execution_limit" if code in {sqlite3.SQLITE_INTERRUPT, sqlite3.SQLITE_TOOBIG,
                                                          sqlite3.SQLITE_NOMEM} else "sql_invalid")
            raise SQLRejected(category) from None
        except (MemoryError, OverflowError):
            raise SQLRejected("sql_execution_limit") from None
        finally:
            db.set_progress_handler(None, 0)
