"""No real network access; exercise registered URL admission and content provenance."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from marketing_web_analytics.config import Config, CrawlLimits
from marketing_web_analytics.graph import Page, build_graph, write_snapshot
from marketing_web_analytics.intelligence.content import Document, extract_text, fetch_document
from marketing_web_analytics.intelligence.documents import DocumentStore
from marketing_web_analytics.transport import Response


class ContentTests(unittest.TestCase):
    def test_extract(self):
        self.assertEqual(extract_text("<head><title>Hidden</title></head><p>A &amp; B</p>"
                                     "<script>bad()</script><p>C</p>"), ("A & B C", False))
        self.assertTrue(extract_text("<p>" + "x" * 100001 + "</p>")[1])

    def test_registered_https_only_and_no_redirects(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            url = "https://example.com/"
            graph = root / "graph.json"
            write_snapshot(graph, build_graph(url, "test", [Page(url, 200)], []))
            config = Config(url, CrawlLimits(), root)
            with patch("marketing_web_analytics.intelligence.content.SiteSession") as factory:
                with self.assertRaises(ValueError):
                    fetch_document("demo", graph, url + "unregistered", config)
                factory.assert_not_called()
                factory.return_value.get.return_value = Response(
                    url, 200, "text/html", "utf-8", b"<p>Example product</p>", ())
                result = fetch_document("demo", graph, url, config)
                self.assertEqual(result.text, "Example product")
                self.assertEqual(result.crawl_id, "test")
                self.assertEqual(factory.call_args.args[0].limits.max_redirects, 0)
                self.assertEqual(factory.call_args.args[0].limits.max_pages, 1)
                factory.return_value.get.return_value = Response(
                    url + "other", 200, "text/html", "utf-8", b"other", ())
                with self.assertRaises(ValueError):
                    fetch_document("demo", graph, url, config)

    def test_store_scope_and_literal_search(self):
        with TemporaryDirectory() as directory:
            store = DocumentStore(Path(directory) / "documents.sqlite")
            doc = Document("demo", "crawl1", "https://example.com/", "now", "hash", "A 50% product", False)
            store.put(doc)
            self.assertEqual(store.get("demo", "crawl1", doc.url), doc)
            self.assertIsNone(store.get("demo", "crawl2", doc.url))
            self.assertEqual(store.search("demo", "crawl1", "%")[0]["url"], doc.url)
            self.assertEqual(store.search("other", "crawl1", "%"), [])
