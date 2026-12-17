"""Independent calendar, comparison and conversational cohort contracts."""

from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from marketing_web_analytics.analytics import store_day
from marketing_web_analytics.gsc import SearchDay, SearchRow
from marketing_web_analytics.server.analytical_plan import compile_plan, parse_plan
from marketing_web_analytics.server.analytical_state import AnalyticalSession
from marketing_web_analytics.server.settings import Dataset
from marketing_web_analytics.server.temporal_analytics import (
    DateInterval, compare_intervals, resolve_period,
)

ROOT = "https://example.com/"
PROP = "sc-domain:example.com"
OLD = date(2026, 1, 31)
NEW = date(2026, 2, 1)
BEFORE = DateInterval(OLD, OLD)
AFTER = DateInterval(NEW, NEW)


def rank(metric: str = "clicks", limit: int = 2):
    return compile_plan(parse_plan({
        "operation": "rank", "entity": "page", "metric": metric,
        "limit": limit, "any_of": [{}],
    }))


class TemporalTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.dataset = Dataset("demo", "Demo", root / "graph.json", root / "analytics.sqlite", PROP)
        self.put(OLD, [
            ("a", 3, 10), ("b", 0, 5), ("old-only", 9, 20), ("c", 2, 10),
        ])
        self.put(NEW, [
            ("a", 7, 12), ("b", 4, 6), ("new-only", 12, 30), ("c", 1, 20),
        ])
        store_day(self.dataset.database, SearchDay("sc-domain:other.example", NEW, (
            SearchRow(ROOT + "foreign", "secret", 100, 100, 1),
        ), 1, "visible_exhausted"))

    def put(self, day: date, values: list[tuple[str, int, int]], coverage: str = "visible_exhausted") -> None:
        store_day(self.dataset.database, SearchDay(PROP, day, tuple(
            SearchRow(ROOT + key, "q", clicks, impressions, 2) for key, clicks, impressions in values
        ), 1, coverage))

    def test_calendar_resolution_and_override(self) -> None:
        reference = date(2024, 3, 15)
        leap = DateInterval(date(2024, 2, 1), date(2024, 2, 29))
        self.assertEqual(resolve_period("last_month", leap, reference), leap)
        self.assertEqual(
            resolve_period("month_before_last", leap, reference, allow_override=True),
            DateInterval(date(2024, 1, 1), date(2024, 1, 31)),
        )
        self.assertEqual(
            resolve_period("last_month", AFTER, NEW, allow_override=True),
            DateInterval(date(2026, 1, 1), OLD),
        )
        self.assertEqual(
            resolve_period("last_month", AFTER, date(2026, 1, 1), allow_override=True),
            DateInterval(date(2025, 12, 1), date(2025, 12, 31)),
        )
        self.assertEqual(resolve_period("previous_period", AFTER, NEW, allow_override=True), BEFORE)
        self.assertEqual(resolve_period("explicit", AFTER, NEW, explicit=BEFORE, allow_override=True), BEFORE)
        with self.assertRaises(ValueError):
            resolve_period("last_month", AFTER, NEW)
        with self.assertRaises(ValueError):
            resolve_period("explicit", AFTER, NEW)
        with self.assertRaises(ValueError):
            DateInterval(NEW, OLD)

    def test_comparison_pairs_and_totals(self) -> None:
        result = compare_intervals(rank(), self.dataset, BEFORE, AFTER, direction="gains")
        self.assertEqual(result["population_count"], 5)
        self.assertEqual(result["paired_count"], 3)
        self.assertEqual(result["previous_only_count"], 1)
        self.assertEqual(result["current_only_count"], 1)
        self.assertEqual(result["total_count"], 2)
        self.assertEqual(result["previous_visible_total"], 14)
        self.assertEqual(result["current_visible_total"], 24)
        self.assertEqual(result["visible_total_delta"], 10)
        self.assertEqual([(row["key"], row["delta"]) for row in result["items"]],
                         [(ROOT + "a", 4), (ROOT + "b", 4)])
        self.assertIsNone(result["items"][1]["percent_change"])
        losses = compare_intervals(rank(), self.dataset, BEFORE, AFTER, direction="losses")
        self.assertEqual([(row["key"], row["delta"]) for row in losses["items"]], [(ROOT + "c", -1)])
        impressions = compare_intervals(rank("impressions", 1), self.dataset, BEFORE, AFTER)
        self.assertEqual(impressions["items"][0]["key"], ROOT + "c")
        self.assertEqual(impressions["items"][0]["delta"], 10)
        self.assertEqual(impressions["total_count"], 3)
        self.assertTrue(impressions["has_next"])

    def test_incomplete_coverage_and_overlapping_dates(self) -> None:
        result = compare_intervals(
            rank(), self.dataset, BEFORE, DateInterval(NEW, date(2026, 2, 2)),
        )
        self.assertFalse(result["comparison_available"])
        self.assertIsNone(result["total_count"])
        self.assertIsNone(result["visible_total_delta"])
        self.assertEqual(result["items"], [])
        with self.assertRaises(ValueError):
            compare_intervals(rank(), self.dataset, AFTER, AFTER)

    def test_followup_window_and_full_population_are_distinct(self) -> None:
        session = AnalyticalSession(self.dataset)
        top = session.run(rank(), AFTER, remember="window")
        self.assertEqual(top["saved_population_count"], 2)
        self.assertEqual([row["key"] for row in top["items"]], [ROOT + "new-only", ROOT + "a"])
        rerank = session.run(rank("impressions"), AFTER, prior=top["cohort_handle"])
        self.assertEqual(rerank["population_count"], 2)
        self.assertEqual(rerank["prior_kind"], "window")
        old = session.run(rank(), BEFORE, prior=top["cohort_handle"])
        self.assertEqual(old["prior_missing_count"], 1)
        self.assertEqual(old["population_count"], 1)
        self.assertEqual(old["items"][0]["clicks"], 3)
        all_pages = session.run(rank(), AFTER, remember="population")
        self.assertEqual(all_pages["saved_population_count"], 4)
        followup = session.run(rank("impressions"), AFTER, prior=all_pages["cohort_handle"])
        self.assertEqual(followup["population_count"], 4)
        count = compile_plan(parse_plan({"operation": "count", "entity": "query", "any_of": [{}]}))
        self.assertEqual(session.run(count, AFTER, prior=top["cohort_handle"])["value"], 1)

    def test_foreign_expired_and_changed_source_handles(self) -> None:
        session = AnalyticalSession(self.dataset)
        first = session.run(rank(), AFTER, remember="window")["cohort_handle"]
        with self.assertRaises(ValueError):
            AnalyticalSession(self.dataset).run(rank(), AFTER, prior=first)
        with patch("marketing_web_analytics.server.analytical_state.monotonic", return_value=10**12):
            with self.assertRaises(ValueError):
                session.run(rank(), AFTER, prior=first)
        second = session.run(rank(), AFTER, remember="window")["cohort_handle"]
        self.put(NEW, [("a", 8, 12)])
        with self.assertRaises(ValueError):
            session.run(rank(), AFTER, prior=second)
        self.assertEqual(session.run(rank(), AFTER)["population_count"], 1)

    def test_bounded_handles_and_capture_validation(self) -> None:
        session = AnalyticalSession(self.dataset)
        with patch("marketing_web_analytics.server.analytical_state.MAX_HANDLES", 1):
            first = session.run(rank(), AFTER, remember="population")["cohort_handle"]
            second = session.run(rank(), AFTER, remember="window")["cohort_handle"]
            with self.assertRaises(ValueError):
                session.run(rank(), AFTER, prior=first)
            self.assertEqual(session.run(rank(), AFTER, prior=second)["population_count"], 2)
        with patch("marketing_web_analytics.server.analytical_state.MAX_STATE_BYTES", 1):
            with self.assertRaises(ValueError):
                session.run(rank(), AFTER, remember="population")
        count = compile_plan(parse_plan({"operation": "count", "entity": "page", "any_of": [{}]}))
        with self.assertRaises(ValueError):
            session.run(count, AFTER, remember="window")


if __name__ == "__main__":
    unittest.main()
