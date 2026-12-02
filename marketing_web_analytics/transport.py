"""Bounded sequential HTTP acquisition over the public-site network policy."""

import http.client
import math
from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic, sleep
from urllib.parse import urlsplit

from .config import CrawlLimits
from .graph import resolve_reference
from .network import NetworkPolicy, NetworkPolicyError


USER_AGENT = "MarketingWebAnalytics/0.1"
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
_TEXT_TYPES = frozenset({"text/html", "application/xhtml+xml", "text/plain",
                         "application/xml", "text/xml"})


class TransportError(RuntimeError):
    """The HTTP operation could not be completed safely."""


class RequestBudgetExceeded(TransportError):
    """The session has exhausted its request attempt budget."""


class SessionDeadlineExceeded(TransportError):
    """The session's elapsed-time budget has expired."""


class RequestDenied(TransportError):
    """The caller's URL authorization check refused the request."""


@dataclass(frozen=True)
class Redirect:
    source: str
    target: str
    status: int


@dataclass(frozen=True)
class Response:
    url: str
    status: int
    media_type: str | None
    charset: str | None
    body: bytes | None
    redirects: tuple[Redirect, ...]


def _request_target(url: str) -> str:
    parts = urlsplit(url)
    return parts.path + ("?" + parts.query if "?" in url else "")


def _body(response: http.client.HTTPResponse, limit: int, deadline: float) -> bytes:
    headers = response.headers
    transfer = headers.get_all("Transfer-Encoding", [])
    lengths = headers.get_all("Content-Length", [])
    encodings = headers.get_all("Content-Encoding", [])
    if encodings and (len(encodings) != 1 or encodings[0].strip().lower() != "identity"):
        raise TransportError("Compressed or unsupported content encoding")
    if transfer and (
        len(transfer) != 1 or not response.chunked or lengths
    ):
        raise TransportError("Unsupported or ambiguous transfer framing")
    expected = None
    if lengths:
        length = lengths[0].strip()
        if len(lengths) != 1 or not length.isascii() or not length.isdecimal() or len(length) > 20:
            raise TransportError("Invalid or ambiguous Content-Length")
        expected = int(length)
        if expected > limit:
            raise TransportError("Response exceeds the configured byte limit")
    result = bytearray()
    while True:
        if monotonic() >= deadline:
            raise TransportError("HTTP response deadline exceeded")
        chunk = response.read(min(65536, limit + 1 - len(result)))
        if monotonic() >= deadline:
            raise TransportError("HTTP response deadline exceeded")
        if not chunk:
            break
        result.extend(chunk)
        if len(result) > limit:
            raise TransportError("Response exceeds the configured byte limit")
    if expected is not None and expected != len(result):
        raise TransportError("Incomplete HTTP response")
    return bytes(result)


