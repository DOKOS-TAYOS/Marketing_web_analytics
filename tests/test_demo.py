import json
import tempfile
import unittest
from pathlib import Path

from marketing_web_analytics.cli import main
from marketing_web_analytics.snapshot import load_snapshot
from marketing_web_analytics.opportunities import review_signals


class DemoTests(unittest.TestCase):
    def test_complete_offline_demo_and_no_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root) / "demo"
            self.assertEqual(main(["demo", "--output", str(directory)]), 0)
            graph = load_snapshot(directory / "graph.json")
            document = (directory / "viewer.html").read_text(encoding="utf-8")
            payload = json.loads(document.split('id="graph-data">', 1)[1].split("</script>", 1)[0])
            self.assertEqual(graph["coverage"], {"observed": 5, "discovered": 6})
            self.assertEqual(payload["analytics"]["unmatched_count"], 1)
            self.assertEqual({s["kind"] for s in payload["signals"]},
                             {"linked_error", "not_reached", "review_ctr"})
            self.assertEqual(main(["demo", "--output", str(directory)]), 2)
            self.assertEqual((directory / "viewer.html").read_text(encoding="utf-8"), document)

    def test_partial_coverage_suppresses_ctr_signal(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root) / "demo"
            self.assertEqual(main(["demo", "--output", str(directory)]), 0)
            graph = load_snapshot(directory / "graph.json")
            document = (directory / "viewer.html").read_text(encoding="utf-8")
            data = json.loads(document.split('id="graph-data">', 1)[1].split("</script>", 1)[0])
            analytics = data["analytics"]
            analytics["coverage"][0]["status"] = "row_cap"
            self.assertNotIn("review_ctr", {s["kind"] for s in review_signals(graph, analytics)})
