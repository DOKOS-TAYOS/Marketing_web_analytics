"""Explicit administrator-owned dataset catalog and web service settings."""

import os
import re
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path

from ..ai.config import AIConfig, load_ai_config
from ..gsc import validate_property
from ..workspace import Workspace


@dataclass(frozen=True)
class Dataset:
    id: str
    label: str
    graph: Path
    database: Path | None
    property: str | None


@dataclass(frozen=True)
class Settings:
    datasets: tuple[Dataset, ...]
    hosts: tuple[str, ...]
    username: str
    password: str = field(repr=False)
    ai: AIConfig | None = None
    taxonomy: Path | None = None
    analysis_state: Path | None = None
    telemetry_state: Path | None = None
    acquisition_workspace: Workspace | None = field(default=None, repr=False)
    compositional_chat: bool = False


def _path(root: Path, value: object) -> Path:
    if not isinstance(value, str) or not value or Path(value).is_absolute():
        raise ValueError("Dataset paths must be relative to data_root")
    path = (root / value).resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError("Dataset file must be inside data_root")
    return path


def load_settings(path: Path) -> Settings:
    """Load a trusted local catalog, not paths or credentials from HTTP clients."""
    with path.open("rb") as stream:
        raw = stream.read(256 * 1024 + 1)
    if len(raw) > 256 * 1024:
        raise ValueError("Server configuration too large")
    config = tomllib.loads(raw.decode("utf-8"))
    if "sites" in config:
        from ..workspace import load_secrets, load_workspace
        workspace = load_workspace(path, config)
        with load_secrets(workspace.env_file):
            settings = _load_settings(path, workspace.server_config())
            if workspace.raw.get("acquisition", {}).get("enabled", False):
                return replace(settings, acquisition_workspace=workspace)
            return settings
    return _load_settings(path, config)


def _load_settings(path: Path, config: dict) -> Settings:
    if not {"server", "datasets"} <= set(config) <= {"server", "datasets", "ai", "intelligence", "observability"}:
        raise ValueError("Expected server and datasets tables")
    server = config["server"]
    if not isinstance(server, dict) or not {"data_root", "hosts", "username"} <= set(server) <= {"data_root", "hosts", "username", "compositional_chat"}:
        raise ValueError("Invalid server configuration keys")
    compositional_chat = server.get("compositional_chat", False)
    if type(compositional_chat) is not bool:
        raise ValueError("Invalid compositional chat flag")
    root_value = server["data_root"]
    if not isinstance(root_value, str) or not root_value:
        raise ValueError("Invalid data root")
    root = (path.resolve().parent / root_value).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Data root must be a directory")
    hosts = server["hosts"]
    if (not isinstance(hosts, list) or not 1 <= len(hosts) <= 16
            or any(not isinstance(host, str) or not re.fullmatch(
                r"[A-Za-z0-9.-]{1,253}", host) for host in hosts)):
        raise ValueError("Use explicit host names or IPv4 addresses")
    username = server["username"]
    password = os.environ.get("MWA_OPERATOR_PASSWORD", "")
    if (not isinstance(username, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", username)
            or password == "REPLACE_WITH_A_RANDOM_PASSWORD"
            or not 24 <= len(password) <= 256
            or any(ord(char) < 33 or ord(char) > 126 for char in password)):
        raise ValueError("Configure an operator name and a strong MWA_OPERATOR_PASSWORD")
    entries = config["datasets"]
    if not isinstance(entries, list) or not 1 <= len(entries) <= 100:
        raise ValueError("Configure between one and 100 datasets")
    datasets = []
    ids = set()
    for entry in entries:
        if (not isinstance(entry, dict)
                or set(entry) not in ({"id", "label", "graph"},
                                      {"id", "label", "graph", "database", "property"})):
            raise ValueError("Invalid dataset keys")
        identifier, label = entry["id"], entry["label"]
        if (not isinstance(identifier, str) or not re.fullmatch(r"[a-z0-9_-]{1,64}", identifier)
                or identifier in ids or not isinstance(label, str)
                or not 1 <= len(label) <= 160 or any(ord(c) < 32 for c in label)):
            raise ValueError("Invalid or repeated dataset identifier/label")
        ids.add(identifier)
        graph = _path(root, entry["graph"])
        database = _path(root, entry["database"]) if "database" in entry else None
        prop = validate_property(entry["property"]) if database else None
        datasets.append(Dataset(identifier, label, graph, database, prop))
    sources = {item.graph for item in datasets} | {item.database for item in datasets}
    ai = load_ai_config(config['ai'], path.resolve().parent) if 'ai' in config else None
    if ai is not None:
        for name in ('ai-usage.sqlite', 'ai-cache.sqlite', 'documents.sqlite', 'query-labels.sqlite', 'telemetry.sqlite'):
            if (ai.state_directory / name).resolve() in sources:
                raise ValueError('AI state must not overwrite source datasets')
    taxonomy = analysis_state = None
    if "intelligence" in config:
        section = config["intelligence"]
        if not isinstance(section, dict) or set(section) != {"taxonomy", "state_directory"}:
            raise ValueError("Invalid intelligence configuration")
        for key in ("taxonomy", "state_directory"):
            if not isinstance(section[key], str) or not section[key]:
                raise ValueError("Invalid intelligence path")
        taxonomy = (path.resolve().parent / section["taxonomy"]).resolve(strict=True)
        analysis_state = (path.resolve().parent / section["state_directory"]).resolve(strict=True)
        if not taxonomy.is_file() or not analysis_state.is_dir():
            raise ValueError("Taxonomy and private intelligence state directory must exist")
        if any((analysis_state / name).resolve() in sources
               for name in ("analysis-jobs.sqlite", "manual-labels.sqlite", "telemetry.sqlite")):
            raise ValueError("Analysis state must not overwrite source datasets")
    telemetry_state = None
    if "observability" in config:
        section = config["observability"]
        if (not isinstance(section, dict) or set(section) != {"state_directory"}
                or not isinstance(section["state_directory"], str)
                or not section["state_directory"]):
            raise ValueError("Invalid observability configuration")
        telemetry_state = (path.resolve().parent / section["state_directory"]).resolve(strict=True)
        if not telemetry_state.is_dir():
            raise ValueError("Observability state directory must exist")
        if (telemetry_state / "telemetry.sqlite").resolve() in sources:
            raise ValueError("Telemetry state must not overwrite source datasets")
    return Settings(tuple(datasets), tuple(hosts), username, password, ai, taxonomy,
                    analysis_state, telemetry_state, compositional_chat=compositional_chat)
