import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from marketing_web_analytics.collected_urls import UrlCandidate, reconciliation
from marketing_web_analytics.config import CrawlLimits
from marketing_web_analytics.crawl import CrawlResult, crawl_pages
from marketing_web_analytics.discovery import SitemapDiscovery
from marketing_web_analytics.network import NetworkPolicy
from marketing_web_analytics.robots import parse_robots
from marketing_web_analytics.scope import Scope
from marketing_web_analytics.snapshot import validate_snapshot
from marketing_web_analytics.transport import CrawlCancelled, Redirect, RequestBudgetExceeded, RequestDenied, Response, RobotsUnavailable, TransportError


ROOT = "https://example.com/"


def html(path: str, text: str, redirects: tuple[Redirect, ...] = ()) -> Response:
    return Response(ROOT + path, 200, "text/html", "utf-8", text.encode(), redirects)


class CrawlTests(unittest.TestCase):
    def session(self, **limits: int) -> Mock:
        session = Mock()
        session.transport.policy = NetworkPolicy(ROOT)
        session.transport.limits = CrawlLimits(**limits)
        session.transport.attempts = 0
        session.transport.body_bytes = 0
        session.robots = parse_robots(ROOT, b"User-agent: *\nDisallow: /private")
        session.may_fetch.side_effect = session.robots.allows
        session.in_scope.return_value = True
        session.stopped = False
        session.robots_revision = 1
        session.sitemap_hints = session.robots.sitemaps
        session.scope = Scope()
        return session

    def crawl(self, session: Mock, sitemap_pages: tuple[str, ...] = ()) -> CrawlResult:
        sitemap = SitemapDiscovery(sitemap_pages, 0, 0, 0, 0, (), None)
        with patch("marketing_web_analytics.crawl.discover_sitemaps", return_value=sitemap):
            return crawl_pages(session)

    def test_links_cycles_and_robots(self) -> None:
        session = self.session()
        session.get.side_effect = [
            html("", '<a href="/a">A</a><a href="/a">A</a><a href="/private">P</a>'),
            html("a", '<a href="/">home</a>'),
        ]
        result = self.crawl(session)
        self.assertEqual(session.get.call_count, 2)
        graph = result.graph("fixture")
        nodes = {node["url"]: node for node in graph["nodes"]}
        self.assertFalse(nodes[ROOT + "private"]["observed"])
        self.assertEqual(nodes[ROOT + "a"]["depth"], 1)
        self.assertEqual(sorted(edge["count"] for edge in graph["edges"]), [1, 1, 2])
        self.assertEqual(result.pending_urls, 1)

    def test_sitemap_root_and_redirect_provenance(self) -> None:
        session = self.session()
        session.get.side_effect = [
            html("landing", '<a href="/child">C</a>',
                 (Redirect(ROOT, ROOT + "landing", 301),)),
            html("orphan", "<title>Orphan</title>"),
            html("child", "<title>Child</title>"),
        ]
        result = self.crawl(session, (ROOT + "orphan", ROOT + "landing"))
        graph = result.graph("fixture")
        nodes = {node["url"]: node for node in graph["nodes"]}
        self.assertEqual(nodes[ROOT]["status"], 301)
        self.assertIsNone(nodes[ROOT + "orphan"]["depth"])
        self.assertEqual(len(graph["edges"]), 1)
        self.assertEqual(result.acquisitions[0].final, ROOT + "landing")
        self.assertEqual(session.get.call_count, 3)

    def test_page_link_and_discovery_limits(self) -> None:
        session = self.session(max_pages=1, max_links=1, max_discovered_urls=2)
        session.get.return_value = html("", '<a href="/a">A</a><a href="/b">B</a>')
        result = self.crawl(session)
        self.assertEqual(result.stop_reason, "page_budget")
        self.assertEqual(result.omitted_links, 1)
        self.assertIn("omitted_links", result.incomplete_reasons)
        self.assertFalse(result.complete)
        self.assertEqual(result.pending_urls, 1)
        session.get.assert_called_once()

    def test_depth_limited_nodes_are_not_fetched(self) -> None:
        session = self.session(max_depth=0)
        session.get.return_value = html("", '<a href="/a">A</a>')
        result = self.crawl(session)
        self.assertEqual(result.pending_urls, 1)
        self.assertEqual(result.stop_reason, "frontier_exhausted")
        session.get.assert_called_once()

    def test_budget_and_failure_coverage(self) -> None:
        session = self.session()
        session.get.side_effect = RequestBudgetExceeded("test")
        result = self.crawl(session)
        self.assertEqual(result.stop_reason, "request_budget")
        self.assertEqual(result.pending_urls, 1)
        self.assertEqual(result.acquisitions, ())

    def test_completed_redirect_alias_does_not_trigger_page_limit(self) -> None:
        session = self.session(max_pages=1)
        session.get.return_value = html("landing", "<title>Landing</title>",
            (Redirect(ROOT, ROOT + "landing", 301),))
        result = self.crawl(session, (ROOT + "landing",))
        self.assertEqual(result.stop_reason, "frontier_exhausted")
        self.assertEqual(result.pending_urls, 0)
        session.get.assert_called_once()

    def test_acquisition_failure_is_not_an_http_status(self) -> None:
        session = self.session()
        session.get.side_effect = TransportError("test")
        result = self.crawl(session)
        self.assertEqual(result.pages[0].error, "acquisition_failed")
        self.assertIsNone(result.pages[0].status)
        self.assertIsNone(result.acquisitions[0].final)

    def test_unsupported_charset_does_not_parse_links(self) -> None:
        session = self.session()
        session.get.return_value = Response(
            ROOT, 200, "text/html", "not-a-codec", b'<a href="/a">A</a>', (),
        )
        result = self.crawl(session)
        self.assertEqual(result.pages[0].error, "unsupported_charset")
        self.assertEqual(result.links, ())
        session.get.assert_called_once()

    def test_non_seed_policy_denial_does_not_make_exhausted_crawl_incomplete(self) -> None:
        session = self.session()
        session.get.side_effect = [html("", '<a href="/denied">D</a>'), RequestDenied("test")]
        result = self.crawl(session)
        self.assertTrue(result.complete)
        self.assertEqual(result.robots_denied_acquisitions, 1)
        self.assertEqual(result.technical_failed_acquisitions, 0)
        self.assertEqual(result.graph("fixture")["crawl"]["failed_acquisitions"], 1)
        self.assertEqual(result.incomplete_reasons, ())

    def test_unavailable_policy_remains_technical_failure(self) -> None:
        session = self.session()
        session.get.side_effect = [html("", '<a href="/denied">D</a>'), RobotsUnavailable("test")]
        result = self.crawl(session)
        self.assertFalse(result.complete)
        self.assertEqual(result.acquisitions[-1].error, "robots_unavailable")
        self.assertEqual(result.technical_failed_acquisitions, 1)
        self.assertIn("technical_failed_acquisitions", result.incomplete_reasons)

    def test_partial_redirect_survives_denial(self) -> None:
        session = self.session()

        def denied(url: str, **kwargs: object) -> Response:
            kwargs["on_redirect"](Redirect(url, ROOT + "private", 302))
            raise RequestDenied("test")

        session.get.side_effect = denied
        result = self.crawl(session)
        self.assertEqual(result.pages[0].status, 302)
        self.assertIsNone(result.acquisitions[0].final)
        self.assertEqual(result.acquisitions[0].redirects[0].target, ROOT + "private")
        graph = result.graph("fixture")
        self.assertEqual(graph["crawl"]["failed_acquisitions"], 1)
        self.assertFalse(result.complete)
        self.assertIn("seed_denied", result.incomplete_reasons)
        self.assertEqual(graph["crawl"]["http_observed_urls"], 1)
        self.assertEqual(graph["edges"], [])

    def test_complete_atomic_export_and_sources(self) -> None:
        session = self.session(max_depth=0)
        session.get.return_value = html("", '<a href="/private">P</a><a href="/a">A</a>')
        result = self.crawl(session)
        self.assertEqual(result.blocked_urls, 1)
        self.assertEqual(result.depth_limited_urls, 1)
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "snapshot.json"
            result.export(target, "fixture")
            original = target.read_bytes()
            graph = json.loads(original)
            nodes = {node["url"]: node for node in graph["nodes"]}
            self.assertEqual(nodes[ROOT]["discovery_sources"], ["seed"])
            self.assertEqual(nodes[ROOT + "a"]["discovery_sources"], ["hyperlink"])
            self.assertEqual(graph["crawl"]["blocked_urls"], 1)
            self.assertEqual(graph["crawl"]["limits"]["max_depth"], 0)
            self.assertEqual(graph["crawl"]["scope"]["additional_hosts"], [])
            with self.assertRaises(ValueError):
                result.export(target, "")
            self.assertEqual(target.read_bytes(), original)

    def test_cancel_before_page_attempt_retains_pending(self) -> None:
        session = self.session()
        session.transport.check_deadline.side_effect = CrawlCancelled("test")
        result = self.crawl(session)
        self.assertEqual(result.stop_reason, "cancelled")
        self.assertEqual(result.pending_urls, 1)
        session.get.assert_not_called()

    def test_cancel_during_parse_retains_http_observation(self) -> None:
        session = self.session()
        session.get.return_value = html("", '<a href="/a">A</a>')
        session.transport.check_deadline.side_effect = [None, CrawlCancelled("test")]
        result = self.crawl(session)
        self.assertEqual(result.stop_reason, "cancelled")
        self.assertEqual(result.pages[0].status, 200)
        self.assertEqual(result.pages[0].error, "cancelled")
        self.assertEqual(result.links, ())

    def test_collected_frontier_preserves_navigation_and_real_edges(self) -> None:
        session = self.session()
        session.get.side_effect = [
            html("", '<a href="/linked">Linked</a>'),
            html("linked", "<title>Linked</title>"),
            Response(ROOT + "gone", 410, None, None, None, ()),
            html("new", "<title>New</title>", (Redirect(ROOT + "old", ROOT + "new", 301),)),
            html("orphan", '<a href="/child">Child</a><a href="/linked">Linked</a>'),
            html("child", "<title>Child</title>"),
        ]
        candidates = tuple(UrlCandidate(url, source) for url, source in (
            (ROOT + "linked", "search_console"),
            (ROOT + "gone", "search_console"),
            (ROOT + "old", "search_console"),
            (ROOT + "orphan", "search_console"),
            (ROOT + "orphan#section", "backlink"),
            (ROOT + "private", "search_console"),
            ("https://outside.example/page", "search_console"),
            ("not-a-url", "search_console"),
        ))
        sitemap = SitemapDiscovery((), 0, 0, 0, 0, (), None)
        with patch("marketing_web_analytics.crawl.discover_sitemaps", return_value=sitemap):
            result = crawl_pages(session, additional_urls=candidates)
        self.assertIsNotNone(result.navigation)
        navigation = result.navigation.graph("fixture")
        expanded = validate_snapshot(result.graph("fixture"))
        self.assertEqual(len(navigation["nodes"]), 2)
        nodes = {node["url"]: node for node in expanded["nodes"]}
        self.assertEqual(session.get.call_count, 6)
        self.assertEqual(nodes[ROOT + "orphan"]["discovery_sources"], ["collected"])
        self.assertIsNone(nodes[ROOT + "orphan"]["depth"])
        self.assertIsNone(nodes[ROOT + "child"]["depth"])
        self.assertEqual(nodes[ROOT + "linked"]["depth"], 1)
        self.assertEqual(len(expanded["edges"]), 3)
        self.assertNotIn("https://outside.example/page", nodes)
        report = reconciliation(navigation, expanded, result.collected_candidates,
                                result.blocked_collected_urls)
        states = {row["url"]: row for row in report["candidates"]}
        self.assertEqual(states[ROOT + "gone"]["state"], "not_found")
        self.assertEqual(states[ROOT + "old"]["state"], "redirect")
        self.assertEqual(states[ROOT + "old"]["redirect_target"], ROOT + "new")
        self.assertEqual(states[ROOT + "orphan"]["incoming_link_sources"], 0)
        self.assertEqual(states[ROOT + "orphan"]["state"], "html_success")
        self.assertEqual(states[ROOT + "orphan"]["media_type"], "text/html")
        self.assertEqual(states[ROOT + "private"]["state"], "blocked_by_policy")
        self.assertEqual(states["https://outside.example/page"]["state"], "outside_scope_or_network_policy")
        self.assertEqual(states["not-a-url"]["state"], "invalid_url")

    def test_collected_frontier_uses_remaining_budget_only(self) -> None:
        session = self.session(max_pages=1)
        session.get.return_value = html("", "<title>Home</title>")
        sitemap = SitemapDiscovery((), 0, 0, 0, 0, (), None)
        with patch("marketing_web_analytics.crawl.discover_sitemaps", return_value=sitemap):
            result = crawl_pages(session, additional_urls=(UrlCandidate(ROOT + "extra", "search_console"),))
        session.get.assert_called_once()
        self.assertTrue(result.navigation.complete)
        self.assertEqual(result.stop_reason, "page_budget")
        report = reconciliation(result.navigation.graph("fixture"), result.graph("fixture"),
                                result.collected_candidates, result.blocked_collected_urls)
        self.assertEqual(report["candidates"][0]["state"], "not_attempted")

    def test_collected_frontier_does_not_restart_stopped_navigation(self) -> None:
        session = self.session(max_pages=1)
        session.get.return_value = html("", '<a href="/linked">Linked</a>')
        sitemap = SitemapDiscovery((), 0, 0, 0, 0, (), None)
        with patch("marketing_web_analytics.crawl.discover_sitemaps", return_value=sitemap):
            result = crawl_pages(session, additional_urls=(UrlCandidate(ROOT + "extra", "search_console"),))
        session.get.assert_called_once()
        self.assertEqual(result.stop_reason, "page_budget")
        self.assertFalse(result.navigation.complete)
        report = reconciliation(result.navigation.graph("fixture"), result.graph("fixture"),
                                result.collected_candidates, result.blocked_collected_urls)
        self.assertFalse(report["candidates"][0]["in_expanded"])
        self.assertEqual(report["candidates"][0]["state"], "not_attempted")

    def test_collected_root_promotes_depth_limited_url(self) -> None:
        session = self.session(max_depth=0)
        session.get.side_effect = [
            html("", '<a href="/linked">Linked</a>'),
            html("linked", '<a href="/child">Child</a>'),
        ]
        sitemap = SitemapDiscovery((), 0, 0, 0, 0, (), None)
        with patch("marketing_web_analytics.crawl.discover_sitemaps", return_value=sitemap):
            result = crawl_pages(session, additional_urls=(UrlCandidate(ROOT + "linked", "search_console"),))
        self.assertFalse(result.navigation.complete)
        self.assertEqual(session.get.call_count, 2)
        nodes = {node["url"]: node for node in result.graph("fixture")["nodes"]}
        self.assertEqual(nodes[ROOT + "linked"]["depth"], 1)
        self.assertTrue(nodes[ROOT + "linked"]["observed"])
        self.assertEqual(nodes[ROOT + "linked"]["discovery_sources"], ["collected", "hyperlink"])
        self.assertEqual(nodes[ROOT + "child"]["depth"], 2)
        self.assertFalse(nodes[ROOT + "child"]["observed"])

    def test_successful_non_html_collected_resource_is_not_an_html_page(self) -> None:
        session = self.session()
        session.get.side_effect = [
            html("", "<title>Home</title>"),
            Response(ROOT + "file.pdf", 200, "application/pdf", None, None, ()),
        ]
        sitemap = SitemapDiscovery((), 0, 0, 0, 0, (), None)
        with patch("marketing_web_analytics.crawl.discover_sitemaps", return_value=sitemap):
            result = crawl_pages(session, additional_urls=(UrlCandidate(ROOT + "file.pdf", "search_console"),))
        report = reconciliation(result.navigation.graph("fixture"), result.graph("fixture"),
                                result.collected_candidates, result.blocked_collected_urls)
        row = report["candidates"][0]
        self.assertEqual(row["state"], "http_success")
        self.assertEqual(row["media_type"], "application/pdf")
        self.assertFalse(row["html_parsed"])
