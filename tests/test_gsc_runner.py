import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

from marketing_web_analytics.analytics import store_day, summarize_pages
from marketing_web_analytics.cli import main
from marketing_web_analytics.gsc import SearchDay, SearchRow
from marketing_web_analytics.gsc_runner import GscError, collect_range, plan_range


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
                          "sc-domain:example.com", date(2026, 1, 1), date(2026, 1, 1) + timedelta(days=500))

    @patch("marketing_web_analytics.gsc_runner.sleep")
    def test_collect_long_range_and_resume(self, sleep) -> None:
        prop = "sc-domain:example.com"
        start = date(2025, 11, 3)
        end = start + timedelta(days=399)
        with tempfile.TemporaryDirectory() as root:
            db = Path(root) / "history.sqlite"
            query = Mock(return_value={"responseAggregationType": "byPage"})
            first = collect_range(query, db, prop, start, end, max_requests=200)
            self.assertEqual((first.stored_days, first.stop_reason), (200, "request_budget"))
            second = collect_range(query, db, prop, start, end, max_requests=1000, resume=True)
            self.assertEqual((second.stored_days, second.reused_days, second.stop_reason),
                             (200, 200, "finished"))
            self.assertEqual(query.call_count, 400)
            self.assertEqual(len(plan_range(db, prop, start, end)), 400)
            self.assertTrue(all(status == "visible_exhausted"
                                for _, status in plan_range(db, prop, start, end)))

    def test_plan_missing_database_has_no_side_effects(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            db = Path(root) / "missing.sqlite"
            self.assertEqual(plan_range(db, "sc-domain:example.com",
                                        date(2026, 1, 1), date(2026, 1, 2)),
                             ((date(2026, 1, 1), "missing"),
                              (date(2026, 1, 2), "missing")))
            self.assertFalse(db.exists())

    @patch("marketing_web_analytics.gsc_runner.sleep")
    def test_resume_reuses_empty_complete_day_and_retries_capped_day(self, sleep) -> None:
        prop = "sc-domain:example.com"
        start, end = date(2026, 1, 1), date(2026, 1, 3)
        with tempfile.TemporaryDirectory() as root:
            db = Path(root) / "data.sqlite"
            store_day(db, SearchDay(prop, start, (), 1, "visible_exhausted"))
            store_day(db, SearchDay(prop, date(2026, 1, 2),
                                    (SearchRow("https://example.com/", "q", 1, 2, 4),),
                                    1, "row_cap"))
            store_day(db, SearchDay("sc-domain:other.example", end, (), 1, "visible_exhausted"))
            self.assertEqual([status for _, status in plan_range(db, prop, start, end)],
                             ["visible_exhausted", "row_cap", "missing"])
            query = Mock(return_value={"responseAggregationType": "byPage"})
            result = collect_range(query, db, prop, start, end, resume=True)
            self.assertEqual((result.stored_days, result.reused_days, result.requests,
                              result.capped_days, result.stop_reason), (2, 1, 2, 0, "finished"))
            self.assertEqual([call.args[1]["startDate"] for call in query.call_args_list],
                             ["2026-01-02", "2026-01-03"])
            self.assertEqual([status for _, status in plan_range(db, prop, start, end)],
                             ["visible_exhausted"] * 3)
            query.reset_mock()
            result = collect_range(query, db, prop, start, end, resume=True)
            self.assertEqual((result.stored_days, result.reused_days, result.requests), (0, 3, 0))
            query.assert_not_called()

    def test_resume_budget_keeps_unfinished_dates(self) -> None:
        prop = "sc-domain:example.com"
        start, end = date(2026, 1, 1), date(2026, 1, 3)
        with tempfile.TemporaryDirectory() as root:
            db = Path(root) / "data.sqlite"
            store_day(db, SearchDay(prop, start, (), 1, "visible_exhausted"))
            result = collect_range(lambda p, b: {"responseAggregationType": "byPage"},
                                   db, prop, start, end, resume=True, max_requests=1)
            self.assertEqual((result.stored_days, result.reused_days, result.requests,
                              result.stop_reason), (1, 1, 1, "request_budget"))
            self.assertEqual([status for _, status in plan_range(db, prop, start, end)],
                             ["visible_exhausted", "visible_exhausted", "missing"])

    def test_cli_resume_without_pending_days_avoids_oauth(self) -> None:
        prop, day = "sc-domain:example.com", date(2026, 1, 1)
        with tempfile.TemporaryDirectory() as root:
            db = Path(root) / "data.sqlite"
            store_day(db, SearchDay(prop, day, (), 1, "visible_exhausted"))
            args = ["--database", str(db), "--property", prop,
                    "--start", day.isoformat(), "--end", day.isoformat()]
            with patch("marketing_web_analytics.cli.open_google_query") as oauth:
                self.assertEqual(main(["plan-gsc", *args]), 0)
                self.assertEqual(main(["collect-gsc", *args, "--client-secrets",
                                       str(Path(root) / "unused.json"),
                                       "--confirm-authorized", "--resume"]), 0)
                oauth.assert_not_called()
