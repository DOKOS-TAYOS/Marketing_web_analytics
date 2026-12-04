"""Daily revalidation retains exact metadata and discovers changes from fresh roots."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from dataclasses import replace

from marketing_web_analytics.config import Config, CrawlLimits
from marketing_web_analytics.crawl import crawl_pages
from marketing_web_analytics.discovery import SitemapDiscovery
from marketing_web_analytics.network import NetworkPolicy
from marketing_web_analytics.page_cache import PageCache
from marketing_web_analytics.scope import Scope
from marketing_web_analytics.transport import Response, ResponseBudgetExceeded, TransportError
from marketing_web_analytics.recovery import RecoveryError, load_recovery
from marketing_web_analytics.graph import write_snapshot
from marketing_web_analytics.snapshot import load_snapshot
from marketing_web_analytics.cli import _operational_config

ROOT = "https://example.com/"


def response(path: str, html: str, tag: str) -> Response:
    return Response(ROOT + path, 200, "text/html", "utf-8", html.encode(), (), tag)


def session(config: Config) -> Mock:
    value = Mock()
    value.transport.policy = NetworkPolicy(ROOT)
    value.transport.limits = config.limits
    value.transport.attempts = 0
    value.transport.body_bytes = 0
    value.may_fetch.return_value = True
    value.in_scope.return_value = True
    value.stopped = False
    value.robots_revision = 1
    value.scope = config.scope
    return value


class IncrementalCrawlTests(unittest.TestCase):
    def test_revalidate_change_new_and_removed_page(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config = Config(ROOT, CrawlLimits(), Path(directory))
            first = session(config)
            first.get.side_effect = [
                response("", '<a href="/stable">A</a><a href="/changing">B</a><a href="/gone">G</a>', '"root1"'),
                response("stable", '<title>Stable</title><a href="/">home</a><a href="/">home</a>', '"stable"'),
                response("changing", '<title>Old</title>', '"changing1"'),
                response("gone", '<title>Gone</title>', '"gone"'),
            ]
            sitemap = SitemapDiscovery((), 0, 0, 0, 0, (), None)
            with patch("marketing_web_analytics.crawl.discover_sitemaps", return_value=sitemap):
                cache = PageCache(config)
                original = crawl_pages(first, page_cache=cache)
                original.export(config.output_directory / "graph.json", "first")
                cache.save("first")
                second = session(config)
                second.get.side_effect = [
                    response("", '<a href="/stable">A</a><a href="/changing">B</a><a href="/new">N</a>', '"root2"'),
                    Response(ROOT + "stable", 304, None, None, None, (), '"stable"'),
                    response("changing", '<title>Updated</title>', '"changing2"'),
                    response("new", '<title>New</title>', '"new"'),
                ]
                reused = PageCache(config)
                result = crawl_pages(second, page_cache=reused)
            self.assertEqual(reused.baseline, "first")
            self.assertEqual(result.revalidated_pages, 1)
            self.assertEqual(result.acquisitions[1].status, 304)
            self.assertEqual(second.get.call_args_list[1].kwargs["etag"], '"stable"')
            self.assertEqual(second.get.call_args_list[2].kwargs["etag"], '"changing1"')
            self.assertIsNone(second.get.call_args_list[3].kwargs["etag"])
            graph = result.graph("second")
            nodes = {node["url"]: node for node in graph["nodes"]}
            self.assertEqual(nodes[ROOT + "stable"]["status"], 200)
            self.assertEqual(nodes[ROOT + "stable"]["title"], "Stable")
            self.assertEqual(nodes[ROOT + "changing"]["title"], "Updated")
            self.assertNotIn(ROOT + "gone", nodes)
            self.assertIn(ROOT + "new", nodes)
            self.assertEqual(sorted(edge["count"] for edge in graph["edges"]), [1, 1, 1, 2])
            self.assertEqual(graph["crawl"]["baseline_crawl_id"], "first")
            self.assertIsNone(PageCache(config, reuse=False).get(ROOT))
            self.assertIsNone(PageCache(Config(ROOT, config.limits, config.output_directory,
                                                Scope(exclude_paths=("/new",)))).get(ROOT))
            (config.output_directory / "page-cache.json").write_text("corrupt")
            self.assertIsNone(PageCache(config).get(ROOT))


    def test_removed_page_is_observed_not_reused(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config = Config(ROOT, CrawlLimits(), Path(directory))
            sitemap = SitemapDiscovery((ROOT + "gone",), 0, 0, 0, 0, (), None)
            first = session(config)
            first.get.side_effect = [
                response("", '<a href="/gone">G</a>', '"root"'),
                response("gone", '<title>Gone</title>', '"gone"'),
            ]
            with patch("marketing_web_analytics.crawl.discover_sitemaps", return_value=sitemap):
                cache = PageCache(config)
                original = crawl_pages(first, page_cache=cache)
                original.export(config.output_directory / "graph.json", "first")
                cache.save("first")
                second = session(config)
                second.get.side_effect = [
                    Response(ROOT, 304, None, None, None, (), '"root"'),
                    Response(ROOT + "gone", 410, None, None, None, ()),
                ]
                updated = crawl_pages(second, page_cache=PageCache(config))
            self.assertEqual(updated.revalidated_pages, 1)
            gone = next(page for page in updated.pages if page.url == ROOT + "gone")
            self.assertEqual(gone.status, 410)
            self.assertIsNone(gone.title)
            self.assertEqual(updated.links, ((ROOT, ROOT + "gone"),))


    def test_recover_previous_partial_without_refetching_successes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config = Config(ROOT, CrawlLimits(max_total_response_bytes=1024**3), Path(directory))
            self.assertEqual(_operational_config(config).limits.max_total_response_bytes, 1024**3)
            first = session(config)
            first.get.side_effect = [
                response("", '<a href="/stable">A</a><a href="/failed">B</a>', '"root"'),
                response("stable", '<title>Stable</title><a href="/">home</a><a href="/">home</a>', '"stable"'),
                TransportError("old generic failure"),
            ]
            sitemap = SitemapDiscovery((), 0, 0, 0, 0, (), None)
            with patch("marketing_web_analytics.crawl.discover_sitemaps", return_value=sitemap):
                original = crawl_pages(first)
                self.assertFalse(original.complete)
                original.export(config.output_directory / "graph.json", "first")
                recovery = load_recovery(config)
                second = session(config)
                second.authorize.return_value = True
                second.get.side_effect = [
                    response("failed", '<title>Recovered</title><a href="/new">N</a>', '"fixed"'),
                    response("new", '<title>New</title>', '"new"'),
                ]
                result = crawl_pages(second, recovery=recovery)
            self.assertTrue(result.complete)
            self.assertEqual(result.retained_pages, 2)
            self.assertEqual([call.args[0] for call in second.get.call_args_list],
                             [ROOT + "failed", ROOT + "new"])
            self.assertEqual({item.requested: item.retained_from for item in result.acquisitions},
                             {ROOT: "first", ROOT+"stable": "first",
                              ROOT+"failed": None, ROOT+"new": None})
            graph = result.graph("second")
            self.assertEqual(graph["crawl"]["recovered_from"], "first")
            self.assertEqual(sorted(edge["count"] for edge in graph["edges"]), [1, 1, 1, 2])
            self.assertEqual(next(n["title"] for n in graph["nodes"] if n["url"] == ROOT+"failed"), "Recovered")
            # A normal daily crawl must still fetch everything.
            third = session(config)
            third.get.side_effect = [response("", "", '"fresh"')]
            with patch("marketing_web_analytics.crawl.discover_sitemaps", return_value=sitemap):
                fresh = crawl_pages(third)
            self.assertEqual(fresh.retained_pages, 0)
            third.get.assert_called_once()

    def test_budget_stop_preserves_frontier_for_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config = Config(ROOT, CrawlLimits(), Path(directory))
            first = session(config)
            first.get.side_effect = [
                response("", '<a href="/a">A</a><a href="/b">B</a>', '"root"'),
                ResponseBudgetExceeded("remaining allowance"),
            ]
            sitemap = SitemapDiscovery((), 0, 0, 0, 0, (), None)
            with patch("marketing_web_analytics.crawl.discover_sitemaps", return_value=sitemap):
                partial = crawl_pages(first)
                self.assertEqual(partial.stop_reason, "response_byte_budget")
                self.assertFalse(partial.complete)
                self.assertEqual(first.get.call_count, 2)
                partial.export(config.output_directory / "graph.json", "first")
                second = session(config)
                second.authorize.return_value = True
                second.get.side_effect = [response("a", "", '"a"'), response("b", "", '"b"')]
                result = crawl_pages(second, recovery=load_recovery(config))
            self.assertTrue(result.complete)
            self.assertEqual(result.retained_pages, 1)
            self.assertEqual([c.args[0] for c in second.get.call_args_list], [ROOT+"a", ROOT+"b"])


    def test_recovery_preserves_complete_sources_when_links_were_omitted(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config = Config(ROOT, CrawlLimits(max_links=3), Path(directory))
            first = session(config)
            first.get.side_effect = [
                response("", '<a href="/a">A</a><a href="/b">B</a>', '"root"'),
                response("a", '<a href="/">Home</a><a href="/new">New</a>', '"a"'),
                response("b", '<title>B</title>', '"b"'),
            ]
            sitemap = SitemapDiscovery((), 0, 0, 0, 0, (), None)
            path = config.output_directory / "graph.json"
            expanded = replace(config, limits=replace(config.limits, max_links=10))
            with patch("marketing_web_analytics.crawl.discover_sitemaps", return_value=sitemap):
                partial = crawl_pages(first)
                self.assertEqual(partial.omitted_links, 1)
                self.assertEqual(partial.incomplete_link_sources, (ROOT + "a",))
                partial.export(path, "first")
                before = path.read_bytes()
                recovery = load_recovery(expanded)
                self.assertEqual(set(recovery.pages), {ROOT, ROOT + "b"})
                second = session(expanded)
                second.authorize.return_value = True
                second.get.side_effect = [
                    response("a", '<a href="/">Home</a><a href="/new">New</a>', '"a"'),
                    response("new", "", '"new"'),
                ]
                result = crawl_pages(second, recovery=recovery)
                self.assertTrue(result.complete)
                self.assertEqual(result.retained_pages, 2)
                self.assertEqual([call.args[0] for call in second.get.call_args_list],
                                 [ROOT + "a", ROOT + "new"])
                self.assertEqual(path.read_bytes(), before)
                # Existing snapshots lack per-source markers. Only the
                # proven prefix before the old link cap is retained.
                legacy = load_snapshot(path)
                del legacy["crawl"]["incomplete_link_sources"]
                write_snapshot(path, legacy)
                self.assertEqual(set(load_recovery(expanded).pages), {ROOT})

    def test_legacy_recovery_uses_matching_complete_cache_for_uncertain_sources(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config = Config(ROOT, CrawlLimits(max_links=1), Path(directory))
            first = session(config)
            first.get.side_effect = [
                response("", '<a href="/a">A</a><a href="/b">B</a>', '"root"'),
                response("a", "", '"a"'),
            ]
            sitemap = SitemapDiscovery((), 0, 0, 0, 0, (), None)
            path = config.output_directory / "graph.json"
            with patch("marketing_web_analytics.crawl.discover_sitemaps", return_value=sitemap):
                cache = PageCache(config)
                partial = crawl_pages(first, page_cache=cache)
                graph = partial.graph("first")
                del graph["crawl"]["incomplete_link_sources"]
                write_snapshot(path, graph)
                cache.save("first")
                before = path.read_bytes()
                with self.assertRaises(RecoveryError):
                    load_recovery(config)
                expanded = replace(config, limits=replace(config.limits, max_links=10))
                recovery = load_recovery(expanded, page_cache=PageCache(expanded))
                self.assertEqual(set(recovery.pages), {ROOT, ROOT + "a"})
                self.assertEqual(recovery.get(ROOT).targets, (ROOT + "a", ROOT + "b"))
                self.assertEqual(path.read_bytes(), before)

    def test_recovery_checks_current_robots_and_scope(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            config = Config(ROOT, CrawlLimits(), Path(directory))
            first = session(config)
            first.get.side_effect = [
                response("", '<a href="/failed">B</a>', '"root"'), TransportError("failure"),
            ]
            sitemap = SitemapDiscovery((), 0, 0, 0, 0, (), None)
            with patch("marketing_web_analytics.crawl.discover_sitemaps", return_value=sitemap):
                crawl_pages(first).export(config.output_directory / "graph.json", "first")
                second = session(config)
                second.authorize.return_value = False
                result = crawl_pages(second, recovery=load_recovery(config))
            self.assertEqual(result.retained_pages, 0)
            self.assertEqual(result.acquisitions[0].error, "robots_denied")
            self.assertFalse(result.complete)
            self.assertIn("seed_denied", result.incomplete_reasons)
            second.get.assert_not_called()
            with self.assertRaises(ValueError):
                load_recovery(Config(ROOT, config.limits, config.output_directory,
                                     Scope(exclude_paths=("/failed",))))
