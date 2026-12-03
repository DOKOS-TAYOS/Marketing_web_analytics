from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from marketing_web_analytics.analytics import store_day
from marketing_web_analytics.gsc import SearchDay, SearchRow
from marketing_web_analytics.server.data import aggregate
from marketing_web_analytics.server.settings import Dataset


class ServerDataTests(unittest.TestCase):
    def test_weighted_metrics_missing_days_and_exact_filters(self):
        with TemporaryDirectory() as directory:
            db = Path(directory) / "analytics.sqlite"
            prop = "sc-domain:example.com"
            first, second, third = (date(2026, 11, day) for day in (1, 2, 3))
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
            self.assertNotEqual(second, third)
