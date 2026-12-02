import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from marketing_web_analytics.analytics import summarize_pages
from marketing_web_analytics.gsc_runner import GscError, collect_range


class RangeTests(unittest.TestCase):
    @patch("marketing_web_analytics.gsc_runner.sleep")
    def test_budget_preserves_completed_day(self, sleep):
        with tempfile.TemporaryDirectory() as root:
            db = Path(root) / "data.sqlite"
            result = collect_range(lambda p, b: {"responseAggregationType": "byPage"},
                                   db, "sc-domain:example.com", date(2026, 1, 1),
                                   date(2026, 1, 2), max_requests=1)
            self.assertEqual((result.stored_days, result.requests, result.stop_reason),
                             (1, 1, "request_budget"))
            summary = summarize_pages(db, "sc-domain:example.com",
                                      date(2026, 1, 1), date(2026, 1, 2))
            self.assertEqual(len(summary["coverage"]), 1)
            sleep.assert_not_called()

    def test_quota_stops_without_retry_or_write(self):
        def query(prop, body):
            raise GscError("quota_or_permission")
        with tempfile.TemporaryDirectory() as root:
            db = Path(root) / "data.sqlite"
            result = collect_range(query, db, "sc-domain:example.com",
                                   date(2026, 1, 1), date(2026, 1, 2))
            self.assertEqual((result.requests, result.stored_days, result.stop_reason),
                             (1, 0, "quota_or_permission"))
            self.assertFalse(db.exists())

    def test_invalid_range_never_queries(self):
        with self.assertRaises(ValueError):
            collect_range(lambda *args: self.fail("unexpected request"), Path("unused"),
                          "sc-domain:example.com", date(2026, 1, 1), date(2026, 2, 1))
