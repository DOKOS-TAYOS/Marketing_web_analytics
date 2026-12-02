"""Opt-in real Chromium smoke test using only a synthetic local file."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from marketing_web_analytics.graph import Page, build_graph
from marketing_web_analytics.viewer import render_viewer


@unittest.skipUnless(os.environ.get("MWA_REQUIRE_BROWSER") == "1",
                     "Enable with MWA_REQUIRE_BROWSER=1")
class BrowserTests(unittest.TestCase):
    def test_file_url_renders_rows_details_and_svg(self) -> None:
        browser = shutil.which("google-chrome") or shutil.which("chromium")
        self.assertIsNotNone(browser, "Chromium executable required")
        root = "https://example.com/"
        graph = build_graph(root, "browser-fixture",
                            [Page(root, 200, title="Synthetic home")],
                            [(root, root + "child")])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "viewer.html"
            path.write_text(render_viewer(graph), encoding="utf-8", newline="\n")
            result = subprocess.run(
                [browser, "--headless", "--disable-background-networking",
                 "--disable-component-update", "--no-first-run",
                 "--no-default-browser-check",
                 "--user-data-dir=" + str(Path(directory) / "profile"),
                 "--dump-dom", path.as_uri()],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=40, check=True,
            )
        self.assertIn('<tbody id="rows"><tr', result.stdout)
        self.assertIn("Title: Synthetic home", result.stdout)
        self.assertIn('marker-end="url(#arrow)"', result.stdout)
        self.assertIn("https://example.com/child", result.stdout)
