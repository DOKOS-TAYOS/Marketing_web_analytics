import unittest
from unittest.mock import Mock

from marketing_web_analytics.config import CrawlLimits
from marketing_web_analytics.discovery import SitemapTraversal, discover_sitemaps
from marketing_web_analytics.network import NetworkPolicy
from marketing_web_analytics.robots import parse_robots
from marketing_web_analytics.transport import CrawlCancelled, Redirect, RequestBudgetExceeded, RequestDenied, Response


ROOT = "https://example.com"
NS = ' xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'


def document(root: str, tag: str, paths: tuple[str, ...]) -> bytes:
    entries = "".join(f"<{tag}><loc>{ROOT}{path}</loc></{tag}>" for path in paths)
    return f"<{root}{NS}>{entries}</{root}>".encode()


class DiscoveryTests(unittest.TestCase):
    def session(self, **limits: int) -> Mock:
        session = Mock()
        session.transport.policy = NetworkPolicy(ROOT)
        session.transport.limits = CrawlLimits(**limits)
        session.robots = parse_robots(ROOT, b"""
User-agent: *
Disallow: /private
Sitemap: https://example.com/index.xml
Sitemap: https://other.example/index.xml
""")
        session.may_fetch.side_effect = session.robots.allows
        session.in_scope.return_value = True
        session.stopped = False
        session.robots_revision = 1
        session.sitemap_hints = session.robots.sitemaps
        return session

    def test_index_cycles_scope_and_page_budget(self) -> None:
        session = self.session(max_discovered_urls=1)
        session.get.side_effect = [
            Response(ROOT + "/index.xml", 200, "text/xml", None,
                     document("sitemapindex", "sitemap",
                              ("/index.xml", "/child.xml", "/private.xml")), ()),
            Response(ROOT + "/child.xml", 200, "text/xml", None,
                     document("urlset", "url", ("/a", "/a", "/b", "/private/x")), ()),
        ]
        result = discover_sitemaps(session)
        self.assertEqual(result.pages, (ROOT + "/a",))
        self.assertEqual(result.fetched, 2)
        self.assertEqual(result.duplicates, 2)
        self.assertEqual(result.rejected, 3)
        self.assertEqual(result.omitted, 1)
        self.assertIsNone(result.stop_reason)
        self.assertEqual(session.get.call_count, 2)

    def test_index_depth_limit(self) -> None:
        session = self.session(max_sitemap_depth=0)
        session.get.return_value = Response(ROOT + "/index.xml", 200, "text/xml", None,
            document("sitemapindex", "sitemap", ("/child.xml",)), ())
        result = discover_sitemaps(session)
        self.assertEqual(result.omitted, 1)
        session.get.assert_called_once()

    def test_request_budget_stops_without_losing_coverage(self) -> None:
        session = self.session()
        session.get.side_effect = RequestBudgetExceeded("test")
        result = discover_sitemaps(session)
        self.assertEqual(result.stop_reason, "request_budget")
        self.assertEqual(result.omitted, 1)
        self.assertEqual(result.fetched, 0)

    def test_bad_document_recorded(self) -> None:
        session = self.session()
        session.get.return_value = Response(ROOT + "/index.xml", 200, "text/xml", None,
                                            b"<bad>", ())
        result = discover_sitemaps(session)
        self.assertEqual(len(result.errors), 1)
        self.assertEqual(result.fetched, 1)

    def test_redirect_alias_not_fetched_again(self) -> None:
        session = self.session()
        target = ROOT + "/actual.xml"
        session.get.return_value = Response(
            target, 200, "text/xml", None,
            document("sitemapindex", "sitemap", ("/actual.xml", "/index.xml")),
            (Redirect(ROOT + "/index.xml", target, 301),),
        )
        result = discover_sitemaps(session)
        self.assertEqual(result.duplicates, 2)
        session.get.assert_called_once()

    def test_cancel_before_fetch_retains_omission_count(self) -> None:
        session = self.session()
        session.transport.check_deadline.side_effect = CrawlCancelled("test")
        result = discover_sitemaps(session)
        self.assertEqual(result.stop_reason, "cancelled")
        self.assertEqual(result.omitted, 1)
        session.get.assert_not_called()

    def test_cancel_during_sitemap_processing(self) -> None:
        session = self.session()
        session.get.return_value = Response(
            ROOT + "/index.xml", 200, "text/xml", None,
            document("urlset", "url", ("/a", "/b")), (),
        )
        # Before fetch, before XML tree, two entry checks, then discovery checks.
        session.transport.check_deadline.side_effect = [
            None, None, None, None, None, CrawlCancelled("test"),
        ]
        result = discover_sitemaps(session)
        self.assertEqual(result.stop_reason, "cancelled")
        self.assertEqual(result.pages, (ROOT + "/a",))
        self.assertEqual(result.omitted, 1)

    def test_partial_sitemap_redirect_provenance(self) -> None:
        session = self.session()

        def denied(url: str, **kwargs: object) -> Response:
            kwargs["on_redirect"](Redirect(url, ROOT + "/private", 302))
            raise RequestDenied("test")

        session.get.side_effect = denied
        result = discover_sitemaps(session)
        self.assertEqual(len(result.errors), 1)
        self.assertEqual(result.acquisitions[0].redirects[0].target, ROOT + "/private")
        self.assertIsNone(result.acquisitions[0].status)

    def test_refresh_cannot_reset_global_sitemap_limit(self) -> None:
        session = self.session(max_sitemaps=1)
        session.get.return_value = Response(ROOT + "/index.xml", 200, "text/xml", None,
            document("urlset", "url", ("/a",)), ())
        state = SitemapTraversal()
        first = discover_sitemaps(session, state)
        session.robots_revision = 2
        session.sitemap_hints += (ROOT + "/another.xml",)
        second = discover_sitemaps(session, state)
        self.assertEqual(second.pages, first.pages)
        self.assertEqual(second.fetched, 1)
        self.assertEqual(second.omitted, 1)
        session.get.assert_called_once()
