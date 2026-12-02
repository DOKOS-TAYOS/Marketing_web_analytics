"""Conservative robots.txt rules and origin-bound acquisition."""

import re
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

from .network import NetworkPolicy
from .transport import (
    USER_AGENT, CrawlCancelled, HttpTransport, RequestBudgetExceeded,
    ResponseBudgetExceeded, SessionDeadlineExceeded, TransportError,
)


_MAX_BYTES = 512 * 1024
_MAX_RULES = 4096
_UNRESERVED = frozenset(b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
_PRODUCT = USER_AGENT.split("/", 1)[0].lower()


class RobotsError(ValueError):
    """No trustworthy robots policy could be established."""


def _normalized(value: str) -> str:
    """Decode only percent-encoded unreserved octets; encode non-ASCII UTF-8."""
    result = []
    index = 0
    while index < len(value):
        char = value[index]
        if char == "%":
            digits = value[index + 1:index + 3]
            if not re.fullmatch(r"[0-9A-Fa-f]{2}", digits):
                raise RobotsError("Malformed percent escape")
            byte = int(digits, 16)
            result.append(chr(byte) if byte in _UNRESERVED else f"%{byte:02X}")
            index += 3
            continue
        if ord(char) < 33 or ord(char) == 127:
            raise RobotsError("Unsupported whitespace or control in rule")
        if char.isascii():
            result.append(char)
        else:
            result.extend(f"%{byte:02X}" for byte in char.encode("utf-8"))
        index += 1
    return "".join(result)


def _matches(pattern: str, target: str) -> bool:
    """Prefix glob with * and optional trailing $, without regex backtracking."""
    anchored = pattern.endswith("$")
    pattern = pattern[:-1] if anchored else pattern
    pieces = pattern.split("*")
    if len(pieces) == 1:
        return target == pattern if anchored else target.startswith(pattern)
    if not target.startswith(pieces[0]):
        return False
    position = len(pieces[0])
    end = len(target)
    if anchored:
        suffix = pieces.pop()
        if not target.endswith(suffix):
            return False
        end -= len(suffix)
        if position > end:
            return False
    for piece in pieces[1:]:
        found = target.find(piece, position, end)
        if found < 0:
            return False
        position = found + len(piece)
    return True


@dataclass(frozen=True)
class Rule:
    allow: bool
    pattern: str


@dataclass(frozen=True)
class RobotsPolicy:
    origin: str
    rules: tuple[Rule, ...] = ()
    sitemaps: tuple[str, ...] = ()
    crawl_delay: float | None = None

    def allows(self, url: str) -> bool:
        try:
            url = NetworkPolicy(self.origin).validate_url(url)
            parts = urlsplit(url)
            if f"{parts.scheme}://{parts.netloc}" != self.origin:
                return False
            target = _normalized(parts.path + ("?" + parts.query if "?" in url else ""))
        except ValueError:
            return False
        matches = [rule for rule in self.rules if _matches(rule.pattern, target)]
        if not matches:
            return True
        # Do not let a percent-encoded Allow outrank a Disallow solely because
        # of its textual representation. Require permission under both measures.
        def permits(length: Callable[[str], int]) -> bool:
            longest = max(length(rule.pattern) for rule in matches)
            strongest = [rule for rule in matches if length(rule.pattern) == longest]
            allowed = {rule.pattern for rule in strongest if rule.allow}
            return all(rule.allow or rule.pattern in allowed for rule in strongest)

        return permits(len) and permits(
            lambda pattern: len(re.sub(r"%[0-9A-F]{2}", "x", pattern))
        )


def parse_robots(origin: str, body: bytes, *,
                 checkpoint: Callable[[], None] | None = None) -> RobotsPolicy:
    """Parse a bounded UTF-8 policy; reject unsupported relevant directives."""
    origin_url = urlsplit(NetworkPolicy(origin).start_url)
    origin = f"{origin_url.scheme}://{origin_url.netloc}"
    if len(body) > _MAX_BYTES:
        raise RobotsError("robots.txt exceeds parser limit")
    try:
        text = body.decode("utf-8-sig")
    except UnicodeError as exc:
        raise RobotsError("robots.txt is not UTF-8") from exc
    if any((ord(char) < 32 and char not in "\t\r\n") or ord(char) == 127
           for char in text):
        raise RobotsError("Unsupported control character in robots.txt")
    groups: list[tuple[list[str], list[tuple[str, str]]]] = []
    agents: list[str] = []
    directives: list[tuple[str, str]] = []
    sitemaps: list[str] = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if checkpoint is not None:
            checkpoint()
        content = line.split("#", 1)[0].strip(" \t")
        if not content:
            continue
        key, separator, value = content.partition(":")
        if not separator:
            raise RobotsError("Malformed robots directive")
        key, value = key.strip(" \t").lower(), value.strip(" \t")
        if key == "sitemap":
            if value and value not in sitemaps:
                if len(sitemaps) >= 1024:
                    raise RobotsError("Too many sitemap declarations")
                sitemaps.append(value)
        elif key == "user-agent":
            if not re.fullmatch(r"[A-Za-z_-]+|\*", value):
                raise RobotsError("Unsupported user-agent token")
            if directives:
                groups.append((agents, directives))
                agents, directives = [], []
            agents.append(value.lower())
        elif key in ("allow", "disallow", "crawl-delay", "request-rate"):
            if not agents:
                raise RobotsError("Robots directive outside a user-agent group")
            directives.append((key, value))
    if agents:
        groups.append((agents, directives))
    selected = [rules for names, rules in groups if _PRODUCT in names]
    if not selected:
        selected = [rules for names, rules in groups if "*" in names]
    rules: list[Rule] = []
    delay = None
    for group in selected:
        for key, value in group:
            if checkpoint is not None:
                checkpoint()
            if key == "request-rate":
                raise RobotsError("Unsupported request-rate directive")
            if key == "crawl-delay":
                if not re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,3})?", value):
                    raise RobotsError("Unsupported crawl-delay")
                delay = max(delay or 0.0, float(value))
                continue
            if not value:
                continue
            if not value.startswith("/") or len(value) > 8192 or "$" in value[:-1]:
                raise RobotsError("Unsupported robots path rule")
            pattern = re.sub(r"\*+", "*", _normalized(value))
            if len(pattern) > 8192 or len(rules) >= _MAX_RULES:
                raise RobotsError("Robots rule limit exceeded")
            rules.append(Rule(key == "allow", pattern))
    return RobotsPolicy(origin, tuple(rules), tuple(sitemaps), delay)


def load_robots(transport: HttpTransport, url: str) -> RobotsPolicy:
    """Acquire one origin's policy using the shared transport and budget.

    Only an exact robots URL is authorized for this bootstrap request.
    A redirect, unavailable policy or unsupported response stops acquisition.
    """
    parts = urlsplit(transport.policy.validate_url(url))
    origin = f"{parts.scheme}://{parts.netloc}"
    robots_url = origin + "/robots.txt"
    try:
        response = transport.get(
            robots_url, allow=lambda target: target == robots_url,
            media_types=frozenset({"text/plain"}),
        )
    except (CrawlCancelled, RequestBudgetExceeded, ResponseBudgetExceeded, SessionDeadlineExceeded):
        raise
    except (TransportError, ValueError) as exc:
        raise RobotsError("Could not retrieve robots.txt safely") from exc
    if response.url != robots_url or response.redirects:
        raise RobotsError("Unexpected robots.txt origin or redirect")
    if response.status in (404, 410):
        return RobotsPolicy(origin)
    if response.status != 200 or response.body is None:
        raise RobotsError("robots.txt is unavailable or unsupported")
    return parse_robots(origin, response.body, checkpoint=transport.check_deadline)
