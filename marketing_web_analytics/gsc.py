"""Read-only Search Console daily page/query collection, independent of crawling."""

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlsplit


READONLY_SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
ROW_LIMIT = 25_000
DAY_LIMIT = 50_000
Query = Callable[[str, dict], dict]


@dataclass(frozen=True)
class SearchRow:
    page: str
    query: str
    clicks: int
    impressions: int
    position: float


@dataclass(frozen=True)
class SearchDay:
    property: str
    day: date
    rows: tuple[SearchRow, ...]
    requests: int
    coverage: str


def validate_property(value: str) -> str:
    """Preserve Google's exact property identifier; never infer authorization."""
    if not isinstance(value, str) or not value or len(value) > 8192 or any(
        ord(char) <= 32 or ord(char) == 127 for char in value
    ):
        raise ValueError("Invalid property identifier")
    if value.startswith("sc-domain:"):
        domain = value.removeprefix("sc-domain:")
        if not domain or not domain.isascii() or any(
            char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-"
            for char in domain
        ) or "." not in domain:
            raise ValueError("Invalid domain property")
    else:
        parts = urlsplit(value)
        if (parts.scheme not in ("http", "https") or not parts.hostname
                or parts.username is not None or parts.password is not None
                or parts.query or parts.fragment):
            raise ValueError("Invalid URL-prefix property")
    return value


def _count(value: object) -> int:
    if type(value) not in (int, float) or not 0 <= value <= 10**12 or int(value) != value:
        raise ValueError("Invalid Search Console count")
    return int(value)


def parse_row(value: object) -> SearchRow:
    if not isinstance(value, dict):
        raise ValueError("Invalid Search Console row")
    keys = value.get("keys")
    if (not isinstance(keys, list) or len(keys) != 2 or
            any(not isinstance(key, str) or len(key) > 8192 for key in keys)
            or not keys[0]):
        raise ValueError("Invalid page/query keys")
    page, query = keys
    # Raw API page identity is retained even if the native crawler cannot normalize it.
    parts = urlsplit(page)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("Invalid page dimension")
    clicks, impressions = _count(value.get("clicks")), _count(value.get("impressions"))
    position = value.get("position")
    if (clicks > impressions or type(position) not in (int, float)
            or not math.isfinite(position) or not 0 <= position <= 10**9
            or (impressions and position < 1)):
        raise ValueError("Invalid Search Console metrics")
    return SearchRow(page, query, clicks, impressions, float(position))


def collect_day(query: Query, property_id: str, day: date, *,
                row_limit: int = ROW_LIMIT, max_rows: int = DAY_LIMIT) -> SearchDay:
    """Collect one final Pacific-time day of web page/query rows.

    The query callback owns OAuth and bounded network execution. A failure raises
    without returning partial rows for storage. Exhausted means only the visible
    API result ended, never that all searches were exposed.
    """
    validate_property(property_id)
    if type(day) is not date:
        raise ValueError("Expected a calendar date")
    if (type(row_limit) is not int or type(max_rows) is not int
            or not 1 <= row_limit <= ROW_LIMIT or not 1 <= max_rows <= DAY_LIMIT
            or (max_rows + row_limit - 1) // row_limit > 100):
        raise ValueError("Invalid pagination limits")
    rows: dict[tuple[str, str], SearchRow] = {}
    requests = 0
    while len(rows) < max_rows:
        limit = min(row_limit, max_rows - len(rows))
        response = query(property_id, {
            "startDate": day.isoformat(), "endDate": day.isoformat(),
            "dimensions": ["page", "query"], "type": "web",
            "aggregationType": "auto", "dataState": "final",
            "rowLimit": limit, "startRow": len(rows),
        })
        requests += 1
        if not isinstance(response, dict) or response.get("responseAggregationType") != "byPage":
            raise ValueError("Unexpected Search Console aggregation")
        batch = response.get("rows", [])
        if not isinstance(batch, list) or len(batch) > limit:
            raise ValueError("Invalid Search Console page")
        for value in batch:
            row = parse_row(value)
            key = row.page, row.query
            if key in rows:
                raise ValueError("Duplicate key across Search Console pages")
            rows[key] = row
        if len(batch) < limit:
            return SearchDay(property_id, day, tuple(rows.values()), requests, "visible_exhausted")
    return SearchDay(property_id, day, tuple(rows.values()), requests, "row_cap")


def google_query(service: object) -> Query:
    """Adapt an externally authenticated official Google API client.

    Construct the service with READONLY_SCOPE and a bounded HTTP transport.
    No implicit credential discovery, token persistence, retries or login here.
    """
    def query(property_id: str, request: dict) -> dict:
        return service.searchanalytics().query(siteUrl=property_id, body=request).execute(num_retries=0)
    return query
