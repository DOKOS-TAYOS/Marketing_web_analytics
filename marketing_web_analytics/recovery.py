"""Explicit continuation of an incomplete native snapshot, not freshness validation."""

import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from .config import Config, matches_crawl_scope
from .graph import Page
from .snapshot import load_snapshot


@dataclass(frozen=True)
class RetainedPage:
    page: Page
    targets: tuple[str, ...]
    source_crawl_id: str


@dataclass(frozen=True)
class Recovery:
    crawl_id: str
    pages: dict[str, RetainedPage]

    def get(self, url: str) -> RetainedPage | None:
        return self.pages.get(url)


def load_recovery(config: Config) -> Recovery:
    """Retain only direct successful observations and their complete saved links.

    The newest dated attempt may be newer than the published graph.json.
    A snapshot with omitted links/URLs cannot prove complete prior extraction.
    """
    pattern = re.compile(r"crawl-\d{8}T\d{6}\.\d{6}Z-[a-f0-9]{32}\.json")
    candidates = (path for path in config.output_directory.glob("crawl-*.json")
                  if pattern.fullmatch(path.name))
    path = max(candidates, key=lambda item: item.name, default=config.output_directory / "graph.json")
    graph = load_snapshot(path)
    if not matches_crawl_scope(config, graph):
        raise ValueError("Recovery requires identical site and scope")
    crawl = graph.get("crawl", {})
    if crawl.get("complete") is not False:
        raise ValueError("Recovery requires an incomplete native snapshot")
    if crawl.get("omitted_links") != 0 or crawl.get("omitted_urls") != 0:
        raise ValueError("Recovery cannot retain incomplete link extraction; run a normal crawl")
    acquisitions = crawl.get("acquisitions")
    if not isinstance(acquisitions, list) or len(acquisitions) > 100_000:
        raise ValueError("Invalid recovery acquisitions")
    nodes = {node["url"]: node for node in graph["nodes"]}
    by_id = {node["id"]: node["url"] for node in graph["nodes"]}
    policy = config.scope.policy(config.start_url)
    retained: dict[str, RetainedPage] = {}
    links: dict[str, list[str]] = defaultdict(list)
    counts = 0
    for edge in graph["edges"]:
        counts += edge["count"]
        if counts > config.limits.max_links:
            raise ValueError("Recovery links exceed current budget")
        links[by_id[edge["source"]]].extend([by_id[edge["target"]]] * edge["count"])
    for item in acquisitions:
        if not isinstance(item, dict):
            raise ValueError("Invalid recovery acquisition")
        url = item.get("requested")
        if (not isinstance(url, str) or item.get("final") != url or item.get("error") is not None
                or item.get("status") not in (200, 304) or item.get("redirects") != []):
            continue
        node = nodes.get(url)
        if (node is None or not node["observed"] or node.get("status") != 200
                or node.get("error") is not None or not config.scope.allows(policy, url)):
            continue
        source = item.get("retained_from") or graph["crawl_id"]
        if not isinstance(source, str) or not source or len(source) > 1024:
            raise ValueError("Invalid retained observation provenance")
        page = Page(url, 200, title=node.get("title"), description=node.get("description"),
                    h1=tuple(node.get("h1") or ()), language=node.get("language"),
                    canonical=node.get("canonical"), robots=node.get("robots"))
        retained[url] = RetainedPage(page, tuple(links[url]), source)
    return Recovery(graph["crawl_id"], retained)
