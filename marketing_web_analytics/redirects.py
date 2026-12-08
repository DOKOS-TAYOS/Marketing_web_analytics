"""Observed redirect components, without inventing hyperlink edges."""

from .graph import normalize_url

_REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})


def _url(value: object) -> str | None:
    if not isinstance(value, str) or len(value) > 8192 or "#" in value:
        return None
    try:
        normalize_url(value)
    except ValueError:
        return None
    return value


def redirect_connectivity(graph: dict) -> tuple[dict[str, dict], dict]:
    """Count directed hyperlink pairs over weak components of observed redirects."""
    nodes = {n["url"]: n for n in graph["nodes"]}
    by_id = {n["id"]: n["url"] for n in graph["nodes"]}
    parents = {url: url for url in nodes}
    sizes = dict.fromkeys(nodes, 1)
    uncertain: set[str] = set()
    sources: set[str] = set()
    hops: set[tuple[str, str]] = set()
    targets: dict[str, set[str]] = {}

    def find(url: str) -> str:
        if url not in parents:
            parents[url] = url
            sizes[url] = 1
        root = url
        while parents[root] != root:
            root = parents[root]
        while parents[url] != url:
            next_url = parents[url]
            parents[url] = root
            url = next_url
        return root

    def join(a: str, b: str) -> None:
        a, b = find(a), find(b)
        if a == b:
            return
        if sizes[a] < sizes[b]:
            a, b = b, a
        parents[b] = a
        sizes[a] += sizes[b]

    crawl = graph.get("crawl")
    acquisitions = crawl.get("acquisitions") if isinstance(crawl, dict) else None
    if isinstance(acquisitions, list) and len(acquisitions) <= 100_000:
        for acquisition in acquisitions:
            redirects = acquisition.get("redirects") if isinstance(acquisition, dict) else None
            if not isinstance(redirects, list) or len(redirects) > 20:
                continue
            for hop in redirects:
                if not isinstance(hop, dict) or type(hop.get("status")) is not int:
                    continue
                source = _url(hop.get("source"))
                if source is None or hop["status"] not in _REDIRECT_CODES:
                    continue
                sources.add(source)
                find(source)
                target = _url(hop.get("target"))
                if target is None:
                    uncertain.add(source)
                    continue
                join(source, target)
                hops.add((source, target))
                targets.setdefault(source, set()).add(target)

    for url, node in nodes.items():
        status = node["status"]
        if (not node["observed"] or status is None or status >= 500 or node.get("error")
                or (status in _REDIRECT_CODES and url not in sources)):
            uncertain.add(url)

    groups: dict[str, dict] = {}
    membership: dict[str, dict] = {}
    for url in parents:
        group = groups.setdefault(find(url), {"urls": 0, "redirects": 0,
            "incoming": 0, "outgoing": 0, "complete": True, "isolated": False})
        group["urls"] += 1
        if url not in nodes or url in uncertain:
            group["complete"] = False
        membership[url] = group
    for source, _ in hops:
        membership[source]["redirects"] += 1
    for edge in graph["edges"]:
        source, target = edge["source"], edge["target"]
        if source != target:
            membership[by_id[source]]["outgoing"] += 1
            membership[by_id[target]]["incoming"] += 1
    for group in groups.values():
        group["isolated"] = group["complete"] and not group["incoming"] and not group["outgoing"]
    result = {
        url: {"incoming_with_redirects": group["incoming"],
              "outgoing_with_redirects": group["outgoing"],
              "redirect_component_urls": group["urls"],
              "redirect_component_complete": group["complete"],
              "isolated_with_redirects": group["isolated"],
              "observed_redirect_targets": sorted(targets.get(url, ()))}
        for url in nodes for group in [membership[url]]
    }
    summary = {"redirect_pairs": len(hops),
               "redirect_components": sum(g["redirects"] > 0 for g in groups.values()),
               "isolated_components": sum(g["isolated"] for g in groups.values()),
               "isolated_urls": sum(r["isolated_with_redirects"] for r in result.values()),
               "incomplete_urls": sum(not r["redirect_component_complete"] for r in result.values())}
    return result, summary
