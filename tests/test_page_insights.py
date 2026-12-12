"""Synthetic regression tests for deterministic page insights."""
import hashlib
import importlib.util
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from marketing_web_analytics.analytics import store_day
from marketing_web_analytics.demo import create_demo
from marketing_web_analytics.gsc import SearchDay, SearchRow

OPTIONAL = all(importlib.util.find_spec(m) is not None
               for m in ("fastapi", "httpx", "pydantic"))


@unittest.skipUnless(OPTIONAL, "Install server and ai extras")
class PageInsightsTests(unittest.TestCase):
    def setUp(self) -> None:
        from marketing_web_analytics.server.settings import Dataset
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name) / "demo"
        create_demo(root)
        self.dataset = Dataset("demo", "Demo", root / "graph.json",
                               root / "analytics.sqlite", "sc-domain:example.com")
        self.day = date(2026, 11, 3)

    def store(self, rows: tuple[SearchRow, ...], *, day: date | None = None,
              property_id: str = "sc-domain:example.com") -> None:
        store_day(self.dataset.database, SearchDay(property_id, day or self.day,
                                                    rows, 1, "visible_exhausted"))

    def test_topic_combines_independent_evidence_and_all_page_queries(self) -> None:
        from marketing_web_analytics.ai.page_insights import topic_pages
        from marketing_web_analytics.intelligence.content import Document
        from marketing_web_analytics.intelligence.documents import DocumentStore
        from marketing_web_analytics.server.data import graph_data

        root = "https://example.com/"
        self.store((
            SearchRow(root + "guide", "gmao mantenimiento", 3, 10, 2.0),
            SearchRow(root + "guide", "other query", 7, 20, 3.0),
            SearchRow(root + "products", "unrelated query", 4, 20, 4.0),
            SearchRow(root + "not-in-graph", "GMAO", 2, 10, 5.0),
        ))
        self.store((SearchRow("https://other.example/", "GMAO", 99, 100, 1.0),),
                   property_id="sc-domain:other.example")
        docs = DocumentStore(Path(self.temp.name) / "documents.sqlite")
        crawl = graph_data(self.dataset)["crawl_id"]
        for site, snapshot, url in (
            ("demo", crawl, root + "products"),
            ("demo", crawl, root + "unlinked"),
            ("demo", "stale", root + "gone"),
            ("other", crawl, root + "pending"),
        ):
            docs.put(Document(site, snapshot, url, "2026-11-03T00:00:00Z",
                              "a" * 64, "GMAO PRIVATE CONTENT SENTINEL", False))
        before = hashlib.sha256(self.dataset.database.read_bytes()).digest()
        result = topic_pages(self.dataset, self.day, self.day, "GMAO", "clicks", 10, docs)
        self.assertEqual([row[:3] for row in result["rows"]], [
            [root + "guide", 10, 30], [root + "products", 4, 20],
            [root + "not-in-graph", 2, 10], [root + "unlinked", None, None],
        ])
        self.assertEqual([row[-1] for row in result["rows"]],
                         ["query", "content", "query", "content"])
        self.assertNotIn("PRIVATE CONTENT SENTINEL", str(result))
        self.assertNotIn("other.example", str(result))
        self.assertEqual(result["content_status"], "searched_stored_documents")
        self.assertFalse(result["has_next"])
        limited = topic_pages(self.dataset, self.day, self.day, "GMAO", "clicks", 1, docs)
        self.assertTrue(limited["has_next"])
        self.assertEqual(limited["ranked_by"], "clicks")
        self.assertEqual(limited["rows"][0][:3], [root + "guide", 10, 30])
        self.assertIn("mayor valor observado", limited["summary_es"])
        self.assertIn("highest observed value", limited["summary_en"])
        self.assertEqual(hashlib.sha256(self.dataset.database.read_bytes()).digest(), before)

    def test_topic_literal_url_title_and_missing_observations(self) -> None:
        from marketing_web_analytics.ai.page_insights import topic_pages
        result = topic_pages(self.dataset, self.day, self.day, "PRODUCTS", "clicks", 10)
        self.assertEqual(result["rows"], [
            ["https://example.com/products", None, None, None, None, "title, url"]])
        self.assertEqual(result["coverage"], [])
        self.assertEqual(result["content_status"], "not_configured")
        self.assertFalse(topic_pages(self.dataset, self.day, self.day,
                                     "%' OR 1=1 --", "clicks", 10)["rows"])

    def test_quartiles_use_entire_population_not_display_limit(self) -> None:
        from marketing_web_analytics.ai.page_insights import traffic_quartiles
        root = "https://example.com/page-"
        self.store(tuple(SearchRow(root + f"{i:03}", "synthetic", i, i * 2, 2.0)
                         for i in range(1, 121)))
        self.store((SearchRow("https://other.example/", "synthetic", 999, 1000, 1.0),),
                   property_id="sc-domain:other.example")
        before = hashlib.sha256(self.dataset.database.read_bytes()).digest()
        result = traffic_quartiles(self.dataset, self.day, self.day, "clicks", 3)
        self.assertEqual(result["population_pages"], 120)
        self.assertEqual(result["top_quarter_pages"], 30)
        self.assertEqual(result["quartiles"], {"q1": 30.75, "q2": 60.5, "q3": 90.25})
        self.assertEqual([row[1] for row in result["rows"]], [120, 119, 118])
        self.assertTrue(result["has_next"])
        self.assertFalse(result["ties_split"])
        impressions = traffic_quartiles(self.dataset, self.day, self.day, "impressions", 50)
        self.assertEqual(impressions["quartiles"], {"q1": 61.5, "q2": 121.0, "q3": 180.5})
        self.assertEqual(len(impressions["rows"]), 30)
        self.assertFalse(impressions["has_next"])
        self.assertEqual(hashlib.sha256(self.dataset.database.read_bytes()).digest(), before)

    def test_positive_click_quartiles_filter_after_aggregating_full_pages(self) -> None:
        from marketing_web_analytics.ai.page_insights import traffic_quartiles
        root = "https://example.com/"
        self.store((
            SearchRow(root + "a", "first", 1, 10, 2.0),
            SearchRow(root + "a", "second", 0, 100, 2.0),
            SearchRow(root + "b", "first", 4, 20, 2.0),
            SearchRow(root + "c", "first", 8, 40, 2.0),
            SearchRow(root + "d", "first", 0, 1000, 2.0),
            SearchRow(root + "e", "first", 0, 2000, 2.0),
        ))
        self.store((SearchRow("https://other.example/", "first", 999, 1000, 1.0),),
                   property_id="sc-domain:other.example")
        before = hashlib.sha256(self.dataset.database.read_bytes()).digest()
        result = traffic_quartiles(self.dataset, self.day, self.day, "clicks", 1,
                                   positive_clicks=True)
        self.assertEqual(result["population_filter"], "positive_clicks")
        self.assertEqual(result["population_pages"], 3)
        self.assertEqual(result["quartiles"], {"q1": 2.5, "q2": 4, "q3": 6.0})
        self.assertEqual(result["rows"], [[root + "c", 8, 40]])
        impressions = traffic_quartiles(self.dataset, self.day, self.day, "impressions", 50,
                                        positive_clicks=True)
        self.assertEqual(impressions["quartiles"], {"q1": 30.0, "q2": 40, "q3": 75.0})
        self.assertEqual(impressions["rows"], [[root + "a", 1, 110]])
        ordinary = traffic_quartiles(self.dataset, self.day, self.day, "clicks", 50)
        self.assertEqual(ordinary["population_pages"], 5)
        self.assertNotIn("population_filter", ordinary)
        self.assertEqual(hashlib.sha256(self.dataset.database.read_bytes()).digest(), before)
        self.store((SearchRow(root + "a", "first", 0, 10, 2.0),))
        empty = traffic_quartiles(self.dataset, self.day, self.day, "clicks", 50,
                                  positive_clicks=True)
        self.assertEqual(empty["quartiles"], {})
        self.assertEqual(empty["population_pages"], 0)
        self.assertIn("positivos", empty["summary_es"])

    def test_quartiles_empty_singleton_and_ties(self) -> None:
        from marketing_web_analytics.ai.page_insights import traffic_quartiles
        empty = traffic_quartiles(self.dataset, self.day, self.day, "clicks", 10)
        self.assertEqual(empty["population_pages"], 0)
        self.assertEqual(empty["quartiles"], {})
        self.store((SearchRow("https://example.com/a", "term", 5, 10, 2.0),))
        one = traffic_quartiles(self.dataset, self.day, self.day, "clicks", 10)
        self.assertEqual(one["quartiles"], {"q1": 5, "q2": 5, "q3": 5})
        self.assertFalse(one["ties_split"])
        self.store(tuple(SearchRow("https://example.com/" + suffix, "term", 5, 10, 2.0)
                         for suffix in ("e", "b", "c", "a", "d")))
        tied = traffic_quartiles(self.dataset, self.day, self.day, "clicks", 10)
        self.assertEqual([row[0] for row in tied["rows"]],
                         ["https://example.com/a", "https://example.com/b"])
        self.assertTrue(tied["ties_split"])


if __name__ == "__main__":
    unittest.main()
