"""Local command-line entry points for bounded authorized acquisition."""

import argparse
import logging
import signal
import sqlite3
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, datetime, timezone
from pathlib import Path
from threading import Event, current_thread, main_thread
from time import perf_counter
from urllib.parse import urlsplit
from uuid import uuid4

from .analytics import summarize_pages, summarize_queries
from .collected_urls import UrlCandidate, reconciliation
from .bundle import create_bundle, verify_bundle
from .gsc_oauth import open_google_query
from .gsc_runner import GscError, collect_range, plan_range, validate_range
from .gsc_process import run_worker
from .config import Config, load_config, matches_crawl_scope
from .crawl import crawl_pages
from .progress import CrawlProgress
from .crawlseo import import_file
from .demo import create_demo
from .site import SiteSession
from .snapshot import load_snapshot
from .reports import compare_files, page_report, query_report, write_report
from .viewer import export_viewer
from .transport import CrawlCancelled, TransportError
from .workspace import load_workspace, read_config


_LOG = logging.getLogger(__name__)


def _pilot_config(config: Config) -> Config:
    """Restrict the experimental pilot, preserving any stricter configured limit."""
    if urlsplit(config.start_url).scheme != "https" or config.scope.additional_hosts:
        raise ValueError("Pilot requires a single explicitly authorized HTTPS hostname")
    limits = config.limits
    ceilings = {
        "max_pages": 25, "max_depth": 3, "max_requests": 80,
        "max_response_bytes": 1_000_000, "max_total_response_bytes": 8 * 1024**2,
        "max_redirects": 3, "max_duration_seconds": 120,
        "max_sitemaps": 5, "max_sitemap_depth": 2, "max_discovered_urls": 500,
        "max_links": 5000, "timeout_seconds": 10,
    }
    bounded = replace(limits, **{name: min(getattr(limits, name), ceiling)
                                 for name, ceiling in ceilings.items()},
                      download_delay=max(1.0, limits.download_delay))
    return replace(config, limits=bounded)


def _operational_config(config: Config) -> Config:
    """Bound routine operator-run HTTPS crawls, without weakening site policy."""
    if urlsplit(config.start_url).scheme != "https":
        raise ValueError("Operational crawl requires HTTPS")
    # CrawlLimits validates the operator's budgets. Keep the mandatory
    # network pacing floor; the pilot retains its smaller ceilings.
    return replace(config, limits=replace(config.limits,
                                          download_delay=max(1.0, config.limits.download_delay)))


@contextmanager
def _cooperative_interrupt(cancellation: Event) -> Iterator[None]:
    """First Ctrl+C requests a partial snapshot; a second forces interruption."""
    if current_thread() is not main_thread():
        yield
        return
    previous = signal.getsignal(signal.SIGINT)

    def interrupt(_signum: int, _frame: object) -> None:
        if cancellation.is_set():
            raise KeyboardInterrupt
        cancellation.set()

    signal.signal(signal.SIGINT, interrupt)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, previous)


def run_crawl(config: Config, cancellation: Event | None = None, *,
              render_report: bool = False, publish_current: bool = False,
              reuse_previous: bool = True, recover: bool = False,
              additional_urls: tuple[UrlCandidate, ...] = ()) -> int:
    """Run the acquisition with cooperative terminal cancellation."""
    cancellation = cancellation if cancellation is not None else Event()
    with _cooperative_interrupt(cancellation):
        return _run_crawl(config, cancellation, render_report=render_report,
                          publish_current=publish_current, reuse_previous=reuse_previous,
                          recover=recover, additional_urls=additional_urls)


