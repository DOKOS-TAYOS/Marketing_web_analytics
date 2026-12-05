"""Read-only URL discovery sources and reconciliation against a native crawl."""

from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path
import re

from ._sqlite import read_analytics
from .graph import normalize_url
from .gsc import validate_property
from .site import SiteSession


MAX_CANDIDATES = 100_000
MAX_SOURCE_BYTES = 32 * 1024**2


@dataclass(frozen=True)
class UrlCandidate:
    """One raw URL identity supplied by an independent discovery source."""

    url: str
    source: str
    last_impression: str | None = None
    last_click: str | None = None
    historical_clicks: int | None = None
    historical_impressions: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.url, str) or not 1 <= len(self.url) <= 8192:
            raise ValueError("Invalid collected URL length")
        if not isinstance(self.source, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", self.source):
            raise ValueError("Invalid URL source identifier")
        for value in (self.last_impression, self.last_click):
            if value is not None and (not isinstance(value, str) or len(value) != 10
                                      or date.fromisoformat(value).isoformat() != value):
                raise ValueError("Invalid historical activity date")
        for value in (self.historical_clicks, self.historical_impressions):
            if value is not None and (type(value) is not int or not 0 <= value <= 2**53 - 1):
                raise ValueError("Invalid historical activity count")
        if (self.historical_clicks is not None and self.historical_impressions is not None
                and self.historical_clicks > self.historical_impressions):
            raise ValueError("Clicks exceed impressions")


@dataclass(frozen=True)
class ResolvedCandidate:
    candidate: UrlCandidate
    url: str | None
    rejection: str | None = None


def search_console_urls(database: Path, property_id: str) -> tuple[UrlCandidate, ...]:
    """Reuse all stored days for the exact configured property, without Google I/O."""
    validate_property(property_id)
    try:
        database.stat()
    except FileNotFoundError:
        return ()
    result: list[UrlCandidate] = []
    size = 0
    with read_analytics(database.resolve().as_uri() + "?mode=ro",
                        deadline_seconds=15.0) as connection:
        for page, last_impression, last_click, clicks, impressions in connection.execute(
            "SELECT page, MAX(CASE WHEN impressions > 0 THEN day END), "
            "MAX(CASE WHEN clicks > 0 THEN day END), SUM(clicks), SUM(impressions) "
            "FROM observation WHERE property=? GROUP BY page ORDER BY page LIMIT ?",
            (property_id, MAX_CANDIDATES + 1),
        ):
            candidate = UrlCandidate(page, "search_console", last_impression, last_click,
                                     clicks, impressions)
            size += len(candidate.url.encode("utf-8"))
            if len(result) >= MAX_CANDIDATES or size > MAX_SOURCE_BYTES:
                raise ValueError("Collected URL source exceeds local bounds")
            result.append(candidate)
    return tuple(result)


def resolve_candidates(session: SiteSession,
                       candidates: tuple[UrlCandidate, ...]) -> tuple[ResolvedCandidate, ...]:
    """Normalize once, preserving raw identity and refusing scope expansion."""
    if len(candidates) > MAX_CANDIDATES:
        raise ValueError("Too many collected URL candidates")
    size = sum(len(item.url.encode("utf-8")) for item in candidates)
    if size > MAX_SOURCE_BYTES:
        raise ValueError("Collected URL sources exceed local bounds")
    result = []
    for item in candidates:
        try:
            url = normalize_url(item.url)
        except ValueError:
            result.append(ResolvedCandidate(item, None, "invalid_url"))
            continue
        try:
            url = session.transport.policy.validate_url(url)
        except ValueError:
            result.append(ResolvedCandidate(item, url, "outside_scope_or_network_policy"))
            continue
        if not session.in_scope(url):
            result.append(ResolvedCandidate(item, url, "outside_scope_or_network_policy"))
        else:
            result.append(ResolvedCandidate(item, url))
    return tuple(result)


def _state(node: dict | None, acquisition: dict, hop: dict | None, blocked: bool) -> str:
    if node is None or not node["observed"]:
        return "blocked_by_policy" if blocked else "not_attempted"
    status = node["status"]
    if hop is not None:
        return "redirect"
    if acquisition.get("retained_from"):
        return "retained_observation"
    error = node["error"] or acquisition.get("error")
    if error in ("robots_denied", "network_policy_denied"):
        return "blocked_by_policy"
    if error is not None:
        return "acquisition_error"
    if acquisition.get("status") == 304:
        return "revalidated"
    if status in (404, 410):
        return "not_found"
    if status in (401, 403):
        return "access_restricted"
    if status == 429:
        return "throttled"
    if status is not None and 500 <= status < 600:
        return "server_error"
    if status is not None and 200 <= status < 300:
        return "html_success" if acquisition.get("html_parsed") else "http_success"
    return "other_http" if status is not None else "not_observed"


def reconciliation(navigation: dict, expanded: dict,
                   candidates: tuple[ResolvedCandidate, ...],
                   blocked_urls: tuple[str, ...]) -> dict:
    """Describe observations, not inferred indexability, soft 404s or lost traffic."""
    original = {node["url"]: node for node in navigation["nodes"]}
    nodes = {node["url"]: node for node in expanded["nodes"]}
    incoming: Counter[str] = Counter()
    for edge in expanded["edges"]:
        incoming[edge["target"]] += 1
    by_request: dict[str, dict] = {}
    by_final: dict[str, dict] = {}
    hops: dict[str, tuple[dict, dict]] = {}
    for item in expanded["crawl"]["acquisitions"]:
        by_request.setdefault(item["requested"], item)
        if item["final"] is not None:
            by_final.setdefault(item["final"], item)
        for hop in item["redirects"]:
            hops.setdefault(hop["source"], (hop, item))
    blocked = set(blocked_urls)
    rows = []
    for resolved in candidates:
        item, url = resolved.candidate, resolved.url
        node = nodes.get(url) if url is not None and resolved.rejection is None else None
        hop, redirect_acquisition = hops.get(url, (None, {}))
        acquisition = by_request.get(url) or redirect_acquisition or by_final.get(url, {})
        if resolved.rejection is not None:
            hop, acquisition = None, {}
        state = resolved.rejection or _state(node, acquisition, hop, url in blocked)
        baseline_node = original.get(url) if node is not None else None
        rows.append({
            "source": item.source, "url": item.url, "normalized_url": url,
            "last_impression": item.last_impression, "last_click": item.last_click,
            "historical_clicks": item.historical_clicks,
            "historical_impressions": item.historical_impressions,
            "state": state,
            "in_navigation": baseline_node is not None,
            "observed_in_navigation": bool(baseline_node and baseline_node["observed"]),
            "in_expanded": node is not None,
            "observed": bool(node and node["observed"]),
            "http_status": node["status"] if node else None,
            "acquisition_status": acquisition.get("status"),
            "media_type": acquisition.get("media_type"),
            "html_parsed": acquisition.get("html_parsed"),
            "final_url": acquisition.get("final"),
            "redirect_target": hop["target"] if hop is not None else None,
            "error": (node["error"] if node else None) or acquisition.get("error"),
            "retained_from": acquisition.get("retained_from"),
            "canonical": node["canonical"] if node else None,
            "depth": node["depth"] if node else None,
            "incoming_link_sources": incoming[node["id"]] if node else None,
        })
    return {
        "schema_version": 1, "crawl_id": expanded["crawl_id"], "site": expanded["site"],
        "navigation_complete": navigation["crawl"]["complete"],
        "expanded_complete": expanded["crawl"]["complete"],
        "stop_reason": expanded["crawl"]["stop_reason"],
        "candidate_count": len(rows),
        "sources": dict(sorted(Counter(row["source"] for row in rows).items())),
        "states": dict(sorted(Counter(row["state"] for row in rows).items())),
        "missing_from_navigation": sum(not row["in_navigation"] for row in rows),
        "added_graph_nodes": len(nodes.keys() - original.keys()),
        "candidates": rows,
    }
