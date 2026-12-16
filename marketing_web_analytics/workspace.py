"""One administrator-owned configuration for recurring acquisition and serving."""

import calendar
import logging
import os
import re
import tomllib
from contextlib import contextmanager
from dataclasses import dataclass, fields
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from collections.abc import Iterator

from .config import Config, CrawlLimits, matches_crawl_scope, parse_config
from .gsc import validate_property

_LOG = logging.getLogger(__name__)
MAX_CONFIG = 256 * 1024
_SERVER_SECRETS = frozenset({"OPENAI_API_KEY", "MWA_OPERATOR_PASSWORD", "MWA_LLAMA_API_KEY"})
_SECRETS = _SERVER_SECRETS | {"MWA_SITE_API_TOKEN"}


def read_config(path: Path) -> dict:
    with path.open("rb") as stream:
        raw = stream.read(MAX_CONFIG + 1)
    if len(raw) > MAX_CONFIG:
        raise ValueError("Configuration too large")
    return tomllib.loads(raw.decode("utf-8"))


def _table(value: object, required: set[str], optional: set[str]) -> dict:
    if not isinstance(value, dict) or not required <= set(value) <= required | optional:
        raise ValueError("Invalid workspace configuration keys")
    return value


def _path(base: Path, value: object) -> Path:
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ValueError("Invalid workspace path")
    return (base / value).resolve()


def _inside(root: Path, value: object) -> Path:
    if not isinstance(value, str) or Path(value).is_absolute():
        raise ValueError("Expected relative data path")
    path = _path(root, value)
    if path == root or not path.is_relative_to(root):
        raise ValueError("Site data must stay inside data_root")
    return path


