"""Synthetic full pipeline: real policies, frontier, parser and export; no DNS."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from marketing_web_analytics.cli import main, run_crawl
from marketing_web_analytics.config import Config, CrawlLimits
from marketing_web_analytics.crawl import crawl_pages
from marketing_web_analytics.scope import Scope
from marketing_web_analytics.site import SiteSession
from marketing_web_analytics.transport import HttpTransport


ROOT = "https://example.com"
BLOG = "https://blog.example.com"


class IntegrationTests(unittest.TestCase):
    def config(self, path: Path) -> Config:
        return Config(ROOT + "/", CrawlLimits(download_delay=0.1), path,
                      Scope(additional_hosts=("blog.example.com",),
                            exclude_paths=("/excluded",),
                            exclude_query_parameters=("utm_source",)))

    def test_multi_origin_pipeline(self) -> None:
        seen = []

        def hop(_transport: HttpTransport, url: str, _types: frozenset[str],
                _deadline: float) -> tuple:
            seen.append(url)
            fixtures = {
                ROOT + "/robots.txt": (200, "text/plain", None,
                    b"User-agent: *\nDisallow: /private\n"
                    b"Sitemap: https://example.com/sitemap.xml\n", None),
                ROOT + "/sitemap.xml": (200, "text/xml", None,
                    b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                    b'<url><loc>https://blog.example.com/post</loc></url></urlset>', None),
                ROOT + "/": (200, "text/html", "utf-8",
                    b'<a href="https://blog.example.com/post">Post</a>'
                    b'<a href="/excluded">Excluded</a>'
                    b'<a href="/private">Private</a>'
                    b'<a href="/a?utm_source=x">Tracking</a>'
                    b'<a href="https://other.example.com/">Outside</a>', None),
                BLOG + "/robots.txt": (200, "text/plain", None,
                    b"User-agent: *\nDisallow: /secret\nCrawl-delay: 1\n", None),
                BLOG + "/post": (200, "text/html", "utf-8",
                    b'<a href="/secret">Secret</a><a href="/">Home</a>', None),
                BLOG + "/": (200, "text/html", "utf-8", b"<title>Blog</title>", None),
            }
            return fixtures[url]

        with tempfile.TemporaryDirectory() as directory, patch.object(
            HttpTransport, "_run_hop", hop
        ), patch("marketing_web_analytics.transport.sleep"):
            session = SiteSession(self.config(Path(directory)))
            result = crawl_pages(session)
            result.export(Path(directory) / "snapshot.json", "fixture")
            graph = json.loads((Path(directory) / "snapshot.json").read_text(encoding="utf-8"))
        self.assertEqual(seen, [ROOT + "/robots.txt", ROOT + "/sitemap.xml",
                                ROOT + "/", BLOG + "/robots.txt", BLOG + "/post", BLOG + "/"])
        self.assertEqual(graph["allowed_hosts"], ["blog.example.com", "example.com"])
        nodes = {node["url"]: node for node in graph["nodes"]}
        self.assertEqual(nodes[BLOG + "/post"]["discovery_sources"], ["hyperlink", "sitemap"])
        self.assertFalse(nodes[BLOG + "/secret"]["observed"])
        self.assertNotIn(ROOT + "/excluded", nodes)
        self.assertEqual(graph["crawl"]["requests"], 6)
        self.assertEqual(result.blocked_urls, 2)
        self.assertEqual(session.transport._delay, 1)

    def test_cross_origin_redirect_needs_its_own_policy(self) -> None:
        seen = []

        def hop(_transport: HttpTransport, url: str, _types: frozenset[str],
                _deadline: float) -> tuple:
            seen.append(url)
            return {
                ROOT + "/robots.txt": (404, None, None, None, None),
                ROOT + "/": (302, None, None, None, BLOG + "/secret"),
                BLOG + "/robots.txt": (200, "text/plain", None,
                    b"User-agent: *\nDisallow: /secret\n", None),
            }[url]

        with patch.object(HttpTransport, "_run_hop", hop), patch(
            "marketing_web_analytics.transport.sleep"
        ):
            result = crawl_pages(SiteSession(self.config(Path("data"))))
        self.assertEqual(seen, [ROOT + "/robots.txt", ROOT + "/", BLOG + "/robots.txt"])
        self.assertEqual(result.acquisitions[0].error, "robots_denied")
        self.assertEqual(result.acquisitions[0].redirects[0].target, BLOG + "/secret")

    def test_secondary_robots_unavailable_does_not_count_as_policy_exclusion(self) -> None:
        seen: list[str] = []

        def hop(_transport: HttpTransport, url: str, _types: frozenset[str],
                _deadline: float) -> tuple:
            seen.append(url)
            return {
                ROOT + "/robots.txt": (404, None, None, None, None),
                ROOT + "/": (200, "text/html", "utf-8",
                    b'<a href="https://blog.example.com/post">Blog</a>', None),
                BLOG + "/robots.txt": (500, None, None, None, None),
            }[url]

        with patch.object(HttpTransport, "_run_hop", hop), patch(
            "marketing_web_analytics.transport.sleep"
        ):
            result = crawl_pages(SiteSession(self.config(Path("data"))))
        self.assertEqual(seen, [ROOT + "/robots.txt", ROOT + "/", BLOG + "/robots.txt"])
        self.assertEqual(result.acquisitions[-1].error, "robots_unavailable")
        self.assertFalse(result.complete)
        self.assertEqual(result.technical_failed_acquisitions, 1)

    def test_cli_check_and_missing_authorization_do_not_fetch(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            path.write_text('[site]\nstart_url="https://example.com/"\n', encoding="utf-8")
            with patch("marketing_web_analytics.cli.SiteSession") as session:
                self.assertEqual(main(["check-config", "--config", str(path)]), 0)
                self.assertEqual(main(["crawl", "--config", str(path)]), 2)
                session.assert_not_called()
            self.assertFalse((path.parent / "data").exists())

    def test_operational_requires_https(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            path.write_text('[site]\nstart_url="http://example.com/"\n', encoding="utf-8")
            with patch("marketing_web_analytics.cli.SiteSession") as session:
                self.assertEqual(main(["crawl", "--config", str(path),
                                       "--confirm-authorized"]), 2)
                session.assert_not_called()
            self.assertFalse((Path(directory) / "data").exists())

    def test_operational_crawl_exceeds_pilot_and_respects_scope(self) -> None:
        seen: list[str] = []

        def hop(transport: HttpTransport, url: str, _types: frozenset[str],
                _deadline: float) -> tuple:
            seen.append(url)
            self.assertEqual(transport.limits.max_pages, 100000)
            self.assertEqual(transport.limits.max_requests, 100000)
            self.assertEqual(transport.limits.max_links, 2000000)
            self.assertEqual(transport.limits.max_discovered_urls, 100000)
            self.assertGreaterEqual(transport._delay, 1)
            if url == ROOT + "/robots.txt":
                return 200, "text/plain", None, b"User-agent: *\nDisallow: /private\n", None
            if url == ROOT + "/":
                body = "".join(f'<a href="/page-{i}">Page</a>' for i in range(30))
                body += '<a href="/private">Blocked</a><a href="https://outside.example/">Outside</a>'
                return 200, "text/html", "utf-8", body.encode(), None
            self.assertTrue(url.startswith(ROOT + "/page-"))
            return 200, "text/html", "utf-8", b"<title>Page</title>", None

        with tempfile.TemporaryDirectory() as directory, patch.object(
            HttpTransport, "_run_hop", hop
        ), patch("marketing_web_analytics.transport.sleep"):
            path = Path(directory) / "config.toml"
            path.write_text('[site]\nstart_url="https://example.com/"\n'
                            '[crawler]\nmax_pages=100000\nmax_requests=100000\n'
                            'max_discovered_urls=100000\nmax_links=2000000\n'
                            'download_delay=0.1\n', encoding="utf-8")
            self.assertEqual(main(["crawl", "--config", str(path),
                                   "--confirm-authorized"]), 0)
            output = Path(directory) / "data" / "output"
            snapshots = list(output.glob("crawl-*.json"))
            self.assertEqual(len(snapshots), 1)
            self.assertEqual(list(output.glob("*.html")), [])
            self.assertEqual(main(["validate-graph", str(snapshots[0])]), 0)
            graph = json.loads(snapshots[0].read_text(encoding="utf-8"))
            self.assertEqual(graph["coverage"]["observed"], 31)
            self.assertEqual(graph["crawl"]["blocked_urls"], 1)
            self.assertEqual(graph["crawl"]["stop_reason"], "frontier_exhausted")
            self.assertNotIn(ROOT + "/private", seen)
            self.assertEqual(len(seen), 32)

    def test_internal_runner_writes_unique_snapshot(self) -> None:
        def hop(_transport: HttpTransport, url: str, _types: frozenset[str],
                _deadline: float) -> tuple:
            if url.endswith("/robots.txt"):
                return 404, None, None, None, None
            return 200, "text/html", "utf-8", b"<title>Home</title>", None

        with tempfile.TemporaryDirectory() as directory, patch.object(
            HttpTransport, "_run_hop", hop
        ), patch("marketing_web_analytics.transport.sleep"):
            config = self.config(Path(directory))
            self.assertEqual(run_crawl(config), 0)
            self.assertEqual(run_crawl(config), 0)
            snapshots = list(Path(directory).glob("crawl-*.json"))
            self.assertEqual(len(snapshots), 2)
            for snapshot in snapshots:
                self.assertEqual(json.loads(snapshot.read_text(encoding="utf-8"))["crawl"]["requests"], 2)

    def test_secondary_robots_throttling_stops_all_requests(self) -> None:
        seen = []

        def hop(_transport: HttpTransport, url: str, _types: frozenset[str],
                _deadline: float) -> tuple:
            seen.append(url)
            return {
                ROOT + "/robots.txt": (404, None, None, None, None),
                ROOT + "/": (200, "text/html", None,
                    b'<a href="https://blog.example.com/post">Blog</a><a href="/later">Later</a>', None),
                BLOG + "/robots.txt": (429, None, None, None, None),
            }[url]

        with patch.object(HttpTransport, "_run_hop", hop), patch(
            "marketing_web_analytics.transport.sleep"
        ):
            result = crawl_pages(SiteSession(self.config(Path("data"))))
        self.assertEqual(seen, [ROOT + "/robots.txt", ROOT + "/", BLOG + "/robots.txt"])
        self.assertEqual(result.stop_reason, "server_throttling")

    def test_new_origin_sitemap_uses_shared_budget_and_no_fake_links(self) -> None:
        seen = []

        def hop(_transport: HttpTransport, url: str, _types: frozenset[str],
                _deadline: float) -> tuple:
            seen.append(url)
            return {
                ROOT + "/robots.txt": (404, None, None, None, None),
                ROOT + "/": (200, "text/html", None,
                    b'<a href="https://blog.example.com/post">Blog</a>', None),
                BLOG + "/robots.txt": (200, "text/plain", None,
                    b"Sitemap: https://blog.example.com/map.xml\n", None),
                BLOG + "/post": (200, "text/html", None, b"<title>Post</title>", None),
                BLOG + "/map.xml": (200, "text/xml", None,
                    b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                    b'<url><loc>https://blog.example.com/orphan</loc></url></urlset>', None),
                BLOG + "/orphan": (200, "text/html", None, b"<title>Orphan</title>", None),
            }[url]

        with patch.object(HttpTransport, "_run_hop", hop), patch(
            "marketing_web_analytics.transport.sleep"
        ):
            result = crawl_pages(SiteSession(self.config(Path("data"))))
        self.assertEqual(seen, [ROOT + "/robots.txt", ROOT + "/", BLOG + "/robots.txt",
                                BLOG + "/post", BLOG + "/map.xml", BLOG + "/orphan"])
        self.assertEqual(result.sitemap.pages, (BLOG + "/orphan",))
        self.assertEqual(len(result.links), 1)
        nodes = {node["url"]: node for node in result.graph("fixture")["nodes"]}
        self.assertIsNone(nodes[BLOG + "/orphan"]["depth"])
        self.assertEqual(nodes[BLOG + "/orphan"]["discovery_sources"], ["sitemap"])

    def test_pilot_rejects_missing_authorization_and_extended_scope(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            command = ["pilot-crawl", "--config", str(path)]
            with patch("marketing_web_analytics.cli.SiteSession") as session:
                for source, flags in (
                    ('[site]\nstart_url="https://example.com/"\n', []),
                    ('[site]\nstart_url="http://example.com/"\n', ["--confirm-authorized"]),
                    ('[site]\nstart_url="https://example.com/"\n[scope]\n'
                     'additional_hosts=["blog.example.com"]\n', ["--confirm-authorized"]),
                ):
                    path.write_text(source, encoding="utf-8")
                    self.assertEqual(main(command + flags), 2)
                session.assert_not_called()
            self.assertFalse((Path(directory) / "data").exists())

    def test_pilot_reuses_policy_budgets_and_exports_report(self) -> None:
        seen: list[str] = []

        def hop(transport: HttpTransport, url: str, _types: frozenset[str],
                _deadline: float) -> tuple:
            seen.append(url)
            self.assertLessEqual(transport.limits.max_pages, 25)
            self.assertLessEqual(transport.limits.max_requests, 80)
            self.assertLessEqual(transport.limits.max_total_response_bytes, 8 * 1024**2)
            self.assertGreaterEqual(transport._delay, 1)
            if url.endswith("/robots.txt"):
                return 200, "text/plain", None, b"User-agent: *\nDisallow: /private\n", None
            self.assertEqual(url, ROOT + "/")
            return 200, "text/html", "utf-8", (
                b'<title>Pilot</title><a href="/private">Blocked</a>'
                b'<a href="https://other.example.com/">Outside</a>'
            ), None

        with tempfile.TemporaryDirectory() as directory, patch.object(
            HttpTransport, "_run_hop", hop
        ), patch("marketing_web_analytics.transport.sleep"):
            path = Path(directory) / "config.toml"
            path.write_text('[site]\nstart_url="https://example.com/"\n'
                            '[crawler]\nmax_pages=10\n', encoding="utf-8")
            with self.assertLogs("marketing_web_analytics", level="INFO") as logs:
                self.assertEqual(main(["pilot-crawl", "--config", str(path),
                                       "--confirm-authorized"]), 0)
            final = next(line for line in logs.output if "Crawl [finished]" in line)
            self.assertIn("acquisitions 1/10", final)
            self.assertIn("requests 2/80", final)
            timing = next(line for line in logs.output if "Timing: pacing=" in line)
            self.assertIn("HTTP attempts (worker + DNS/TLS/response)=", timing)
            self.assertIn("slowest attempt=", timing)
            self.assertIn("export/finalization=", timing)
            output = Path(directory) / "data" / "output"
            snapshots = list(output.glob("crawl-*.json"))
            self.assertEqual(len(snapshots), 1)
            graph = json.loads(snapshots[0].read_text(encoding="utf-8"))
            self.assertEqual(graph["crawl"]["limits"]["max_pages"], 10)
            self.assertEqual(graph["crawl"]["limits"]["max_requests"], 80)
            self.assertEqual(graph["crawl"]["blocked_urls"], 1)
            report = snapshots[0].with_suffix(".html").read_text(encoding="utf-8")
            self.assertIn("Pilot", report)
            self.assertEqual(seen, [ROOT + "/robots.txt", ROOT + "/"])
            self.assertEqual(main(["pilot-crawl", "--config", str(path),
                                   "--confirm-authorized", "--data-only"]), 0)
            self.assertEqual(len(list(output.glob("crawl-*.json"))), 2)
            self.assertEqual(len(list(output.glob("crawl-*.html"))), 1)
