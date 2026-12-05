import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from marketing_web_analytics.graph import Page, build_graph
from marketing_web_analytics.snapshot import load_snapshot, validate_snapshot


ROOT = "https://example.com/"


class SnapshotTests(unittest.TestCase):
    def fixture(self) -> dict:
        return build_graph(ROOT, "fixture", [Page(ROOT, 200, title="Home")],
                           [(ROOT, ROOT + "a"), (ROOT, ROOT + "a")])

    def test_roundtrip_and_legacy_host_scope(self) -> None:
        graph = self.fixture()
        graph.pop("allowed_hosts")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "graph.json"
            path.write_text(json.dumps(graph), encoding="utf-8")
            self.assertEqual(load_snapshot(path), graph)

    def test_reject_inconsistent_structure(self) -> None:
        for field in ("id", "depth", "observed", "url"):
            graph = self.fixture()
            graph["nodes"][0][field] = "invalid"
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_snapshot(graph)
        graph = self.fixture()
        for bad in (True, 0, -1):
            candidate = copy.deepcopy(graph)
            candidate["edges"][0]["count"] = bad
            with self.assertRaises(ValueError):
                validate_snapshot(candidate)
        graph["coverage"]["observed"] = 0
        with self.assertRaises(ValueError):
            validate_snapshot(graph)

    def test_duplicate_edges_and_unobserved_sources(self) -> None:
        graph = self.fixture()
        graph["edges"].append(graph["edges"][0].copy())
        with self.assertRaises(ValueError):
            validate_snapshot(graph)
        graph = self.fixture()
        graph["edges"][0]["source"] = graph["edges"][0]["target"]
        with self.assertRaises(ValueError):
            validate_snapshot(graph)

    def test_shortest_depths_with_cycles_and_alternative_paths(self) -> None:
        a, b, target, orphan = (ROOT + name for name in ("a", "b", "target", "orphan"))
        graph = build_graph(ROOT, "paths", [Page(url, 200) for url in (ROOT, a, b, target, orphan)],
                            [(ROOT, a), (a, b), (b, target), (ROOT, target),
                             (target, ROOT), (orphan, b)])
        self.assertEqual(validate_snapshot(graph), graph)
        depths = {node["url"]: node["depth"] for node in graph["nodes"]}
        self.assertEqual(depths, {ROOT: 0, a: 1, b: 2, target: 1, orphan: None})
        next(node for node in graph["nodes"] if node["url"] == target)["depth"] = 3
        with self.assertRaisesRegex(ValueError, "Graph depth does not match"):
            validate_snapshot(graph)

    def test_json_limits_and_duplicate_keys(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "graph.json"
            for content in ('{"schema_version":1,"schema_version":1}', '{"x":NaN}'):
                path.write_text(content, encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_snapshot(path)
            path.write_bytes(b"\xff")
            with self.assertRaisesRegex(ValueError, "Invalid snapshot encoding or nesting"):
                load_snapshot(path)
            path.write_bytes(b"x" * 100)
            with patch("marketing_web_analytics.snapshot.MAX_SNAPSHOT_BYTES", 10):
                with self.assertRaises(ValueError):
                    load_snapshot(path)
