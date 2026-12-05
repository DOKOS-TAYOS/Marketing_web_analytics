"""Deterministic bounded page exploration for authorized site sessions."""

from collections import deque
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from .collected_urls import ResolvedCandidate, UrlCandidate, resolve_candidates
from .config import CrawlLimits
from .discovery import SitemapDiscovery, SitemapTraversal, discover_sitemaps
from .graph import Page, build_graph, write_snapshot
from .html import parse_html
from .page_cache import CachedPage, PageCache
from .site import SiteSession
from .network import NetworkPolicyError
from .recovery import Recovery
from .scope import Scope
from .transport import (
    CrawlCancelled, Redirect, RequestBudgetExceeded, RequestDenied, ResponseBudgetExceeded, SessionDeadlineExceeded,
    AcquisitionFailure, AttemptDeadlineExceeded, Response, ResponseTooLarge, RobotsUnavailable, ServerThrottled, TransportError,
)


_HTML_TYPES = frozenset({"text/html", "application/xhtml+xml"})
# Limit codec choices: never dispatch arbitrary codecs supplied by a website.
_ENCODINGS = {
    "utf-8": "utf-8-sig", "utf8": "utf-8-sig",
    "us-ascii": "ascii", "ascii": "ascii",
    "iso-8859-1": "latin-1", "latin-1": "latin-1",
    "windows-1252": "cp1252", "cp1252": "cp1252",
}


@dataclass(frozen=True)
class Acquisition:
    requested: str
    final: str | None
    status: int | None
    error: str | None
    redirects: tuple[Redirect, ...] = ()
    retained_from: str | None = None
    media_type: str | None = None
    html_parsed: bool = False


@dataclass(frozen=True)
class CrawlResult:
    seed: str
    pages: tuple[Page, ...]
    links: tuple[tuple[str, str], ...]
    discoveries: tuple[str, ...]
    sitemap: SitemapDiscovery
    acquisitions: tuple[Acquisition, ...]
    rejected_links: int
    omitted_links: int
    omitted_urls: int
    pending_urls: int
    requests: int
    stop_reason: str
    blocked_urls: int = 0
    depth_limited_urls: int = 0
    allowed_hosts: tuple[str, ...] = ()
    limits: CrawlLimits | None = None
    scope: Scope | None = None
    body_bytes: int = 0
    revalidated_pages: int = 0
    baseline_crawl_id: str | None = None
    recovered_from: str | None = None
    retained_pages: int = 0
    incomplete_link_sources: tuple[str, ...] = ()
    navigation: "CrawlResult | None" = None
    collected_candidates: tuple[ResolvedCandidate, ...] = ()
    blocked_collected_urls: tuple[str, ...] = ()

    @property
    def robots_denied_acquisitions(self) -> int:
        return sum(item.error == "robots_denied" for item in self.acquisitions)

    @property
    def technical_failed_acquisitions(self) -> int:
        return sum(item.error is not None and item.error != "robots_denied"
                   for item in self.acquisitions)

    @property
    def incomplete_reasons(self) -> tuple[str, ...]:
        reasons: list[str] = []
        if self.stop_reason != "frontier_exhausted":
            reasons.append(self.stop_reason)
        for name, count in (
            ("omitted_links", self.omitted_links),
            ("omitted_urls", self.omitted_urls),
            ("depth_limited_urls", self.depth_limited_urls),
            ("sitemap_omitted", self.sitemap.omitted),
            ("sitemap_errors", len(self.sitemap.errors)),
            ("technical_failed_acquisitions", self.technical_failed_acquisitions),
        ):
            if count:
                reasons.append(name)
        # A crawl whose seed itself is denied does not establish a usable baseline.
        if any(item.requested == self.seed and item.error == "robots_denied"
               for item in self.acquisitions):
            reasons.append("seed_denied")
        return tuple(reasons)

    @property
    def complete(self) -> bool:
        return not self.incomplete_reasons

    def graph(self, crawl_id: str) -> dict:
        graph = build_graph(self.seed, crawl_id, self.pages, self.links,
                            discovered=self.discoveries, allowed_hosts=self.allowed_hosts)
        sources: dict[str, set[str]] = {}

        def mark(url: str, source: str) -> None:
            sources.setdefault(url, set()).add(source)

        mark(self.seed, "seed")
        for url in self.sitemap.pages:
            mark(url, "sitemap")
        for _, target in self.links:
            mark(target, "hyperlink")
        for acquisition in self.acquisitions:
            for hop in acquisition.redirects:
                if hop.target is not None:
                    mark(hop.target, "redirect")
        for candidate in self.collected_candidates:
            if candidate.rejection is None and candidate.url is not None:
                mark(candidate.url, "collected")
        for node in graph["nodes"]:
            node["discovery_sources"] = sorted(sources.get(node["url"], ()))
        graph["crawl"] = {
            "stop_reason": self.stop_reason,
            "complete": self.complete,
            "incomplete_reasons": list(self.incomplete_reasons),
            "limits": asdict(self.limits) if self.limits is not None else None,
            "scope": asdict(self.scope) if self.scope is not None else None,
            "requests": self.requests,
            "accepted_body_bytes": self.body_bytes,
            "revalidated_pages": self.revalidated_pages,
            "baseline_crawl_id": self.baseline_crawl_id,
            "recovered_from": self.recovered_from,
            "retained_pages": self.retained_pages,
            "page_attempts": len(self.acquisitions),
            "rejected_links": self.rejected_links,
            "omitted_links": self.omitted_links,
            "omitted_urls": self.omitted_urls,
            "incomplete_link_sources": list(self.incomplete_link_sources),
            "pending_urls": self.pending_urls,
            "blocked_urls": self.blocked_urls,
            "depth_limited_urls": self.depth_limited_urls,
            "http_observed_urls": sum(page.status is not None for page in self.pages),
            "failed_acquisitions": sum(item.error is not None for item in self.acquisitions),
            "robots_denied_acquisitions": self.robots_denied_acquisitions,
            "technical_failed_acquisitions": self.technical_failed_acquisitions,
            "sitemap": asdict(self.sitemap),
            "acquisitions": [asdict(item) for item in self.acquisitions],
        }
        return graph

    def export(self, destination: Path, crawl_id: str) -> None:
        """Write the complete snapshot without replacing prior output on failure."""
        write_snapshot(destination, self.graph(crawl_id))


