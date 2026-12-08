"""Versioned local SQLite store for final web page/query observations."""

import json
import sqlite3
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path

from ._sqlite import read_analytics
from .gsc import SearchDay, parse_row, validate_property
from .snapshot import validate_snapshot


MAX_DETAIL_ROWS = 100_000
MAX_DETAIL_BYTES = 32 * 1024**2


_SCHEMA = """
CREATE TABLE IF NOT EXISTS collection (
    property TEXT NOT NULL, day TEXT NOT NULL,
    coverage TEXT NOT NULL CHECK(coverage IN ('visible_exhausted','row_cap')),
    requests INTEGER NOT NULL, row_count INTEGER NOT NULL, collected_at TEXT NOT NULL,
    PRIMARY KEY(property, day)
);
CREATE TABLE IF NOT EXISTS observation (
    property TEXT NOT NULL, day TEXT NOT NULL, page TEXT NOT NULL, query TEXT NOT NULL,
    clicks INTEGER NOT NULL, impressions INTEGER NOT NULL, position REAL NOT NULL,
    PRIMARY KEY(property, day, page, query),
    FOREIGN KEY(property, day) REFERENCES collection(property, day) ON DELETE CASCADE
);
"""


def _connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    try:
        connection.execute("PRAGMA foreign_keys=ON")
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            tables = connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
            if tables:
                raise ValueError("Refusing to initialize an unrelated database")
            connection.executescript("BEGIN;\n" + _SCHEMA + "\nPRAGMA user_version=1;\nCOMMIT;")
        elif version != 1:
            raise ValueError("Unsupported analytics schema version")
        return connection
    except BaseException:
        connection.close()
        raise


def store_day(path: Path, day: SearchDay) -> None:
    """Replace one property/day atomically; failed collection never writes."""
    validate_property(day.property)
    if (type(day.day) is not date or day.coverage not in ("visible_exhausted", "row_cap")
            or type(day.requests) is not int or not 1 <= day.requests <= 100
            or len(day.rows) > 50_000):
        raise ValueError("Invalid collection metadata")
    rows = [parse_row({"keys": [row.page, row.query], "clicks": row.clicks,
                       "impressions": row.impressions, "position": row.position})
            for row in day.rows]
    if len({(row.page, row.query) for row in rows}) != len(rows):
        raise ValueError("Duplicate observation")
    key = day.property, day.day.isoformat()
    with closing(_connect(path)) as connection, connection:
        connection.execute("BEGIN IMMEDIATE")
        old = connection.execute(
            "SELECT coverage FROM collection WHERE property=? AND day=?", key
        ).fetchone()
        if old == ("visible_exhausted",) and day.coverage == "row_cap":
            raise ValueError("Refusing to replace exhausted visible data with capped data")
        connection.execute("DELETE FROM collection WHERE property=? AND day=?", key)
        connection.execute("INSERT INTO collection VALUES(?,?,?,?,?,?)",
                           (*key, day.coverage, day.requests, len(rows),
                            datetime.now(timezone.utc).isoformat()))
        connection.executemany("INSERT INTO observation VALUES(?,?,?,?,?,?,?)",
                               ((*key, row.page, row.query, row.clicks,
                                 row.impressions, row.position) for row in rows))


