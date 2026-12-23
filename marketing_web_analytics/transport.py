"""Bounded sequential HTTP acquisition over the public-site network policy."""

import base64
import binascii
import http.client
import io
import json
import math
import re
import socket
import ssl
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from threading import Event
from time import monotonic, perf_counter, sleep
from typing import BinaryIO
from urllib.parse import urlsplit

from .config import CrawlLimits
from .graph import resolve_reference
from .network import NetworkPolicy, NetworkPolicyError


USER_AGENT = "MarketingWebAnalytics/0.1"
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
_TEXT_TYPES = frozenset({"text/html", "application/xhtml+xml", "text/plain",
                         "application/xml", "text/xml"})


def http_worker_command() -> list[str]:
    """Use the bundled desktop entry point only when running frozen."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--mwa-http-worker"]
    return [sys.executable, "-m", "marketing_web_analytics._http_worker"]


class TransportError(RuntimeError):
    """The HTTP operation could not be completed safely."""


class ResponseTooLarge(TransportError):
    """A representation exceeds the worker's body allowance."""


class AcquisitionFailure(TransportError):
    """An allowlisted diagnostic code, safe to retain across process boundaries."""

    CODES = frozenset({"dns_error", "tls_error", "connection_error", "http_protocol_error"})

    def __init__(self, code: str) -> None:
        if code not in self.CODES:
            raise ValueError("Invalid acquisition failure code")
        self.code = code
        super().__init__(code)


class RequestBudgetExceeded(TransportError):
    """The session has exhausted its request attempt budget."""


class ResponseBudgetExceeded(TransportError):
    """The accepted-document byte budget cannot accommodate another response."""


class SessionDeadlineExceeded(TransportError):
    """The session's elapsed-time budget has expired."""


class CrawlCancelled(TransportError):
    """The caller cancelled the crawl."""


class AttemptDeadlineExceeded(TransportError):
    """The isolated HTTP attempt exceeded its time budget."""


class ServerThrottled(TransportError):
    """The server instructed the shared acquisition session to stop."""


class RequestDenied(TransportError):
    """The caller's URL authorization check refused the request."""


class RobotsUnavailable(RequestDenied):
    """Authorization failed closed because an origin policy could not be loaded."""


@dataclass(frozen=True)
class Redirect:
    source: str
    target: str | None
    status: int


@dataclass(frozen=True)
class Response:
    url: str
    status: int
    media_type: str | None
    charset: str | None
    body: bytes | None
    redirects: tuple[Redirect, ...]
    etag: str | None = None


HopResult = tuple[int, str | None, str | None, bytes | None, str | None]
TaggedHop = tuple[int, str | None, str | None, bytes | None, str | None, str | None]


def strong_etag(value: object) -> bool:
    """Only bounded ASCII strong entity tags; never accept arbitrary headers."""
    return isinstance(value, str) and re.fullmatch(r'"[!#-~]{0,254}"', value) is not None


def _response_etag(headers: http.client.HTTPMessage) -> str | None:
    tags = headers.get_all("ETag", [])
    controls = {part.strip().lower().partition("=")[0]
                for line in headers.get_all("Cache-Control", []) for part in line.split(",")}
    vary = {part.strip().lower() for line in headers.get_all("Vary", []) for part in line.split(",")}
    if (len(tags) != 1 or not strong_etag(tags[0]) or controls & {"no-store", "private"}
            or not vary <= {"host", "user-agent", "accept-encoding", "accept"}):
        return None
    return tags[0]


class _LimitedReader(io.RawIOBase):
    """Count plaintext HTTP bytes before http.client parses message framing."""

    def __init__(self, source: BinaryIO, limit: int) -> None:
        super().__init__()
        self._source = source
        self._remaining = limit

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: bytearray) -> int:
        if self.closed:
            raise ValueError("Read from closed HTTP stream")
        view = memoryview(buffer)
        count = self._source.readinto(view[:self._remaining + 1])
        if count is None:
            raise TransportError("Unexpected nonblocking HTTP stream")
        if count > self._remaining:
            raise TransportError("HTTP byte budget exceeded")
        self._remaining -= count
        return count

    def close(self) -> None:
        if not self.closed:
            try:
                self._source.close()
            finally:
                super().close()


