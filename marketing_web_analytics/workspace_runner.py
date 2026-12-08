"""Sequential orchestration of existing bounded acquisition entry points."""

import argparse
import logging
import sqlite3
from collections.abc import Callable
from datetime import datetime, timezone
from threading import Event
from uuid import uuid4

from .acquisition_lock import acquisition_lock
from .collected_urls import search_console_urls
from .config import Config
from .recovery import RecoveryError
from .workspace import Workspace
from .transport import CrawlCancelled, TransportError

_LOG = logging.getLogger(__name__)


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ") + "-" + uuid4().hex[:8]


def run_workspace(workspace: Workspace, args: argparse.Namespace,
                  cli: Callable[[list[str]], int], crawl: Callable[..., int],
                  operational_config: Callable[[Config], Config]) -> int:
    if args.command in ("crawl", "collect", "acquire-all"):
        if not args.confirm_authorized:
            raise ValueError("Explicit site/property authorization required")
        with acquisition_lock(workspace.root):
            return _run_workspace(workspace, args, cli, crawl, operational_config)
    return _run_workspace(workspace, args, cli, crawl, operational_config)


def _run_workspace(workspace: Workspace, args: argparse.Namespace,
                   cli: Callable[[list[str]], int], crawl: Callable[..., int],
                   operational_config: Callable[[Config], Config]) -> int:
    if args.command == "init":
        workspace.initialize()
        _LOG.info("Workspace directories ready; no network access")
        return 0
    if args.command == "check-config":
        for site in workspace.sites:
            operational_config(site.crawl)
        _LOG.info("Workspace valid: %d sites; no network or writes", len(workspace.sites))
        return 0
    if args.command == "serve":
        from .server.app import main
        main(["--config", str(workspace.path), "--port", str(workspace.port)]
             + (["--check-config"] if args.check_config else []))
        return 0
    if args.command != "plan" and not args.confirm_authorized:
        raise ValueError("Explicit site/property authorization required")
    sites = workspace.select(getattr(args, "site", None))
    # Validate selected operational policies before any network calls.
    if args.command in ("crawl", "acquire-all"):
        for site in sites:
            operational_config(site.crawl)
    google = workspace.google
    status = 0
    for site in sites:
        codes = []
        # Publish the current graph before collecting the independent historical metrics.
        if args.command in ("crawl", "acquire-all"):
            try:
                config = operational_config(site.crawl)
                config.output_directory.mkdir(parents=True, exist_ok=True, mode=0o700)
                logger = logging.getLogger("marketing_web_analytics")
                handler = logging.FileHandler(config.output_directory / ("crawl-" + _stamp() + ".log"),
                                              mode="x", encoding="utf-8")
                handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
                logger.addHandler(handler)
                try:
                    additional_urls = ()
                    if site.database is not None and site.property is not None:
                        try:
                            additional_urls = search_console_urls(site.database, site.property)
                        except (OSError, ValueError, sqlite3.Error):
                            _LOG.warning("Site %s: stored URL discovery unavailable; continuing ordinary crawl",
                                         site.id)
                        if additional_urls:
                            _LOG.info("Site %s: %d collected URL candidates available",
                                      site.id, len(additional_urls))
                    codes.append(crawl(config, Event(), publish_current=True,
                                       reuse_previous=not args.full,
                                       recover=getattr(args, "recover", False),
                                       **({"additional_urls": additional_urls} if additional_urls else {})))
                except CrawlCancelled:
                    raise
                except (OSError, ValueError, sqlite3.Error, TransportError) as exc:
                    # Exceptions may contain private URL or path details. Send
                    # the traceback only to the per-attempt file handler.
                    record = _LOG.makeRecord(
                        _LOG.name, logging.ERROR, __file__, 0,
                        "Crawl failed; traceback follows", (),
                        (type(exc), exc, exc.__traceback__),
                    )
                    handler.handle(record)
                    raise
                finally:
                    logger.removeHandler(handler)
                    handler.close()
            except CrawlCancelled:
                return 130
            except RecoveryError as exc:
                _LOG.error("Site %s recovery failed: %s", site.id, exc)
                codes.append(2)
            except (OSError, ValueError, sqlite3.Error, TransportError) as exc:
                _LOG.error("Site %s crawl failed (%s); see latest local crawl log", site.id, type(exc).__name__)
                codes.append(2)
        if 130 in codes:
            return 130
        try:
            if args.command in ("collect", "plan", "acquire-all") and site.property is not None:
                assert google is not None and site.database is not None
                start, end = google.dates()
                params = ["--database", str(site.database), "--property", site.property,
                          "--start", start.isoformat(), "--end", end.isoformat()]
                if args.command == "plan":
                    codes.append(cli(["plan-gsc", *params]))
                else:
                    site.crawl.output_directory.mkdir(parents=True, exist_ok=True, mode=0o700)
                    site.database.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                    command = ["collect-gsc", *params, "--client-secrets", str(google.client_secrets),
                               "--max-requests", str(google.max_requests), "--confirm-authorized",
                               "--log-file", str(site.crawl.output_directory / ("gsc-" + _stamp() + ".log"))]
                    if not args.refresh:
                        command.append("--resume")
                    if args.verbose:
                        command.append("--verbose")
                    codes.append(cli(command))
            elif args.command in ("collect", "plan"):
                _LOG.info("Site %s: no Search Console property configured; skipped", site.id)
        except (OSError, ValueError, sqlite3.Error) as exc:
            _LOG.error("Site %s collection failed (%s)", site.id, type(exc).__name__)
            codes.append(2)
        if 130 in codes:
            return 130
        site_status = max(codes, default=0)
        _LOG.info("Site %s finished with status %d", site.id, site_status)
        status = max(status, site_status)
    return status
