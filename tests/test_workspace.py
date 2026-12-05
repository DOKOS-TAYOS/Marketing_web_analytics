"""One permanent configuration, bounded selection and stable graph publication."""
import json
import os
import re
import signal
from dataclasses import replace
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch, Mock

from marketing_web_analytics.analytics import store_day
from marketing_web_analytics.cli import main
from marketing_web_analytics.collected_urls import UrlCandidate
from marketing_web_analytics.gsc import SearchDay, SearchRow
from marketing_web_analytics.config import Config
from marketing_web_analytics.crawl import CrawlResult
from marketing_web_analytics.discovery import SitemapDiscovery
from marketing_web_analytics.graph import Page
from marketing_web_analytics.snapshot import load_snapshot
from marketing_web_analytics.transport import Response, TransportError
from marketing_web_analytics.server.settings import load_settings
from marketing_web_analytics.workspace import load_workspace, load_secrets


EXAMPLE = Path(__file__).resolve().parents[1] / "config.workspace.example.toml"
CONFIG = """
[server]
data_root = "data"
hosts = ["localhost"]
username = "operator"
[search_console]
client_secrets = "private/client.json"
[scope]
exclude_paths = ["/private"]
[[sites]]
id = "alpha"
label = "Alpha"
start_url = "https://example.com/"
property = "sc-domain:example.com"
database = "history/source.sqlite"
[[sites]]
id = "beta"
label = "Beta"
start_url = "https://other.example/"
"""


def make_result(config: Config, *, complete: bool) -> CrawlResult:
    return CrawlResult(config.start_url, (Page(config.start_url, 200),), (), (),
                       SitemapDiscovery((), 0, 0, 0, 0, (), None),
                       (), 0, 0, 0, 0, 1, "frontier_exhausted" if complete else "page_budget",
                       allowed_hosts=(config.allowed_host,), limits=config.limits, scope=config.scope)


class WorkspaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.path = self.root / "config.toml"
        self.path.write_text(CONFIG, encoding="utf-8")

    def test_example_and_paths(self) -> None:
        example = load_workspace(EXAMPLE)
        self.assertEqual(example.sites[0].id, "example")
        workspace = load_workspace(self.path)
        self.assertEqual(workspace.select("alpha")[0].database,
                         self.root / "data/alpha/history/source.sqlite")
        self.assertEqual(workspace.sites[0].crawl.scope.exclude_paths, ("/private",))
        self.assertEqual(workspace.google.dates(date(2026, 12, 4)),
                         (date(2025, 8, 4), date(2026, 11, 30)))
        self.assertFalse(workspace.root.exists())
        self.assertEqual(main(["check-config", "--config", str(self.path)]), 0)
        self.assertFalse(workspace.root.exists())
        self.assertEqual(main(["init", "--config", str(self.path)]), 0)
        self.assertTrue(workspace.sites[0].database.parent.is_dir())
        with self.assertRaises(ValueError):
            workspace.select("missing")

    def test_invalid_scope_paths_and_duplicate_properties(self) -> None:
        for invalid in (
            CONFIG.replace('database = "history/source.sqlite"', 'database = "../other.sqlite"'),
            CONFIG.replace('id = "beta"', 'id = "alpha"'),
            CONFIG.replace('id = "beta"', 'id = "beta"\ndirectory = "alpha/sub"'),
            CONFIG.replace('start_url = "https://other.example/"',
                           'start_url = "https://other.example/"\nproperty = "sc-domain:example.com"'),
            CONFIG.replace('exclude_paths = ["/private"]', 'additional_hosts = ["other.example"]'),
        ):
            self.path.write_text(invalid, encoding="utf-8")
            with self.assertRaises(ValueError):
                load_workspace(self.path)

    def test_collection_selection_and_resume(self) -> None:
        with patch("marketing_web_analytics.cli.run_worker", return_value=0) as worker:
            self.assertEqual(main(["collect", "--config", str(self.path), "--all"]), 2)
            worker.assert_not_called()
            self.assertEqual(main(["collect", "--config", str(self.path), "--all",
                                   "--confirm-authorized"]), 0)
            worker.assert_called_once()
            arguments = worker.call_args.args[0]
            self.assertIn("--resume", arguments)
            self.assertIn("sc-domain:example.com", arguments)
            self.assertIn(str(self.root / "private/client.json"), arguments)
            self.assertIn(str(self.root / "data/alpha/history/source.sqlite"), arguments)
            self.assertEqual(main(["collect", "--config", str(self.path), "--site", "alpha",
                                   "--confirm-authorized", "--refresh"]), 0)
            self.assertNotIn("--resume", worker.call_args.args[0])
        self.assertEqual(main(["plan", "--config", str(self.path), "--site", "alpha"]), 0)

    def test_acquire_all_crawls_before_collection(self) -> None:
        operations: list[tuple[str, str]] = []

        def crawl(config, *args, **kwargs):
            operations.append(("crawl", config.start_url))
            return 1 if config.start_url == "https://example.com/" else 0

        def collect(arguments, *args, **kwargs):
            operations.append(("collect", arguments[arguments.index("--property") + 1]))
            return 0

        with patch("marketing_web_analytics.cli.run_crawl", side_effect=crawl), patch(
                "marketing_web_analytics.cli.run_worker", side_effect=collect):
            self.assertEqual(main(["acquire-all", "--config", str(self.path),
                                   "--confirm-authorized"]), 1)
        self.assertEqual(operations, [
            ("crawl", "https://example.com/"),
            ("collect", "sc-domain:example.com"),
            ("crawl", "https://other.example/"),
        ])

    def test_acquire_all_stops_before_collection_when_crawl_cancelled(self) -> None:
        with patch("marketing_web_analytics.cli.run_crawl", return_value=130) as crawl, patch(
                "marketing_web_analytics.cli.run_worker") as collect:
            self.assertEqual(main(["acquire-all", "--config", str(self.path),
                                   "--confirm-authorized"]), 130)
            crawl.assert_called_once()
            collect.assert_not_called()

    def test_acquire_all_stops_after_cancelled_collection(self) -> None:
        with patch("marketing_web_analytics.cli.run_crawl", return_value=0) as crawl, patch(
                "marketing_web_analytics.cli.run_worker", return_value=130) as collect:
            self.assertEqual(main(["acquire-all", "--config", str(self.path),
                                   "--confirm-authorized"]), 130)
            crawl.assert_called_once()
            collect.assert_called_once()

    def test_workspace_reuses_collected_history_without_google(self) -> None:
        site = load_workspace(self.path).sites[0]
        site.database.parent.mkdir(parents=True)
        url = "https://example.com/old"
        store_day(site.database, SearchDay(site.property, date(2026, 1, 1),
                  (SearchRow(url, "query", 1, 2, 1.0),), 1, "visible_exhausted"))
        with patch("marketing_web_analytics.cli.run_crawl", return_value=0) as crawl, patch(
                "marketing_web_analytics.cli.run_worker") as google:
            self.assertEqual(main(["crawl", "--config", str(self.path), "--site", "alpha",
                                   "--confirm-authorized"]), 0)
            self.assertEqual(crawl.call_args.kwargs["additional_urls"],
                             (UrlCandidate(url, "search_console", "2026-01-01", "2026-01-01", 1, 2),))
            google.assert_not_called()

    def test_workspace_exports_three_matching_results_and_preserves_complete_alias(self) -> None:
        site = load_workspace(self.path).sites[0]
        site.database.parent.mkdir(parents=True)
        seed = site.crawl.start_url
        url = seed + "old"
        store_day(site.database, SearchDay(site.property, date(2026, 1, 1),
                  (SearchRow(url, "query", 1, 2, 1.0),), 1, "visible_exhausted"))
        session = Mock()
        session.transport.policy = site.crawl.scope.policy(seed)
        session.transport.limits = site.crawl.limits
        session.transport.attempts = 2
        session.transport.body_bytes = 0
        session.transport.pacing_seconds = 0.0
        session.transport.hop_seconds = 0.0
        session.transport.max_hop_seconds = 0.0
        session.robots_revision = 1
        session.scope = site.crawl.scope
        session.stopped = False
        session.may_fetch.side_effect = lambda value: session.scope.allows(session.transport.policy, value)
        session.in_scope.side_effect = session.may_fetch.side_effect
        home = Response(seed, 200, "text/html", "utf-8", b"<title>Home</title>", ())
        old = Response(url, 200, "text/html", "utf-8",
                       b'<title>Old</title><link rel="canonical" href="/replacement">', ())
        session.get.side_effect = [home, old]
        sitemap = SitemapDiscovery((), 0, 0, 0, 0, (), None)
        args = ["crawl", "--config", str(self.path), "--site", "alpha", "--confirm-authorized"]
        with patch("marketing_web_analytics.cli.SiteSession", return_value=session), patch(
                "marketing_web_analytics.crawl.discover_sitemaps", return_value=sitemap):
            self.assertEqual(main(args), 0)
            expanded = load_snapshot(site.graph)
            directory = site.crawl.output_directory
            files = expanded["crawl"]["supplemental"]
            navigation = load_snapshot(directory / files["navigation"])
            report = json.loads((directory / files["reconciliation"]).read_text(encoding="utf-8"))
            self.assertEqual(expanded["crawl_id"], navigation["crawl_id"])
            self.assertEqual(expanded["crawl_id"], report["crawl_id"])
            self.assertEqual({node["url"] for node in navigation["nodes"]}, {seed})
            self.assertEqual({node["url"] for node in expanded["nodes"]}, {seed, url})
            self.assertEqual(expanded["edges"], [])
            row = report["candidates"][0]
            self.assertEqual(row["state"], "html_success")
            self.assertEqual(row["canonical"], seed + "replacement")
            self.assertEqual(row["historical_clicks"], 1)
            self.assertEqual(row["historical_impressions"], 2)
            self.assertIsNone(row["depth"])
            previous = site.graph.read_bytes()
            session.get.side_effect = [home, TransportError("test")]
            self.assertEqual(main(args), 1)
            self.assertEqual(site.graph.read_bytes(), previous)
            self.assertEqual(len(list(directory.glob("navigation-*.json"))), 2)
            self.assertEqual(len(list(directory.glob("reconciliation-*.json"))), 2)
            self.assertEqual(len(list(directory.glob("crawl-*.json"))), 2)

    def test_workspace_crawl_and_current_graph_policy(self) -> None:
        workspace = load_workspace(self.path)
        config = workspace.sites[0].crawl
        first = make_result(config, complete=False)
        complete = make_result(config, complete=True)
        session = Mock()
        session.transport.pacing_seconds = 0.0
        session.transport.hop_seconds = 0.0
        session.transport.max_hop_seconds = 0.0
        with patch("marketing_web_analytics.cli.SiteSession", return_value=session), patch(
                "marketing_web_analytics.cli.crawl_pages", side_effect=[first, complete, first, complete]) as crawl:
            args = ["crawl", "--config", str(self.path), "--site", "alpha", "--confirm-authorized"]
            self.assertEqual(main(args), 1)
            alias = config.output_directory / "graph.json"
            self.assertFalse(load_snapshot(alias)["crawl"]["complete"])
            self.assertEqual(main(args), 0)
            previous = alias.read_bytes()
            self.assertEqual(main(args), 1)
            self.assertEqual(alias.read_bytes(), previous)
            self.assertEqual(main([*args, "--full"]), 0)
            self.assertIsNone(crawl.call_args.kwargs["page_cache"].baseline)
        snapshots = list(config.output_directory.glob("crawl-*.json"))
        self.assertEqual(len(snapshots), 4)
        self.assertTrue(all(re.fullmatch(r"crawl-\d{8}T\d{6}\.\d{6}Z-[a-f0-9]{32}\.json",
                                         p.name) for p in snapshots))
        self.assertFalse(workspace.sites[1].graph.exists())
        with patch.dict(os.environ, {"MWA_OPERATOR_PASSWORD": "x" * 32}):
            settings = load_settings(self.path)
        self.assertEqual([item.id for item in settings.datasets], ["alpha"])
        self.assertEqual(settings.datasets[0].graph, alias)

    def test_ctrl_c_preserves_partial_snapshot(self) -> None:
        config = load_workspace(self.path).sites[0].crawl
        result = replace(make_result(config, complete=False), stop_reason="cancelled")
        session = Mock()
        session.transport.pacing_seconds = 0.0
        session.transport.hop_seconds = 0.0
        session.transport.max_hop_seconds = 0.0
        previous = signal.getsignal(signal.SIGINT)

        def cancel(_session: object, **_kwargs: object) -> CrawlResult:
            signal.raise_signal(signal.SIGINT)
            self.assertTrue(create_session.call_args.kwargs["cancellation"].is_set())
            return result

        with patch("marketing_web_analytics.cli.SiteSession", return_value=session) as create_session, patch(
                "marketing_web_analytics.cli.crawl_pages", side_effect=cancel):
            self.assertEqual(main(["crawl", "--config", str(self.path), "--site", "alpha",
                                   "--confirm-authorized"]), 130)
        self.assertEqual(signal.getsignal(signal.SIGINT), previous)
        snapshot = next(config.output_directory.glob("crawl-*.json"))
        self.assertEqual(load_snapshot(snapshot)["crawl"]["stop_reason"], "cancelled")
        self.assertFalse((config.output_directory / "graph.json").exists())

    def test_crawl_error_has_local_traceback_without_console_details(self) -> None:
        config = load_workspace(self.path).sites[0].crawl
        args = ["crawl", "--config", str(self.path), "--site", "alpha", "--confirm-authorized", "--recover"]
        with patch("marketing_web_analytics.cli.run_crawl", side_effect=ValueError("private diagnostic")):
            with self.assertLogs("marketing_web_analytics", level="INFO") as logs:
                self.assertEqual(main(args), 2)
        self.assertNotIn("private diagnostic", "\n".join(logs.output))
        logfile = next(config.output_directory.glob("crawl-*.log"))
        self.assertIn("ValueError: private diagnostic", logfile.read_text(encoding="utf-8"))

    def test_secrets_are_scoped_and_do_not_override_environment(self) -> None:
        path = self.root / ".env"
        path.write_text("MWA_OPERATOR_PASSWORD=" + "a" * 32 + "\nOPENAI_API_KEY=synthetic-key\n")
        with patch.dict(os.environ, {"MWA_OPERATOR_PASSWORD": "b" * 32}, clear=True):
            with load_secrets(path):
                self.assertEqual(os.environ["MWA_OPERATOR_PASSWORD"], "b" * 32)
                self.assertEqual(os.environ["OPENAI_API_KEY"], "synthetic-key")
            self.assertNotIn("OPENAI_API_KEY", os.environ)
        path.write_text("PATH=anything\n")
        with self.assertRaises(ValueError), load_secrets(path):
            pass
