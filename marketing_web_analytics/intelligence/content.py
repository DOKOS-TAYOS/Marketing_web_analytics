"""Explicit, bounded retrieval of registered HTTPS pages for later analysis.

The existing crawler enforces public DNS/IP policy, robots, pacing, deadlines
and response limits. No redirects, recursive crawling or model calls here.
"""

import hashlib
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

from ..config import Config, load_config
from ..site import SiteSession
from ..snapshot import load_snapshot

MAX_TEXT = 100_000
EXTRACTOR_VERSION = "visible-text-v1"
_ENCODINGS = {"utf-8": "utf-8-sig", "utf8": "utf-8-sig", "ascii": "ascii",
              "us-ascii": "ascii", "iso-8859-1": "latin-1", "latin-1": "latin-1",
              "windows-1252": "cp1252", "cp1252": "cp1252"}
_IGNORED = {"script", "style", "template", "noscript", "svg", "head", "iframe"}
_BLOCKS = {"p", "div", "section", "article", "main", "li", "br", "h1", "h2",
           "h3", "h4", "h5", "h6", "td", "tr", "header", "footer"}


class _TextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.size = 0
        self.ignored: list[str] = []
        self.truncated = False

    def _append(self, value: str) -> None:
        available = MAX_TEXT - self.size
        if len(value) > available:
            self.truncated = True
        if available > 0:
            part = value[:available]
            self.parts.append(part)
            self.size += len(part)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _IGNORED:
            self.ignored.append(tag)
        elif not self.ignored and tag in _BLOCKS:
            self._append(" ")

    def handle_endtag(self, tag: str) -> None:
        if self.ignored:
            if tag == self.ignored[-1]:
                self.ignored.pop()
        elif tag in _BLOCKS:
            self._append(" ")

    def handle_data(self, data: str) -> None:
        if not self.ignored:
            self._append(data)


def extract_text(html: str) -> tuple[str, bool]:
    """Approximate visible HTML text; does not execute JS or evaluate CSS."""
    parser = _TextParser()
    parser.feed(html)
    parser.close()
    return " ".join("".join(parser.parts).split()), parser.truncated


@dataclass(frozen=True)
class Document:
    site_id: str
    crawl_id: str
    url: str
    fetched_at: str
    content_hash: str
    text: str
    truncated: bool
    extractor: str = EXTRACTOR_VERSION


def fetch_document(site_id: str, graph_path: Path, url: str, config: Config) -> Document:
    """Require both explicit crawler authorization and exact graph membership."""
    graph = load_snapshot(graph_path)
    if graph["site"] != config.start_url or urlsplit(url).scheme != "https":
        raise ValueError("Content acquisition requires the registered HTTPS seed")
    if not any(node["url"] == url for node in graph["nodes"]):
        raise ValueError("URL is not registered in the graph")
    policy = config.scope.policy(config.start_url)
    if not config.scope.allows(policy, url):
        raise ValueError("URL outside explicit crawler scope")
    # No redirect target is fetched, even if it is in the same host scope.
    # Robots redirects are also refused. Keep stricter configured ceilings.
    limits = replace(config.limits, max_pages=1,
                     max_requests=min(config.limits.max_requests, 8),
                     max_response_bytes=min(config.limits.max_response_bytes, 2_000_000),
                     max_total_response_bytes=min(config.limits.max_total_response_bytes, 4_000_000),
                     max_redirects=0, max_duration_seconds=min(config.limits.max_duration_seconds, 60),
                     timeout_seconds=min(config.limits.timeout_seconds, 15),
                     download_delay=max(config.limits.download_delay, 1.0))
    session = SiteSession(replace(config, limits=limits))
    response = session.get(url, media_types=frozenset({"text/html", "application/xhtml+xml"}))
    if response.status != 200 or response.body is None or response.url != url or response.redirects:
        raise ValueError("No complete registered HTML document returned")
    encoding = _ENCODINGS.get((response.charset or "utf-8").lower())
    if encoding is None:
        raise ValueError("Unsupported document encoding")
    text, truncated = extract_text(response.body.decode(encoding, errors="replace"))
    return Document(site_id, graph["crawl_id"], url,
                    datetime.now(timezone.utc).isoformat(),
                    hashlib.sha256(response.body).hexdigest(), text, truncated)