class _LimitedSocket:
    """Only the socket operations needed by the standard HTTP parser."""

    def __init__(self, stream: socket.socket, limit: int) -> None:
        self._stream = stream
        self._limit = limit

    def sendall(self, data: bytes) -> None:
        self._stream.sendall(data)

    def makefile(self, mode: str) -> BinaryIO:
        if mode != "rb":
            raise ValueError("Unsupported HTTP stream mode")
        raw = self._stream.makefile("rb", buffering=0)
        return io.BufferedReader(_LimitedReader(raw, self._limit))

    def close(self) -> None:
        self._stream.close()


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
            raise ResponseTooLarge("Response exceeds the configured byte limit")
    result = bytearray()
    while True:
        if monotonic() >= deadline:
            raise AttemptDeadlineExceeded("HTTP response deadline exceeded")
        chunk = response.read(min(65536, limit + 1 - len(result)))
        if monotonic() >= deadline:
            raise AttemptDeadlineExceeded("HTTP response deadline exceeded")
        if not chunk:
            break
        result.extend(chunk)
        if len(result) > limit:
            raise ResponseTooLarge("Response exceeds the configured byte limit")
    if expected is not None and expected != len(result):
        raise TransportError("Incomplete HTTP response")
    return bytes(result)


class HttpTransport:
    """Sequential request session; caller supplies authorization for every hop.

    This is not a crawler. The authorization callback must enforce the crawler's
    robots policy before page requests. The session is not thread-safe.
    """

    def __init__(self, policy: NetworkPolicy, limits: CrawlLimits, *,
                 cancellation: Event | None = None,
                 on_attempt: Callable[[], None] | None = None) -> None:
        self.policy = policy
        self.limits = limits
        self._attempts = 0
        self._pacing_seconds = 0.0
        self._hop_seconds = 0.0
        self._max_hop_seconds = 0.0
        self._body_bytes = 0
        self._last_start: float | None = None
        self._session_deadline: float | None = None
        self._delay = limits.download_delay
        self._cancellation = cancellation
        self._on_attempt = on_attempt
        self.server_throttled = False

    @property
    def attempts(self) -> int:
        return self._attempts

    @property
    def pacing_seconds(self) -> float:
        return self._pacing_seconds

    @property
    def hop_seconds(self) -> float:
        return self._hop_seconds

    @property
    def max_hop_seconds(self) -> float:
        return self._max_hop_seconds

    @property
    def body_bytes(self) -> int:
        return self._body_bytes

    @property
    def remaining_body_bytes(self) -> int:
        return self.limits.max_total_response_bytes - self._body_bytes

    def require_delay(self, seconds: float) -> None:
        """Only increase pacing, never weaken the configured minimum."""
        if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds < 0:
            raise ValueError("Invalid crawl delay")
        self._delay = max(self._delay, seconds)

    def check_deadline(self) -> None:
        if self._cancellation is not None and self._cancellation.is_set():
            raise CrawlCancelled("Crawl cancelled")
        if self._session_deadline is not None and monotonic() >= self._session_deadline:
            raise SessionDeadlineExceeded("HTTP session duration exceeded")

    def _begin_attempt(self) -> float:
        if self.server_throttled:
            raise ServerThrottled("HTTP session stopped after server throttling")
        if self._cancellation is not None and self._cancellation.is_set():
            raise CrawlCancelled("Crawl cancelled")
        if self.remaining_body_bytes < 1024:
            raise ResponseBudgetExceeded("Accepted document byte budget exhausted")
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
            started = perf_counter()
            try:
                if self._cancellation is None:
                    sleep(delay)
                elif self._cancellation.wait(delay):
                    raise CrawlCancelled("Crawl cancelled during pacing")
            finally:
                self._pacing_seconds += perf_counter() - started
        if self._cancellation is not None and self._cancellation.is_set():
            raise CrawlCancelled("Crawl cancelled")
        self._last_start = monotonic()
        if self._last_start >= self._session_deadline:
            raise SessionDeadlineExceeded("HTTP session duration exceeded")
        self._attempts += 1
        if self._on_attempt is not None:
            self._on_attempt()
        return min(self._last_start + self.limits.timeout_seconds, self._session_deadline)

    def _get_once(
        self, url: str, media_types: frozenset[str], *,
        capture_etag: bool = False, etag: str | None = None,
    ) -> HopResult | TaggedHop:
        deadline = self._begin_attempt()
        started = perf_counter()
        try:
            if capture_etag:
                result = self._run_hop(url, media_types, deadline, capture_etag=True, etag=etag)
            else:
                result = self._run_hop(url, media_types, deadline)
        finally:
            elapsed = perf_counter() - started
            self._hop_seconds += elapsed
            self._max_hop_seconds = max(self._max_hop_seconds, elapsed)
        body = result[3]
        if body is not None:
            if len(body) > self.remaining_body_bytes:
                raise ResponseBudgetExceeded("Accepted document byte budget exceeded")
            self._body_bytes += len(body)
        return result

    def _run_hop(
        self, url: str, media_types: frozenset[str], deadline: float, *,
        capture_etag: bool = False, etag: str | None = None,
    ) -> HopResult | TaggedHop:
        """Run one authorized hop in a child that can be killed on timeout."""
        body_limit = min(self.limits.max_response_bytes, self.remaining_body_bytes)
        if body_limit < 1024:
            raise ResponseBudgetExceeded("Accepted document byte budget exhausted")
        if etag is not None and (not capture_etag or not strong_etag(etag)):
            raise ValueError("Invalid conditional entity tag")
        payload = json.dumps({
            "seed": self.policy.start_url, "url": url,
            "additional_hosts": self.policy.additional_hosts,
            "media_types": sorted(media_types),
            "max_response_bytes": body_limit,
            "timeout_seconds": self.limits.timeout_seconds,
            "capture_etag": capture_etag,
            "etag": etag,
        }).encode("utf-8")
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise AttemptDeadlineExceeded("HTTP attempt deadline exceeded")
        try:
            output = self._communicate_worker(payload, deadline, remaining)
        except subprocess.TimeoutExpired as exc:
            self.check_deadline()
            raise AttemptDeadlineExceeded("HTTP attempt deadline exceeded") from exc
        except (OSError, subprocess.CalledProcessError) as exc:
            # Ctrl+C can reach the child as well as the cooperative parent.
            self.check_deadline()
            raise TransportError("HTTP worker failed") from exc
        if monotonic() >= deadline:
            self.check_deadline()
            raise AttemptDeadlineExceeded("HTTP attempt deadline exceeded")
        if self._cancellation is not None and self._cancellation.is_set():
            raise CrawlCancelled("Crawl cancelled")
        try:
            message = json.loads(output)
            if message == {"error": "policy"}:
                raise NetworkPolicyError("HTTP worker rejected network target")
            if message == {"error": "transport"}:
                raise TransportError("HTTP worker could not acquire response")
            if message == {"error": "timeout"}:
                raise AttemptDeadlineExceeded("HTTP worker timed out")
            if message == {"error": "response_too_large"}:
                if body_limit < self.limits.max_response_bytes:
                    # No way to establish that this body fits in a fresh session.
                    # Stop conservatively rather than recording every later URL as failed.
                    raise ResponseBudgetExceeded("Remaining document budget cannot fit response")
                raise ResponseTooLarge("Response exceeds the configured byte limit")
            if isinstance(message, dict) and set(message) == {"error"}:
                code = message["error"]
                if isinstance(code, str) and code in AcquisitionFailure.CODES:
                    raise AcquisitionFailure(code)
            result = message["result"]
            if not isinstance(result, list) or len(result) != (6 if capture_etag else 5):
                raise TransportError("Invalid HTTP worker response")
            status, media_type, charset, encoded, location = result[:5]
            response_tag = result[5] if capture_etag else None
            if response_tag is not None and not strong_etag(response_tag):
                raise TransportError("Invalid HTTP worker entity tag")
            if type(status) is not int or not 100 <= status <= 599:
                raise TransportError("Invalid HTTP worker status")
            if any(value is not None and not isinstance(value, str)
                   for value in (media_type, charset, encoded, location)):
                raise TransportError("Invalid HTTP worker metadata")
            if encoded is not None:
                if len(encoded) > 4 * ((body_limit + 2) // 3):
                    raise TransportError("HTTP worker body exceeds limit")
                body = base64.b64decode(encoded, validate=True)
                if len(body) > body_limit:
                    raise TransportError("HTTP worker body exceeds limit")
            else:
                body = None
        except (KeyError, TypeError, json.JSONDecodeError, UnicodeError, binascii.Error) as exc:
            raise TransportError("Invalid HTTP worker response") from exc
        if monotonic() >= deadline:
            self.check_deadline()
            raise AttemptDeadlineExceeded("HTTP attempt deadline exceeded")
        hop = (status, media_type, charset, body, location)
        return (*hop, response_tag) if capture_etag else hop

    def _communicate_worker(self, payload: bytes, deadline: float, remaining: float) -> bytes:
        command = http_worker_command()
        options = ({"creationflags": subprocess.CREATE_NO_WINDOW}
                   if sys.platform == "win32" and getattr(sys, "frozen", False) else {})
        if self._cancellation is None:
            return subprocess.run(
                command, input=payload, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, timeout=remaining, check=True, **options,
            ).stdout
        self.check_deadline()
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, **options) as child:
            first = True
            completed = False
            try:
                while True:
                    self.check_deadline()
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        raise AttemptDeadlineExceeded("HTTP attempt deadline exceeded")
                    try:
                        output, _ = child.communicate(
                            input=payload if first else None, timeout=min(remaining, 0.2),
                        )
                    except subprocess.TimeoutExpired:
                        first = False
                        continue
                    completed = True
                    self.check_deadline()
                    if child.returncode:
                        raise subprocess.CalledProcessError(child.returncode, command)
                    return output
            finally:
                if not completed:
                    if child.poll() is None:
                        child.kill()
                    child.communicate()

    def _fetch_once(
        self, url: str, media_types: frozenset[str], deadline: float, *,
        capture_etag: bool = False, etag: str | None = None,
    ) -> HopResult | TaggedHop:
        """Perform the actual HTTP I/O inside the isolated worker."""
        parts = urlsplit(url)
        connection = http.client.HTTPConnection(
            parts.hostname or "", port=443 if parts.scheme == "https" else 80,
            timeout=self.limits.timeout_seconds,
        )
        # Never let http.client resolve or open a replacement socket.
        connection.auto_open = False
        response = None
        try:
            stream = self.policy.connect(url, self.limits.timeout_seconds)
            # Include HTTP headers and chunk framing, not just decoded body bytes.
            connection.sock = _LimitedSocket(
                stream, 8 * self.limits.max_response_bytes + 256 * 1024,
            )
            if monotonic() >= deadline:
                raise AttemptDeadlineExceeded("HTTP connection deadline exceeded")
            request_headers = {
                "Host": parts.hostname or "",
                "User-Agent": USER_AGENT,
                "Accept-Encoding": "identity",
                "Connection": "close",
            }
            if etag is not None:
                if not capture_etag or not strong_etag(etag):
                    raise TransportError("Invalid conditional entity tag")
                request_headers["If-None-Match"] = etag
            connection.request("GET", _request_target(url), headers=request_headers)
            response = connection.getresponse()
            if monotonic() >= deadline:
                raise AttemptDeadlineExceeded("HTTP header deadline exceeded")
            status = response.status
            headers = response.headers
            if headers.defects:
                raise TransportError("Malformed HTTP headers")
            if status in _REDIRECTS:
                locations = headers.get_all("Location", [])
                if (len(locations) != 1 or not locations[0].strip()
                        or any(ord(char) < 32 or ord(char) == 127 for char in locations[0])):
                    raise TransportError("Missing or ambiguous redirect Location")
                hop = (status, None, None, None, locations[0])
                return (*hop, None) if capture_etag else hop
            content_types = headers.get_all("Content-Type", [])
            if len(content_types) > 1:
                raise TransportError("Ambiguous Content-Type")
            media_type = headers.get_content_type() if content_types else None
            charset = headers.get_content_charset() if content_types else None
            body = None
            if 200 <= status < 300 and status not in (204, 205, 206) and media_type in media_types:
                body = _body(response, self.limits.max_response_bytes, deadline)
            hop = (status, media_type, charset, body, None)
            return (*hop, _response_etag(headers)) if capture_etag else hop
        except socket.gaierror as exc:
            raise AcquisitionFailure("dns_error") from exc
        except TimeoutError as exc:
            raise AttemptDeadlineExceeded("HTTP operation timed out") from exc
        except ssl.SSLError as exc:
            raise AcquisitionFailure("tls_error") from exc
        except OSError as exc:
            raise AcquisitionFailure("connection_error") from exc
        except http.client.HTTPException as exc:
            raise AcquisitionFailure("http_protocol_error") from exc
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
        on_redirect: Callable[[Redirect], None] | None = None,
        capture_etag: bool = False, etag: str | None = None,
    ) -> Response:
        """Fetch text resources, checking scope and caller authorization per hop."""
        url = self.policy.validate_url(url)
        if etag is not None and (not capture_etag or not strong_etag(etag)):
            raise ValueError("Invalid conditional entity tag")
        seen = {url}
        redirects: list[Redirect] = []
        while True:
            if not allow(url):
                raise RequestDenied("URL denied by caller authorization")
            if capture_etag:
                # A validator belongs only to the exact initial URL, never a redirect.
                sent_tag = etag if not redirects else None
                hop = self._get_once(url, media_types, capture_etag=True, etag=sent_tag)
                status, media_type, charset, body, location, response_tag = hop
                if status == 304 and (sent_tag is None or response_tag != sent_tag):
                    # An ambiguous or unsolicited 304 cannot validate cached data.
                    if not allow(url):
                        raise RequestDenied("URL denied by caller authorization")
                    hop = self._get_once(url, media_types, capture_etag=True)
                    status, media_type, charset, body, location, response_tag = hop
                    if status == 304:
                        raise TransportError("Unsolicited not-modified response")
            else:
                status, media_type, charset, body, location = self._get_once(url, media_types)
                response_tag = None
            if status in (429, 503):
                self.server_throttled = True
            self.check_deadline()
            if location is None:
                return Response(url, status, media_type, charset, body, tuple(redirects), response_tag)
            target = resolve_reference(url, location)
            # Record an observed redirect before attempting or authorizing its target.
            # Invalid targets remain null; an out-of-scope target is never fetched.
            hop = Redirect(url, target, status)
            if on_redirect is not None:
                on_redirect(hop)
            if len(redirects) >= self.limits.max_redirects:
                raise TransportError("Redirect limit exceeded")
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
