"""Read-time logical page identities. Keep the raw graph and observations intact.

The conservative rules mirror web/page-identity.js for the offline viewer.
Callers must validate the original snapshot before constructing the identity.
"""

from collections import defaultdict, deque
from dataclasses import dataclass
import re

_TRACKING_KEYS = frozenset({
    "utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "utm_id",
    "utm_source_platform", "utm_creative_format", "utm_marketing_tactic",
    "gclid", "dclid", "gbraid", "wbraid", "fbclid", "msclkid", "_ga", "_gl",
    "mc_cid", "mc_eid",
})
_URL = re.compile(r"(https?)://([a-z0-9.-]+)(?::(\d+))?(/[^?]*)?(\?.*)?", re.I | re.ASCII)
_PAGINATION = re.compile(r"/page/\d+(?:/|$)", re.I | re.ASCII)
_SLUG = re.compile(r"[a-z0-9][a-z0-9%-]*[a-z][a-z0-9%-]*", re.I | re.ASCII)
_PERMANENT = {301, 308}
_REDIRECTS = {301, 302, 303, 307, 308}
_MISSING = object()
URLKey = tuple[str, str, str, str]


def _parts(url: str) -> URLKey | None:
    if (not isinstance(url, str) or len(url) > 8192 or not url.isascii()
            or any(not 33 <= ord(c) <= 126 for c in url) or "\\" in url or "#" in url):
        return None
    match = _URL.fullmatch(url)
    if match is None:
        return None
    scheme, host, port, path, query = match.groups()
    scheme, host = scheme.lower(), host.lower()
    if port and port != ("443" if scheme == "https" else "80"):
        return None
    fields = query[1:].split("&") if query else []
    retained = [field for field in fields
                if field.split("=", 1)[0].lower() not in _TRACKING_KEYS]
    return scheme, host, path or "/", "?" + "&".join(retained) if retained else ""


def _slash_neutral(path: str) -> str:
    return path[:-1] if len(path) > 1 and path.endswith("/") and not path.endswith("//") else path


def _variant_key(url: str, origin_alias: bool = False) -> URLKey | None:
    parts = _parts(url)
    if parts is None:
        return None
    scheme, host, path, query = parts
    return ("" if origin_alias else scheme, host.removeprefix("www.") if origin_alias else host,
            _slash_neutral(path), query)


def _permanent_variant(a: str, b: str) -> bool:
    key = _variant_key(a, True)
    if key is not None and key == _variant_key(b, True):
        return True
    x, y = _parts(a), _parts(b)
    if x is None or y is None or x[1].removeprefix("www.") != y[1].removeprefix("www.") or x[3] != y[3]:
        return False
    leaf = _slash_neutral(x[2]).rsplit("/", 1)[-1]
    return (len(leaf) >= 8 and leaf == _slash_neutral(y[2]).rsplit("/", 1)[-1]
            and _SLUG.fullmatch(leaf) is not None
            and not any(_PAGINATION.search(path) for path in (x[2], y[2])))


def _live(node: dict | None) -> bool:
    return bool(node and node["observed"] and node.get("status") == 200 and not node.get("error"))


def _same_metadata(a: dict, b: dict) -> bool:
    title = a.get("title")
    return (_live(a) and _live(b) and isinstance(title, str) and bool(title.strip())
            and title == b.get("title")
            and all(a.get(key, _MISSING) == b.get(key, _MISSING) for key in ("description", "language"))
            and (a.get("h1") or []) == (b.get("h1") or []))


def _same_links(a: dict, b: dict, outgoing: dict[str, set[str]]) -> bool:
    left, right = outgoing.get(a["id"], set()), outgoing.get(b["id"], set())
    if abs(len(left) - len(right)) > 2:
        return False
    endpoints = {a["id"], b["id"]}
    targets = left - endpoints
    return bool(targets) and targets == right - endpoints


def _canonical_compatible(a: dict, b: dict, outgoing: dict[str, set[str]]) -> bool:
    if not _same_metadata(a, b):
        return False
    x, y = _parts(a["url"]), _parts(b["url"])
    if x is None or y is None or x[1].removeprefix("www.") != y[1].removeprefix("www."):
        return False
    if x[3] != y[3] and not ((not x[3] and re.fullmatch(r"\?[^=&?]+", y[3]))
                            or (not y[3] and re.fullmatch(r"\?[^=&?]+", x[3]))):
        return False
    if (_slash_neutral(x[2]) != _slash_neutral(y[2])
            and any(_PAGINATION.search(path) for path in (x[2], y[2]))):
        return False
    return _same_links(a, b, outgoing)


def _redirect_index(graph: dict, known: dict[str, dict]) -> dict[str, set[tuple[int, str | None]]]:
    """Optional diagnostics are untrusted; ambiguous/incomplete evidence stays separate."""
    index: dict[str, set[tuple[int, str | None]]] = defaultdict(set)
    acquisitions = graph.get("crawl", {}).get("acquisitions")
    if not isinstance(acquisitions, list) or len(acquisitions) > 100_000:
        return index
    for acquisition in acquisitions:
        hops = acquisition.get("redirects") if isinstance(acquisition, dict) else None
        if not isinstance(hops, list) or len(hops) > 20:
            continue
        for hop in hops:
            if not isinstance(hop, dict):
                continue
            source, status, target = hop.get("source"), hop.get("status"), hop.get("target")
            if not isinstance(source, str) or source not in known or type(status) is not int or status not in _REDIRECTS:
                continue
            # Only exact graph URLs can ultimately be used as alias targets.
            index[source].add((status, target if isinstance(target, str) and _parts(target) is not None else None))
    return index


