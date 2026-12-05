"""Strict local configuration for the native crawler."""

import math
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path
from urllib.parse import urlsplit

from .scope import Scope


def _integer(name: str, value: int, minimum: int, maximum: int) -> None:
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be an integer between {minimum} and {maximum}")


def _number(name: str, value: float, minimum: float, maximum: float) -> None:
    if type(value) not in (int, float) or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be a number between {minimum} and {maximum}")
    if not math.isfinite(value):
        raise ValueError(f"{name} must be finite")


@dataclass(frozen=True)
class CrawlLimits:
    max_pages: int = 1000
    max_depth: int = 20
    max_requests: int = 2000
    max_response_bytes: int = 2_000_000
    max_total_response_bytes: int = 128 * 1024**2
    max_redirects: int = 5
    max_duration_seconds: float = 1800.0
    max_sitemaps: int = 100
    max_sitemap_depth: int = 5
    max_discovered_urls: int = 20_000
    max_links: int = 200_000
    timeout_seconds: float = 15.0
    download_delay: float = 0.5
    respect_robots_txt: bool = True

    def __post_init__(self) -> None:
        _integer("max_pages", self.max_pages, 1, 100_000)
        _integer("max_depth", self.max_depth, 0, 1000)
        _integer("max_requests", self.max_requests, 1, 1_000_000)
        _integer("max_response_bytes", self.max_response_bytes, 1024, 32 * 1024**2)
        _integer("max_total_response_bytes", self.max_total_response_bytes, 1024, 64 * 1024**3)
        _integer("max_redirects", self.max_redirects, 0, 20)
        _number("max_duration_seconds", self.max_duration_seconds, 1.0, 604800.0)
        _integer("max_sitemaps", self.max_sitemaps, 1, 1000)
        _integer("max_sitemap_depth", self.max_sitemap_depth, 0, 20)
        _integer("max_discovered_urls", self.max_discovered_urls, 1, 1_000_000)
        _integer("max_links", self.max_links, 1, 2_000_000)
        _number("timeout_seconds", self.timeout_seconds, 1.0, 120.0)
        _number("download_delay", self.download_delay, 0.1, 60.0)
        if self.respect_robots_txt is not True:
            raise ValueError("respect_robots_txt must be true")
        if self.max_requests < self.max_pages:
            raise ValueError("max_requests must be at least max_pages")


@dataclass(frozen=True)
class Config:
    start_url: str
    limits: CrawlLimits
    output_directory: Path
    scope: Scope = Scope()

    def __post_init__(self) -> None:
        policy = self.scope.policy(self.start_url)
        if not self.scope.allows(policy, policy.start_url):
            raise ValueError("Seed URL excluded by configured scope")
        object.__setattr__(self, "start_url", policy.start_url)

    @property
    def allowed_host(self) -> str:
        # start_url has already been validated by load_config.
        host = urlsplit(self.start_url).hostname
        if host is None:
            raise ValueError("Missing site hostname")
        return host


def _table(data: dict[str, object], name: str, allowed: set[str]) -> dict[str, object]:
    value = data.get(name, {})
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a TOML table")
    unknown = set(value) - allowed
    if unknown:
        raise ValueError(f"Unknown settings in {name}: {', '.join(sorted(unknown))}")
    return value


def load_config(path: Path) -> Config:
    """Load TOML without side effects; output paths are relative to the config."""
    with path.open("rb") as stream:
        data = tomllib.load(stream)
    return parse_config(data, path.parent)


def parse_config(data: dict[str, object], directory_root: Path) -> Config:
    """Apply the legacy crawler validation to an in-memory site configuration."""
    unknown = set(data) - {"site", "crawler", "output", "scope"}
    if unknown:
        raise ValueError(f"Unknown configuration tables: {', '.join(sorted(unknown))}")
    site = _table(data, "site", {"start_url"})
    start_url = site.get("start_url")
    if not isinstance(start_url, str):
        raise ValueError("site.start_url is required and must be a string")
    scope_data = _table(data, "scope", {field.name for field in fields(Scope)})
    if any(not isinstance(value, list) or not all(isinstance(item, str) for item in value)
           for value in scope_data.values()):
        raise ValueError("Scope settings must be arrays of strings")
    scope = Scope(**{name: tuple(value) for name, value in scope_data.items()})
    crawler = _table(data, "crawler", {field.name for field in fields(CrawlLimits)})
    limits = CrawlLimits(**crawler)
    output = _table(data, "output", {"directory"})
    directory = output.get("directory", "data/output")
    if not isinstance(directory, str) or not directory.strip() or "\x00" in directory:
        raise ValueError("output.directory must be a non-empty path string")
    return Config(start_url, limits, directory_root / directory, scope)


def matches_crawl_scope(config: Config, graph: dict) -> bool:
    """Compare snapshot identity and exact recorded route policy."""
    return (graph.get("site") == config.start_url
            and set(graph.get("allowed_hosts", ())) == set(config.scope.policy(config.start_url).allowed_hosts)
            and graph.get("crawl", {}).get("scope") == {
                name: list(value) for name, value in vars(config.scope).items()})