def crawl_pages(session: SiteSession, *,
                on_acquisition: Callable[[Acquisition], None] | None = None,
                on_phase: Callable[[str], None] | None = None,
                page_cache: PageCache | None = None,
                recovery: Recovery | None = None,
                additional_urls: tuple[UrlCandidate, ...] = ()) -> CrawlResult:
    """Explore a preauthorized session with independent page and link budgets.

    Depth here is frontier distance from seed, sitemap or collected roots, not graph depth.
    Collected roots are admitted only after the ordinary frontier is exhausted.
    The graph computes directed hyperlink depth from the original seed alone.
    """
    transport = session.transport
    limits = transport.limits
    policy = transport.policy
    seed = policy.start_url
    candidates = resolve_candidates(session, additional_urls)
    traversal = SitemapTraversal()
    if on_phase is not None:
        on_phase("sitemaps")
    sitemap = discover_sitemaps(session, traversal)
    if on_phase is not None:
        on_phase("pages")
    sitemap_revision = session.robots_revision
    known: dict[str, int] = {}
    pending: deque[tuple[str, int]] = deque()
    pages: dict[str, Page] = {}
    links: list[tuple[str, str]] = []
    acquisitions: list[Acquisition] = []

    def record(acquisition: Acquisition) -> None:
        acquisitions.append(acquisition)
        if on_acquisition is not None:
            on_acquisition(acquisition)

    rejected_links = omitted_links = omitted_urls = revalidated = retained_pages = 0
    blocked: set[str] = set()
    depth_limited: set[str] = set()
    incomplete_link_sources: set[str] = set()

    def discover(url: str, depth: int) -> bool:
        nonlocal omitted_urls
        if url in known:
            if depth < known[url] and url not in pages:
                known[url] = depth
                if url in depth_limited and depth <= limits.max_depth:
                    depth_limited.remove(url)
                    if session.may_fetch(url):
                        pending.append((url, depth))
                    else:
                        blocked.add(url)
            return True
        if len(known) >= limits.max_discovered_urls:
            omitted_urls += 1
            return False
        known[url] = depth
        if not session.may_fetch(url):
            blocked.add(url)
        elif depth > limits.max_depth:
            depth_limited.add(url)
        else:
            pending.append((url, depth))
        return True

    discover(seed, 0)
    for url in sitemap.pages:
        discover(url, 0)

    stop = sitemap.stop_reason

    def refresh_sitemaps() -> None:
        nonlocal sitemap, sitemap_revision, stop
        if session.robots_revision == sitemap_revision or stop is not None:
            return
        before = len(sitemap.pages)
        if on_phase is not None:
            on_phase("sitemaps")
        sitemap = discover_sitemaps(session, traversal)
        if on_phase is not None:
            on_phase("pages")
        sitemap_revision = session.robots_revision
        for url in sitemap.pages[before:]:
            discover(url, 0)
        stop = sitemap.stop_reason

    def finish() -> CrawlResult:
        # Count retained but unobserved discoveries (including robots/depth skips).
        pending_count = sum(url not in pages for url in known)
        return CrawlResult(seed, tuple(pages.values()), tuple(links), tuple(known),
                           sitemap, tuple(acquisitions), rejected_links, omitted_links,
                           omitted_urls, pending_count, transport.attempts,
                           stop or "frontier_exhausted",
                           len(blocked - pages.keys()), len(depth_limited - pages.keys()),
                           tuple(sorted(policy.allowed_hosts)), limits, session.scope, transport.body_bytes,
                           revalidated, page_cache.baseline if page_cache is not None else None,
                           recovery.crawl_id if recovery is not None else None, retained_pages,
                           tuple(sorted(incomplete_link_sources)))

    navigation: CrawlResult | None = None
    supplemental_started = not candidates
    if not session.may_fetch(seed) and not pending and stop is None:
        stop = "robots_denied"
    while stop is None and (pending or not supplemental_started):
        if not pending:
            navigation = finish()
            supplemental_started = True
            if on_phase is not None:
                on_phase("collected_urls")
            # Deduplicate normalized roots across sources. Existing observations
            # are not fetched again; previously depth-limited URLs can be promoted.
            for candidate_url in dict.fromkeys(
                item.url for item in candidates if item.rejection is None and item.url is not None
            ):
                if candidate_url not in pages:
                    discover(candidate_url, 0)
            if not pending:
                break
        url, depth = pending.popleft()
        depth = known[url]
        if url in pages:
            continue
        if len(acquisitions) >= limits.max_pages:
            pending.appendleft((url, depth))
            stop = "page_budget"
            break
        if session.stopped:
            pending.appendleft((url, depth))
            stop = "server_throttling"
            break
        trace: list[Redirect] = []
        attempts_before = transport.attempts
        try:
            transport.check_deadline()
            cached = page_cache.get(url) if page_cache is not None else None
            retained = recovery.get(url) if recovery is not None else None
            if retained is not None and not session.authorize(url):
                raise RequestDenied("Retained URL denied by current policy")
            if retained is None:
                options = ({"capture_etag": True, "etag": cached.etag if cached else None}
                           if page_cache is not None else {})
                response = session.get(url, media_types=_HTML_TYPES, on_redirect=trace.append, **options)
            else:
                # A retained observation is explicitly historical, not a new HTTP response.
                response = Response(url, 200, None, None, None, ())
        except (TransportError, ValueError) as exc:
            if isinstance(exc, (CrawlCancelled, RequestBudgetExceeded, ResponseBudgetExceeded, SessionDeadlineExceeded, ServerThrottled)):
                stop = ("cancelled" if isinstance(exc, CrawlCancelled) else
                        "request_budget" if isinstance(exc, RequestBudgetExceeded)
                        else "response_byte_budget" if isinstance(exc, ResponseBudgetExceeded)
                        else "server_throttling" if isinstance(exc, ServerThrottled)
                        else "session_duration")
                if not trace and transport.attempts == attempts_before:
                    pending.appendleft((url, depth))
                    break
                error = stop
            else:
                error = (
                    "robots_unavailable" if isinstance(exc, RobotsUnavailable) else
                    "robots_denied" if isinstance(exc, RequestDenied) else
                    "network_policy_denied" if isinstance(exc, NetworkPolicyError) else
                    "response_too_large" if isinstance(exc, ResponseTooLarge) else
                    "timeout" if isinstance(exc, AttemptDeadlineExceeded) else
                    exc.code if isinstance(exc, AcquisitionFailure) else "acquisition_failed"
                )
            record(Acquisition(url, None, None, error, tuple(trace)))
            for hop in trace:
                pages.setdefault(hop.source, Page(hop.source, hop.status))
            if url not in pages:
                pages[url] = Page(url, error=error)
            if stop is not None:
                break
            refresh_sitemaps()
            continue

        final = response.url
        # A redirect observation is not a hyperlink and never rewrites identity.
        for redirect in response.redirects:
            pages.setdefault(redirect.source, Page(redirect.source, redirect.status))
        error = None
        page = Page(final, response.status)
        targets: tuple[str, ...] = ()
        html_parsed = False
        if retained is not None:
            page, targets = retained.page, retained.targets
            retained_pages += 1
            if (cached is not None and page_cache is not None
                    and page_cache.baseline == recovery.crawl_id and cached.page == page):
                page_cache.remember(cached)
        elif response.status == 304 and page_cache is not None:
            if (cached is not None and final == url and not response.redirects
                    and response.etag == cached.etag):
                page, targets = cached.page, cached.targets
                html_parsed = True
                revalidated += 1
                page_cache.remember(cached)
            else:
                error = "invalid_not_modified"
        elif response.body is not None and response.media_type in _HTML_TYPES:
            encoding = _ENCODINGS.get((response.charset or "utf-8").lower())
            if encoding is None:
                error = "unsupported_charset"
            else:
                try:
                    html = response.body.decode(encoding, errors="strict")
                    page, targets = parse_html(final, html, response.status,
                                               checkpoint=transport.check_deadline,
                                               allowed_hosts=policy.allowed_hosts)
                    html_parsed = True
                except (CrawlCancelled, SessionDeadlineExceeded) as exc:
                    stop = "cancelled" if isinstance(exc, CrawlCancelled) else "session_duration"
                    error = stop
                except (UnicodeError, ValueError):
                    error = "html_decode_or_parse_failed"
        if (page_cache is not None and error is None and response.status == 200
                and response.body is not None and response.media_type in _HTML_TYPES
                and final == url and not response.redirects and response.etag is not None):
            page_cache.remember(CachedPage(page, targets, response.etag, len(response.body)))
        if error is not None:
            page = Page(final, response.status, error=error)
        record(Acquisition(url, final, response.status, error, response.redirects,
                           retained.source_crawl_id if retained is not None else None,
                           response.media_type, html_parsed))
        already_observed = final in pages
        pages.setdefault(final, page)
        if not already_observed and stop is None:
            for index, target in enumerate(targets):
                try:
                    transport.check_deadline()
                except (CrawlCancelled, SessionDeadlineExceeded) as exc:
                    stop = "cancelled" if isinstance(exc, CrawlCancelled) else "session_duration"
                    omitted_links += len(targets) - index
                    incomplete_link_sources.add(final)
                    break
                try:
                    target = policy.validate_url(target)
                except ValueError:
                    rejected_links += 1
                    continue
                if not session.in_scope(target):
                    rejected_links += 1
                    continue
                # Preserve actual in-scope links even when robots blocks traversal.
                if len(links) >= limits.max_links:
                    omitted_links += 1
                    incomplete_link_sources.add(final)
                    continue
                if discover(target, depth + 1):
                    links.append((final, target))
                else:
                    omitted_links += 1
                    incomplete_link_sources.add(final)
        if session.stopped and stop is None:
            stop = "server_throttling"
        refresh_sitemaps()

    result = finish()
    if not candidates:
        return result
    # A primary crawl that stopped early must not start a second budget or
    # imply that collected URLs were verified.
    return replace(result, navigation=navigation or result,
                   collected_candidates=candidates,
                   blocked_collected_urls=tuple(sorted(blocked)))
