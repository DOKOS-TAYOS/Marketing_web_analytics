"""A reproducible offline workflow with completion and integrity evidence."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from marketing_web_analytics.bundle import create_bundle, verify_bundle
from marketing_web_analytics.cli import main
from marketing_web_analytics.demo import create_demo
from marketing_web_analytics.graph import Page, build_graph, write_snapshot


class BundleTests(unittest.TestCase):
    def test_complete_cli_bundle_with_analytics_and_baseline(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            demo = root/"demo"
            create_demo(demo)
            baseline = root/"before.json"
            write_snapshot(baseline, build_graph("https://example.com/", "baseline",
                                                [Page("https://example.com/", 200)], []))
            output = root/"report"
            args = ["report-bundle", str(demo/"graph.json"), "--output", str(output),
                    "--baseline", str(baseline), "--analytics-db", str(demo/"analytics.sqlite"),
                    "--property", "sc-domain:example.com", "--start", "2026-11-01",
                    "--end", "2026-11-02"]
            self.assertEqual(main(args), 0)
            manifest = verify_bundle(output)
            self.assertEqual(set(manifest["artifacts"]), {"graph.json", "viewer.html",
                             "pages.csv", "pages.json", "comparison.json"})
            self.assertFalse(manifest["contains_query_details"])
            self.assertFalse((output/"analytics.sqlite").exists())
            self.assertNotIn("example product", (output/"viewer.html").read_text(encoding="utf-8"))
            self.assertEqual(main(["verify-bundle", str(output)]), 0)
            previous = (output/"manifest.json").read_bytes()
            self.assertEqual(main(args), 2)
            self.assertEqual((output/"manifest.json").read_bytes(), previous)
            with (output/"pages.csv").open("a", encoding="utf-8") as stream:
                stream.write("changed")
            self.assertEqual(main(["verify-bundle", str(output)]), 2)

    def test_failed_generation_does_not_publish_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            graph = root/"graph.json"
            write_snapshot(graph, build_graph("https://example.com/", "fixture",
                                             [Page("https://example.com/", 200)], []))
            output = root/"report"
            with patch("marketing_web_analytics.bundle.export_viewer", side_effect=OSError):
                with self.assertRaises(OSError):
                    create_bundle(graph, output)
            self.assertFalse((output/"manifest.json").exists())
            self.assertFalse(output.exists())
            self.assertTrue(graph.exists())

    def test_manifest_cannot_reference_arbitrary_paths(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            graph = root/"graph.json"
            write_snapshot(graph, build_graph("https://example.com/", "fixture",
                                             [Page("https://example.com/", 200)], []))
            output = root/"report"
            manifest = create_bundle(graph, output)
            manifest["artifacts"]["../graph.json"] = manifest["artifacts"]["graph.json"]
            (output/"manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaises(ValueError):
                verify_bundle(output)
