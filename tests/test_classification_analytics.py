"""Independent synthetic tests for evidence cohorts and page-level screening."""

from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from marketing_web_analytics.analytics import store_day
from marketing_web_analytics.graph import Page, build_graph, write_snapshot
from marketing_web_analytics.gsc import SearchDay, SearchRow
from marketing_web_analytics.intelligence.content import Document
from marketing_web_analytics.intelligence.documents import DocumentStore
from marketing_web_analytics.intelligence.review import ReviewStore
from marketing_web_analytics.intelligence.taxonomy import Category, Taxonomy
from marketing_web_analytics.server.analytical_plan import compile_plan, parse_plan
from marketing_web_analytics.server.analytical_presentation import render_result
from marketing_web_analytics.server.classification_analytics import (
    ClassificationContext, execute_classified, page_review_scope,
)
from marketing_web_analytics.server.page_anomalies import detect_page_anomalies
from marketing_web_analytics.server.settings import Dataset
from marketing_web_analytics.server.temporal_analytics import DateInterval

ROOT = "https://example.com/"
PROP = "sc-domain:example.com"
FIRST = date(2026, 1, 1)
SECOND = date(2026, 1, 2)
TAXONOMY = Taxonomy("1", "fixture-revision", (
    Category("robotics", "topic", "Robotics", ("robotics", "robótica", "automatización industrial")),
    Category("hydrogen", "topic", "Hydrogen", ("hydrogen", "hidrógeno")),
    Category("commercial", "intent", "Commercial", ("quote", "presupuesto")),
    Category("product", "page_type", "Product", ("product", "producto")),
))


class CachedLabels:
    def get(self, scope: str, terms: list[str]) -> dict[str, list[str]]:
        if scope != "trusted-fixture-scope":
            raise ValueError("Unexpected scope")
        return {"need integration": ["commercial"]} if "need integration" in terms else {}


class ClassificationTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.dataset = Dataset("demo", "Demo", root / "graph.json", root / "analytics.sqlite", PROP)
        pages = [Page(ROOT, 200, "Home"),
                 Page(ROOT + "alpha", 200, "Automatizacion industrial", h1=("Producto",)),
                 Page(ROOT + "beta", 200, "Hidrógeno"),
                 Page(ROOT + "both", 200, "Robotics and hydrogen"),
                 Page(ROOT + "stale", 200, "Other"),
                 Page(ROOT + "review", 200, "Other"),
                 Page(ROOT + "override", 200, "Robotics"),
                 Page(ROOT + "body", 200, "Other"),
                 Page(ROOT + "robotics-error", 404),
                 *[Page(ROOT + f"item-{i:02}", 200, "Robótica") for i in range(60)]]
        graph = build_graph(ROOT, "crawl-a", pages, [(ROOT, page.url) for page in pages[1:]])
        write_snapshot(self.dataset.graph, graph)
        rows = [SearchRow(ROOT + f"item-{i:02}", f"quote {i:02}", 1, 10, 2) for i in range(60)]
        rows += [
            SearchRow(ROOT + "alpha", "presupuesto", 5, 20, 2),
            SearchRow(ROOT + "alpha", "need integration", 7, 20, 2),
            SearchRow(ROOT + "alpha", "quote learning", 9, 20, 2),
            SearchRow(ROOT + "alpha", "informational", 10, 20, 2),
            SearchRow(ROOT + "beta", "quote", 100, 100, 2),
            SearchRow(ROOT + "both", "q", 4, 10, 2),
            SearchRow(ROOT + "stale", "q", 1, 10, 2),
            SearchRow(ROOT + "review", "q", 1, 10, 2),
            SearchRow(ROOT + "override", "q", 1, 10, 2),
            SearchRow(ROOT + "body", "q", 1, 10, 2),
            SearchRow(ROOT + "robotics-error", "q", 1, 10, 2),
        ]
        store_day(self.dataset.database, SearchDay(PROP, FIRST, tuple(rows), 1, "visible_exhausted"))
        self.docs = DocumentStore(root / "documents.sqlite")
        for url, crawl in ((ROOT + "body", "crawl-a"), (ROOT + "stale", "crawl-old")):
            self.docs.put(Document("demo", crawl, url, "2026-01-01T00:00:00+00:00",
                                   "fixture", "Robotics secret-body-marker", False))
        self.pages = ReviewStore(root / "page-reviews.sqlite")
        scope = page_review_scope("demo", "crawl-a")
        self.pages.set(scope, TAXONOMY, ROOT + "review", ["robotics"])
        self.pages.set(scope, TAXONOMY, ROOT + "override", [])
        self.queries = ReviewStore(root / "query-reviews.sqlite")
        self.queries.set("demo", TAXONOMY, "quote learning", [])
        self.context = ClassificationContext(TAXONOMY, self.docs, self.pages, self.queries,
                                             CachedLabels(), "trusted-fixture-scope")

    def run_plan(self, payload: dict) -> dict:
        return execute_classified(compile_plan(parse_plan(payload)), self.dataset, FIRST, FIRST,
                                  self.context, identity_mode="raw")

    def test_category_population_and_evidence(self) -> None:
        base = {"operation": "count", "entity": "page"}
        count = self.run_plan({**base, "any_of": [{"categories_all": ["robotics"]}]})
        self.assertEqual(count["value"], 64)
        self.assertEqual(count["classification"]["page_evidence"]["unclassified"], 3)
        union = self.run_plan({**base, "any_of": [
            {"categories_all": ["robotics"]}, {"categories_all": ["hydrogen"]},
        ]})
        self.assertEqual(union["value"], 65)
        intersection = self.run_plan({**base, "any_of": [
            {"categories_all": ["robotics", "hydrogen"]},
        ]})
        self.assertEqual(intersection["value"], 1)
        rank = self.run_plan({
            "operation": "rank", "entity": "page", "metric": "clicks", "limit": 50,
            "any_of": [{"categories_all": ["robotics"]}],
        })
        self.assertEqual(rank["total_count"], 64)
        self.assertTrue(rank["has_next"])
        evidence = {row["key"]: row["labels"] for row in rank["classification"]["displayed_evidence"]}
        self.assertIn({"category": "robotics", "sources": ["title"]}, evidence[ROOT + "alpha"])
        self.assertIn({"category": "product", "sources": ["h1"]}, evidence[ROOT + "alpha"])
        self.assertIn({"category": "robotics", "sources": ["document"]}, evidence[ROOT + "body"])
        self.assertNotIn("secret-body-marker", str(rank))
        self.assertNotIn(ROOT + "stale", evidence)
        self.assertNotIn(ROOT + "override", evidence)
        self.assertTrue(any("evidencia positiva" in line for line in render_result(rank)["text"]))

    def test_commercial_query_ranking_before_pagination(self) -> None:
        payload = {"operation": "rank", "entity": "query", "metric": "clicks", "limit": 1,
                   "any_of": [{"categories_all": ["robotics"]}], "query_categories_all": ["commercial"]}
        result = self.run_plan(payload)
        self.assertEqual(result["population_count"], 64)
        self.assertEqual(result["total_count"], 62)
        self.assertEqual(result["items"][0]["key"], "need integration")
        self.assertEqual(result["items"][0]["clicks"], 7)
        self.assertEqual(result["classification"]["displayed_evidence"][0]["labels"],
                         [{"category": "commercial", "sources": ["cached_model_label"]}])
        count = self.run_plan({**payload, "operation": "count", "metric": None, "limit": None})
        self.assertEqual(count["value"], 62)
        self.assertNotIn("items", count)

    def test_missing_context_and_unknown_categories_fail_closed(self) -> None:
        payload = {"operation": "count", "entity": "page", "any_of": [{"categories_all": ["unknown"]}]}
        compiled = compile_plan(parse_plan(payload))
        with self.assertRaises(ValueError):
            compiled.execute(self.dataset, FIRST, FIRST)
        with patch("marketing_web_analytics.server.classification_analytics.graph_data") as graph:
            with self.assertRaises(ValueError):
                self.run_plan(payload)
            graph.assert_not_called()
        with self.assertRaises(ValueError):
            parse_plan({**payload, "query_categories_all": ["commercial"]})
        with patch("marketing_web_analytics.server.classification_analytics.MAX_EVIDENCE_LINKS", 1):
            with self.assertRaises(ValueError):
                self.run_plan({**payload, "any_of": [{"categories_all": ["robotics"]}]})


class AnomalyTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.dataset = Dataset("demo", "Demo", root / "graph.json", root / "analytics.sqlite", PROP)
        pages = [Page(ROOT, 200, "Home"), Page(ROOT + "rise", 200, "Robotics"),
                 Page(ROOT + "fall", 200, "Hydrogen"), Page(ROOT + "stable", 200, "Other"),
                 Page(ROOT + "tiny", 200, "Other"), Page(ROOT + "new", 200, "Other")]
        write_snapshot(self.dataset.graph, build_graph(ROOT, "crawl-a", pages, []))
        old = [("rise", 10, 1000), ("fall", 100, 1000), ("stable", 20, 1000), ("tiny", 0, 10)]
        new = [("rise", 100, 1000), ("fall", 10, 1000), ("stable", 20, 1000),
               ("tiny", 10, 10), ("new", 100, 1000)]
        for day, rows in ((FIRST, old), (SECOND, new)):
            store_day(self.dataset.database, SearchDay(PROP, day, tuple(
                SearchRow(ROOT + key, "q", clicks, impressions, 2) for key, clicks, impressions in rows
            ), 1, "visible_exhausted"))
        self.plan = compile_plan(parse_plan({"operation": "count", "entity": "page", "any_of": [{}]}))

    def detect(self, **kwargs: object) -> dict:
        return detect_page_anomalies(self.plan, self.dataset, DateInterval(FIRST, FIRST),
                                     DateInterval(SECOND, SECOND), identity_mode="raw", **kwargs)

    def test_paired_score_and_pagination(self) -> None:
        result = self.detect(limit=1)
        self.assertEqual(result["population_count"], 5)
        self.assertEqual(result["paired_count"], 4)
        self.assertEqual(result["current_only_count"], 1)
        self.assertEqual(result["eligible_count"], 3)
        self.assertEqual(result["total_count"], 2)
        self.assertTrue(result["has_next"])
        self.assertEqual(result["items"][0]["key"], ROOT + "fall")
        self.assertAlmostEqual(result["items"][0]["ctr_change"], -.09)
        self.assertAlmostEqual(result["items"][0]["score"], -.09 / (.055 * .945 * .002)**.5)
        tail = self.detect(limit=1, offset=1)
        self.assertEqual(tail["items"][0]["key"], ROOT + "rise")
        self.assertFalse(tail["has_next"])
        view = render_result(result)
        self.assertEqual(view["chart"]["points"], [
            {"key": ROOT + "fall", "previous_ctr": .1, "current_ctr": .01},
        ])
        self.assertTrue(any("no pruebas" in line for line in view["text"]))
        corrupt = {**result, "items": [{**result["items"][0], "score": 999}]}
        with self.assertRaises(ValueError):
            render_result(corrupt)

    def test_unavailable_is_not_zero_and_classified_anomaly(self) -> None:
        none_eligible = self.detect(min_impressions=2000)
        self.assertIsNone(none_eligible["total_count"])
        self.assertEqual(none_eligible["eligible_count"], 0)
        self.assertIn("Detección no disponible.", render_result(none_eligible)["text"])
        none_flagged = self.detect(z_threshold=100)
        self.assertEqual(none_flagged["total_count"], 0)
        classified = compile_plan(parse_plan({
            "operation": "count", "entity": "page", "any_of": [{"categories_all": ["robotics"]}],
        }))
        result = detect_page_anomalies(
            classified, self.dataset, DateInterval(FIRST, FIRST), DateInterval(SECOND, SECOND),
            context=ClassificationContext(TAXONOMY), identity_mode="raw",
        )
        self.assertEqual(result["total_count"], 1)
        self.assertEqual(result["items"][0]["key"], ROOT + "rise")
        self.assertEqual(result["classification"]["page_categories"], ["robotics"])
        self.assertIsNone(detect_page_anomalies(
            self.plan, self.dataset, DateInterval(date(2025, 12, 31), date(2025, 12, 31)),
            DateInterval(FIRST, FIRST), identity_mode="raw",
        )["total_count"])
        with self.assertRaises(ValueError):
            detect_page_anomalies(self.plan, self.dataset, DateInterval(FIRST, FIRST),
                                  DateInterval(FIRST, SECOND))
        with self.assertRaises(ValueError):
            self.detect(z_threshold=float("nan"))


if __name__ == "__main__":
    unittest.main()