def _integer(value: object, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise ValueError("Invalid acquisition limit")
    return value


@dataclass(frozen=True)
class SearchConsole:
    client_secrets: Path
    history_months: int
    final_lag_days: int
    max_requests: int

    def dates(self, today: date | None = None) -> tuple[date, date]:
        # UTC-08 is conservative by at most one day near Pacific DST midnight.
        today = today or (datetime.now(timezone.utc) - timedelta(hours=8)).date()
        month = today.year * 12 + today.month - 1 - self.history_months
        year, month = divmod(month, 12)
        month += 1
        first = date(year, month, min(today.day, calendar.monthrange(year, month)[1]))
        return first, today - timedelta(days=self.final_lag_days)


@dataclass(frozen=True)
class Site:
    id: str
    label: str
    crawl: Config
    property: str | None
    database: Path | None

    @property
    def graph(self) -> Path:
        return self.crawl.output_directory / "graph.json"


@dataclass(frozen=True)
class Workspace:
    path: Path
    root: Path
    sites: tuple[Site, ...]
    google: SearchConsole | None
    env_file: Path | None
    port: int
    raw: dict

    def select(self, identifier: str | None = None) -> tuple[Site, ...]:
        if identifier is None:
            return self.sites
        result = tuple(site for site in self.sites if site.id == identifier)
        if not result:
            raise ValueError("Unknown configured site")
        return result

    def initialize(self) -> None:
        """Explicit local directory creation; no credentials or network needed."""
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        for site in self.sites:
            site.crawl.output_directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            if site.database is not None:
                site.database.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        for key in ("ai", "intelligence", "observability"):
            if key in self.raw:
                section = self.raw[key]
                if not isinstance(section, dict):
                    raise ValueError("Invalid state configuration")
                _path(self.path.parent, section.get("state_directory")).mkdir(
                    parents=True, exist_ok=True, mode=0o700)

    def server_config(self) -> dict:
        """Use the same catalog; skip not-yet-acquired sites, never invent files."""
        entries = []
        for site in self.sites:
            if not site.graph.is_file():
                _LOG.warning("Site %s has no published graph; acquire it before serving", site.id)
                continue
            if site.graph.resolve() != site.graph:
                raise ValueError("Graph alias must not be a symlink")
            from .snapshot import load_snapshot
            graph = load_snapshot(site.graph)
            # Scope changes must not silently serve a previous wider graph.
            if not matches_crawl_scope(site.crawl, graph):
                raise ValueError("Published graph scope differs from configured site; recrawl")
            entry = {"id": site.id, "label": site.label,
                     "graph": site.graph.relative_to(self.root).as_posix()}
            if site.database is not None and site.database.is_file():
                if site.database.resolve() != site.database:
                    raise ValueError("Database path changed")
                entry.update(database=site.database.relative_to(self.root).as_posix(),
                             property=site.property)
            entries.append(entry)
        if not entries:
            raise ValueError("No published graphs; run crawl first")
        server = dict(self.raw["server"])
        server.pop("port", None)
        return {"server": server, "datasets": entries, **{
            key: self.raw[key] for key in ("ai", "intelligence", "observability")
            if key in self.raw}}


def load_workspace(path: Path, raw: dict | None = None) -> Workspace:
    path = path.resolve()
    data = read_config(path) if raw is None else raw
    _table(data, {"server", "sites"},
           {"crawler", "scope", "search_console", "secrets", "ai", "intelligence", "observability", "acquisition"})
    acquisition = _table(data.get("acquisition", {}), set(), {"enabled"})
    if type(acquisition.get("enabled", False)) is not bool:
        raise ValueError("Invalid acquisition enabled flag")
    server = _table(data["server"], {"data_root", "hosts", "username"}, {"port", "compositional_chat"})
    if type(server.get("compositional_chat", False)) is not bool:
        raise ValueError("Invalid compositional chat flag")
    root = _path(path.parent, server["data_root"])
    port = _integer(server.get("port", 8000), 1, 65535)
    google = None
    if "search_console" in data:
        section = _table(data["search_console"], {"client_secrets"},
                         {"history_months", "final_lag_days", "max_requests"})
        google = SearchConsole(_path(path.parent, section["client_secrets"]),
                               _integer(section.get("history_months", 16), 1, 16),
                               _integer(section.get("final_lag_days", 4), 3, 14),
                               _integer(section.get("max_requests", 1000), 1, 1000))
    env_file = None
    if "secrets" in data:
        section = _table(data["secrets"], {"env_file"}, set())
        env_file = _path(path.parent, section["env_file"])
    entries = data["sites"]
    if not isinstance(entries, list) or not 1 <= len(entries) <= 100:
        raise ValueError("Configure between one and 100 sites")
    common_crawler = _table(data.get("crawler", {}), set(), {field.name for field in fields(CrawlLimits)})
    common_scope = _table(data.get("scope", {}), set(),
                          {"additional_hosts", "include_paths", "exclude_paths",
                           "exclude_query_parameters"})
    if common_scope.get("additional_hosts"):
        raise ValueError("Additional hosts must be explicitly configured per site")
    sites = []
    ids = set()
    directories = set()
    properties = set()
    protected = {path, env_file, google.client_secrets if google else None}
    if "intelligence" in data:
        section = data["intelligence"]
        if not isinstance(section, dict):
            raise ValueError("Invalid intelligence configuration")
        protected.add(_path(path.parent, section.get("taxonomy")))
    for entry in entries:
        _table(entry, {"id", "label", "start_url"},
               {"directory", "property", "database", "scope", "crawler"})
        identifier, label = entry["id"], entry["label"]
        if (not isinstance(identifier, str) or not re.fullmatch(r"[a-z0-9_-]{1,64}", identifier)
                or identifier in ids or not isinstance(label, str)
                or not 1 <= len(label) <= 160 or any(ord(c) < 32 for c in label)):
            raise ValueError("Invalid or repeated site identifier/label")
        ids.add(identifier)
        directory = _inside(root, entry.get("directory", identifier))
        if directory.exists() and not directory.is_dir():
            raise ValueError("Site output must be a directory")
        if any(directory.is_relative_to(other) or other.is_relative_to(directory)
               for other in directories):
            raise ValueError("Site directories must be distinct and non-nested")
        directories.add(directory)
        prop = None
        database = None
        if "property" in entry:
            if google is None:
                raise ValueError("Search Console configuration required")
            prop = validate_property(entry["property"])
            if prop in properties:
                raise ValueError("Duplicate Search Console property")
            properties.add(prop)
            database = _inside(directory, entry.get("database", "analytics.sqlite"))
            if database.suffix != ".sqlite" or (database.exists() and not database.is_file()):
                raise ValueError("Expected a SQLite destination")
        elif "database" in entry:
            raise ValueError("A database requires a property")
        if any(target is not None and target.is_relative_to(directory) for target in protected):
            raise ValueError("Keep credentials and configuration outside site output directories")
        # No global aliases; each per-site scope is validated by the legacy loader.
        local_scope = _table(entry.get("scope", {}), set(),
                             {"additional_hosts", "include_paths", "exclude_paths", "exclude_query_parameters"})
        local_crawler = _table(entry.get("crawler", {}), set(), {field.name for field in fields(CrawlLimits)})
        crawl = parse_config({"site": {"start_url": entry["start_url"]},
                              "scope": {**common_scope, **local_scope},
                              "crawler": {**common_crawler, **local_crawler},
                              "output": {"directory": str(directory)}}, path.parent)
        if not crawl.start_url.startswith("https://"):
            raise ValueError("Workspace crawl requires HTTPS")
        sites.append(Site(identifier, label, crawl, prop, database))
    for key in ("ai", "intelligence", "observability"):
        if key in data:
            section = data[key]
            if not isinstance(section, dict):
                raise ValueError("Invalid state configuration")
            state = _path(path.parent, section.get("state_directory"))
            if any(state.is_relative_to(directory) or directory.is_relative_to(state)
                   for directory in directories):
                raise ValueError("Keep state separate from site outputs")
    return Workspace(path, root, tuple(sites), google, env_file, port, data)


@contextmanager
def load_secrets(path: Path | None, *, keys: frozenset[str] = _SERVER_SECRETS) -> Iterator[None]:
    """Temporarily load only named application secrets; existing environment wins."""
    if not keys <= _SECRETS:
        raise ValueError("Invalid selected secret keys")
    if path is None:
        yield
        return
    with path.open("rb") as stream:
        raw = stream.read(16 * 1024 + 1)
    if len(raw) > 16 * 1024:
        raise ValueError("Secrets file too large")
    values = {}
    for line in raw.decode("utf-8-sig").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep or key not in _SECRETS or key in values or not value or any(
                ord(char) < 33 or ord(char) > 126 for char in value):
            raise ValueError("Invalid application secrets file")
        values[key] = value
    injected = []
    try:
        for key, value in values.items():
            if key in keys and key not in os.environ:
                if value.startswith("REPLACE_WITH_"):
                    raise ValueError("Replace placeholder credentials")
                os.environ[key] = value
                injected.append(key)
        yield
    finally:
        for key in injected:
            os.environ.pop(key, None)