def summarize_pages(path: Path, property_id: str, start: date, end: date, *,
                    include_details: bool = False) -> dict:
    """Read-only aggregation over returned query-visible rows, never property totals."""
    validate_property(property_id)
    if type(start) is not date or type(end) is not date or not 0 <= (end-start).days <= 365:
        raise ValueError("Invalid date range")
    uri = path.resolve().as_uri() + "?mode=ro"
    with read_analytics(uri, deadline_seconds=15.0) as connection:
        connection.execute("BEGIN")
        args = property_id, start.isoformat(), end.isoformat()
        coverage = connection.execute(
            "SELECT day, coverage, row_count FROM collection "
            "WHERE property=? AND day BETWEEN ? AND ? ORDER BY day", args
        ).fetchall()
        raw = connection.execute(
            "SELECT page, SUM(clicks), SUM(impressions), SUM(position*impressions), "
            "MAX(CASE WHEN clicks>0 THEN day END), MAX(CASE WHEN impressions>0 THEN day END) "
            "FROM observation WHERE property=? AND day BETWEEN ? AND ? GROUP BY page "
            "ORDER BY page LIMIT 100001", args
        ).fetchall()
        if len(raw) > 100_000:
            raise ValueError("Analytics page limit exceeded")
        details = []
        if include_details:
            size = 0
            for day, page, query, clicks, impressions, position in connection.execute(
                "SELECT day,page,query,clicks,impressions,position FROM observation "
                "WHERE property=? AND day BETWEEN ? AND ? ORDER BY day,page,query LIMIT ?",
                (*args, MAX_DETAIL_ROWS + 1),
            ):
                row = parse_row({"keys": [page, query], "clicks": clicks,
                                 "impressions": impressions, "position": position})
                record = [day, row.page, row.query, row.clicks, row.impressions, row.position]
                serialized = json.dumps(record, ensure_ascii=True)
                size += len(serialized) + 1 + 5 * sum(serialized.count(c) for c in "<>&")
                if len(details) >= MAX_DETAIL_ROWS or size > MAX_DETAIL_BYTES:
                    raise ValueError("Interactive analytics exceeds export limits; narrow the range")
                details.append(record)
    pages = [{"page": page, "clicks": clicks, "impressions": impressions,
              "ctr": clicks / impressions if impressions else None,
              "position": weighted / impressions if impressions else None,
              "last_click_in_interval": last_click, "last_impression_in_interval": last_impression}
             for page, clicks, impressions, weighted, last_click, last_impression in raw]
    return {"property": property_id, "start": start.isoformat(), "end": end.isoformat(),
            "search_type": "web", "aggregation": "byPage", "dimensions": ["page", "query"],
            "data_state": "final", "coverage": [
                {"day": day, "status": status, "row_count": count}
                for day, status, count in coverage],
            "requested_days": (end-start).days+1, "pages": pages,
            **({"records": details} if include_details else {})}

def summarize_queries(path: Path, property_id: str, start: date, end: date) -> dict:
    """Explicit opt-in export of query aggregates, never raw page-query rows."""
    validate_property(property_id)
    if type(start) is not date or type(end) is not date or not 0 <= (end-start).days <= 365:
        raise ValueError("Invalid date range")
    args = property_id, start.isoformat(), end.isoformat()
    with read_analytics(path.resolve().as_uri() + "?mode=ro", deadline_seconds=15.0) as connection:
        connection.execute("BEGIN")
        coverage = connection.execute(
            "SELECT day, coverage, row_count FROM collection "
            "WHERE property=? AND day BETWEEN ? AND ? ORDER BY day", args).fetchall()
        raw = connection.execute(
            "SELECT query, SUM(clicks), SUM(impressions), SUM(position*impressions), "
            "COUNT(DISTINCT CASE WHEN impressions>0 THEN page END), MAX(day) "
            "FROM observation WHERE property=? AND day BETWEEN ? AND ? "
            "GROUP BY query ORDER BY query LIMIT 100001", args).fetchall()
        if len(raw) > 100_000:
            raise ValueError("Analytics query limit exceeded")
    queries = []
    for query, clicks, impressions, weighted, pages, last_seen in raw:
        if not 0 <= clicks <= impressions <= 2**53 - 1:
            raise ValueError("Analytics count outside safe display range")
        queries.append({"query": query, "query_word_count": len(query.split()),
                        "pages_with_impressions": pages, "clicks": clicks,
                        "impressions": impressions, "ctr": clicks / impressions if impressions else None,
                        "position": weighted / impressions if impressions else None,
                        "last_recorded_in_interval": last_seen})
    return {"property": property_id, "start": args[1], "end": args[2],
            "search_type": "web", "aggregation": "byPage", "dimensions": ["page", "query"],
            "data_state": "final", "coverage": [
                {"day": day, "status": status, "row_count": count} for day, status, count in coverage],
            "requested_days": (end-start).days+1, "queries": queries}


def associate_pages(graph: dict, summary: dict) -> dict:
    """Match exact raw page URL identities; never infer canonical equivalence."""
    graph = validate_snapshot(graph)
    nodes = {node["url"]: node["id"] for node in graph["nodes"]}
    matched = {}
    unmatched = []
    for row in summary["pages"]:
        for key in ("clicks", "impressions"):
            if type(row[key]) is not int or not 0 <= row[key] <= 2**53 - 1:
                raise ValueError("Analytics count outside safe display range")
        node = nodes.get(row["page"])
        if node is None:
            unmatched.append(row)
        else:
            matched[node] = {key: row.get(key) for key in ("clicks", "impressions", "ctr", "position",
                             "last_click_in_interval", "last_impression_in_interval")}
    return {**{key: summary[key] for key in ("property", "start", "end", "search_type",
                "aggregation", "dimensions", "data_state", "coverage", "requested_days")},
            "matched": matched, "unmatched_count": len(unmatched),
            "unmatched_sample": unmatched[:100],
            **({"records": summary["records"]} if "records" in summary else {})}
