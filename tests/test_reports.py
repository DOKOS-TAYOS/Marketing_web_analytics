"""Offline historical and interoperable report regression tests."""

import csv
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

from marketing_web_analytics.analytics import store_day, summarize_pages
from marketing_web_analytics.cli import main
from marketing_web_analytics.graph import Page, build_graph, write_snapshot
from marketing_web_analytics.gsc import SearchDay, SearchRow
from marketing_web_analytics.reports import compare_snapshots, page_report, write_report


ROOT = "https://example.com/"
PROP = "sc-domain:example.com"
DAY = date(2026, 11, 1)


def graphs() -> tuple[dict, dict]:
    before = build_graph(ROOT, "before", [Page(ROOT, 200, title="Old"),
                         Page(ROOT+"gone", 200)], [(ROOT, ROOT+"gone"),
                         (ROOT, ROOT+"child")])
    after = build_graph(ROOT, "after", [Page(ROOT, 200, title="New"),
                        Page(ROOT+"child", 404)], [(ROOT, ROOT+"child"),
                        (ROOT, ROOT+"child"), (ROOT, ROOT+"new")])
    return before, after


class ReportTests(unittest.TestCase):
    def test_comparison_distinguishes_absence_observation_and_multiplicity(self) -> None:
        before, after = graphs()
        report = compare_snapshots(before, after)
        self.assertEqual(report["node_counts"],
                         {"only_before": 1, "only_after": 1, "changed": 2, "unchanged": 0})
        nodes = {item["url"]: item for item in report["node_changes"]}
        self.assertEqual(nodes[ROOT+"gone"]["change"], "only_before")
        self.assertIsNone(nodes[ROOT+"gone"]["after"])
        self.assertFalse(nodes[ROOT+"child"]["before"]["observed"])
        self.assertEqual(nodes[ROOT+"child"]["after"]["status"], 404)
        self.assertEqual(nodes[ROOT]["metadata_changes"]["title"],
                         {"before": "Old", "after": "New"})
        edges = {item["target"]: item for item in report["edge_changes"]}
        self.assertIsNone(edges[ROOT+"gone"]["after_count"])
        self.assertEqual(edges[ROOT+"child"]["change"], "count_changed")
        self.assertEqual(edges[ROOT+"child"]["after_count"], 2)

    def test_incompatible_scope_source_and_id_refused(self) -> None:
        for alter in (
            lambda graph: graph.update(crawl_id="before"),
            lambda graph: graph.update(allowed_hosts=["example.com", "www.example.com"]),
            lambda graph: graph.update(crawl={"source": "crawlseo"}),
            lambda graph: graph.update(crawl={"scope": {"exclude_paths": ["/private"]}}),
        ):
            before, after = graphs()
            alter(after)
            with self.assertRaises(ValueError):
                compare_snapshots(before, after)

    def test_limits_differ_without_inferred_deletion(self) -> None:
        before, after = graphs()
        before["crawl"] = {"scope": {}, "limits": {"max_pages": 10}}
        after["crawl"] = {"scope": {}, "limits": {"max_pages": 20}}
        result = compare_snapshots(before, after)
        self.assertTrue(result["recorded_route_scope_available"])
        self.assertFalse(result["recorded_limits_equal"])

    def test_page_export_preserves_unknown_zero_unmatched_and_privacy(self) -> None:
        graph = build_graph(ROOT, "report", [Page(ROOT, 200, title="=1+1")],
                            [(ROOT, ROOT+"unknown")])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            db = root/"data.sqlite"
            store_day(db, SearchDay(PROP, DAY, (SearchRow(ROOT, "private query", 0, 0, 0),
                SearchRow(ROOT+"outside", "private query", 2, 4, 5)), 1, "visible_exhausted"))
            summary = summarize_pages(db, PROP, DAY, DAY, include_details=True)
            result = page_report(graph, summary)
            rows = {row["url"]: row for row in result["pages"]}
            self.assertEqual(rows[ROOT]["impressions"], 0)
            self.assertIsNone(rows[ROOT]["ctr"])
            self.assertEqual(rows[ROOT+"unknown"]["analytics_status"], "no_returned_rows")
            self.assertIsNone(rows[ROOT+"unknown"]["clicks"])
            self.assertEqual(rows[ROOT+"outside"]["kind"], "analytics_only")
            self.assertIsNone(rows[ROOT+"outside"]["observed"])
            for format in ("json", "csv"):
                output = root/f"pages.{format}"
                write_report(output, result, format=format)
                self.assertNotIn("private query", output.read_text(encoding="utf-8"))
            with (root/"pages.csv").open(encoding="utf-8", newline="") as stream:
                exported = {row["url"]: row for row in csv.DictReader(stream)}
            self.assertEqual(exported[ROOT]["title"], "'=1+1")
            self.assertEqual(exported[ROOT]["impressions"], "0")
            self.assertEqual(exported[ROOT+"unknown"]["impressions"], "")
            self.assertEqual(exported[ROOT]["aggregation"], "byPage")
            raw = json.loads((root/"pages.json").read_text(encoding="utf-8"))
            self.assertEqual(raw["pages"][0]["title"], "=1+1")

    def test_redirect_chains_and_activity_exports(self) -> None:
        graph = build_graph(ROOT, "redirects",
            [Page(ROOT, 200), Page(ROOT+"a", 301), Page(ROOT+"b", 302),
             Page(ROOT+"c", 200), Page(ROOT+"d", 301), Page(ROOT+"e", 404),
             Page(ROOT+"unknown", 301), Page(ROOT+"standalone", 200)],
            [(ROOT, ROOT+"a"), (ROOT+"c", ROOT), (ROOT+"standalone", ROOT+"standalone")])
        graph["crawl"] = {"acquisitions": [{"redirects": [
            {"source": ROOT+a, "target": ROOT+b, "status": status}
            for a, b, status in (("a", "b", 301), ("b", "c", 302),
                                 ("d", "e", 301), ("unknown", "missing", 301))
        ]}]}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            db = root/"data.sqlite"
            store_day(db, SearchDay(PROP, DAY, (SearchRow(ROOT+"a", "q", 2, 4, 3),),
                                    1, "visible_exhausted"))
            day2 = date(2026, 11, 2)
            store_day(db, SearchDay(PROP, day2, (SearchRow(ROOT+"a", "q", 0, 5, 4),),
                                    1, "visible_exhausted"))
            result = page_report(graph, summarize_pages(db, PROP, DAY, day2))
            rows = {r["url"]: r for r in result["pages"]}
            self.assertEqual(rows[ROOT+"b"]["incoming_with_redirects"], 1)
            self.assertEqual(rows[ROOT+"b"]["outgoing_with_redirects"], 1)
            self.assertFalse(rows[ROOT+"a"]["isolated_with_redirects"])
            self.assertTrue(rows[ROOT+"d"]["isolated_with_redirects"])
            self.assertTrue(rows[ROOT+"standalone"]["isolated_with_redirects"])
            self.assertFalse(rows[ROOT+"unknown"]["redirect_component_complete"])
            self.assertEqual(result["redirect_audit"]["isolated_urls"], 3)
            self.assertEqual(rows[ROOT+"a"]["last_click_in_interval"], DAY.isoformat())
            self.assertEqual(rows[ROOT+"a"]["last_impression_in_interval"], day2.isoformat())
            self.assertIsNone(rows[ROOT+"c"]["last_click_in_interval"])
            write_report(root/"pages.csv", result, format="csv")
            for fmt in ("json", "csv"):
                output = root/("queries."+fmt)
                self.assertEqual(main(["export-queries", "--analytics-db", str(db),
                    "--property", PROP, "--start", DAY.isoformat(), "--end", day2.isoformat(),
                    "--output", str(output), "--format", fmt]), 0)
                if fmt == "json":
                    query = json.loads(output.read_text(encoding="utf-8"))["queries"][0]
                else:
                    with output.open(encoding="utf-8", newline="") as stream:
                        query = next(csv.DictReader(stream))
                self.assertEqual(query["last_recorded_in_interval"], day2.isoformat())
                self.assertEqual(query["query"], "q")

    def test_atomic_byte_limit_and_cli(self) -> None:
        before, after = graphs()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            old, new, output = root/"before.json", root/"after.json", root/"report.json"
            write_snapshot(old, before)
            write_snapshot(new, after)
            self.assertEqual(main(["compare-graphs", str(old), str(new),
                                   "--output", str(output)]), 0)
            original = output.read_bytes()
            with patch("marketing_web_analytics.reports.MAX_REPORT_BYTES", 10):
                self.assertEqual(main(["compare-graphs", str(old), str(new),
                                       "--output", str(output)]), 2)
            self.assertEqual(output.read_bytes(), original)
            self.assertEqual(main(["export-pages", str(old), "--output", str(old)]), 2)
            self.assertEqual(main(["export-pages", str(old), "--output", str(output),
                                   "--format", "json"]), 0)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8"))["kind"], "page_report")
