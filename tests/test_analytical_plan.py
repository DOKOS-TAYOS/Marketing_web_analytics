"""Independent analytical intent contracts, using no provider or private data."""

import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from marketing_web_analytics.analytics import store_day
from marketing_web_analytics.gsc import SearchDay, SearchRow
from marketing_web_analytics.server.analytical_plan import (
    AnalyticalPlan,
    PopulationClause,
    compile_plan,
    parse_plan,
)
from marketing_web_analytics.server.settings import Dataset

ROOT = "https://example.com/"
PROP = "sc-domain:example.com"
FIRST = date(2026, 2, 1)
THIRD = date(2026, 2, 3)


class PlanTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.dataset = Dataset(
            "demo", "Demo", root / "graph.json", root / "analytics.sqlite", PROP
        )
        rows = [
            SearchRow(ROOT + f"item-{i:02}", f"q{i:02}", 0, 10, 4) for i in range(60)
        ]
        rows.extend(
            (
                SearchRow(ROOT, "home", 100, 1000, 1),
                SearchRow(ROOT + "blue-special", "shared", 9, 20, 2),
                SearchRow(ROOT + "red-special", "shared", 5, 10, 4),
                SearchRow(ROOT + "item-00", "shared", 2, 10, 6),
            )
        )
        store_day(
            self.dataset.database,
            SearchDay(PROP, FIRST, tuple(rows), 1, "visible_exhausted"),
        )
        store_day(
            self.dataset.database,
            SearchDay(
                PROP,
                THIRD,
                (SearchRow(ROOT + "blue-special", "extra", 3, 10, 8),),
                1,
                "row_cap",
            ),
        )
        store_day(
            self.dataset.database,
            SearchDay(
                "sc-domain:other.example",
                FIRST,
                (SearchRow(ROOT + "item-01", "foreign", 1000, 1000, 1),),
                1,
                "visible_exhausted",
            ),
        )

    def run_plan(self, value: dict) -> dict:
        return compile_plan(parse_plan(value)).execute(self.dataset, FIRST, THIRD)

    def test_exact_cardinality_and_zero_clicks(self) -> None:
        result = self.run_plan(
            {
                "operation": "count",
                "entity": "page",
                "any_of": [{"min_impressions": 1, "max_clicks": 0}],
            }
        )
        self.assertEqual(result["value"], 59)
        self.assertEqual(result["population_count"], 59)
        self.assertNotIn("items", result)
        self.assertFalse(result["visible_coverage_complete"])
        self.assertEqual(result["requested_days"], 3)
        self.assertEqual(len(result["coverage"]), 2)
        all_pages = self.run_plan(
            {"operation": "count", "entity": "page", "any_of": [{}]}
        )
        self.assertEqual(all_pages["value"], 63)

    def test_rank_exclusion_and_set_algebra(self) -> None:
        result = self.run_plan(
            {
                "operation": "rank",
                "entity": "page",
                "metric": "clicks",
                "limit": 1,
                "any_of": [{"exclude_keys": [ROOT]}],
            }
        )
        self.assertEqual(result["total_count"], 62)
        self.assertTrue(result["has_next"])
        self.assertEqual(result["items"][0]["key"], ROOT + "blue-special")
        self.assertEqual(result["items"][0]["clicks"], 12)
        plan = {
            "operation": "count",
            "entity": "page",
            "any_of": [
                {"url_all": ["item-", "00"]},
                {"url_all": ["special"], "url_none": ["red"]},
                {"exact_keys": [ROOT + "item-00"]},
            ],
        }
        self.assertEqual(self.run_plan(plan)["value"], 2)
        plan["any_of"].reverse()
        self.assertEqual(self.run_plan(plan)["value"], 2)

    def test_query_cardinality_uses_full_cohort(self) -> None:
        result = self.run_plan(
            {
                "operation": "count",
                "entity": "query",
                "any_of": [{"url_all": ["item-"]}, {"url_all": ["special"]}],
            }
        )
        self.assertEqual(result["population_count"], 62)
        self.assertEqual(result["value"], 62)
        self.assertEqual(result["total_count"], 62)
        self.assertNotIn("has_next", result)
        rank = self.run_plan(
            {
                "operation": "rank",
                "entity": "query",
                "metric": "clicks",
                "limit": 1,
                "any_of": [{"url_all": ["item-"]}, {"url_all": ["special"]}],
            }
        )
        self.assertEqual(rank["items"][0]["key"], "shared")
        self.assertEqual(rank["items"][0]["clicks"], 16)
        self.assertEqual(rank["total_count"], 62)

    def test_daily_and_total_scope(self) -> None:
        population = [{"url_all": ["special"]}]
        series = self.run_plan(
            {
                "operation": "series",
                "entity": "day",
                "metric": "clicks",
                "limit": 10,
                "any_of": population,
            }
        )
        self.assertEqual(series["population_count"], 2)
        self.assertEqual(series["total_count"], 2)
        self.assertEqual(
            [(row["key"], row["clicks"]) for row in series["items"]],
            [("2026-02-01", 14), ("2026-02-03", 3)],
        )
        self.assertFalse(series["has_next"])
        result = self.run_plan(
            {
                "operation": "total",
                "entity": "page",
                "metric": "impressions",
                "any_of": population,
            }
        )
        self.assertEqual(result["value"], 40)
        self.assertEqual(result["metrics"]["clicks"], 17)
        self.assertAlmostEqual(result["metrics"]["position"], 4.0)
        self.assertEqual(result["start"], "2026-02-01")
        self.assertEqual(result["end"], "2026-02-03")

    def test_empty_selection_is_not_zero_traffic(self) -> None:
        result = self.run_plan(
            {
                "operation": "total",
                "entity": "page",
                "metric": "clicks",
                "any_of": [{"exact_keys": []}],
            }
        )
        self.assertEqual(result["population_count"], 0)
        self.assertIsNone(result["value"])
        self.assertIsNone(result["metrics"])
        actual_zero = self.run_plan(
            {
                "operation": "total",
                "entity": "page",
                "metric": "clicks",
                "any_of": [{"exact_keys": [ROOT + "item-01"]}],
            }
        )
        self.assertEqual(actual_zero["value"], 0)

    def test_unsupported_and_invalid_plans_fail_before_reading(self) -> None:
        valid = {"operation": "count", "entity": "page", "any_of": [{}]}
        invalid = [
            {**valid, "operation": "delete"},
            {**valid, "operation": []},
            {**valid, "entity": "day"},
            {**valid, "entity": "redirect"},
            {**valid, "metric": "clicks"},
            {**valid, "limit": 50},
            {**valid, "offset": True},
            {**valid, "dataset": "other"},
            {**valid, "start": "2000-01-01"},
            {**valid, "identity_mode": "raw"},
            {**valid, "sql": "SELECT 1"},
            {**valid, "any_of": []},
            {**valid, "any_of": [{}] * 9},
            {**valid, "any_of": [{"topic": "blue"}]},
            {**valid, "any_of": [{"url_all": "item"}]},
            {**valid, "any_of": [{"url_all": [""]}]},
            {**valid, "any_of": [{"url_none": ["x"] * 9}]},
            {**valid, "any_of": [{"exact_keys": [ROOT] * 65}]},
            {**valid, "any_of": [{"exact_keys": ["file:///tmp/x"]}]},
            {**valid, "any_of": [{"max_clicks": True}]},
            {**valid, "any_of": [{"min_clicks": 4, "max_clicks": 3}]},
            {**valid, "operation": "rank", "metric": "sessions", "limit": 5},
            {**valid, "operation": "total", "metric": "ctr"},
            {**valid, "operation": "rank", "metric": "clicks", "limit": 501},
            {**valid, "operation": "series", "metric": "clicks", "limit": 5},
        ]
        with (
            patch(
                "marketing_web_analytics.server.analytical_plan.load_page_population"
            ) as load,
            patch(
                "marketing_web_analytics.server.analytical_plan.aggregate_cohort"
            ) as aggregate,
        ):
            for value in invalid:
                with self.subTest(value=value), self.assertRaises(ValueError):
                    compile_plan(parse_plan(value))
            compile_plan(parse_plan(valid))
            load.assert_not_called()
            aggregate.assert_not_called()
        with self.assertRaises(ValueError):
            AnalyticalPlan("count", "page", ())
        with self.assertRaises(ValueError):
            PopulationClause(min_clicks=True)


if __name__ == "__main__":
    unittest.main()
