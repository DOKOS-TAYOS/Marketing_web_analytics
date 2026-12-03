"""Bounded read-only operations over existing graph and Search Console data."""

import math
import sqlite3
from contextlib import closing
from datetime import date
from time import monotonic
from typing import Literal

from ..analytics import summarize_pages
from ..gsc import parse_row
from ..snapshot import load_snapshot
from .settings import Dataset

Group = Literal["page", "query", "day", "total"]
Sort = Literal["impressions", "clicks", "ctr", "position"]
_GROUPS = {"page": "page", "query": "query", "day": "day", "total": "'total'"}
_SORT = {
    "impressions": "SUM(impressions) DESC",
    "clicks": "SUM(clicks) DESC",
    "ctr": "SUM(impressions)=0, 1.0*SUM(clicks)/NULLIF(SUM(impressions),0) DESC",
    "position": "SUM(impressions)=0, SUM(position*impressions)/NULLIF(SUM(impressions),0) ASC",
}


def graph_data(dataset: Dataset) -> dict:
    return load_snapshot(dataset.graph)


def _analytics_source(dataset: Dataset) -> tuple[str, str]:
    if dataset.database is None or dataset.property is None:
        raise ValueError("Dataset does not have Search Console data")
    return dataset.database.as_uri() + "?mode=ro", dataset.property


def _range(start: date, end: date) -> int:
    if type(start) is not date or type(end) is not date:
        raise ValueError("Expected calendar dates")
    days = (end - start).days + 1
    if not 1 <= days <= 366:
        raise ValueError("Select between one and 366 days")
    return days


def viewer_data(dataset: Dataset, start: date, end: date) -> dict:
    """Reuse the existing bounded detailed export contract; never send a database file."""
    _range(start, end)
    _analytics_source(dataset)
    assert dataset.database is not None and dataset.property is not None
    return summarize_pages(dataset.database, dataset.property, start, end, include_details=True)


def _metric(key: str, clicks: int, impressions: int, weighted: float) -> dict:
    if (type(clicks) is not int or type(impressions) is not int
            or not 0 <= clicks <= impressions <= 2**53 - 1 or not math.isfinite(weighted)
            or weighted < 0):
        raise ValueError("Invalid stored metric")
    return {"key": key, "clicks": clicks, "impressions": impressions,
            "ctr": clicks / impressions if impressions else None,
            "position": weighted / impressions if impressions else None}


def aggregate(dataset: Dataset, start: date, end: date, group: Group, *,
              page: str | None = None, query: str | None = None,
              limit: int = 100, offset: int = 0, sort: Sort = 'impressions') -> dict:
    """Aggregate visible page/query rows with fixed SQL and an explicit coverage window."""
    days = _range(start, end)
    if group not in _GROUPS or sort not in _SORT or type(limit) is not int or not 1 <= limit <= 500:
        raise ValueError("Invalid grouping or limit")
    if type(offset) is not int or not 0 <= offset <= 100_000:
        raise ValueError("Invalid offset")
    for value in (page, query):
        if value is not None and (not isinstance(value, str) or len(value) > 8192):
            raise ValueError("Invalid exact filter")
    uri, prop = _analytics_source(dataset)
    column = _GROUPS[group]
    args = [prop, start.isoformat(), end.isoformat()]
    where = "property=? AND day BETWEEN ? AND ?"
    filters = list(args)
    if page is not None:
        where += " AND page=?"
        filters.append(page)
    if query is not None:
        where += " AND query=?"
        filters.append(query)
    order = column if group in {"day", "total"} else _SORT[sort] + ", " + column
    with closing(sqlite3.connect(uri, uri=True, timeout=3.0)) as connection:
        connection.execute("PRAGMA trusted_schema=OFF")
        connection.execute("PRAGMA query_only=ON")
        deadline = monotonic() + 15
        connection.set_progress_handler(lambda: int(monotonic() >= deadline), 10_000)
        if connection.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise ValueError("Unsupported analytics schema version")
        connection.execute("BEGIN")
        coverage = connection.execute(
            "SELECT day,coverage,row_count FROM collection "
            "WHERE property=? AND day BETWEEN ? AND ? ORDER BY day", args
        ).fetchall()
        counts = {}
        for day, status, count in coverage:
            if (day in counts or date.fromisoformat(day).isoformat() != day
                    or status not in {"visible_exhausted", "row_cap"}
                    or type(count) is not int or not 0 <= count <= 50_000):
                raise ValueError("Invalid stored coverage")
            counts[day] = count
        actual = dict(connection.execute(
            "SELECT day,COUNT(*) FROM observation WHERE property=? AND day BETWEEN ? AND ? GROUP BY day",
            args).fetchall())
        if any(day not in counts or count != counts[day] for day, count in actual.items()) or any(
                actual.get(day, 0) != count for day, count in counts.items()):
            raise ValueError("Inconsistent stored observations")
        # The only interpolated identifiers are selected from the fixed mapping above.
        rows = connection.execute(
            f"SELECT {column}, SUM(clicks), SUM(impressions), SUM(position*impressions) "
            f"FROM observation WHERE {where} GROUP BY {column} ORDER BY {order} LIMIT ? OFFSET ?",
            (*filters, limit + 1, offset),
        ).fetchall()
    return {
        "dataset_id": dataset.id, "property": prop, "start": start.isoformat(),
        "end": end.isoformat(), "group": group, "page": page, "query": query,
        "sort": sort if group in {"page", "query"} else None,
        "aggregation": "byPage", "dimensions": ["page", "query"],
        "search_type": "web", "data_state": "final", "requested_days": days,
        "coverage": [{"day": d, "status": status, "row_count": count}
                     for d, status, count in coverage],
        "items": [_metric(*row) for row in rows[:limit]],
        "offset": offset, "has_next": len(rows) > limit,
    }


