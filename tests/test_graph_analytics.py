"""Structural analytical plans: synthetic graph, independent expected results."""

from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from marketing_web_analytics.graph import Page, build_graph, write_snapshot
from marketing_web_analytics.server.analytical_plan import compile_plan, parse_plan
from marketing_web_analytics.server.settings import Dataset

ROOT = "https://example.com/"
LIVE = ROOT + "product/"
ALIAS = ROOT + "product"
TEMP = ROOT + "temporary"
MISSING = ROOT + "missing"
CONFLICT = ROOT + "conflict"
DEAD = ROOT + "gone"
PENDING = ROOT + "pending"
DAY = date(2026, 1, 1)


class GraphPlanTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        path = Path(temporary.name) / "graph.json"
        self.dataset = Dataset("demo", "Demo", path, None, None)
        leaves = [ROOT + f"leaf-{i:02}" for i in range(65)]
        pages = [
            Page(ROOT, 200, "Home"),
            Page(LIVE, 200, "Product", canonical=LIVE),
            Page(ALIAS, 301), Page(TEMP, 302), Page(MISSING, 308),
            Page(CONFLICT, 307), Page(DEAD, 404),
            Page(ROOT + "forbidden", 403), Page(ROOT + "not-modified", 304),
            *[Page(url, 200) for url in leaves],
        ]
        links = [(ROOT, url) for url in leaves]
        links += [(url, ROOT) for url in leaves[:3]]
        links += [(ROOT, ROOT), (ROOT, DEAD), (ROOT, DEAD), (ROOT, ALIAS),
                  (ROOT, LIVE), (LIVE, DEAD), (ROOT, PENDING)]
        self.graph = build_graph(ROOT, "structural-fixture", pages, links)
        records = [
            (ALIAS, LIVE, 301), (ALIAS, LIVE, 301),
            (TEMP, ROOT + "outside-graph", 302),
            (CONFLICT, LIVE, 307), (CONFLICT, DEAD, 307),
            (MISSING, None, 308),
        ]
        self.graph["crawl"] = {"complete": False, "acquisitions": [
            {"redirects": [{"source": source, "target": target, "status": status}]}
            for source, target, status in records
        ]}
        write_snapshot(path, self.graph)

    def run_plan(self, value: dict, mode: str = "raw") -> dict:
        return compile_plan(parse_plan(value)).execute(
            self.dataset, DAY, DAY, identity_mode=mode,
        )

    def test_raw_status_inventory_and_broken_hyperlinks(self) -> None:
        result = self.run_plan({"operation": "count", "entity": "graph_url", "statuses": [404, 410]})
        self.assertEqual(result["value"], 1)
        self.assertEqual(result["scope_kind"], "crawl_snapshot")
        self.assertNotIn("start", result)
        self.assertFalse(result["crawl_reported_complete"])
        redirects = self.run_plan({
            "operation": "count", "entity": "graph_url", "statuses": [301, 302, 303, 307, 308],
        })
        self.assertEqual(redirects["value"], 4)
        self.assertEqual(self.run_plan({
            "operation": "count", "entity": "graph_url", "observed": False,
        })["value"], 1)
        broken = self.run_plan({
            "operation": "list", "entity": "hyperlink", "statuses": [404, 410], "limit": 1,
        })
        self.assertEqual(broken["total_count"], 2)
        self.assertTrue(broken["has_next"])
        self.assertEqual(broken["items"], [{
            "source": ROOT, "target": DEAD, "occurrences": 2, "target_status": 404,
        }])
        self.assertEqual(self.run_plan({
            "operation": "count", "entity": "hyperlink", "statuses": [404],
            "root": DEAD, "direction": "incoming",
        })["value"], 2)

    def test_neighbor_counts_ignore_preview_and_deduplicate(self) -> None:
        query = {"entity": "neighbor", "root": ROOT, "direction": "both"}
        self.assertEqual(self.run_plan({**query, "operation": "count"})["value"], 69)
        first = self.run_plan({**query, "operation": "list", "limit": 50})
        tail = self.run_plan({**query, "operation": "list", "limit": 50, "offset": 50})
        self.assertEqual(first["total_count"], 69)
        self.assertTrue(first["has_next"])
        self.assertFalse(tail["has_next"])
        keys = [row["key"] for row in first["items"] + tail["items"]]
        expected = {ROOT + f"leaf-{i:02}" for i in range(65)} | {DEAD, ALIAS, LIVE, PENDING}
        self.assertEqual(keys, sorted(expected))
        self.assertEqual(self.run_plan({
            **query, "operation": "count", "direction": "incoming",
        })["value"], 3)
        logical = self.run_plan({**query, "operation": "count"}, mode="logical")
        self.assertEqual(logical["value"], 68)
        self.assertEqual(self.run_plan({
            "operation": "count", "entity": "neighbor", "root": ALIAS, "direction": "outgoing",
        }, mode="logical")["value"], 1)

    def test_two_way_neighbors_aliases_and_repeated_links(self) -> None:
        # A redirect alias and its target contribute one logical endpoint.
        # A bidirectional neighbor still contributes two directed pairs.
        graph = build_graph(
            ROOT,
            "three-vertices",
            [Page(ROOT, 200), Page(LIVE, 200), Page(ALIAS, 301)],
            [(ROOT, LIVE), (ROOT, LIVE), (ROOT, ALIAS), (LIVE, ROOT), (ROOT, ROOT)],
        )
        graph["crawl"] = {
            "acquisitions": [
                {"redirects": [{"source": ALIAS, "target": LIVE, "status": 301}]}
            ]
        }
        write_snapshot(self.dataset.graph, graph)
        neighbors = {"entity": "neighbor", "root": ROOT, "direction": "both"}
        self.assertEqual(self.run_plan({**neighbors, "operation": "count"})["value"], 2)
        self.assertEqual(
            self.run_plan({**neighbors, "operation": "count"}, mode="logical")["value"],
            1,
        )
        self.assertEqual(
            self.run_plan(
                {**neighbors, "operation": "count", "entity": "hyperlink"},
                mode="logical",
            )["value"],
            3,
        )
        listed = self.run_plan(
            {**neighbors, "operation": "list", "limit": 1}, mode="logical"
        )
        self.assertEqual(
            listed["items"], [{"key": LIVE, "status": 200, "observed": True}]
        )
        self.assertFalse(listed["has_next"])

    def test_redirect_sources_hops_and_unresolved_destinations(self) -> None:
        sources = self.run_plan({"operation": "list", "entity": "redirect_source", "limit": 20})
        self.assertEqual(sources["total_count"], 4)
        by_url = {row["key"]: row for row in sources["items"]}
        self.assertEqual(by_url[ALIAS]["direct_target"], LIVE)
        self.assertEqual(by_url[MISSING]["destination_state"], "missing")
        self.assertIsNone(by_url[MISSING]["direct_target"])
        self.assertEqual(by_url[CONFLICT]["destination_state"], "conflicting")
        self.assertEqual(by_url[CONFLICT]["target_count"], 2)
        self.assertIsNone(by_url[CONFLICT]["direct_target"])
        self.assertEqual(sources["invalid_redirect_records"], 1)
        hops = self.run_plan({"operation": "list", "entity": "redirect_hop", "limit": 20})
        self.assertEqual(hops["total_count"], 4)
        self.assertEqual(
            {(row["source"], row["target"], row["status"]) for row in hops["items"]},
            {(ALIAS, LIVE, 301), (TEMP, ROOT + "outside-graph", 302),
             (CONFLICT, LIVE, 307), (CONFLICT, DEAD, 307)},
        )
        external = self.run_plan({
            "operation": "list", "entity": "redirect_hop", "root": TEMP, "limit": 10,
        })
        self.assertFalse(external["items"][0]["target_in_graph"])
        self.assertEqual(self.run_plan({
            "operation": "count", "entity": "redirect_hop", "root": ALIAS,
        })["value"], 1)

    def test_missing_diagnostics_are_not_zero_redirects(self) -> None:
        del self.graph["crawl"]
        write_snapshot(self.dataset.graph, self.graph)
        result = self.run_plan({"operation": "count", "entity": "redirect_hop"})
        self.assertIsNone(result["value"])
        self.assertFalse(result["redirect_diagnostics_available"])
        self.assertEqual(self.run_plan({"operation": "count", "entity": "redirect_source"})["value"], 4)

    def test_reject_invalid_intent_and_identity_before_data_access(self) -> None:
        base = {"operation": "count", "entity": "graph_url"}
        invalid = [
            {**base, "operation": "rank"}, {**base, "statuses": [True]},
            {**base, "statuses": [99]}, {**base, "statuses": "404"},
            {**base, "observed": 1}, {**base, "limit": 1},
            {**base, "any_of": [{}]}, {**base, "sql": "SELECT 1"},
            {**base, "identity_mode": "raw"}, {**base, "dataset": "other"},
            {**base, "entity": "neighbor"},
            {**base, "entity": "neighbor", "root": ROOT, "direction": "sideways"},
            {**base, "entity": "hyperlink", "root": ROOT},
            {**base, "entity": "redirect_source", "direction": "incoming"},
            {**base, "entity": "redirect_hop", "statuses": [301]},
            {**base, "entity": "redirect_hop", "root": "file:///tmp/x"},
            {**base, "operation": "list", "limit": 501},
        ]
        with patch("marketing_web_analytics.server.graph_analytics.graph_data") as load:
            for value in invalid:
                with self.subTest(value=value), self.assertRaises(ValueError):
                    compile_plan(parse_plan(value))
            for value in (
                {**base, "statuses": [404]}, {"operation": "count", "entity": "redirect_source"},
            ):
                with self.assertRaises(ValueError):
                    self.run_plan(value, mode="logical")
            load.assert_not_called()
        with self.assertRaises(ValueError):
            self.run_plan({
                "operation": "count", "entity": "neighbor",
                "root": "https://other.example/", "direction": "both",
            })


if __name__ == "__main__":
    unittest.main()
