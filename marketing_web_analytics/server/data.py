"""Bounded read-only operations over existing graph and Search Console data."""

import math
import re
import sqlite3
import unicodedata
from functools import lru_cache
from pathlib import Path
from urllib.parse import unquote
from contextlib import AbstractContextManager
from datetime import date, timedelta
from typing import Literal

from .._sqlite import read_analytics
from ..analytics import summarize_pages
from ..gsc import parse_row
from ..page_identity import EMPTY_PAGE_IDENTITY, PageIdentity, build_page_identity, project_graph
from ..snapshot import _read_bounded_json, load_snapshot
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


@lru_cache(maxsize=2)
def _identity_at_revision(path: Path, revision: tuple[int, ...]) -> PageIdentity:
    # Only the small identity index survives the bounded snapshot read.
    return build_page_identity(load_snapshot(path))


def dataset_page_identity(dataset: Dataset) -> PageIdentity:
    """Resolve against the current graph; invalidate the index on atomic replacement."""
    try:
        stat = dataset.graph.stat()
    except FileNotFoundError:
        # Standalone analytics without a graph retain their original identities.
        return EMPTY_PAGE_IDENTITY
    revision = (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    return _identity_at_revision(dataset.graph, revision)


def logical_graph_data(dataset: Dataset) -> tuple[dict, PageIdentity]:
    """Internal logical view; the graph/reconciliation endpoints retain the raw snapshot."""
    raw = graph_data(dataset)
    identity = build_page_identity(raw)
    return project_graph(raw, identity), identity


def _register_page_identity(connection: sqlite3.Connection, identity: PageIdentity) -> None:
    connection.create_function("logical_page", 1, lru_cache(maxsize=16_384)(identity.resolve),
                               deterministic=True)


def reconciliation_data(dataset: Dataset) -> dict | None:
    """Read only the companion of the current configured graph, never a client path."""
    graph = graph_data(dataset)
    metadata = graph.get("crawl", {}).get("supplemental")
    if metadata is None:
        return None
    if not isinstance(metadata, dict):
        raise ValueError("Invalid reconciliation metadata")
    name = metadata.get("reconciliation")
    if (not isinstance(name, str)
            or not re.fullmatch(r"reconciliation-\d{8}T\d{6}\.\d{6}Z-[a-f0-9]{32}\.json", name)
            or not name.endswith("-" + graph["crawl_id"] + ".json")):
        raise ValueError("Invalid reconciliation companion name")
    path = dataset.graph.parent / name
    if path.is_symlink() or path.resolve().parent != dataset.graph.parent.resolve():
        raise ValueError("Invalid reconciliation companion path")
    if not path.exists():
        return None
    if not path.is_file():
        raise ValueError("Invalid reconciliation companion")
    report = _read_bounded_json(
        path, max_bytes=128 * 1024**2,
        limit_error="Reconciliation companion exceeds size limit",
        encoding_error="Invalid reconciliation companion encoding",
    )
    if (not isinstance(report, dict) or report.get("schema_version") != 1
            or report.get("crawl_id") != graph["crawl_id"] or report.get("site") != graph["site"]
            or not isinstance(report.get("candidates"), list)
            or len(report["candidates"]) > 100_000
            or report.get("candidate_count") != len(report["candidates"])):
        raise ValueError("Reconciliation companion does not match the current graph")
    return report


def _analytics_source(dataset: Dataset) -> tuple[str, str]:
    if dataset.database is None or dataset.property is None:
        raise ValueError("Dataset does not have Search Console data")
    return dataset.database.as_uri() + "?mode=ro", dataset.property


def _range(start: date, end: date) -> int:
    if type(start) is not date or type(end) is not date:
        raise ValueError("Expected calendar dates")
    days = (end - start).days + 1
    if days < 1:
        raise ValueError("Select an ordered calendar interval")
    return days


def _read_connection(uri: str, *, deadline_seconds: int | None = None) -> AbstractContextManager[sqlite3.Connection]:
    """Keep the server's shorter SQLite lock timeout."""
    return read_analytics(uri, timeout=3.0, deadline_seconds=deadline_seconds)


def _coverage_counts(coverage: list[tuple[str, str, int]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for day, status, count in coverage:
        if (day in counts or date.fromisoformat(day).isoformat() != day
                or status not in {"visible_exhausted", "row_cap"}
                or type(count) is not int or not 0 <= count <= 50_000):
            raise ValueError("Invalid stored coverage")
        counts[day] = count
    return counts


def _checked_coverage(connection: sqlite3.Connection, args: list[str]) -> list[tuple[str, str, int]]:
    """Validate collection counts in the same read transaction as analytics."""
    coverage = connection.execute(
        "SELECT day,coverage,row_count FROM collection "
        "WHERE property=? AND day BETWEEN ? AND ? ORDER BY day", args
    ).fetchall()
    counts = _coverage_counts(coverage)
    actual = dict(connection.execute(
        "SELECT day,COUNT(*) FROM observation WHERE property=? AND day BETWEEN ? AND ? GROUP BY day",
        args).fetchall())
    if any(day not in counts or count != counts[day] for day, count in actual.items()) or any(
            actual.get(day, 0) != count for day, count in counts.items()):
        raise ValueError("Inconsistent stored observations")
    return coverage


def viewer_data(dataset: Dataset, start: date, end: date) -> dict:
    """Reuse the existing bounded detailed export contract; never send a database file."""
    if _range(start, end) > 366:
        raise ValueError("Detailed viewer-data export supports up to 366 days; use viewer-records")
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


def _fold_page_text(value: str) -> str:
    """Case/accent-insensitive literal matching, never SQL wildcards."""
    return "".join(char for char in unicodedata.normalize("NFKD", value.casefold())
                   if not unicodedata.combining(char))


def aggregate(dataset: Dataset, start: date, end: date, group: Group, *,
              page: str | None = None, query: str | None = None,
              limit: int | None = 100, offset: int = 0, sort: Sort = 'impressions',
              query_contains: str | None = None, page_contains: str | None = None,
              whole_series: bool = False) -> dict:
    """Aggregate visible page/query rows with fixed SQL and an explicit coverage window."""
    days = _range(start, end)
    if (group not in _GROUPS or sort not in _SORT
            or (limit is None and (group != "day" or offset or whole_series))
            or (limit is not None and (type(limit) is not int or not 1 <= limit <= 500))
            or (whole_series and (group != "day" or offset))):
        raise ValueError("Invalid grouping or limit")
    if type(offset) is not int or not 0 <= offset <= 100_000:
        raise ValueError("Invalid offset")
    for value in (page, query):
        if value is not None and (not isinstance(value, str) or len(value) > 8192):
            raise ValueError("Invalid exact filter")
    if query_contains is not None and (query is not None or not isinstance(query_contains, str)
            or not 1 <= len(query_contains.strip()) <= 200 or len(query_contains) > 200
            or any(ord(char) < 32 for char in query_contains)):
        raise ValueError("Invalid literal query substring")
    identity = (dataset_page_identity(dataset) if group == "page" or page is not None
                else EMPTY_PAGE_IDENTITY)
    title_matches: set[str] = set()
    term = ""
    if page_contains is not None:
        if (group != "page" or any(value is not None for value in (page, query, query_contains))
                or not isinstance(page_contains, str) or not 1 <= len(page_contains.strip()) <= 200
                or len(page_contains) > 200 or any(ord(char) < 32 for char in page_contains)):
            raise ValueError("Invalid literal page substring")
        term = _fold_page_text(page_contains.strip())
        if not term:
            raise ValueError("Invalid literal page substring")
        title_matches = {identity.resolve(node["url"]) for node in graph_data(dataset)["nodes"]
                         if term in _fold_page_text(node.get("title") or "")
                         or term in _fold_page_text(unquote(node["url"]))}
    uri, prop = _analytics_source(dataset)
    column = "logical_page(page)" if group == "page" else _GROUPS[group]
    bucket_days = 1
    if whole_series and limit is not None and days > limit:
        # Fixed-width calendar buckets cover the entire selected interval,
        # not just the first LIMIT days. ISO dates and integer widths are
        # application-generated; no model-supplied SQL is interpolated.
        bucket_days = (days + limit - 1) // limit
        origin = start.isoformat()
        column = (f"date('{origin}', '+' || "
                  f"(CAST(julianday(day)-julianday('{origin}') AS INTEGER)/{bucket_days}*{bucket_days}) "
                  "|| ' days')")
    args = [prop, start.isoformat(), end.isoformat()]
    where = "property=? AND day BETWEEN ? AND ?"
    filters = list(args)
    if page is not None:
        where += " AND logical_page(page)=?"
        filters.append(identity.resolve(page))
    if query is not None:
        where += " AND query=?"
        filters.append(query)
    if query_contains is not None:
        # Literal substring, not LIKE pattern or model-generated SQL. SQLite lower is ASCII-only.
        where += " AND instr(lower(query), lower(?)) > 0"
        filters.append(query_contains)
    # Match at group level so an alias match includes every contribution.
    having = " HAVING MAX(matches_page(page))=1" if page_contains is not None else ""
    order = column if group in {"day", "total"} else _SORT[sort] + ", " + column
    with _read_connection(uri, deadline_seconds=60) as connection:
        _register_page_identity(connection, identity)
        if page_contains is not None:
            @lru_cache(maxsize=16384)
            def matches_page(url: str) -> int:
                return int(identity.resolve(url) in title_matches or term in _fold_page_text(unquote(url)))
            connection.create_function("matches_page", 1, matches_page, deterministic=True)
        connection.execute("BEGIN")
        coverage = _checked_coverage(connection, args)
        # Fixed identifiers and application-generated calendar buckets only.
        rows = connection.execute(
            f"SELECT {column}, SUM(clicks), SUM(impressions), SUM(position*impressions) "
            f"FROM observation WHERE {where} GROUP BY {column}{having} ORDER BY {order} LIMIT ? OFFSET ?",
            (*filters, -1 if limit is None else limit + 1, offset),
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
        "offset": offset, "has_next": limit is not None and len(rows) > limit,
        **({"page_contains": page_contains} if page_contains is not None else {}),
        **({"bucket_days": bucket_days} if bucket_days > 1 else {}),
    }


def seo_opportunities(dataset: Dataset, start: date, end: date, *,
                      group: Literal["page", "query"], limit: int) -> dict:
    """Rank all visible candidates matching fixed CTR/impression thresholds."""
    days = _range(start, end)
    if group not in {"page", "query"} or type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("Invalid SEO ranking")
    uri, prop = _analytics_source(dataset)
    column = "logical_page(page)" if group == "page" else _GROUPS[group]
    identity = dataset_page_identity(dataset) if group == "page" else EMPTY_PAGE_IDENTITY
    args = [prop, start.isoformat(), end.isoformat()]
    with _read_connection(uri, deadline_seconds=60) as connection:
        _register_page_identity(connection, identity)
        connection.execute("BEGIN")
        coverage = _checked_coverage(connection, args)
        rows = connection.execute(
            f"SELECT {column}, SUM(clicks), SUM(impressions), SUM(position*impressions) "
            f"FROM observation WHERE property=? AND day BETWEEN ? AND ? GROUP BY {column} "
            f"HAVING SUM(impressions)>=100 AND 1.0*SUM(clicks)/SUM(impressions)<=0.02 "
            f"ORDER BY SUM(impressions) DESC, {column} LIMIT ?", (*args, limit + 1)
        ).fetchall()
    return {"items": [_metric(*row) for row in rows[:limit]],
            "coverage": [{"day": d, "status": s, "row_count": n} for d,s,n in coverage],
            "requested_days": days, "has_next": len(rows) > limit}


def traffic_changes(dataset: Dataset, start: date, end: date, *,
                    direction: Literal["gains", "losses"], limit: int) -> dict:
    """Compare page clicks over adjacent periods, excluding unobserved groups."""
    days = _range(start, end)
    if (start.toordinal() <= days or direction not in {"gains", "losses"}
            or type(limit) is not int or not 1 <= limit <= 50):
        raise ValueError("Invalid adjacent-period comparison")
    previous_start, previous_end = start - timedelta(days=days), start - timedelta(days=1)
    uri, prop = _analytics_source(dataset)
    args = [prop, previous_start.isoformat(), end.isoformat()]
    order = "DESC" if direction == "gains" else "ASC"
    sign = ">" if direction == "gains" else "<"
    identity = dataset_page_identity(dataset)
    with _read_connection(uri, deadline_seconds=60) as connection:
        _register_page_identity(connection, identity)
        connection.execute("BEGIN")
        coverage = _checked_coverage(connection, args)
        complete = len(coverage) == 2 * days and all(s == "visible_exhausted" for _,s,_ in coverage)
        rows = []
        if complete:
            # One transaction and a fixed GROUP BY over all pages. Require
            # observed rows in both periods, not zero-filled missing pages.
            rows = connection.execute(
                "WITH compared AS (SELECT logical_page(page) AS page, "
                "SUM(CASE WHEN day<? THEN clicks END) AS previous, "
                "SUM(CASE WHEN day>=? THEN clicks END) AS current "
                "FROM observation WHERE property=? AND day BETWEEN ? AND ? GROUP BY logical_page(page)) "
                "SELECT page,previous,current,current-previous AS delta FROM compared "
                f"WHERE previous IS NOT NULL AND current IS NOT NULL AND current-previous {sign} 0 "
                f"ORDER BY delta {order},page LIMIT ?",
                (start.isoformat(), start.isoformat(), *args, limit + 1)
            ).fetchall()
    values = []
    for page, previous, current, delta in rows[:limit]:
        if not (type(previous) is int and type(current) is int
                and 0 <= previous <= 2**53-1 and 0 <= current <= 2**53-1):
            raise ValueError("Invalid stored clicks")
        values.append([page, previous, current, delta, 100.0 * delta / previous if previous else None])
    return {"rows": values, "comparable": complete, "has_next": len(rows) > limit,
            "coverage": [{"day": d, "status": s, "row_count": n} for d,s,n in coverage],
            "requested_days": 2 * days, "previous_start": previous_start.isoformat(),
            "previous_end": previous_end.isoformat()}


def viewer_dates(dataset: Dataset) -> dict:
    uri, prop = _analytics_source(dataset)
    with _read_connection(uri) as connection:
        start, end = connection.execute(
            "SELECT MIN(day), MAX(day) FROM collection WHERE property=?", (prop,)
        ).fetchone()
    if start is not None and (date.fromisoformat(start).isoformat() != start
                              or date.fromisoformat(end).isoformat() != end):
        raise ValueError("Invalid stored dates")
    return {"property": prop, "start": start, "end": end}


def viewer_records(dataset: Dataset, start: date, end: date) -> dict:
    """Read all observations in a valid calendar interval, without transferring SQLite."""
    if type(start) is not date or type(end) is not date or start > end:
        raise ValueError("Expected an ordered calendar interval")
    days = (end - start).days + 1
    uri, prop = _analytics_source(dataset)
    args = (prop, start.isoformat(), end.isoformat())
    records = []
    actual = {}
    with _read_connection(uri, deadline_seconds=30) as connection:
        connection.execute("BEGIN")
        coverage = connection.execute(
            "SELECT day,coverage,row_count FROM collection "
            "WHERE property=? AND day BETWEEN ? AND ? ORDER BY day", args
        ).fetchall()
        counts = _coverage_counts(coverage)
        for day, page, query, clicks, impressions, position in connection.execute(
            "SELECT day,page,query,clicks,impressions,position FROM observation "
            "WHERE property=? AND day BETWEEN ? AND ? ORDER BY day,page,query", args
        ):
            if day not in counts:
                raise ValueError("Observation outside stored coverage")
            row = parse_row({"keys": [page, query], "clicks": clicks,
                             "impressions": impressions, "position": position})
            actual[day] = actual.get(day, 0) + 1
            records.append([day, row.page, row.query, row.clicks, row.impressions, row.position])
        if any(actual.get(day, 0) != count for day, count in counts.items()):
            raise ValueError("Inconsistent stored observations")
    return {"property": prop, "start": args[1], "end": args[2], "days": days,
            "coverage": coverage, "records": records}