"""Explicit-host acquisition with mandatory origin-specific robots authorization."""

from collections.abc import Callable
from threading import Event
from urllib.parse import urlsplit

from .config import Config
from .robots import RobotsError, RobotsPolicy, load_robots
from .transport import (
    HttpTransport, Redirect, RequestDenied, Response, RobotsUnavailable, ServerThrottled,
)


def _origin(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


class SiteSession:
    """One shared budget, exact configured hosts, and a policy per origin."""

    def __init__(self, config: Config, *, cancellation: Event | None = None,
                 on_attempt: Callable[[], None] | None = None) -> None:
        self.scope = config.scope
        self.transport = HttpTransport(config.scope.policy(config.start_url), config.limits,
                                       cancellation=cancellation, on_attempt=on_attempt)
        self.robots = load_robots(self.transport, config.start_url)
        self._policies: dict[str, RobotsPolicy] = {self.robots.origin: self.robots}
        self._unavailable: set[str] = set()
        if self.robots.crawl_delay is not None:
            self.transport.require_delay(self.robots.crawl_delay)
        self._stopped = False

    @property
    def robots_revision(self) -> int:
        return len(self._policies)

    @property
    def sitemap_hints(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(url for policy in self._policies.values()
                                   for url in policy.sitemaps))

    def in_scope(self, url: str) -> bool:
        return self.scope.allows(self.transport.policy, url)

    def may_fetch(self, url: str) -> bool:
        """Queue only in-scope URLs not denied by a known policy; no network I/O."""
        if not self.in_scope(url):
            return False
        origin = _origin(self.transport.policy.validate_url(url))
        if origin in self._unavailable:
            return False
        policy = self._policies.get(origin)
        return policy is None or policy.allows(url)

    def authorize(self, url: str) -> bool:
        """Check current scope and robots, loading the origin policy if needed."""
        return self._authorize(self.transport.policy.validate_url(url))

    def _authorize(self, url: str) -> bool:
        self.transport.check_deadline()
        if not self.in_scope(url):
            return False
        origin = _origin(url)
        if origin in self._unavailable:
            raise RobotsUnavailable("Origin robots policy unavailable")
        if not self.may_fetch(url):
            return False
        if origin not in self._policies:
            try:
                policy = load_robots(self.transport, url)
            except RobotsError as exc:
                self._unavailable.add(origin)
                if self.transport.server_throttled:
                    raise ServerThrottled("Robots acquisition was throttled") from exc
                raise RobotsUnavailable("Origin robots policy unavailable") from exc
            self._policies[origin] = policy
            if policy.crawl_delay is not None:
                # The shared pacing can only grow, including across origins.
                self.transport.require_delay(policy.crawl_delay)
        return self._policies[origin].allows(url)

    def get(
        self, url: str, *, media_types: frozenset[str],
        on_redirect: Callable[[Redirect], None] | None = None,
        capture_etag: bool = False, etag: str | None = None,
    ) -> Response:
        if self.stopped:
            raise ServerThrottled("Site session stopped after server throttling")
        target = self.transport.policy.validate_url(url)
        if not self._authorize(target):
            raise RequestDenied("URL outside scope or denied by robots.txt")
        response = self.transport.get(
            target, allow=self._authorize, media_types=media_types,
            on_redirect=on_redirect,
            **({"capture_etag": True, "etag": etag} if capture_etag else {}),
        )
        if response.status in (429, 503):
            self._stopped = True
        return response

    @property
    def stopped(self) -> bool:
        return self._stopped or self.transport.server_throttled