def _run_crawl(config: Config, cancellation: Event, *, render_report: bool,
               publish_current: bool, reuse_previous: bool, recover: bool,
               additional_urls: tuple[UrlCandidate, ...] = ()) -> int:
    """Retain the completed portion without replacing the prior current graph."""
    # Reject unusable output directories before issuing any request.
    config.output_directory.mkdir(parents=True, exist_ok=True)
    from .page_cache import PageCache
    page_cache = PageCache(config, reuse=reuse_previous) if publish_current else None
    from .recovery import load_recovery
    recovery = load_recovery(config, page_cache=page_cache) if recover else None
    started = perf_counter()
    with CrawlProgress(config.limits.max_pages, config.limits.max_requests,
                       stream=sys.stderr if sys.stderr is not None and sys.stderr.isatty() else None) as progress:
        session = SiteSession(config, cancellation=cancellation, on_attempt=progress.request_started)
        result = crawl_pages(session, on_acquisition=progress.acquisition_finished,
                             on_phase=progress.set_phase, page_cache=page_cache, recovery=recovery,
                             **({"additional_urls": additional_urls} if additional_urls else {}))
        acquisition_elapsed = perf_counter() - started
        progress.set_phase("export")
        config.output_directory.mkdir(parents=True, exist_ok=True)
        crawl_id = uuid4().hex
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
        graph = config.output_directory / f"crawl-{timestamp}-{crawl_id}.json"
        if result.navigation is not None:
            from .graph import write_snapshot
            navigation = result.navigation.graph(crawl_id)
            expanded = result.graph(crawl_id)
            navigation["crawl"]["variant"] = "navigation"
            expanded["crawl"]["variant"] = "expanded"
            navigation_path = config.output_directory / f"navigation-{timestamp}-{crawl_id}.json"
            reconciliation_path = config.output_directory / f"reconciliation-{timestamp}-{crawl_id}.json"
            report = reconciliation(navigation, expanded, result.collected_candidates,
                                    result.blocked_collected_urls)
            expanded["crawl"]["supplemental"] = {
                "navigation": navigation_path.name, "reconciliation": reconciliation_path.name,
                "candidate_count": report["candidate_count"],
                "missing_from_navigation": report["missing_from_navigation"],
                "added_graph_nodes": report["added_graph_nodes"],
                "states": report["states"],
            }
            write_snapshot(navigation_path, navigation)
            write_snapshot(reconciliation_path, report)
            write_snapshot(graph, expanded)
            _LOG.info("Collected URL reconciliation: %d candidates, %d absent from navigation, "
                      "%d additional graph nodes; navigation=%s; reconciliation=%s",
                      report["candidate_count"], report["missing_from_navigation"],
                      report["added_graph_nodes"], navigation_path.name, reconciliation_path.name)
        else:
            result.export(graph, crawl_id)
        if render_report and result.stop_reason != "cancelled":
            export_viewer(graph, graph.with_suffix(".html"))
        if result.stop_reason == "cancelled":
            progress.set_phase("cancelled")
    if render_report and result.stop_reason != "cancelled":
        _LOG.info("Offline report written for snapshot %s", crawl_id)
    total_elapsed = perf_counter() - started
    _LOG.info("Snapshot %s: %d requests, %d acquisitions, stop=%s, acquisition=%.2fs, total=%.2fs",
              crawl_id, result.requests, len(result.acquisitions), result.stop_reason,
              acquisition_elapsed, total_elapsed)
    transport = session.transport
    _LOG.info("Timing: pacing=%.2fs | HTTP attempts (worker + DNS/TLS/response)=%.2fs"
              " | mean attempt=%.2fs | slowest attempt=%.2fs | other acquisition=%.2fs"
              " | export/finalization=%.2fs",
              transport.pacing_seconds, transport.hop_seconds,
              transport.hop_seconds / result.requests if result.requests else 0.0,
              transport.max_hop_seconds,
              max(0.0, acquisition_elapsed - transport.pacing_seconds - transport.hop_seconds),
              max(0.0, total_elapsed - acquisition_elapsed))
    from collections import Counter
    for error, count in sorted(Counter(item.error for item in result.acquisitions if item.error).items()):
        _LOG.info("Acquisition errors: %s=%d", error, count)
    _LOG.info("Crawl coverage: link occurrences=%d/%d; omitted_links=%d; omitted_urls=%d; "
              "pending_urls=%d; blocked_urls=%d; depth_limited_urls=%d; "
              "sitemap_omitted=%d; sitemap_errors=%d; robots_denied=%d; technical_failures=%d; "
              "complete=%s; incomplete_reasons=%s",
              len(result.links), config.limits.max_links, result.omitted_links, result.omitted_urls,
              result.pending_urls, result.blocked_urls, result.depth_limited_urls,
              result.sitemap.omitted, len(result.sitemap.errors), result.robots_denied_acquisitions,
              result.technical_failed_acquisitions, result.complete,
              ",".join(result.incomplete_reasons) or "none")
    if recover:
        _LOG.info("Recovery retained %d historical page observations; source=%s",
                  result.retained_pages, result.recovered_from)
    if result.stop_reason == "cancelled":
        return 130
    if publish_current:
        from .graph import write_snapshot
        alias = config.output_directory / "graph.json"
        promote = result.complete or not alias.exists()
        if not promote:
            # A complete graph protects only the same configured scope.
            # Keep the newest usable partial if no compatible complete graph exists.
            try:
                previous = load_snapshot(alias)
                promote = (not matches_crawl_scope(config, previous)
                           or previous.get("crawl", {}).get("complete") is False)
            except (OSError, ValueError):
                promote = False
        if promote:
            write_snapshot(alias, load_snapshot(graph))
            if page_cache is not None:
                page_cache.save(crawl_id)
            _LOG.info("Published current graph: %s; complete=%s; %d pages revalidated; %d accepted body bytes",
                      graph.name, result.complete, result.revalidated_pages, result.body_bytes)
        else:
            _LOG.warning("Partial snapshot retained; current graph unchanged")
    return 0 if result.complete else 1


