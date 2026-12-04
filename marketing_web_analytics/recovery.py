"""Explicit continuation of an incomplete native snapshot, not freshness validation."""

import logging
import re
from collections import defaultdict
from dataclasses import dataclass

from .config import Config, matches_crawl_scope
from .graph import Page
from .page_cache import PageCache
from .snapshot import load_snapshot

_LOG = logging.getLogger(__name__)


class RecoveryError(ValueError):
    """An operator-actionable recovery rejection with a safe diagnostic."""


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


def _complete_sources(crawl: dict, nodes: dict[str, dict],
                      links: dict[str, list[str]], count: int) -> set[str]:
    """Prove link completeness per source, including conservative legacy recovery."""
    omitted_links = crawl.get("omitted_links")
    omitted_urls = crawl.get("omitted_urls")
    if any(type(n) is not int or n < 0 for n in (omitted_links, omitted_urls)):
        raise RecoveryError("Recovery requires valid snapshot omission counters")
    if "incomplete_link_sources" in crawl:
        incomplete = crawl["incomplete_link_sources"]
        if (not isinstance(incomplete, list) or len(incomplete) > len(nodes)
                or any(not isinstance(url, str) or url not in nodes
                       or not nodes[url]["observed"] for url in incomplete)
                or len(set(incomplete)) != len(incomplete)
                or bool(incomplete) != bool(omitted_links)):
            raise RecoveryError("Invalid per-source link completeness")
        return set(nodes) - set(incomplete)
    if not omitted_links and not omitted_urls:
        return set(nodes)
    # Older snapshots lack per-source omission markers. When the discovery
    # budget did not omit URLs, link-budget exhaustion can affect only the
    # source that reaches the old cap and subsequent sources. Never reuse
    # those sources without an independently complete extraction cache entry.
    if omitted_urls:
        return set()
    limits = crawl.get("limits")
    cap = limits.get("max_links") if isinstance(limits, dict) else None
    if type(cap) is not int or not 1 <= cap <= 2_000_000 or count > cap:
        return set()
    seen: set[str] = set()
    order: list[str] = []
    for acquisition in crawl["acquisitions"]:
        url = acquisition.get("final")
        if isinstance(url, str) and url in nodes and url not in seen:
            seen.add(url)
            order.append(url)
    # A missing source in acquisition order invalidates the prefix proof.
    if any(url not in seen for url in links):
        return set()
    if count == cap:
        complete: set[str] = set()
        running = 0
        for url in order:
            running += len(links.get(url, ()))
            if running >= cap:
                break
            complete.add(url)
        return complete
    if crawl.get("stop_reason") in ("cancelled", "session_duration"):
        # A deadline can interrupt link insertion only on the last acquisition.
        last = crawl["acquisitions"][-1].get("final") if crawl["acquisitions"] else None
        return seen - {last} if isinstance(last, str) else set()
    return set()


def load_recovery(config: Config, *, page_cache: PageCache | None = None) -> Recovery:
    """Retain direct successful observations only with proven complete links.

    The newest dated attempt may be newer than the published graph.json.
    Reacquire uncertain sources instead of rejecting an entire partial snapshot.
    """
    pattern = re.compile(r"crawl-\d{8}T\d{6}\.\d{6}Z-[a-f0-9]{32}\.json")
    candidates = (path for path in config.output_directory.glob("crawl-*.json")
                  if pattern.fullmatch(path.name))
    path = max(candidates, key=lambda item: item.name, default=config.output_directory / "graph.json")
    try:
        graph = load_snapshot(path)
    except (OSError, ValueError) as exc:
        raise RecoveryError("Recovery snapshot unavailable or invalid; inspect the local crawl log") from exc
    if not matches_crawl_scope(config, graph):
        raise RecoveryError("Recovery requires identical site and scope")
    crawl = graph.get("crawl", {})
    if crawl.get("complete") is not False:
        raise RecoveryError("Recovery requires an incomplete native snapshot")
    acquisitions = crawl.get("acquisitions")
    if (not isinstance(acquisitions, list) or len(acquisitions) > 100_000
            or any(not isinstance(item, dict) for item in acquisitions)):
        raise RecoveryError("Invalid recovery acquisitions")
    nodes = {node["url"]: node for node in graph["nodes"]}
    by_id = {node["id"]: node["url"] for node in graph["nodes"]}
    policy = config.scope.policy(config.start_url)
    retained: dict[str, RetainedPage] = {}
    links: dict[str, list[str]] = defaultdict(list)
    counts = 0
    for edge in graph["edges"]:
        counts += edge["count"]
        if counts > config.limits.max_links:
            raise RecoveryError("Recovery links exceed current budget; increase max_links within the operational limits")
        links[by_id[edge["source"]]].extend([by_id[edge["target"]]] * edge["count"])
    complete_sources = _complete_sources(crawl, nodes, links, counts)
    uncertain = 0
    for item in acquisitions:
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
            raise RecoveryError("Invalid retained observation provenance")
        page = Page(url, 200, title=node.get("title"), description=node.get("description"),
                    h1=tuple(node.get("h1") or ()), language=node.get("language"),
                    canonical=node.get("canonical"), robots=node.get("robots"))
        if url in complete_sources:
            targets = tuple(links.get(url, ()))
        else:
            cached = (page_cache.get(url) if page_cache is not None
                      and page_cache.baseline == graph["crawl_id"] else None)
            if cached is None or cached.page != page:
                uncertain += 1
                continue
            targets = cached.targets
        retained[url] = RetainedPage(page, targets, source)
    if uncertain and not retained:
        raise RecoveryError("No complete prior page extraction can be proven; existing snapshots were not changed")
    if uncertain:
        _LOG.info("Recovery will reacquire %d direct observations with uncertain links", uncertain)
    return Recovery(graph["crawl_id"], retained)
