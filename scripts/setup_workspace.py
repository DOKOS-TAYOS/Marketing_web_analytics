"""Prepare a private workspace for offline, local or Sites use without overwriting files."""
import argparse
import json
import os
import re
import secrets
import sqlite3
import sys
import tomllib
from pathlib import Path
from typing import Literal

from marketing_web_analytics._sqlite import read_analytics
from marketing_web_analytics.config import matches_crawl_scope
from marketing_web_analytics.snapshot import load_snapshot
from marketing_web_analytics.workspace import load_workspace

Mode = Literal["offline", "local", "sites"]
Providers = Literal["none", "local", "cloud", "both"]


def _toml(value: str | list[str]) -> str:
    return json.dumps(value, ensure_ascii=False)


def _section(source: str, header: str, replacement: str = "") -> str:
    pattern = rf"(?ms)^{re.escape(header)}\n.*?(?=^\[|\Z)"
    result, count = re.subn(pattern, lambda _: replacement, source)
    if count != 1:
        raise ValueError("Unexpected workspace template structure")
    return result


def _existing_property(database: Path, requested: str | None) -> str | None:
    if not database.is_file():
        return requested
    with read_analytics(database.resolve().as_uri() + "?mode=ro", deadline_seconds=5) as db:
        values = db.execute("SELECT DISTINCT property FROM collection LIMIT 2").fetchall()
        if requested is not None:
            present = db.execute("SELECT 1 FROM collection WHERE property=? LIMIT 1",
                                 (requested,)).fetchone()
            if values and present is None:
                raise ValueError("Requested property is absent from the existing database")
            return requested
        if len(values) != 1:
            raise ValueError("Supply --property for an empty or multi-property database")
        return values[0][0]


