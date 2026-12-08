from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from marketing_web_analytics.analytics import store_day
from marketing_web_analytics.gsc import SearchDay, SearchRow
from marketing_web_analytics.server.data import aggregate, viewer_dates, viewer_records
from marketing_web_analytics.server.settings import Dataset


class ServerDataTests(unittest.TestCase):
    def test_weighted_metrics_missing_days_and_exact_filters(self):
        with TemporaryDirectory() as directory:
            db = Path(directory) / "analytics.sqlite"
            prop = "sc-domain:example.com"
            first, third = (date(2026, 11, day) for day in (1, 3))
            page = "https://example.com/a"
            store_day(db, SearchDay(prop, first, (SearchRow(page, "term", 2, 10, 4),),
                                     1, "visible_exhausted"))
            store_day(db, SearchDay(prop, third, (SearchRow(page, "term", 3, 30, 8),),
                                     1, "row_cap"))
            # A different property must never leak into the selected scope.
            store_day(db, SearchDay("sc-domain:other.example", first,
                                     (SearchRow(page, "secret", 100, 100, 1),),
                                     1, "visible_exhausted"))
            ds = Dataset("demo", "Demo", Path(directory) / "graph.json", db, prop)
            result = aggregate(ds, first, third, "query")
            self.assertEqual(result["requested_days"], 3)
            self.assertEqual(len(result["coverage"]), 2)
            self.assertEqual(result["coverage"][1]["status"], "row_cap")
            self.assertEqual(result["items"], [{"key": "term", "clicks": 5,
                             "impressions": 40, "ctr": .125, "position": 7.0}])
            self.assertEqual(aggregate(ds, first, third, "day")["items"][1]["key"],
                             third.isoformat())
            self.assertEqual(aggregate(ds, first, third, "query", query="' OR 1=1 --")["items"], [])
            self.assertEqual(aggregate(ds, first, third, "query", query="term")["items"],
                             result["items"])
            with self.assertRaises(ValueError):
                aggregate(ds, third, first, "page")
            with self.assertRaises(ValueError):
                aggregate(ds, first, third, "page; DROP TABLE observation")


    def test_total_and_ordering(self):
        with TemporaryDirectory() as directory:
            db = Path(directory) / "analytics.sqlite"
            prop = "sc-domain:example.com"
            day = date(2026, 11, 1)
            store_day(db, SearchDay(prop, day, (
                SearchRow("https://example.com/a", "a", 2, 100, 10),
                SearchRow("https://example.com/b", "b", 9, 20, 2),
            ), 1, "visible_exhausted"))
            ds = Dataset("demo", "Demo", Path(directory) / "graph.json", db, prop)
            self.assertEqual(aggregate(ds, day, day, "query", sort="clicks")["items"][0]["key"], "b")
            self.assertEqual(aggregate(ds, day, day, "query", sort="position")["items"][0]["key"], "b")
            self.assertEqual(aggregate(ds, day, day, "query", sort="ctr")["items"][0]["key"], "b")
            self.assertEqual(aggregate(ds, day, day, "total")["items"][0]["impressions"], 120)
            self.assertEqual(aggregate(ds, day, day, "total", query="absent")["items"], [])


    def test_full_history_aggregates_and_series_cover_both_ends(self) -> None:
        from history_fixture import create_history
        with TemporaryDirectory() as directory:
            root = Path(directory)
            db = root / "history.sqlite"
            start, end = create_history(db, rows_per_day=3)
            ds = Dataset("history", "History", root / "graph.json", db, "sc-domain:example.com")
            result = aggregate(ds, start, end, "total")
            self.assertEqual(result["requested_days"], 502)
            self.assertEqual(len(result["coverage"]), 502)
            self.assertEqual(result["items"][0]["clicks"], 1506)
            self.assertEqual(result["items"][0]["impressions"], 3012)
            self.assertEqual(result["items"][0]["position"], 3.0)
            ranking = aggregate(ds, start, end, "query", limit=1)
            self.assertEqual(ranking["items"][0]["clicks"], 502)
            self.assertTrue(ranking["has_next"])
            series = aggregate(ds, start, end, "day", limit=366, whole_series=True)
            self.assertEqual(series["bucket_days"], 2)
            self.assertEqual(len(series["items"]), 251)
            self.assertFalse(series["has_next"])
            self.assertEqual(series["items"][0]["key"], start.isoformat())
            self.assertEqual(sum(r["clicks"] for r in series["items"]), 1506)
            self.assertEqual(sum(r["impressions"] for r in series["items"]), 3012)
            daily = aggregate(ds, start, end, "day", limit=None)
            self.assertEqual(len(daily["items"]), 502)
            self.assertEqual(daily["items"][-1]["key"], end.isoformat())
            # A request extending beyond observed data must not fabricate rows.
            wide = aggregate(ds, date(2000,1,1), date(2030,1,1), "day", limit=50, whole_series=True)
            self.assertLessEqual(len(wide["items"]), 50)
            self.assertEqual(sum(r["clicks"] for r in wide["items"]), 1506)
            self.assertEqual(len(wide["coverage"]), 502)

    def test_topic_ranking_uses_all_page_queries_and_selected_dates(self):
        from unittest.mock import patch
        with TemporaryDirectory() as directory:
            root = Path(directory)
            db = root / "analytics.sqlite"
            prop = "sc-domain:example.com"
            first, last = date(2026, 1, 1), date(2026, 1, 2)
            page = "https://example.com/products"
            title_only = "https://example.com/other"
            for day, clicks in ((first, 3), (last, 40)):
                store_day(db, SearchDay(prop, day, (
                    SearchRow(page, "unrelated search", clicks, 100, 4),
                    SearchRow("https://example.com/guide", "products", 50, 100, 2),
                    SearchRow(title_only, "another search", 1, 10, 5),
                ), 1, "visible_exhausted"))
            ds = Dataset("demo", "Demo", root / "graph.json", db, prop)
            snapshot = {"nodes": [{"url": title_only, "title": "Próducts guide"}]}
            with patch("marketing_web_analytics.server.data.graph_data", return_value=snapshot):
                result = aggregate(ds, first, last, "page", page_contains="PRODUCTS", sort="clicks")
                self.assertEqual([(x["key"], x["clicks"]) for x in result["items"]],
                                 [(page, 43), (title_only, 2)])
                self.assertEqual(aggregate(ds, first, first, "page", page_contains="products",
                                           sort="clicks")["items"][0]["clicks"], 3)
                self.assertEqual(aggregate(ds, first, last, "page", page=page)["items"][0],
                                 result["items"][0])
                self.assertEqual(aggregate(ds, first, last, "page", page_contains="absent")["items"], [])
                with self.assertRaises(ValueError):
                    aggregate(ds, first, last, "query", page_contains="products")

    def test_inconsistent_coverage_rejected(self):
        import sqlite3
        from contextlib import closing
        with TemporaryDirectory() as directory:
            root = Path(directory)
            db = root / "analytics.sqlite"
            prop = "sc-domain:example.com"
            day = date(2026, 11, 1)
            store_day(db, SearchDay(prop, day, (SearchRow("https://example.com/a", "term", 2, 10, 4),),
                                     1, "visible_exhausted"))
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute("UPDATE collection SET row_count=0")
            ds = Dataset("demo", "Demo", root / "graph.json", db, prop)
            with self.assertRaises(ValueError):
                aggregate(ds, day, day, "query")
            with self.assertRaises(ValueError):
                viewer_records(ds, day, day)


    def test_read_only_endpoints_reject_unsupported_schema(self) -> None:
        import sqlite3
        from contextlib import closing
        with TemporaryDirectory() as directory:
            root = Path(directory)
            db = root / "analytics.sqlite"
            prop = "sc-domain:example.com"
            day = date(2026, 11, 1)
            store_day(db, SearchDay(prop, day, (SearchRow("https://example.com/a", "term", 2, 10, 4),),
                                     1, "visible_exhausted"))
            ds = Dataset("demo", "Demo", root / "graph.json", db, prop)
            self.assertEqual(viewer_dates(ds)["start"], day.isoformat())
            self.assertEqual(viewer_records(ds, day, day)["records"][0][3:5], [2, 10])
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute("PRAGMA user_version=2")
            for operation in (lambda: aggregate(ds, day, day, "query"),
                              lambda: viewer_records(ds, day, day),
                              lambda: viewer_dates(ds)):
                with self.assertRaisesRegex(ValueError, "Unsupported analytics schema"):
                    operation()
