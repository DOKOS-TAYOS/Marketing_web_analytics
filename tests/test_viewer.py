import base64
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from marketing_web_analytics.cli import main
from marketing_web_analytics.graph import Page, build_graph
from marketing_web_analytics.viewer import export_viewer, render_viewer


ROOT = "https://example.com/"


class ViewerTests(unittest.TestCase):
    def fixture(self) -> dict:
        return build_graph(ROOT, "fixture", [Page(ROOT, 200,
            title='</script><img src=x onerror=alert(1)>')],
            [(ROOT, ROOT + "a")])

    def test_inert_payload_and_csp(self) -> None:
        html = render_viewer(self.fixture())
        self.assertNotIn("<img src=x", html)
        self.assertNotIn("__GRAPH_JSON__", html)
        payload = html.split('id="graph-data">', 1)[1].split("</script>", 1)[0]
        self.assertEqual(json.loads(payload)["nodes"][0]["title"],
                         '</script><img src=x onerror=alert(1)>')
        for tag in ("style", "script"):
            code = html.split("<" + tag + ">", 1)[1].split("</" + tag + ">", 1)[0]
            digest = base64.b64encode(hashlib.sha256(code.encode()).digest()).decode()
            self.assertIn("'sha256-" + digest + "'", html)
        self.assertNotIn("innerHTML", html)
        self.assertNotIn("fetch(", html)

    def test_cli_and_atomic_destination(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "graph.json"
            target = Path(directory) / "viewer.html"
            source.write_text(json.dumps(self.fixture()), encoding="utf-8")
            self.assertEqual(main(["validate-graph", str(source)]), 0)
            self.assertEqual(main(["render-graph", str(source), "--output", str(target)]), 0)
            original = target.read_bytes()
            with self.assertRaises(ValueError):
                export_viewer(source, source)
            source.write_text("{}", encoding="utf-8")
            with self.assertRaises(ValueError):
                export_viewer(source, target)
            self.assertEqual(target.read_bytes(), original)
