"""Independent synthetic contracts for aggregating complete page cohorts."""

import sqlite3
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from marketing_web_analytics.analytics import store_day
from marketing_web_analytics.graph import Page, build_graph, write_snapshot
from marketing_web_analytics.gsc import SearchDay, SearchRow
from marketing_web_analytics.server.populations import (
    PagePopulation,
    aggregate_cohort,
    load_page_population,
)
from marketing_web_analytics.server.settings import Dataset

ROOT = "https://example.com/"
PROP = "sc-domain:example.com"
FIRST = date(2026, 1, 1)
THIRD = date(2026, 1, 3)
FOURTH = date(2026, 1, 4)
LIVE = ROOT + "item-01/"
ALIAS = ROOT + "item-01"


class CohortTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.db = root / "analytics.sqlite"
        self.graph = root / "graph.json"
        self.dataset = Dataset("demo", "Demo", self.graph, self.db, PROP)

    def populate(self) -> None:
        graph = build_graph(
            ROOT,
            "synthetic-cohort",
            [
                Page(ROOT, 200, "Home"),
                Page(LIVE, 200, "Item", canonical=LIVE),
                Page(ALIAS, 301),
                Page(ROOT + "item-unseen/", 200, "Unseen"),
            ],
            [(ROOT, LIVE), (ROOT, ALIAS)],
        )
        graph["crawl"] = {
            "acquisitions": [
                {"redirects": [{"source": ALIAS, "target": LIVE, "status": 301}]}
            ]
        }
        write_snapshot(self.graph, graph)
        rows = [
            SearchRow(ROOT + f"item-{i:02}/", f"q{i:02}", 1, 10, 2)
            for i in range(1, 61)
        ]
        rows.extend(
            (
                SearchRow(ALIAS, "shared", 2, 20, 4),
                SearchRow(LIVE, "shared", 3, 30, 6),
                SearchRow(ROOT + "item-02/", "shared", 4, 40, 8),
                SearchRow(ROOT, "home", 100, 1000, 1),
            )
        )
        store_day(self.db, SearchDay(PROP, FIRST, tuple(rows), 1, "visible_exhausted"))
        store_day(
            self.db,
            SearchDay(
                PROP,
                THIRD,
                (
                    SearchRow(LIVE, "q01", 2, 20, 10),
                    SearchRow(ROOT + "item-60/", "extra", 5, 50, 4),
                ),
                1,
                "row_cap",
            ),
        )
        store_day(self.db, SearchDay(PROP, FOURTH, (), 1, "visible_exhausted"))
        store_day(
            self.db,
            SearchDay(
                "sc-domain:other.example",
                FIRST,
                (SearchRow(LIVE, "foreign", 1000, 1000, 1),),
                1,
                "visible_exhausted",
            ),
        )
        store_day(
            self.db,
            SearchDay(
                PROP,
                date(2026, 2, 1),
                (SearchRow(LIVE, "outside-period", 1000, 1000, 1),),
                1,
                "visible_exhausted",
            ),
        )

    def test_query_count_and_overlapping_cohort(self) -> None:
        self.populate()

        def selector(universe: PagePopulation) -> PagePopulation:
            items = universe.select(url_contains="ITEM-")
            overlap = universe.restrict(frozenset({LIVE}))
            return items.union(overlap)

        result = aggregate_cohort(
            self.dataset,
            FIRST,
            FOURTH,
            selector,
            group="query",
            sort="clicks",
        )
        self.assertEqual(result["population_count"], 60)
        self.assertEqual(result["total_count"], 62)
        self.assertEqual(len(result["items"]), 50)
        self.assertTrue(result["has_next"])
        shared = result["items"][0]
        self.assertEqual(shared["key"], "shared")
        self.assertEqual(shared["clicks"], 9)
        self.assertEqual(shared["impressions"], 90)
        self.assertAlmostEqual(shared["position"], 580 / 90)
        self.assertEqual(
            [row["key"] for row in result["items"][:4]],
            ["shared", "extra", "q01", "q02"],
        )
        tail = aggregate_cohort(
            self.dataset,
            FIRST,
            FOURTH,
            selector,
            group="query",
            sort="clicks",
            offset=50,
        )
        self.assertEqual(tail["total_count"], 62)
        self.assertEqual(len(tail["items"]), 12)
        self.assertFalse(tail["has_next"])
        keys = [row["key"] for row in result["items"] + tail["items"]]
        self.assertEqual(
            set(keys), {f"q{i:02}" for i in range(1, 61)} | {"shared", "extra"}
        )
        self.assertEqual(len(keys), len(set(keys)))
        beyond = aggregate_cohort(
            self.dataset,
            FIRST,
            FOURTH,
            selector,
            group="query",
            offset=100,
        )
        self.assertEqual(beyond["total_count"], 62)
        self.assertEqual(beyond["items"], [])

    def test_query_threshold_is_having_and_page_threshold_stays_in_cohort(self) -> None:
        self.populate()
        query_result = aggregate_cohort(
            self.dataset,
            FIRST,
            FOURTH,
            lambda universe: universe,
            group="query",
            sort="ctr",
            query_min_impressions=61,
        )
        with closing(sqlite3.connect(self.db)) as connection:
            expected = connection.execute(
                "SELECT query, SUM(clicks), SUM(impressions) "
                "FROM observation WHERE property=? AND day BETWEEN ? AND ? "
                "GROUP BY query HAVING SUM(impressions)>=? ORDER BY query",
                (PROP, FIRST.isoformat(), FOURTH.isoformat(), 61),
            ).fetchall()
        observed = sorted(
            (row["key"], row["clicks"], row["impressions"])
            for row in query_result["items"]
        )
        self.assertEqual(observed, expected)
        self.assertEqual(query_result["total_count"], len(expected))
        self.assertEqual({row[0] for row in expected}, {"home", "shared"})

        page_result = aggregate_cohort(
            self.dataset,
            FIRST,
            FOURTH,
            lambda universe: universe.select(min_impressions=61),
            group="query",
        )
        page_scoped_queries = {row["key"] for row in page_result["items"]}
        self.assertEqual(page_scoped_queries, {"home", "shared", "q01"})
        self.assertNotEqual(page_scoped_queries, {row[0] for row in expected})

    def test_days_and_totals_keep_coverage_and_scope(self) -> None:
        self.populate()

        def selector(universe: PagePopulation) -> PagePopulation:
            return universe.select(url_contains="item-")

        day = aggregate_cohort(self.dataset, FIRST, FOURTH, selector, group="day")
        self.assertEqual(day["total_count"], 2)
        self.assertEqual(day["population_count"], 60)
        self.assertEqual(day["requested_days"], 4)
        self.assertFalse(day["visible_coverage_complete"])
        self.assertEqual(
            [(row["day"], row["status"]) for row in day["coverage"]],
            [
                (FIRST.isoformat(), "visible_exhausted"),
                (THIRD.isoformat(), "row_cap"),
                (FOURTH.isoformat(), "visible_exhausted"),
            ],
        )
        self.assertEqual(
            [(r["key"], r["clicks"], r["impressions"]) for r in day["items"]],
            [(FIRST.isoformat(), 69, 690), (THIRD.isoformat(), 7, 70)],
        )
        total = aggregate_cohort(self.dataset, FIRST, FOURTH, selector, group="total")
        self.assertEqual(total["total_count"], 1)
        self.assertEqual(total["items"][0]["clicks"], 76)
        self.assertEqual(total["items"][0]["impressions"], 760)
        self.assertAlmostEqual(total["items"][0]["position"], (1200 + 580 + 400) / 760)
        raw = aggregate_cohort(
            self.dataset,
            FIRST,
            FOURTH,
            selector,
            group="total",
            identity_mode="raw",
        )
        self.assertEqual(raw["population_count"], 61)
        self.assertEqual(raw["items"], total["items"])

    def test_empty_and_foreign_snapshot(self) -> None:
        self.populate()
        for group in ("query", "day", "total"):
            with self.subTest(group=group):
                result = aggregate_cohort(
                    self.dataset,
                    FIRST,
                    FOURTH,
                    lambda universe: universe.restrict(
                        frozenset({ROOT + "item-unseen/"})
                    ),
                    group=group,
                )
                self.assertEqual(result["population_count"], 0)
                self.assertEqual(result["total_count"], 0)
                self.assertEqual(result["items"], [])
                self.assertFalse(result["has_next"])
        old = load_page_population(self.dataset, FIRST, FOURTH)
        with self.assertRaises(ValueError):
            aggregate_cohort(self.dataset, FIRST, FOURTH, lambda _: old, group="query")
        with self.assertRaises(ValueError):
            aggregate_cohort(self.dataset, FIRST, FOURTH, lambda _: None, group="query")
        for options in (
            {"group": "page"},
            {"group": "day", "limit": True},
            {"group": "query", "offset": -1},
            {"group": "day", "sort": "ctr"},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                aggregate_cohort(self.dataset, FIRST, FOURTH, lambda p: p, **options)

    def test_selection_and_aggregation_share_sqlite_snapshot(self) -> None:
        store_day(
            self.db,
            SearchDay(
                PROP, FIRST, (SearchRow(LIVE, "old", 2, 10, 2),), 1, "visible_exhausted"
            ),
        )
        with closing(sqlite3.connect(self.db)) as connection:
            self.assertEqual(
                connection.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal"
            )

        def select_and_update(universe: PagePopulation) -> PagePopulation:
            selected = universe.select(min_clicks=1)
            store_day(
                self.db,
                SearchDay(
                    PROP,
                    FIRST,
                    (SearchRow(LIVE, "new", 8, 10, 2),),
                    1,
                    "visible_exhausted",
                ),
            )
            return selected

        result = aggregate_cohort(
            self.dataset, FIRST, FIRST, select_and_update, group="query"
        )
        self.assertEqual(
            [(row["key"], row["clicks"]) for row in result["items"]], [("old", 2)]
        )
        fresh = aggregate_cohort(self.dataset, FIRST, FIRST, lambda p: p, group="query")
        self.assertEqual(
            [(row["key"], row["clicks"]) for row in fresh["items"]], [("new", 8)]
        )


if __name__ == "__main__":
    unittest.main()