def prepare(root: Path, *, mode: Mode, site_id: str, url: str | None = None,
            label: str | None = None, property_id: str | None = None,
            database: str = "analytics.sqlite",
            client_secrets: str = "../mwa-private/client_secret.json",
            providers: Providers | None = None, managed_wsl: bool = False) -> tuple[Path, bool]:
    """Create config.toml and, for server modes, a private .env if absent."""
    root = root.resolve()
    target = root / "config.toml"
    env_path = root / ".env"
    if target.exists() or target.is_symlink():
        raise ValueError("config.toml already exists; preserve and edit it instead")
    if mode not in ("offline", "local", "sites"):
        raise ValueError("Invalid mode")
    providers = providers or ("none" if mode == "offline" else "both")
    if providers not in ("none", "local", "cloud", "both"):
        raise ValueError("Invalid provider selection")
    if mode == "offline" and providers != "none":
        raise ValueError("Offline mode does not configure inference")
    if managed_wsl and providers not in ("local", "both"):
        raise ValueError("Managed WSL requires the local provider")
    if not re.fullmatch(r"[a-z0-9_-]{1,64}", site_id):
        raise ValueError("Use a stable lowercase site ID")
    if not re.fullmatch(r"[A-Za-z0-9_.-]+\.sqlite", database):
        raise ValueError("Use a SQLite filename inside the site directory")
    data_root = root / "data"
    site_dir = data_root / site_id
    if data_root.is_symlink() or site_dir.is_symlink():
        raise ValueError("Use a real private data directory")
    graph_path = site_dir / "graph.json"
    db_path = site_dir / database
    if graph_path.is_symlink() or db_path.is_symlink():
        raise ValueError("Graph and database must not be symlinks")
    graph = load_snapshot(graph_path) if graph_path.is_file() else None
    if graph is not None:
        url = url or graph["site"]
        crawl = graph.get("crawl")
        scope = crawl.get("scope") if isinstance(crawl, dict) else None
        if (not isinstance(scope, dict) or set(scope) !=
                {"additional_hosts", "include_paths", "exclude_paths", "exclude_query_parameters"}
                or any(not isinstance(value, list) or not all(isinstance(item, str) for item in value)
                       for value in scope.values())):
            raise ValueError("Existing graph lacks explicit crawl scope; use the documented read-only legacy server or an authorized fresh crawl")
    else:
        scope = None
    if not url:
        raise ValueError("Supply --url for a new website")
    property_id = _existing_property(db_path, property_id)
    source = (root / "config.workspace.example.toml").read_text(encoding="utf-8")
    site = ("[[sites]]\n"
            f"id = {_toml(site_id)}\nlabel = {_toml(label or site_id)}\n"
            f"start_url = {_toml(url)}\ndirectory = {_toml(site_id)}\n")
    if property_id:
        site += f"property = {_toml(property_id)}\ndatabase = {_toml(database)}\n"
    if scope is not None:
        site += "\n[sites.scope]\n" + "".join(f"{key} = {_toml(scope[key])}\n" for key in
                                              ("additional_hosts", "include_paths", "exclude_paths",
                                               "exclude_query_parameters"))
    source = _section(source, "[[sites]]", site + "\n")
    if property_id:
        source = source.replace('client_secrets = "../mwa-private/client_secret.json"',
                                f"client_secrets = {_toml(client_secrets)}", 1)
    else:
        source = _section(source, "[search_console]")
    if mode == "offline":
        for header in ("[secrets]", "[intelligence]", "[observability]"):
            source = _section(source, header)
    else:
        source = source.replace("enabled = false", "enabled = true", 1)
    if providers not in ("cloud", "both"):
        source = _section(source, "[ai.openai]")
        for name, old in (("monthly_budget_nanos", 5000000000),
                          ("per_call_budget_nanos", 50000000),
                          ("agent_budget_nanos", 250000000)):
            source = source.replace(f"{name} = {old}", f"{name} = 0", 1)
    if providers not in ("local", "both"):
        source = _section(source, "[ai.llama_cpp]")
    if providers == "none":
        source = _section(source, "[ai]")
    if managed_wsl:
        marker = "# [ai.llama_cpp.launch]"
        start = source.index(marker)
        source = source[:start] + "\n".join(line.removeprefix("# ") for line in
                                              source[start:].splitlines()) + "\n"
    raw = tomllib.loads(source)
    workspace = load_workspace(target, raw)
    if graph is not None and not matches_crawl_scope(workspace.sites[0].crawl, graph):
        raise ValueError("Existing graph and requested scope do not match")
    # Exclusive writes: no template update should replace credentials or data.
    created_env = False
    if mode != "offline":
        if env_path.is_symlink():
            raise ValueError("Secrets file must not be a symlink")
        if not env_path.exists():
            lines = ["# Private native workspace credentials. Never commit.",
                     "MWA_OPERATOR_PASSWORD=" + secrets.token_urlsafe(32)]
            if providers in ("cloud", "both"):
                lines.append("# OPENAI_API_KEY=REPLACE_WITH_YOUR_API_KEY")
            if mode == "sites":
                lines.append("MWA_SITE_API_TOKEN=" + secrets.token_urlsafe(32))
            fd = os.open(env_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                file.write("\n".join(lines) + "\n")
            created_env = True
        elif not env_path.is_file():
            raise ValueError("Expected a private .env file")
    with target.open("x", encoding="utf-8") as file:
        file.write(source)
    return target, created_env


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("offline", "local", "sites"), required=True)
    parser.add_argument("--site-id", required=True, help="Directory under data/ and stable catalog ID")
    parser.add_argument("--url", help="Authorized HTTPS seed; inferred from existing graph.json when omitted")
    parser.add_argument("--label")
    parser.add_argument("--property", dest="property_id", help="Exact Search Console property")
    parser.add_argument("--database", default="analytics.sqlite")
    parser.add_argument("--client-secrets", default="../mwa-private/client_secret.json")
    parser.add_argument("--providers", choices=("none", "local", "cloud", "both"))
    parser.add_argument("--managed-wsl", action="store_true")
    args = parser.parse_args(argv)
    try:
        target, created_env = prepare(Path(__file__).resolve().parents[1], **vars(args))
    except (OSError, ValueError, sqlite3.Error) as exc:
        # Invalid private graph/config paths may appear in exception text;
        # print only local diagnostics, never credential contents.
        print(f"Configuration not created: {exc}", file=sys.stderr)
        return 2
    print(f"Created {target.name}; no network calls or acquisitions performed.")
    if args.mode != "offline":
        print("Created private .env." if created_env else "Existing .env preserved.")
        print("Check the required credentials in .env; uncomment and fill OPENAI_API_KEY if using Cloud.")
        if args.mode == "sites":
            print("Reuse the existing Site token if applicable; keep it private in .env and Sites settings.")
    print("Review site scope, credentials, limits and provider settings before running init/check-config.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
