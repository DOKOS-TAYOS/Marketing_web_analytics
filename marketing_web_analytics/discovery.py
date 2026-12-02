"""Bounded deterministic sitemap traversal through a robots-aware site session."""

from collections import deque
from dataclasses import dataclass

from .sitemap import parse_sitemap
from .site import SiteSession
from .transport import (
    CrawlCancelled, RequestBudgetExceeded, SessionDeadlineExceeded, TransportError,
)


_XML_TYPES = frozenset({"application/xml", "text/xml"})


@dataclass(frozen=True)
class SitemapDiscovery:
    pages: tuple[str, ...]
    fetched: int
    rejected: int
    duplicates: int
    omitted: int
    errors: tuple[tuple[str, str], ...]
    stop_reason: str | None


def discover_sitemaps(session: SiteSession) -> SitemapDiscovery:
    """Use only advertised sitemaps; discoveries are not hyperlink edges."""
    limits = session.transport.limits
    policy = session.transport.policy
    pending: deque[tuple[str, int]] = deque()
    scheduled: set[str] = set()
    resolved: set[str] = set()
    pages: dict[str, None] = {}
    fetched = rejected = duplicates = omitted = 0
    errors: list[tuple[str, str]] = []
    stop_reason = None

    def schedule(raw_url: str, depth: int) -> None:
        nonlocal rejected, duplicates, omitted
        try:
            url = policy.validate_url(raw_url)
        except ValueError:
            rejected += 1
            return
        if not session.robots.allows(url):
            rejected += 1
            return
        if url in scheduled or url in resolved:
            duplicates += 1
            return
        if depth > limits.max_sitemap_depth or len(scheduled) >= limits.max_sitemaps:
            omitted += 1
            return
        scheduled.add(url)
        pending.append((url, depth))

    for raw_url in session.robots.sitemaps:
        schedule(raw_url, 0)

    while pending:
        url, depth = pending.popleft()
        if url in resolved:
            duplicates += 1
            continue
        try:
            session.transport.check_deadline()
            response = session.get(url, media_types=_XML_TYPES)
            fetched += 1
            if session.stopped:
                stop_reason = "server_throttling"
                omitted += 1
                break
            if response.status != 200 or response.body is None:
                errors.append((url, f"Unsupported sitemap response: {response.status}"))
                continue
            if response.url in resolved:
                duplicates += 1
                continue
            resolved.update(redirect.source for redirect in response.redirects)
            resolved.add(response.url)
            document = parse_sitemap(response.body, policy,
                                     checkpoint=session.transport.check_deadline)
        except (CrawlCancelled, RequestBudgetExceeded, SessionDeadlineExceeded) as exc:
            stop_reason = ("cancelled" if isinstance(exc, CrawlCancelled) else
                           "request_budget" if isinstance(exc, RequestBudgetExceeded)
                           else "session_duration")
            omitted += 1
            break
        except (TransportError, ValueError):
            errors.append((url, "Sitemap acquisition or parsing failed"))
            continue

        rejected += document.rejected
        duplicates += document.duplicates
        remaining_entries = len(document.indexes) + len(document.pages)
        try:
            for child in document.indexes:
                session.transport.check_deadline()
                schedule(child, depth + 1)
                remaining_entries -= 1
            for page in document.pages:
                session.transport.check_deadline()
                if not session.robots.allows(page):
                    rejected += 1
                elif page in pages:
                    duplicates += 1
                elif len(pages) >= limits.max_discovered_urls:
                    omitted += 1
                else:
                    pages[page] = None
                remaining_entries -= 1
        except (CrawlCancelled, SessionDeadlineExceeded) as exc:
            stop_reason = ("cancelled" if isinstance(exc, CrawlCancelled)
                           else "session_duration")
            omitted += remaining_entries
            break

    omitted += len(pending)
    return SitemapDiscovery(tuple(pages), fetched, rejected, duplicates, omitted,
                            tuple(errors), stop_reason)
