"""Synthetic desktop contracts; no display, models, real websites or credentials."""

import base64
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from marketing_web_analytics.desktop import create_desktop_demo, crawl_site, dataset_from_folder
from marketing_web_analytics.transport import http_worker_command


class DesktopCoreTests(unittest.TestCase):
    def test_crawl_requires_explicit_authorization_and_https(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "absent"
            for url, authorized in (("https://example.com/", False), ("http://example.com/", True)):
                with self.assertRaises(ValueError):
                    crawl_site(url, root, authorized=authorized, cancel=Event())
                self.assertFalse(root.exists())

    def test_crawl_uses_existing_crawler_without_overwriting(self) -> None:
        with tempfile.TemporaryDirectory() as temporary, patch(
            "marketing_web_analytics.cli.run_crawl", return_value=1
        ) as run:
            root = Path(temporary)
            before = root / "existing.txt"
            before.write_text("keep", encoding="utf-8")
            cancel = Event()
            output, code = crawl_site("https://example.com/", root, authorized=True, cancel=cancel)
            config = run.call_args.args[0]
            self.assertEqual(config.output_directory, output)
            self.assertEqual(config.limits.download_delay, 1.0)
            self.assertTrue(config.limits.respect_robots_txt)
            self.assertIn("/login", config.scope.exclude_paths)
            self.assertEqual(run.call_args.args[1], cancel)
            self.assertTrue(run.call_args.kwargs["publish_current"])
            self.assertEqual(code, 1)
            self.assertEqual(before.read_text(encoding="utf-8"), "keep")
            self.assertTrue(output.is_dir())
            self.assertEqual(output.parent, root)

    def test_demo_isolated_and_fresh(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = create_desktop_demo(root)
            original = (first / "graph.json").read_bytes()
            second = create_desktop_demo(root)
            self.assertNotEqual(first, second)
            self.assertEqual((first / "graph.json").read_bytes(), original)
            self.assertTrue((second / "analytics.sqlite").is_file())

    def test_http_worker_route_and_source_worker(self) -> None:
        with patch.object(sys, "frozen", False, create=True):
            self.assertEqual(http_worker_command(), [sys.executable, "-m", "marketing_web_analytics._http_worker"])
        with patch.object(sys, "frozen", True, create=True):
            self.assertEqual(http_worker_command(), [sys.executable, "--mwa-http-worker"])
        # Reject a prohibited literal-IP seed before any DNS or HTTP call.
        payload = json.dumps({"seed": "https://127.0.0.1/", "url": "https://127.0.0.1/"})
        completed = subprocess.run([sys.executable, "-m", "marketing_web_analytics.desktop",
                                    "--mwa-http-worker"], input=payload, text=True, capture_output=True,
                                   timeout=15, check=True)
        self.assertEqual(json.loads(completed.stdout), {"error": "policy"})


@unittest.skipUnless(importlib.util.find_spec("fastapi") and importlib.util.find_spec("uvicorn"),
                     "optional server dependencies not installed")
class DesktopPanelTests(unittest.TestCase):
    def test_authenticated_loopback_panel_no_models_and_restart(self) -> None:
        from marketing_web_analytics.desktop import LocalServer

        with tempfile.TemporaryDirectory() as temporary:
            folder = create_desktop_demo(Path(temporary))
            graph = folder / "graph.json"
            db = folder / "analytics.sqlite"
            before = graph.read_bytes(), db.read_bytes()
            dataset = dataset_from_folder(folder)
            self.assertEqual(dataset.property, "sc-domain:example.com")
            opener = build_opener(ProxyHandler({}))
            with patch.dict(os.environ, {"OPENAI_API_KEY": "unused-synthetic", "MWA_OPERATOR_PASSWORD": "ignored"}):
                server = LocalServer(dataset)
                password = server.password
                address = server.address
                try:
                    self.assertTrue(address.startswith("http://127.0.0.1:"))
                    self.assertTrue(server.running)
                    self.assertNotEqual(password, "ignored")
                    with self.assertRaises(HTTPError) as unused:
                        opener.open(address, timeout=5)
                    self.assertEqual(unused.exception.code, 401)
                    unused.exception.close()
                    auth = "Basic " + base64.b64encode(f"operator:{password}".encode()).decode()
                    for endpoint in ("", "assets/viewer.js", "api/v1/sites", "api/v1/sites/local/graph"):
                        with opener.open(Request(address + endpoint, headers={"Authorization": auth}), timeout=5) as response:
                            self.assertEqual(response.status, 200)
                            self.assertTrue(response.read())
                    with opener.open(Request(address + "api/v1/analysis/config", headers={"Authorization": auth}), timeout=5) as response:
                        self.assertEqual(json.load(response), {"enabled": False})
                    with self.assertRaises(HTTPError) as denied:
                        opener.open(Request(address, headers={"Authorization": auth, "Host": "not-local.example"}), timeout=5)
                    self.assertEqual(denied.exception.code, 400)
                    denied.exception.close()
                finally:
                    server.stop()
                self.assertFalse(server.running)
                second = LocalServer(dataset)
                try:
                    self.assertNotEqual(second.password, password)
                finally:
                    second.stop()
            self.assertEqual((graph.read_bytes(), db.read_bytes()), before)

    def test_graph_only_folder(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            demo = create_desktop_demo(Path(temporary))
            (demo / "analytics.sqlite").unlink()
            dataset = dataset_from_folder(demo)
            self.assertIsNone(dataset.database)
            self.assertIsNone(dataset.property)


if __name__ == "__main__":
    unittest.main()
