"""Origin-bound acquisition with mandatory robots authorization."""

from collections.abc import Callable
from threading import Event
from urllib.parse import urlsplit

from .config import Config
from .network import NetworkPolicy
from .robots import load_robots
from .transport import HttpTransport, Redirect, Response, RequestDenied, TransportError


class SiteSession:
    """One exact origin, one request budget, and no unaudited redirect hops."""

    def __init__(self, config: Config, *, cancellation: Event | None = None) -> None:
        self.transport = HttpTransport(NetworkPolicy(config.start_url), config.limits,
                                       cancellation=cancellation)
        self.robots = load_robots(self.transport, config.start_url)
        if self.robots.crawl_delay is not None:
            self.transport.require_delay(self.robots.crawl_delay)
        self._stopped = False

    def get(
        self, url: str, *, media_types: frozenset[str],
        on_redirect: Callable[[Redirect], None] | None = None,
    ) -> Response:
        if self._stopped:
            raise TransportError("Site session stopped after server throttling")
        target = self.transport.policy.validate_url(url)
        parts = urlsplit(target)
        if f"{parts.scheme}://{parts.netloc}" != self.robots.origin:
            raise RequestDenied("URL outside the established robots origin")
        if not self.robots.allows(target):
            raise RequestDenied("URL disallowed by robots.txt")
        response = self.transport.get(
            target, allow=self.robots.allows, media_types=media_types,
            on_redirect=on_redirect,
        )
        if response.status in (429, 503):
            self._stopped = True
        return response

    @property
    def stopped(self) -> bool:
        return self._stopped