def main(argv: list[str] | None = None, *, _collection_worker: bool = False) -> int:
    parser = argparse.ArgumentParser(description="Local-first website structure analytics")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("check-config", "Validate configuration without network or output writes"),
        ("crawl", "Bounded authorized HTTPS site acquisition"),
    ):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("--config", type=Path, default=Path("config.toml"))
        if name == "crawl":
            operational = command
            selector = command.add_mutually_exclusive_group()
            selector.add_argument("--all", action="store_true")
            selector.add_argument("--site")
            mode = command.add_mutually_exclusive_group()
            mode.add_argument("--full", action="store_true", help="Do not reuse previous page extraction")
            mode.add_argument("--recover", action="store_true",
                              help="Continue the newest incomplete workspace snapshot (not a fresh crawl)")
            command.add_argument("--confirm-authorized", action="store_true",
                                 help="Confirm authorization for every configured host")
    pilot = commands.add_parser("pilot-crawl", help="Experimental restricted authorized HTTPS pilot")
    pilot.add_argument("--config", type=Path, default=Path("config.toml"))
    pilot.add_argument("--confirm-authorized", action="store_true")
    pilot.add_argument("--data-only", action="store_true",
                       help="Write only graph JSON for the reusable portable viewer")
    validate = commands.add_parser("validate-graph", help="Validate a local JSON graph")
    validate.add_argument("graph", type=Path)
    viewer = commands.add_parser("render-graph", help="Generate a standalone HTML viewer")
    viewer.add_argument("graph", type=Path)
    viewer.add_argument("--output", type=Path, required=True)
    viewer.add_argument("--analytics-db", type=Path)
    viewer.add_argument("--property")
    viewer.add_argument("--start", type=date.fromisoformat)
    viewer.add_argument("--end", type=date.fromisoformat)
    viewer.add_argument("--interactive-analytics", action="store_true",
                        help="Include bounded sensitive query-level data for local date filters")
    pages = commands.add_parser("export-pages", help="Export portable page-level SEO data")
    pages.add_argument("graph", type=Path)
    pages.add_argument("--output", type=Path, required=True)
    pages.add_argument("--format", choices=("json", "csv"), default="csv")
    pages.add_argument("--analytics-db", type=Path)
    pages.add_argument("--property")
    pages.add_argument("--start", type=date.fromisoformat)
    pages.add_argument("--end", type=date.fromisoformat)
    queries = commands.add_parser("export-queries", help="Export sensitive aggregate query data (explicit opt-in)")
    queries.add_argument("--analytics-db", type=Path, required=True)
    queries.add_argument("--property", required=True)
    queries.add_argument("--start", type=date.fromisoformat, required=True)
    queries.add_argument("--end", type=date.fromisoformat, required=True)
    queries.add_argument("--output", type=Path, required=True)
    queries.add_argument("--format", choices=("json", "csv"), default="csv")
    comparison = commands.add_parser("compare-graphs", help="Compare two historical snapshots")
    comparison.add_argument("before", type=Path)
    comparison.add_argument("after", type=Path)
    comparison.add_argument("--output", type=Path, required=True)
    bundle = commands.add_parser("report-bundle", help="Build a coherent offline report directory")
    bundle.add_argument("graph", type=Path)
    bundle.add_argument("--output", type=Path, required=True)
    bundle.add_argument("--baseline", type=Path)
    bundle.add_argument("--analytics-db", type=Path)
    bundle.add_argument("--property")
    bundle.add_argument("--start", type=date.fromisoformat)
    bundle.add_argument("--end", type=date.fromisoformat)
    bundle.add_argument("--interactive-analytics", action="store_true",
                        help="Include sensitive query data in the HTML only")
    verify = commands.add_parser("verify-bundle", help="Verify local report artifact hashes")
    verify.add_argument("directory", type=Path)
    gsc = commands.add_parser("collect-gsc", help="Experimental authorized Search Console collection")
    gsc.add_argument("--client-secrets", required=True, type=Path)
    gsc.add_argument("--database", required=True, type=Path)
    gsc.add_argument("--property", required=True)
    gsc.add_argument("--start", required=True, type=date.fromisoformat)
    gsc.add_argument("--end", required=True, type=date.fromisoformat)
    gsc.add_argument("--max-requests", type=int, default=200)
    gsc.add_argument("--confirm-authorized", action="store_true")
    gsc.add_argument("--resume", action="store_true",
                     help="Skip dates with exhausted visible results")
    plan = commands.add_parser("plan-gsc", help="Inspect local daily collection checkpoints")
    plan.add_argument("--database", required=True, type=Path)
    plan.add_argument("--property", required=True)
    plan.add_argument("--start", required=True, type=date.fromisoformat)
    plan.add_argument("--end", required=True, type=date.fromisoformat)
    external = commands.add_parser("import-crawlseo", help="Convert an offline CrawlSEO export")
    external.add_argument("bundle", type=Path)
    external.add_argument("--output", type=Path, required=True)
    external.add_argument("--allow-www-alias", action="store_true")
    demo = commands.add_parser("demo", help="Generate a fresh offline synthetic example")
    demo.add_argument("--output", type=Path, required=True)
    for name in ("init", "collect", "plan", "acquire-all", "serve"):
        command = commands.add_parser(name, help="Workspace " + name)
        command.add_argument("--config", type=Path, default=Path("config.toml"))
        if name in ("collect", "plan", "acquire-all"):
            selector = command.add_mutually_exclusive_group()
            selector.add_argument("--all", action="store_true")
            selector.add_argument("--site")
        if name in ("collect", "acquire-all"):
            command.add_argument("--confirm-authorized", action="store_true")
            mode = command.add_mutually_exclusive_group()
            mode.add_argument("--incremental", action="store_true", help="Default: resume historical checkpoints")
            mode.add_argument("--refresh", action="store_true", help="Recollect the selected history window")
            command.add_argument("--verbose", action="store_true")
        if name == "acquire-all":
            command.add_argument("--full", action="store_true", help="Do not reuse previous page extraction")
        if name == "serve":
            command.add_argument("--check-config", action="store_true")
    for command in (gsc, pilot, operational):
        command.add_argument("-v", "--verbose", action="store_true",
                             help="Show safe application diagnostics (never OAuth secrets)")
        command.add_argument("--log-file", type=Path,
                             help="Write diagnostics to a new local file; never overwrite")
    arguments = list(sys.argv[1:] if argv is None else argv)
    args = parser.parse_args(arguments)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    app_log = logging.getLogger("marketing_web_analytics")
    previous_level = app_log.level
    handler = None
    try:
        if getattr(args, "verbose", False):
            app_log.setLevel(logging.DEBUG)
        if getattr(args, "log_file", None) is not None and (
            args.command != "collect-gsc" or _collection_worker
        ):
            if args.command == "collect-gsc" and args.log_file.resolve() in (
                args.database.resolve(), args.client_secrets.resolve()
            ):
                raise ValueError("Log file must be separate from data and credentials")
            handler = logging.FileHandler(args.log_file, mode="x", encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
            app_log.addHandler(handler)
        if args.command == "import-crawlseo":
            import_file(args.bundle, args.output, allow_www_alias=args.allow_www_alias)
            _LOG.info("CrawlSEO structural snapshot imported; no network access performed")
            return 0
        if args.command == "demo":
            create_demo(args.output)
            _LOG.info("Synthetic demo created: graph.json, analytics.sqlite, viewer.html")
            return 0
        if args.command == "plan-gsc":
            plan = plan_range(args.database, args.property, args.start, args.end)
            for day, status in plan:
                _LOG.info("%s: %s", day.isoformat(), status)
            _LOG.info("Pending collection: %d/%d days",
                      sum(status != "visible_exhausted" for _, status in plan), len(plan))
            return 0
        if args.command == "collect-gsc":
            if not args.confirm_authorized:
                raise ValueError("Explicit property authorization required")
            validate_range(args.property, args.start, args.end, args.max_requests, 25000, 0.5)
            if (args.database.resolve() == args.client_secrets.resolve()
                    or not args.database.parent.is_dir()):
                raise ValueError("Invalid database destination")
            if not _collection_worker:
                # Preserve the no-network fast path for an already collected range.
                if args.resume and args.log_file is None:
                    plan = plan_range(args.database, args.property, args.start, args.end)
                    if all(status == "visible_exhausted" for _, status in plan):
                        _LOG.info("Collection: %d/%d days reused; no authentication or requests", len(plan), len(plan))
                        return 0
                return run_worker(arguments)
            _LOG.info("Collection requested: %d days, budget %d requests",
                      (args.end - args.start).days + 1, args.max_requests)
            if args.resume:
                plan = plan_range(args.database, args.property, args.start, args.end)
                if all(status == "visible_exhausted" for _, status in plan):
                    _LOG.info("Collection: %d/%d days reused; no authentication or requests",
                              len(plan), len(plan))
                    return 0
            _LOG.info("Preparing authorized Google credentials (desktop or dedicated service account)")
            with open_google_query(args.client_secrets) as query:
                result = collect_range(query, args.database, args.property, args.start, args.end,
                                       max_requests=args.max_requests, resume=args.resume)
            _LOG.info("Collection: %d stored + %d reused / %d days, %d capped, %d attempts, stop=%s",
                      result.stored_days, result.reused_days, result.requested_days,
                      result.capped_days, result.requests, result.stop_reason)
            return 0 if result.stop_reason == "finished" and not result.capped_days else 1
        if args.command == "export-queries":
            if args.output.resolve() == args.analytics_db.resolve():
                raise ValueError("Report cannot replace analytics database")
            summary = summarize_queries(args.analytics_db, args.property, args.start, args.end)
            write_report(args.output, query_report(summary), format=args.format)
            _LOG.info("Offline query report written; keep sensitive query data private")
            return 0
        if args.command == "compare-graphs":
            compare_files(args.before, args.after, args.output)
            _LOG.info("Offline snapshot comparison written")
            return 0
        if args.command == "verify-bundle":
            verify_bundle(args.directory)
            _LOG.info("Report bundle hashes verified")
            return 0
        if args.command in ("render-graph", "export-pages", "report-bundle"):
            options = (args.analytics_db, args.property, args.start, args.end)
            if any(value is not None for value in options) and not all(value is not None for value in options):
                raise ValueError("All analytics options must be provided together")
            detailed = getattr(args, "interactive_analytics", False)
            if detailed and args.analytics_db is None:
                raise ValueError("Interactive analytics requires a database and date range")
            summary = None
            if args.analytics_db is not None:
                if args.output.resolve() == args.analytics_db.resolve():
                    raise ValueError("Viewer cannot replace analytics database")
                summary = summarize_pages(args.analytics_db, args.property, args.start, args.end,
                                          include_details=detailed)
            if args.command == "report-bundle":
                manifest = create_bundle(args.graph, args.output, summary=summary,
                                         baseline=args.baseline)
                _LOG.info("Report bundle written: %d artifacts", len(manifest["artifacts"]))
            elif args.command == "export-pages":
                if args.output.resolve() == args.graph.resolve():
                    raise ValueError("Report cannot replace source graph")
                write_report(args.output, page_report(load_snapshot(args.graph), summary),
                             format=args.format)
                _LOG.info("Offline page report written")
            else:
                export_viewer(args.graph, args.output, summary=summary)
                _LOG.info("Offline viewer written")
            return 0
        if args.command == "validate-graph":
            graph = load_snapshot(args.graph)
            _LOG.info("Graph valid: %d nodes, %d edges", len(graph["nodes"]), len(graph["edges"]))
            return 0
        if args.command in ("init", "collect", "plan", "acquire-all", "serve", "check-config", "crawl"):
            raw = read_config(args.config)
            if "sites" in raw or args.command in ("init", "collect", "plan", "acquire-all", "serve"):
                from .workspace_runner import run_workspace
                return run_workspace(load_workspace(args.config, raw), args,
                                     lambda arguments: main(arguments, _collection_worker=_collection_worker),
                                     run_crawl, _operational_config)
            if getattr(args, "site", None) or getattr(args, "all", False) or getattr(args, "full", False) or getattr(args, "recover", False):
                raise ValueError("Site selection requires a workspace config")
        config = load_config(args.config)
        if args.command == "check-config":
            _LOG.info("Configuration valid; no network access performed")
            return 0
        if args.command == "pilot-crawl":
            if not args.confirm_authorized:
                raise ValueError("Explicit site authorization required")
            return run_crawl(_pilot_config(config), Event(), render_report=not args.data_only)
        if args.command == "crawl":
            if not args.confirm_authorized:
                raise ValueError("Explicit site authorization required")
            config = _operational_config(config)
            _LOG.info("Authorized crawl: up to %d pages, %d HTTP attempts, %.0fs; minimum delay %.1fs",
                      config.limits.max_pages, config.limits.max_requests,
                      config.limits.max_duration_seconds, config.limits.download_delay)
            return run_crawl(config, Event())
        return 2
    except GscError as exc:
        reason = str(exc)
        if reason not in ("authorization_failed", "authorization_timeout", "optional_dependency_missing",
                          "quota_or_permission", "transport_error", "invalid_response", "http_error"):
            reason = "collection_error"
        _LOG.error("Search Console: %s", reason)
        return 2
    except (OSError, ValueError, TransportError, sqlite3.Error) as exc:
        # Exceptions can include website URLs, paths or query parameters.
        _LOG.error("Operation failed (%s)", type(exc).__name__)
        return 130 if isinstance(exc, CrawlCancelled) else 2
    except KeyboardInterrupt:
        _LOG.warning("Interrupted")
        return 130
    finally:
        if handler is not None:
            app_log.removeHandler(handler)
            handler.close()
        app_log.setLevel(previous_level)
