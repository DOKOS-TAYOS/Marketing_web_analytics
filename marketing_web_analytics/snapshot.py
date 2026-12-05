"""Bounded offline validation of the structural graph contract."""

import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from .graph import _hyperlink_depths, normalize_url, page_id


MAX_SNAPSHOT_BYTES = 512 * 1024**2
MAX_NODES = 1_000_000
MAX_EDGES = 2_000_000


def _object(value: object) -> dict:
    if not isinstance(value, dict):
        raise ValueError("Expected graph object")
    return value


def _array(value: object, limit: int) -> list:
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError("Invalid or excessive graph array")
    return value


def _integer(value: object, minimum: int, maximum: int) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError("Invalid graph integer")
    return value


def _url(value: object) -> str:
    if not isinstance(value, str) or len(value) > 8192 or normalize_url(value) != value:
        raise ValueError("Expected normalized graph URL")
    return value


def _nullable_text(value: object) -> None:
    if value is not None and not isinstance(value, str):
        raise ValueError("Invalid graph metadata")


def validate_snapshot(data: object) -> dict:
    """Validate structural v1 fields, identities, edges, coverage and BFS depth.

    Optional crawl diagnostics are carried as opaque metadata, not trusted as
    proof of coverage. No network policy or fetch is performed.
    """
    graph = _object(data)
    _integer(graph.get("schema_version"), 1, 1)
    site = _url(graph.get("site"))
    seed_host = urlsplit(site).hostname
    hosts = _array(graph.get("allowed_hosts", [seed_host]), 33)
    if any(not isinstance(host, str) or not host or
           urlsplit(_url("https://" + host + "/")).hostname != host for host in hosts):
        raise ValueError("Invalid graph host")
    if len(set(hosts)) != len(hosts) or seed_host not in hosts:
        raise ValueError("Invalid graph host scope")
    host_set = set(hosts)
    crawl_id = graph.get("crawl_id")
    if not isinstance(crawl_id, str) or not crawl_id.strip() or len(crawl_id) > 1024:
        raise ValueError("Invalid crawl ID")
    created = graph.get("created_at")
    if not isinstance(created, str) or len(created) > 64:
        raise ValueError("Invalid creation time")
    if datetime.fromisoformat(created).utcoffset() is None:
        raise ValueError("Creation time must contain a UTC offset")

    nodes = _array(graph.get("nodes"), MAX_NODES)
    edges = _array(graph.get("edges"), MAX_EDGES)
    by_id: dict[str, dict] = {}
    observed = 0
    for value in nodes:
        node = _object(value)
        url = _url(node.get("url"))
        identifier = node.get("id")
        if (identifier != page_id(url) or identifier in by_id
                or urlsplit(url).hostname not in host_set):
            raise ValueError("Invalid, duplicated or out-of-scope node")
        if type(node.get("observed")) is not bool:
            raise ValueError("Invalid observation flag")
        observed += int(node["observed"])
        status = node.get("status")
        if status is not None:
            _integer(status, 100, 599)
        depth = node.get("depth")
        if depth is not None:
            _integer(depth, 0, MAX_NODES - 1)
        for key in ("title", "description", "error", "language", "robots", "canonical"):
            _nullable_text(node.get(key))
        if node.get("canonical") is not None:
            _url(node["canonical"])
        headings = node.get("h1")
        if headings is not None and any(not isinstance(item, str) for item in
                                        _array(headings, MAX_NODES)):
            raise ValueError("Invalid H1 metadata")
        if not node["observed"] and any(node.get(key) is not None for key in (
            "status", "title", "description", "error", "language", "robots", "canonical", "h1"
        )):
            raise ValueError("Unobserved node contains observed metadata")
        sources = _array(node.get("discovery_sources", []), 5)
        if any(not isinstance(item, str) or item not in
               ("seed", "sitemap", "hyperlink", "redirect", "collected") for item in sources):
            raise ValueError("Invalid discovery source")
        if len(set(sources)) != len(sources):
            raise ValueError("Duplicate discovery source")
        by_id[identifier] = node

    seed = page_id(site)
    if seed not in by_id:
        raise ValueError("Graph lacks seed node")
    adjacency: dict[str, list[str]] = defaultdict(list)
    seen: set[tuple[str, str]] = set()
    for value in edges:
        edge = _object(value)
        source, target = edge.get("source"), edge.get("target")
        if (not isinstance(source, str) or not isinstance(target, str)
                or source not in by_id or target not in by_id
                or not by_id[source]["observed"] or edge.get("type") != "hyperlink"
                or (source, target) in seen):
            raise ValueError("Invalid or duplicate hyperlink")
        _integer(edge.get("count"), 1, 2_000_000)
        seen.add((source, target))
        adjacency[source].append(target)
    depths = _hyperlink_depths(seed, adjacency)
    if any(node.get("depth") != depths.get(identifier) for identifier, node in by_id.items()):
        raise ValueError("Graph depth does not match hyperlink distances")
    coverage = _object(graph.get("coverage"))
    if (_integer(coverage.get("observed"), 0, MAX_NODES) != observed
            or _integer(coverage.get("discovered"), 0, MAX_NODES) != len(nodes)):
        raise ValueError("Graph coverage does not match nodes")
    if "crawl" in graph:
        _object(graph["crawl"])
    return graph


def _unique_pairs(pairs: list[tuple[str, object]]) -> dict:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON member")
        result[key] = value
    return result


def _invalid_constant(value: str) -> None:
    raise ValueError("Non-finite JSON number")


def _read_bounded_json(path: Path, *, max_bytes: int, limit_error: str,
                       encoding_error: str) -> object:
    """Read strict UTF-8 JSON with a caller-specific input bound."""
    with path.open("rb") as stream:
        raw = stream.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError(limit_error)
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs,
                          parse_constant=_invalid_constant)
    except (UnicodeError, RecursionError) as exc:
        raise ValueError(encoding_error) from exc


def load_snapshot(path: Path) -> dict:
    """Read a bounded UTF-8 snapshot, rejecting duplicate JSON keys."""
    return validate_snapshot(_read_bounded_json(
        path, max_bytes=MAX_SNAPSHOT_BYTES,
        limit_error="Snapshot exceeds offline import limit",
        encoding_error="Invalid snapshot encoding or nesting",
    ))