class HttpTransport:
    """Sequential request session; caller supplies authorization for every hop.

    This is not a crawler. The authorization callback must enforce the crawler's
    robots policy before page requests. The session is not thread-safe.
    """

    def __init__(self, policy: NetworkPolicy, limits: CrawlLimits) -> None:
        self.policy = policy
        self.limits = limits
        self._attempts = 0
        self._last_start: float | None = None
        self._session_deadline: float | None = None
        self._delay = limits.download_delay

    @property
    def attempts(self) -> int:
        return self._attempts

    def require_delay(self, seconds: float) -> None:
        """Only increase pacing, never weaken the configured minimum."""
        if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds < 0:
            raise ValueError("Invalid crawl delay")
        self._delay = max(self._delay, seconds)

    def check_deadline(self) -> None:
        if self._session_deadline is not None and monotonic() >= self._session_deadline:
            raise SessionDeadlineExceeded("HTTP session duration exceeded")

    def _begin_attempt(self) -> float:
        if self._attempts >= self.limits.max_requests:
            raise RequestBudgetExceeded("HTTP request budget exhausted")
        now = monotonic()
        if self._session_deadline is None:
            self._session_deadline = now + self.limits.max_duration_seconds
        delay = 0.0 if self._last_start is None else max(
            0.0, self._delay - (now - self._last_start)
        )
        if now + delay >= self._session_deadline:
            raise SessionDeadlineExceeded("No time remains for the next HTTP attempt")
        if delay:
            sleep(delay)
        self._last_start = monotonic()
        if self._last_start >= self._session_deadline:
            raise SessionDeadlineExceeded("HTTP session duration exceeded")
        self._attempts += 1
        return min(self._last_start + self.limits.timeout_seconds, self._session_deadline)

    def _get_once(
        self, url: str, media_types: frozenset[str]
    ) -> tuple[int, str | None, str | None, bytes | None, str | None]:
        deadline = self._begin_attempt()
        parts = urlsplit(url)
        connection = http.client.HTTPConnection(
            parts.hostname or "", port=443 if parts.scheme == "https" else 80,
            timeout=self.limits.timeout_seconds,
        )
        # Never let http.client resolve or open a replacement socket.
        connection.auto_open = False
        response = None
        try:
            connection.sock = self.policy.connect(url, self.limits.timeout_seconds)
            if monotonic() >= deadline:
                raise TransportError("HTTP connection deadline exceeded")
            connection.request(
                "GET", _request_target(url),
                headers={
                    "Host": parts.hostname or "",
                    "User-Agent": USER_AGENT,
                    "Accept-Encoding": "identity",
                    "Connection": "close",
                },
            )
            response = connection.getresponse()
            if monotonic() >= deadline:
                raise TransportError("HTTP header deadline exceeded")
            status = response.status
            headers = response.headers
            if headers.defects:
                raise TransportError("Malformed HTTP headers")
            if status in _REDIRECTS:
                locations = headers.get_all("Location", [])
                if (len(locations) != 1 or not locations[0].strip()
                        or any(ord(char) < 32 or ord(char) == 127 for char in locations[0])):
                    raise TransportError("Missing or ambiguous redirect Location")
                return status, None, None, None, locations[0]
            content_types = headers.get_all("Content-Type", [])
            if len(content_types) > 1:
                raise TransportError("Ambiguous Content-Type")
            media_type = headers.get_content_type() if content_types else None
            charset = headers.get_content_charset() if content_types else None
            body = None
            if 200 <= status < 300 and status not in (204, 205, 206) and media_type in media_types:
                body = _body(response, self.limits.max_response_bytes, deadline)
            return status, media_type, charset, body, None
        except (OSError, http.client.HTTPException) as exc:
            raise TransportError("HTTP connection or response failed") from exc
        finally:
            if response is not None:
                response.close()
            connection.close()

    def get(
        self,
        url: str,
        *,
        allow: Callable[[str], bool],
        media_types: frozenset[str] = _TEXT_TYPES,
    ) -> Response:
        """Fetch text resources, checking scope and caller authorization per hop."""
        url = self.policy.validate_url(url)
        seen = {url}
        redirects: list[Redirect] = []
        while True:
            if not allow(url):
                raise RequestDenied("URL denied by caller authorization")
            status, media_type, charset, body, location = self._get_once(url, media_types)
            self.check_deadline()
            if location is None:
                return Response(url, status, media_type, charset, body, tuple(redirects))
            if len(redirects) >= self.limits.max_redirects:
                raise TransportError("Redirect limit exceeded")
            target = resolve_reference(url, location)
            if target is None:
                raise TransportError("Invalid or unsupported redirect Location")
            target = self.policy.validate_url(target)
            if urlsplit(url).scheme == "https" and urlsplit(target).scheme != "https":
                raise NetworkPolicyError("HTTPS redirect downgrade is not allowed")
            if target in seen:
                raise TransportError("Redirect loop detected")
            seen.add(target)
            redirects.append(Redirect(url, target, status))
            url = target