@dataclass(frozen=True)
class PageIdentity:
    """Mapping to a representative graph URL, plus conservative analytics-only fallback."""

    aliases: dict[str, str]
    known_urls: frozenset[str]
    fallback: dict[URLKey, str]
    aliases_by_page: dict[str, tuple[str, ...]]

    def resolve(self, url: str) -> str:
        if url in self.known_urls:
            return self.aliases.get(url, url)
        key = _variant_key(url)
        return self.fallback.get(key, url) if key is not None else url

    def members(self, url: str) -> tuple[str, ...]:
        representative = self.resolve(url)
        return (representative, *self.aliases_by_page.get(representative, ()))


EMPTY_PAGE_IDENTITY = PageIdentity({}, frozenset(), {}, {})


def build_page_identity(graph: dict) -> PageIdentity:
    """Resolve only evidenced aliases; never infer equivalence from similar titles alone."""
    known = {node["url"]: node for node in graph["nodes"]}
    outgoing: dict[str, set[str]] = defaultdict(set)
    for edge in graph["edges"]:
        outgoing[edge["source"]].add(edge["target"])
    redirects = _redirect_index(graph, known)
    variants: dict[URLKey, list[dict]] = defaultdict(list)
    candidates: dict[str, str] = {}
    for url, node in known.items():
        key = _variant_key(url)
        if key is not None:
            variants[key].append(node)
        if url == graph["site"]:
            continue
        hops = redirects.get(url, set())
        if node.get("status") in _PERMANENT and not node.get("error") and len(hops) == 1:
            status, target_url = next(iter(hops))
            target = known.get(target_url) if target_url is not None else None
            if (status in _PERMANENT and target is not None and _permanent_variant(url, target["url"])
                    and (_live(target) or target.get("status") in _PERMANENT)):
                candidates[url] = target["url"]
            continue
        target = known.get(node.get("canonical"))
        if target is not None and target is not node and _canonical_compatible(node, target, outgoing):
            candidates[url] = target["url"]

    def rank(node: dict) -> tuple[bool, bool, bool, bool, str]:
        url = node["url"]
        parts = _parts(url)
        assert parts is not None  # ranked only inside a valid variant group
        raw_query = "?" + url.split("?", 1)[1] if "?" in url else ""
        return (url != graph["site"], node.get("canonical") != url,
                parts[3] != raw_query, not parts[2].endswith("/"), url)

    for members in variants.values():
        if len(members) != 2:
            continue
        a, b = members
        if (a["url"] in candidates or b["url"] in candidates
                or any(n.get("canonical") and n["canonical"] != n["url"] for n in members)
                or not _same_metadata(a, b) or not _same_links(a, b, outgoing)):
            continue
        target, source = sorted(members, key=rank)
        if source["url"] != graph["site"]:
            candidates[source["url"]] = target["url"]

    terminal: dict[str, str | None] = {}
    for source in candidates:
        cursor = source
        path: list[str] = []
        seen: set[str] = set()
        while cursor in candidates and cursor not in terminal and cursor not in seen:
            seen.add(cursor)
            path.append(cursor)
            cursor = candidates[cursor]
        if cursor in terminal:
            end = terminal[cursor]
        else:
            end = None if cursor in seen or not _live(known.get(cursor)) else cursor
        for url in path:
            terminal[url] = end
    aliases = {url: end for url, end in terminal.items() if end is not None and url != end}
    aliases_by_page: dict[str, list[str]] = defaultdict(list)
    for url, end in aliases.items():
        aliases_by_page[end].append(url)
    fallback: dict[URLKey, str] = {}
    for key, members in variants.items():
        identities = {aliases.get(n["url"], n["url"]) for n in members}
        if len(identities) == 1:
            url = next(iter(identities))
            node = known[url]
            if (_live(node) and (not node.get("canonical") or node["canonical"] == url)
                    and (node.get("title") or node.get("canonical") or node.get("h1"))):
                fallback[key] = url
    return PageIdentity(aliases, frozenset(known), fallback,
                        {url: tuple(members) for url, members in aliases_by_page.items()})


def project_graph(graph: dict, identity: PageIdentity) -> dict:
    """Project actual links onto representatives and recompute directed BFS depth."""
    if not identity.aliases:
        return graph
    known = {node["url"]: node for node in graph["nodes"]}
    ids = {node["id"]: known[identity.resolve(url)]["id"] for url, node in known.items()}
    nodes: list[dict] = []
    for url, node in known.items():
        if url in identity.aliases:
            continue
        sources = {s for member in identity.members(url) for s in known[member].get("discovery_sources", [])}
        nodes.append({**node, "depth": None, **({"discovery_sources": sorted(sources)} if sources else {})})
    pairs: dict[tuple[str, str], int] = defaultdict(int)
    adjacency: dict[str, list[str]] = defaultdict(list)
    for edge in graph["edges"]:
        key = ids[edge["source"]], ids[edge["target"]]
        if key not in pairs:
            adjacency[key[0]].append(key[1])
        pairs[key] += edge["count"]
    seed = known[graph["site"]]["id"]
    depths = {seed: 0}
    queue = deque([seed])
    while queue:
        source = queue.popleft()
        for target in adjacency[source]:
            if target not in depths:
                depths[target] = depths[source] + 1
                queue.append(target)
    for node in nodes:
        node["depth"] = depths.get(node["id"])
    edges = [{"source": source, "target": target, "type": "hyperlink", "count": count}
             for (source, target), count in pairs.items()]
    return {**graph, "nodes": nodes, "edges": edges,
            "coverage": {"observed": sum(n["observed"] for n in nodes), "discovered": len(nodes)}}
