import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import Mock, patch

from marketing_web_analytics.analytics import associate_pages, store_day, summarize_pages
from marketing_web_analytics.graph import Page, build_graph
from marketing_web_analytics.viewer import render_viewer
from marketing_web_analytics.gsc import collect_day, SearchDay, SearchRow


PROPERTY = "sc-domain:example.com"
DAY = date(2026, 11, 1)
PAGE = "https://example.com/"


def response(*rows: dict) -> dict:
    return {"responseAggregationType": "byPage", "rows": list(rows)}


def row(query: str, clicks: int, impressions: int, position: float) -> dict:
    return {"keys": [PAGE, query], "clicks": clicks, "impressions": impressions,
            "position": position}


class AnalyticsTests(unittest.TestCase):
    def test_pagination_and_exact_boundary(self) -> None:
        query = Mock(side_effect=[response(row("a", 1, 2, 4)),
                                  response(row("b", 0, 8, 8)), response()])
        result = collect_day(query, PROPERTY, DAY, row_limit=1, max_rows=4)
        self.assertEqual(result.coverage, "visible_exhausted")
        self.assertEqual(result.requests, 3)
        requests = [call.args[1] for call in query.call_args_list]
        self.assertEqual([item["startRow"] for item in requests], [0, 1, 2])
        self.assertEqual(requests[0]["dimensions"], ["page", "query"])
        self.assertEqual(requests[0]["dataState"], "final")
        self.assertEqual(requests[0]["aggregationType"], "auto")

    def test_capped_and_duplicate_pages(self) -> None:
        query = Mock(return_value=response(row("a", 1, 2, 4)))
        self.assertEqual(collect_day(query, PROPERTY, DAY, row_limit=1,
                                     max_rows=1).coverage, "row_cap")
        with self.assertRaises(ValueError):
            collect_day(query, PROPERTY, DAY, row_limit=1, max_rows=4)

    def test_invalid_aggregation_or_metrics(self) -> None:
        for value in ({"responseAggregationType": "byProperty"},
                      response(row("a", 5, 1, 2)), response(row("a", 0, 2, float("nan")))):
            with self.assertRaises(ValueError):
                collect_day(Mock(return_value=value), PROPERTY, DAY)

    def test_storage_idempotence_and_weighted_metrics(self) -> None:
        result = SearchDay(PROPERTY, DAY, (SearchRow(PAGE, "a", 1, 2, 4),
            SearchRow(PAGE, "b", 0, 8, 8)), 1, "visible_exhausted")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "data.sqlite"
            store_day(path, result)
            store_day(path, result)
            summary = summarize_pages(path, PROPERTY, DAY, date(2026, 11, 2))
            self.assertEqual(summary["requested_days"], 2)
            self.assertEqual(len(summary["coverage"]), 1)
            self.assertEqual(summary["pages"][0]["clicks"], 1)
            self.assertAlmostEqual(summary["pages"][0]["ctr"], 0.1)
            self.assertAlmostEqual(summary["pages"][0]["position"], 7.2)
            with self.assertRaises(ValueError):
                store_day(path, SearchDay(PROPERTY, DAY, (), 1, "row_cap"))
            self.assertEqual(summarize_pages(path, PROPERTY, DAY, DAY)["pages"],
                             summary["pages"])

    def test_missing_day_and_zero_impressions_are_distinct(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "data.sqlite"
            store_day(path, SearchDay(PROPERTY, DAY, (SearchRow(PAGE, "zero", 0, 0, 0),),
                                     1, "visible_exhausted"))
            summary = summarize_pages(path, PROPERTY, DAY, date(2026, 11, 2))
            self.assertEqual(summary["pages"][0]["impressions"], 0)
            self.assertIsNone(summary["pages"][0]["ctr"])
            self.assertIsNone(summary["pages"][0]["position"])
            self.assertEqual(len(summary["coverage"]), 1)
            self.assertEqual(summarize_pages(path, "sc-domain:other.example", DAY, DAY)["pages"], [])

    def test_exact_join_and_unmatched_rows(self) -> None:
        graph = build_graph(PAGE, "fixture", [Page(PAGE, 200)], [(PAGE, PAGE+"missing")])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "data.sqlite"
            store_day(path, SearchDay(PROPERTY, DAY, (SearchRow(PAGE, "a", 1, 2, 4),
                SearchRow(PAGE+"?x=1", "b", 0, 3, 5)), 1, "visible_exhausted"))
            summary = summarize_pages(path, PROPERTY, DAY, DAY)
            result = associate_pages(graph, summary)
            self.assertEqual(len(result["matched"]), 1)
            self.assertEqual(result["unmatched_count"], 1)
            self.assertEqual(result["unmatched_sample"][0]["page"], PAGE+"?x=1")
            document = render_viewer(graph, summary=summary)
            self.assertIn('"unmatched_count":1', document)

    def test_interactive_export_opt_in_and_limit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "data.sqlite"
            store_day(path, SearchDay(PROPERTY, DAY, (SearchRow(PAGE, "private query", 1, 2, 4),),
                                     1, "visible_exhausted"))
            self.assertNotIn("records", summarize_pages(path, PROPERTY, DAY, DAY))
            detail = summarize_pages(path, PROPERTY, DAY, DAY, include_details=True)
            self.assertEqual(detail["records"], [[DAY.isoformat(), PAGE, "private query", 1, 2, 4.0]])
            with patch("marketing_web_analytics.analytics.MAX_DETAIL_BYTES", 1):
                with self.assertRaises(ValueError):
                    summarize_pages(path, PROPERTY, DAY, DAY, include_details=True)
