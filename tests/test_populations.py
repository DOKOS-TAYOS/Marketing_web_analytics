"""Independent synthetic contracts for full observed-page populations."""

import hashlib
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from marketing_web_analytics.analytics import store_day
from marketing_web_analytics.graph import Page, build_graph, write_snapshot
from marketing_web_analytics.gsc import SearchDay, SearchRow
from marketing_web_analytics.server.populations import load_page_population
from marketing_web_analytics.server.settings import Dataset

ROOT = "https://example.com/"
PROP = "sc-domain:example.com"
DAY = date(2026, 1, 1)


class PopulationTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.db = root / "analytics.sqlite"
        self.graph = root / "graph.json"
        self.dataset = Dataset("demo", "Demo", self.graph, self.db, PROP)

    def populate(self) -> None:
        rows = [
            SearchRow(ROOT + f"item-{i:02}", "generic", max(0, i - 55), 100 + i, 4)
            for i in range(1, 61)
        ]
        rows.extend(
            (
                SearchRow(ROOT, "home", 100, 1000, 1),
                SearchRow(ROOT + "item-60", "second", 3, 10, 8),
                SearchRow(ROOT + "note%20one", "note", 1, 10, 2),
            )
        )
        store_day(self.db, SearchDay(PROP, DAY, tuple(rows), 1, "visible_exhausted"))
        store_day(
            self.db,
            SearchDay(
                "sc-domain:other.example",
                DAY,
                (SearchRow(ROOT + "outside", "other", 1000, 1000, 1),),
                1,
                "visible_exhausted",
            ),
        )

    def test_population_before_window_and_aggregate_filters(self) -> None:
        self.populate()
        before = hashlib.sha256(self.db.read_bytes()).digest()
        population = load_page_population(self.dataset, DAY, DAY)
        self.assertEqual(population.count, 62)
        zero = population.select(min_impressions=1, max_clicks=0)
        self.assertEqual(zero.count, 55)
        self.assertEqual(zero.window()["total_count"], 55)
        self.assertEqual(len(zero.window()["items"]), 50)
        self.assertTrue(zero.window()["has_next"])
        self.assertEqual(len(zero.window(offset=50)["items"]), 5)
        self.assertFalse(zero.window(offset=50)["has_next"])
        winner = population.select(exclude_keys=frozenset({ROOT})).window(
            sort="clicks", limit=1
        )
        self.assertEqual(winner["items"][0]["key"], ROOT + "item-60")
        self.assertEqual(winner["items"][0]["clicks"], 8)
        self.assertEqual(winner["items"][0]["impressions"], 170)
        self.assertEqual(winner["total_count"], 61)
        self.assertNotIn(ROOT + "outside", population.members)
        self.assertEqual(population.totals()["clicks"], 119)
        self.assertEqual(hashlib.sha256(self.db.read_bytes()).digest(), before)

    def test_set_operations_and_literal_filters(self) -> None:
        self.populate()
        population = load_page_population(self.dataset, DAY, DAY)
        items = population.select(url_contains="ITEM-")
        positive = population.select(min_clicks=1)
        self.assertEqual(items.count, 60)
        self.assertEqual(positive.count, 7)
        self.assertEqual(items.intersection(positive).count, 5)
        self.assertEqual(items.union(positive).count, 62)
        self.assertEqual(items.difference(positive).count, 55)
        self.assertEqual(
            population.select(url_contains="%").members,
            frozenset({ROOT + "note%20one"}),
        )
        self.assertEqual(items.restrict(frozenset({ROOT, ROOT + "item-60"})).count, 1)
        self.assertEqual(items.restrict(frozenset({ROOT})).count, 0)
        self.assertIsNone(items.restrict(frozenset()).totals())
        self.assertEqual(
            [
                row["key"]
                for row in items.select(max_clicks=0).window(sort="clicks", limit=2)[
                    "items"
                ]
            ],
            [ROOT + "item-01", ROOT + "item-02"],
        )
        independent = load_page_population(self.dataset, DAY, DAY)
        with self.assertRaises(ValueError):
            items.union(independent)
        with self.assertRaises(ValueError):
            items.intersection(independent)
        with self.assertRaises(ValueError):
            items.difference(independent)

    def test_identity_modes_and_weighted_position(self) -> None:
        live, alias = ROOT + "product/", ROOT + "product"
        graph = build_graph(
            ROOT,
            "synthetic-identity",
            [
                Page(ROOT, 200, "Home"),
                Page(live, 200, "Product", canonical=live),
                Page(alias, 301),
                Page(ROOT + "unobserved-traffic", 200, "No observations"),
            ],
            [(ROOT, live), (ROOT, alias)],
        )
        graph["crawl"] = {
            "acquisitions": [
                {"redirects": [{"source": alias, "target": live, "status": 301}]}
            ]
        }
        write_snapshot(self.graph, graph)
        store_day(
            self.db,
            SearchDay(
                PROP,
                DAY,
                (
                    SearchRow(alias, "first", 2, 10, 3),
                    SearchRow(live, "second", 4, 30, 8),
                ),
                1,
                "visible_exhausted",
            ),
        )
        raw = load_page_population(self.dataset, DAY, DAY, identity_mode="raw")
        logical = load_page_population(self.dataset, DAY, DAY)
        self.assertEqual(raw.count, 2)
        self.assertEqual(logical.count, 1)
        self.assertEqual(raw.metadata()["identity_mode"], "raw")
        self.assertEqual(logical.members, frozenset({live}))
        self.assertEqual(
            logical.window()["items"],
            [
                {
                    "key": live,
                    "clicks": 6,
                    "impressions": 40,
                    "ctr": 0.15,
                    "position": 6.75,
                }
            ],
        )
        self.assertEqual(raw.totals(), logical.totals())
        with self.assertRaises(ValueError):
            raw.union(logical)

    def test_coverage_and_no_observations(self) -> None:
        third = date(2026, 1, 3)
        store_day(
            self.db,
            SearchDay(
                PROP,
                DAY,
                (SearchRow(ROOT, "observed", 0, 1, 2),),
                1,
                "visible_exhausted",
            ),
        )
        store_day(self.db, SearchDay(PROP, third, (), 1, "row_cap"))
        population = load_page_population(self.dataset, DAY, third)
        self.assertEqual(population.count, 1)
        self.assertEqual(population.metadata()["requested_days"], 3)
        self.assertEqual(len(population.metadata()["coverage"]), 2)
        self.assertFalse(population.metadata()["visible_coverage_complete"])
        self.assertEqual(population.totals()["clicks"], 0)
        empty = load_page_population(self.dataset, date(2026, 1, 2), date(2026, 1, 2))
        self.assertEqual(empty.count, 0)
        self.assertFalse(empty.metadata()["visible_coverage_complete"])
        self.assertIsNone(empty.totals())

    def test_derived_rank_aggregates_before_sort_and_pagination(self) -> None:
        from marketing_web_analytics.server.analytical_plan import (
            compile_plan,
            parse_plan,
        )
        from marketing_web_analytics.server.analytical_presentation import render_result

        later = date(2026, 1, 2)
        store_day(
            self.db,
            SearchDay(
                PROP,
                DAY,
                (
                    SearchRow(ROOT + "a", "a", 9, 10, 1),
                    SearchRow(ROOT + "b", "b", 20, 100, 8),
                    SearchRow(ROOT + "c", "c", 1, 5, 8),
                    SearchRow(ROOT + "z", "z", 0, 0, 1),
                ),
                1,
                "visible_exhausted",
            ),
        )
        store_day(
            self.db,
            SearchDay(
                PROP,
                later,
                (SearchRow(ROOT + "a", "a", 1, 90, 11),),
                1,
                "visible_exhausted",
            ),
        )
        store_day(
            self.db,
            SearchDay(
                "sc-domain:other.example",
                later,
                (SearchRow(ROOT + "foreign", "foreign", 100, 100, 1),),
                1,
                "visible_exhausted",
            ),
        )
        source_before = self.db.read_bytes()
        for entity in ("query", "page"):
            for metric, direction, expected in (
                ("ctr", None, ["b", "c", "a", "z"]),
                ("position", None, ["b", "c", "a", "z"]),
                ("ctr", "asc", ["a", "b", "c", "z"]),
                ("position", "desc", ["a", "b", "c", "z"]),
            ):
                with self.subTest(entity=entity, metric=metric, direction=direction):
                    plan = {
                        "operation": "rank",
                        "entity": entity,
                        "any_of": [{}],
                        "metric": metric,
                        "rank_order": direction,
                        "limit": 4,
                    }
                    result = compile_plan(parse_plan(plan)).execute(
                        self.dataset, DAY, later
                    )
                    self.assertEqual(
                        [row["key"].removeprefix(ROOT) for row in result["items"]],
                        expected,
                    )
                    self.assertEqual(result["items"][-1][metric], None)
                    row_a = next(
                        row for row in result["items"] if row["key"].endswith("a")
                    )
                    self.assertEqual(
                        (
                            row_a["clicks"],
                            row_a["impressions"],
                            row_a["ctr"],
                            row_a["position"],
                        ),
                        (10, 100, 0.1, 10),
                    )
                    page = compile_plan(
                        parse_plan(dict(plan, limit=1, offset=1))
                    ).execute(self.dataset, DAY, later)
                    self.assertEqual(page["items"], result["items"][1:2])
                    self.assertEqual(page["total_count"], 4)
                    self.assertTrue(page["has_next"])
                    chart = render_result(result)["chart"]
                    self.assertEqual(
                        [point[metric] for point in chart["points"]],
                        [row[metric] for row in result["items"]],
                    )
        self.assertEqual(self.db.read_bytes(), source_before)
        for operation, metric, order in (
            ("total", "ctr", None),
            ("rank", "ctr", "random"),
        ):
            with self.assertRaises(ValueError):
                parse_plan(
                    {
                        "operation": operation,
                        "entity": "page",
                        "any_of": [{}],
                        "metric": metric,
                        "rank_order": order,
                        "limit": 1 if operation == "rank" else None,
                    }
                )

    def test_bounds_and_invalid_arguments_fail_closed(self) -> None:
        self.populate()
        population = load_page_population(self.dataset, DAY, DAY)
        with (
            patch("marketing_web_analytics.server.populations.MAX_POPULATION_PAGES", 2),
            self.assertRaises(ValueError),
        ):
            load_page_population(self.dataset, DAY, DAY)
        with (
            patch(
                "marketing_web_analytics.server.populations.MAX_POPULATION_URL_BYTES", 1
            ),
            self.assertRaises(ValueError),
        ):
            load_page_population(self.dataset, DAY, DAY)
        for arguments in (
            {"limit": 0},
            {"limit": True},
            {"offset": -1},
            {"sort": "query"},
        ):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                population.window(**arguments)
        for arguments in (
            {"url_contains": ""},
            {"min_clicks": True},
            {"max_clicks": -1},
            {"min_clicks": 5, "max_clicks": 4},
        ):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                population.select(**arguments)
        with self.assertRaises(ValueError):
            load_page_population(self.dataset, DAY, DAY, identity_mode="unknown")


if __name__ == "__main__":
    unittest.main()
