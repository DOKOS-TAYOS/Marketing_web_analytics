"""Bounded previous-crawl extraction cache; never authorizes or skips requests."""

import hashlib
import json
import logging
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from .config import Config, matches_crawl_scope
from .graph import Page, normalize_url, write_snapshot
from .snapshot import load_snapshot
from .transport import USER_AGENT, strong_etag

_LOG = logging.getLogger(__name__)
MAX_BYTES = 256 * 1024**2
MAX_ENTRY_BYTES = 1024 * 1024
MAX_ENTRIES = 100_000
EXTRACTOR = "html-links-v1"


@dataclass(frozen=True)
class CachedPage:
    page: Page
    targets: tuple[str, ...]
    etag: str
    body_size: int


class PageCache:
    def __init__(self, config: Config, *, reuse: bool = True) -> None:
        self.config = config
        self.path = config.output_directory / "page-cache.json"
        self.fingerprint = hashlib.sha256(json.dumps(
            [EXTRACTOR, USER_AGENT, config.start_url, asdict(config.scope)],
            sort_keys=True).encode()).hexdigest()
        self.baseline: str | None = None
        self.previous: dict[str, dict] = {}
        self.entries: dict[str, dict] = {}
        self.size = 1024
        if not reuse:
            return
        try:
            if not self.path.is_file():
                return
            with self.path.open("rb") as stream:
                raw = stream.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise ValueError("Cache too large")
            data = json.loads(raw)
            if (not isinstance(data, dict) or data.get("fingerprint") != self.fingerprint
                    or not isinstance(data.get("entries"), list)
                    or len(data["entries"]) > MAX_ENTRIES):
                raise ValueError("Cache configuration mismatch")
            previous = load_snapshot(config.output_directory / "graph.json")
            if (data.get("crawl_id") != previous["crawl_id"]
                    or not matches_crawl_scope(config, previous)):
                raise ValueError("Cache snapshot mismatch")
            self.baseline = previous["crawl_id"]
            for entry in data["entries"]:
                if not isinstance(entry, dict) or not isinstance(entry.get("page"), dict):
                    raise ValueError("Invalid cache record")
                url = entry["page"].get("url")
                if not isinstance(url, str) or url in self.previous:
                    raise ValueError("Invalid cached URL")
                self.previous[url] = entry
        except (OSError, ValueError, TypeError, RecursionError):
            self.previous.clear()
            self.baseline = None
            _LOG.warning("Previous extraction cache unavailable; fetching full representations")

    def get(self, url: str) -> CachedPage | None:
        entry = self.previous.get(url)
        if entry is None:
            return None
        try:
            if (set(entry) != {"page", "targets", "etag", "body_size"}
                    or not strong_etag(entry["etag"])
                    or type(entry["body_size"]) is not int
                    or not 0 <= entry["body_size"] <= self.config.limits.max_response_bytes):
                return None
            raw = entry["page"]
            if (set(raw) != {field.name for field in fields(Page)}
                    or raw["url"] != url or type(raw["status"]) is not int
                    or raw["status"] != 200 or raw["error"] is not None
                    or not isinstance(raw["h1"], list)
                    or any(not isinstance(value, str) for value in raw["h1"])
                    or any(raw[key] is not None and not isinstance(raw[key], str)
                           for key in ("title", "description", "language", "canonical", "robots"))):
                return None
            if raw["canonical"] is not None:
                normalize_url(raw["canonical"])
            targets = entry["targets"]
            if (not isinstance(targets, list) or len(targets) > 5000
                    or any(not isinstance(target, str) or len(target) > 8192 for target in targets)):
                return None
            page = Page(**{**raw, "h1": tuple(raw["h1"])})
            return CachedPage(page, tuple(targets), entry["etag"], entry["body_size"])
        except (KeyError, TypeError, ValueError):
            return None

    def remember(self, entry: CachedPage) -> None:
        if (len(self.entries) >= MAX_ENTRIES or entry.page.url in self.entries
                or len(entry.targets) > 5000 or not strong_etag(entry.etag)):
            return
        data = asdict(entry)
        try:
            size = len(json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")) + 4
        except (ValueError, UnicodeError):
            return
        if size > MAX_ENTRY_BYTES or self.size + size > MAX_BYTES:
            return
        self.entries[entry.page.url] = data
        self.size += size

    def save(self, crawl_id: str) -> None:
        try:
            write_snapshot(self.path, {"fingerprint": self.fingerprint, "crawl_id": crawl_id,
                                       "entries": list(self.entries.values())}, indent=None)
        except (OSError, ValueError):
            _LOG.warning("Extraction cache write failed; next run may fetch full representations")
