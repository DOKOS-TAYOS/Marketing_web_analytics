"""Synthetic desktop contracts; no display, models, real websites or credentials."""

import base64
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
from datetime import date
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from marketing_web_analytics.desktop import (_desktop_crawl_config, collect_search_console,
                                               create_desktop_demo, crawl_site, dataset_from_folder)
from marketing_web_analytics.transport import http_worker_command


class DesktopCoreTests(unittest.TestCase):
    def test_crawl_requires_explicit_authorization_and_https(self) -> None:
        invalid = (
            "", "http://example.com/", "ftp://example.com/", "https:example.com",
            "//example.com", "/example.com", "user:pass@example.com", "example.com:444",
            "https://user:pass@example.com/", "127.0.0.1", "localhost",
            "example.com/login", "example.com/?utm_source=test", "example.com/a b",
            "example.com\\\\other.example", "example.com@other.example", "https:///example.com",
        )
        with tempfile.TemporaryDirectory() as temporary, patch(
            "marketing_web_analytics.cli.run_crawl"
        ) as run, patch("socket.getaddrinfo") as resolve:
            root = Path(temporary) / "absent"
            for url, authorized in [("https://example.com/", False), ("example.com", False),
                                    *((value, True) for value in invalid)]:
                with self.subTest(url=url, authorized=authorized):
                    with self.assertRaises(ValueError):
                        crawl_site(url, root, authorized=authorized, cancel=Event())
                    self.assertFalse(root.exists())
            for url in invalid:
                with self.subTest(preflight=url), self.assertRaises(ValueError):
                    _desktop_crawl_config(url, root)
            run.assert_not_called()
            resolve.assert_not_called()
            self.assertFalse(root.exists())

    def test_crawl_preflight_normalizes_bare_domain_without_network_or_writes(self) -> None:
        with tempfile.TemporaryDirectory() as temporary, patch("socket.getaddrinfo") as resolve:
            root = Path(temporary) / "absent"
            for value, expected in (
                ("example.com", "https://example.com/"),
                ("  WWW.Example.com  ", "https://www.example.com/"),
                ("example.com:443/docs?page=2", "https://example.com/docs?page=2"),
                ("example.com?next=https://other.example/", "https://example.com/?next=https://other.example/"),
                ("HTTPS://Example.com/docs?page=2", "https://example.com/docs?page=2"),
            ):
                with self.subTest(value=value):
                    config = _desktop_crawl_config(value, root)
                    self.assertEqual(config.start_url, expected)
                    self.assertEqual(config.scope.additional_hosts, ())
                    self.assertEqual(config.scope.policy(config.start_url).allowed_hosts,
                                     frozenset((config.allowed_host,)))
                    self.assertFalse(root.exists())
            resolve.assert_not_called()

    def test_crawl_uses_existing_crawler_without_overwriting(self) -> None:
        with tempfile.TemporaryDirectory() as temporary, patch(
            "marketing_web_analytics.cli.run_crawl", return_value=1
        ) as run:
            root = Path(temporary)
            before = root / "existing.txt"
            before.write_text("keep", encoding="utf-8")
            cancel = Event()
            outputs = []
            for value in ("example.com/docs?page=2", "https://example.com/docs?page=2"):
                with self.subTest(value=value):
                    output, code = crawl_site(value, root, authorized=True, cancel=cancel)
                    config = run.call_args.args[0]
                    self.assertEqual(config.start_url, "https://example.com/docs?page=2")
                    self.assertEqual(config.output_directory, output)
                    self.assertEqual(config.limits.download_delay, 1.0)
                    self.assertTrue(config.limits.respect_robots_txt)
                    self.assertIn("/login", config.scope.exclude_paths)
                    self.assertIn("utm_source", config.scope.exclude_query_parameters)
                    self.assertEqual(run.call_args.args[1], cancel)
                    self.assertTrue(run.call_args.kwargs["publish_current"])
                    self.assertEqual(code, 1)
                    self.assertEqual(before.read_text(encoding="utf-8"), "keep")
                    self.assertTrue(output.is_dir())
                    self.assertEqual(output.parent, root)
                    outputs.append(output)
            self.assertNotEqual(*outputs)
            self.assertEqual(run.call_count, 2)
            cancel.set()
            output, code = crawl_site("example.com", root, authorized=True, cancel=cancel)
            self.assertEqual(code, 130)
            self.assertFalse(output.exists())
            self.assertEqual(run.call_count, 2)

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

    def test_collection_only_user_owned_desktop_and_matching_property(self) -> None:
        start, end = date(2026, 11, 1), date(2026, 11, 2)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            demo = create_desktop_demo(root)
            creds = root / "fixture.json"
            creds.write_text(json.dumps({"installed": {"client_id": "synthetic-client",
                "client_secret": "synthetic-secret", "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token"}}), encoding="utf-8")
            cancel = Event()
            before = (demo / "analytics.sqlite").read_bytes()
            with patch("marketing_web_analytics.gsc_process.run_worker", return_value=0) as run:
                for prop, auth in (("sc-domain:example.com", False), ("sc-domain:other.example", True),
                                   ("https://example.com.evil.example/", True), ("https://example.com/", True)):
                    with self.assertRaises(ValueError):
                        collect_search_console(demo, creds, prop, start, end, authorized=auth, cancel=cancel)
                self.assertFalse(run.called)
                self.assertEqual(collect_search_console(demo, creds, "sc-domain:example.com", start, end,
                                                       authorized=True, cancel=cancel), 0)
                args = run.call_args.args[0]
                self.assertIn("--confirm-authorized", args)
                self.assertIn("--resume", args)
                self.assertEqual(Path(args[args.index("--client-secrets") + 1]), creds.resolve())
                self.assertNotIn("synthetic-secret", args)
                self.assertIs(run.call_args.kwargs["cancel"], cancel)
                self.assertEqual((demo / "analytics.sqlite").read_bytes(), before)
                cancel.set()
                self.assertEqual(collect_search_console(demo, creds, "sc-domain:example.com", start, end,
                                                       authorized=True, cancel=cancel), 130)
                self.assertEqual(run.call_count, 1)

    def test_gsc_frozen_worker_route_and_completed_resume(self) -> None:
        from marketing_web_analytics.gsc_process import gsc_worker_command, wait_for_worker
        with patch.object(sys, "frozen", False, create=True):
            self.assertEqual(gsc_worker_command(["collect-gsc"]),
                             [sys.executable, "-m", "marketing_web_analytics._gsc_worker", "collect-gsc"])
        with patch.object(sys, "frozen", True, create=True):
            self.assertEqual(gsc_worker_command(["collect-gsc"]), [sys.executable, "--mwa-gsc-worker", "collect-gsc"])
        with tempfile.TemporaryDirectory() as temporary:
            demo = create_desktop_demo(Path(temporary))
            db = demo / "analytics.sqlite"
            previous = db.read_bytes()
            # Completed dates must never require credentials or Google connectivity.
            subprocess.run([sys.executable, "-m", "marketing_web_analytics.desktop", "--mwa-gsc-worker",
                            "collect-gsc", "--client-secrets", str(demo / "never-created.json"),
                            "--database", str(db), "--property", "sc-domain:example.com", "--start", "2026-11-01",
                            "--end", "2026-11-02", "--confirm-authorized", "--resume"], check=True, timeout=15)
            self.assertEqual(db.read_bytes(), previous)
        with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"]) as child:
            cancel = Event()
            cancel.set()
            self.assertEqual(wait_for_worker(child, cancel=cancel), 130)
            self.assertIsNotNone(child.poll())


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