def viewer_dates(dataset: Dataset) -> dict:
    uri, prop = _analytics_source(dataset)
    with closing(sqlite3.connect(uri, uri=True, timeout=3.0)) as connection:
        connection.execute("PRAGMA trusted_schema=OFF")
        connection.execute("PRAGMA query_only=ON")
        if connection.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise ValueError("Unsupported analytics schema version")
        start, end = connection.execute(
            "SELECT MIN(day), MAX(day) FROM collection WHERE property=?", (prop,)
        ).fetchone()
    if start is not None:
        if date.fromisoformat(start).isoformat() != start or date.fromisoformat(end).isoformat() != end:
            raise ValueError("Invalid stored dates")
    return {"property": prop, "start": start, "end": end}


def viewer_records(dataset: Dataset, start: date, end: date) -> dict:
    """Match the portable viewer's bounded record window, without transferring SQLite."""
    days = (end - start).days + 1
    if not 1 <= days <= 500:
        raise ValueError("Select between one and 500 days")
    uri, prop = _analytics_source(dataset)
    args = (prop, start.isoformat(), end.isoformat())
    records = []
    actual = {}
    text_size = 0
    with closing(sqlite3.connect(uri, uri=True, timeout=3.0)) as connection:
        connection.execute("PRAGMA trusted_schema=OFF")
        connection.execute("PRAGMA query_only=ON")
        deadline = monotonic() + 30
        connection.set_progress_handler(lambda: int(monotonic() >= deadline), 10_000)
        if connection.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise ValueError("Unsupported analytics schema version")
        connection.execute("BEGIN")
        coverage = connection.execute(
            "SELECT day,coverage,row_count FROM collection "
            "WHERE property=? AND day BETWEEN ? AND ? ORDER BY day LIMIT 501", args
        ).fetchall()
        counts = {}
        for day, status, count in coverage:
            if (day in counts or date.fromisoformat(day).isoformat() != day
                    or status not in {"visible_exhausted", "row_cap"}
                    or type(count) is not int or not 0 <= count <= 50_000):
                raise ValueError("Invalid stored coverage")
            counts[day] = count
        if sum(counts.values()) > 500_000:
            raise ValueError("Viewer record limit exceeded; narrow the interval")
        for day, page, query, clicks, impressions, position in connection.execute(
            "SELECT day,page,query,clicks,impressions,position FROM observation "
            "WHERE property=? AND day BETWEEN ? AND ? ORDER BY day,page,query LIMIT 500001", args
        ):
            if day not in counts or len(records) >= 500_000:
                raise ValueError("Invalid or excessive observations")
            row = parse_row({"keys": [page, query], "clicks": clicks,
                             "impressions": impressions, "position": position})
            text_size += len(page.encode("utf-8")) + len(query.encode("utf-8"))
            if text_size > 64 * 1024**2:
                raise ValueError("Viewer text limit exceeded; narrow the interval")
            actual[day] = actual.get(day, 0) + 1
            records.append([day, row.page, row.query, row.clicks, row.impressions, row.position])
        if any(actual.get(day, 0) != count for day, count in counts.items()):
            raise ValueError("Inconsistent stored observations")
    return {"property": prop, "start": args[1], "end": args[2], "days": days,
            "coverage": coverage, "records": records}
