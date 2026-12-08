"""Web acquisition permission, command and workspace lock contracts."""
import importlib.util
import os
import subprocess
import sys
from time import monotonic, sleep
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch, Mock

from marketing_web_analytics.acquisition_lock import acquisition_lock
from marketing_web_analytics.workspace import load_workspace

CONFIG = """
[server]
data_root = "data"
hosts = ["testserver"]
username = "operator"
[acquisition]
enabled = true
[search_console]
client_secrets = "private/client.json"
[[sites]]
id = "alpha"
label = "Alpha"
start_url = "https://example.com/"
property = "sc-domain:example.com"
"""

OPTIONAL = all(importlib.util.find_spec(name) is not None
               for name in ("fastapi", "httpx", "pydantic"))


class AcquisitionLockTests(unittest.TestCase):
    def test_workspace_lock_across_processes(self) -> None:
        with TemporaryDirectory() as root:
            code = ("from pathlib import Path; import sys; "
                    "from marketing_web_analytics.acquisition_lock import acquisition_lock; "
                    "lock=acquisition_lock(Path(sys.argv[1])); lock.__enter__()")
            args = [sys.executable, "-c", code, root]
            with acquisition_lock(Path(root)):
                result = subprocess.run(args, capture_output=True, timeout=30)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b"Another workspace acquisition", result.stderr)
            result = subprocess.run(args, capture_output=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))

    def test_workspace_opt_in_requires_boolean(self) -> None:
        with TemporaryDirectory() as root:
            path = Path(root) / "config.toml"
            path.write_text(CONFIG, encoding="utf-8")
            self.assertIs(load_workspace(path).raw["acquisition"]["enabled"], True)
            path.write_text(CONFIG.replace("enabled = true", 'enabled = "true"'), encoding="utf-8")
            with self.assertRaises(ValueError):
                load_workspace(path)


@unittest.skipUnless(OPTIONAL, "Install server and ai extras")
class AcquisitionHTTPTests(unittest.TestCase):
    def setUp(self) -> None:
        from marketing_web_analytics.server.acquisition_api import AcquisitionManager
        from marketing_web_analytics.server.app import create_app
        from marketing_web_analytics.server.settings import Dataset, Settings
        from fastapi.testclient import TestClient

        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.path = root / "config.toml"
        self.path.write_text(CONFIG, encoding="utf-8")
        self.workspace = load_workspace(self.path)
        self.manager = AcquisitionManager(self.workspace, ("alpha",))
        self.settings = Settings((Dataset("alpha", "Alpha", root / "graph.json",
                                  None, None),), ("testserver",), "operator", "x" * 24)
        self.client = TestClient(create_app(self.settings))
        self.auth = ("operator", "x" * 24)
        self.headers = {"X-MWA-Request": "acquisition"}
        self.body = {"site_id": "alpha", "kind": "crawl", "confirm_authorized": True}

    def test_disabled_default(self) -> None:
        self.assertEqual(self.client.get("/api/v1/acquisition").status_code, 401)
        self.assertEqual(self.client.get("/api/v1/acquisition", auth=self.auth).json(),
                         {"enabled": False, "sites": {}, "job": None})
        self.assertEqual(self.client.post("/api/v1/acquisition", auth=self.auth,
                         headers=self.headers, json=self.body).status_code, 403)

    def test_start_validate_poll_and_no_injected_arguments(self) -> None:
        from dataclasses import replace
        from marketing_web_analytics.server.app import create_app
        from fastapi.testclient import TestClient

        process = Mock()
        process.poll.return_value = None
        with patch("marketing_web_analytics.server.acquisition_api.subprocess.Popen",
                   return_value=process) as launch:
            client = TestClient(create_app(replace(self.settings, acquisition_workspace=self.workspace)))
            path = "/api/v1/acquisition"
            self.assertEqual(client.post(path, headers=self.headers, json=self.body).status_code, 401)
            self.assertEqual(client.post(path, auth=self.auth, json=self.body).status_code, 403)
            self.assertEqual(client.post(path, auth=self.auth,
                             headers={**self.headers, "Origin": "https://evil.example"},
                             json=self.body).status_code, 403)
            for bad in ({**self.body, "confirm_authorized": False},
                        {**self.body, "command": "evil"},
                        {**self.body, "kind": "shell"}):
                self.assertEqual(client.post(path, auth=self.auth, headers=self.headers,
                                             json=bad).status_code, 400)
            for bad in ({**self.body, "site_id": "../other"},
                        {**self.body, "kind": "collect"}):
                self.assertEqual(client.post(path, auth=self.auth, headers=self.headers,
                                             json=bad).status_code, 403)
            launch.assert_not_called()
            response = client.post(path, auth=self.auth, headers=self.headers, json=self.body)
            self.assertEqual(response.status_code, 202)
            job = response.json()
            self.assertEqual(job["state"], "running")
            self.assertEqual(launch.call_args.args[0],
                [sys.executable, "-m", "marketing_web_analytics._acquisition_worker",
                 "crawl", "--config", str(self.workspace.path), "--site", "alpha",
                 "--confirm-authorized"])
            self.assertNotIn("OPENAI_API_KEY", launch.call_args.kwargs["env"])
            self.assertEqual(client.post(path, auth=self.auth, headers=self.headers,
                                         json=self.body).status_code, 409)
            launch.assert_called_once()
            self.assertEqual(client.get(path, auth=self.auth).json()["job"], job)
            process.poll.return_value = 1
            status = client.get(path, auth=self.auth).json()["job"]
            self.assertEqual(status["state"], "partial")
            self.assertEqual(status["exit_code"], 1)
            self.path.write_text(CONFIG.replace("Alpha", "Changed"), encoding="utf-8")
            self.assertEqual(client.post(path, auth=self.auth, headers=self.headers,
                                         json=self.body).status_code, 409)

    def test_cancel_reaps_child_and_allows_restart(self) -> None:
        from marketing_web_analytics.server.acquisition_api import AcquisitionRequest
        from fastapi import HTTPException
        process = Mock()
        process.poll.return_value = None
        def stopped(*args, **kwargs):
            process.poll.return_value = 130
            return 130
        process.wait.side_effect = stopped
        with patch("marketing_web_analytics.server.acquisition_api.subprocess.Popen",
                   return_value=process):
            first = self.manager.start(AcquisitionRequest(**self.body))
            with self.assertRaises(HTTPException):
                self.manager.start(AcquisitionRequest(site_id="alpha", kind="cancel",
                                   job_id="a" * 32, confirm_authorized=True))
            self.assertIsNotNone(self.manager._process)
            cancelled = self.manager.start(AcquisitionRequest(site_id="alpha", kind="cancel",
                                           job_id=first["id"], confirm_authorized=True))
            self.assertEqual(cancelled["state"], "cancelled")
            self.assertIsNone(self.manager._process)
            process.poll.return_value = None
            second = self.manager.start(AcquisitionRequest(**self.body))
            self.assertNotEqual(first["id"], second["id"])
            self.manager._expire(first["id"])
            self.assertIsNotNone(self.manager._process)
            self.manager._expire(second["id"])
            self.assertEqual(self.manager.status()["job"]["state"], "timed_out")
            self.assertIsNone(self.manager._process)

    def test_cancel_real_child_releases_workspace_lock(self) -> None:
        from marketing_web_analytics.server.acquisition_api import AcquisitionRequest
        ready = self.workspace.root / "ready"
        self.workspace.root.mkdir()
        code = ("from pathlib import Path; import sys,time; "
                "from marketing_web_analytics.acquisition_lock import acquisition_lock; "
                "lock=acquisition_lock(Path(sys.argv[1])); lock.__enter__(); "
                "Path(sys.argv[2]).touch(); time.sleep(120)")
        options = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
                   if os.name == "nt" else {"start_new_session": True})
        process = subprocess.Popen([sys.executable, "-c", code, str(self.workspace.root),
                                    str(ready)], stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **options)
        try:
            deadline = monotonic() + 10
            while not ready.exists() and process.poll() is None and monotonic() < deadline:
                sleep(0.05)
            self.assertTrue(ready.is_file(), "Synthetic worker did not acquire lock")
            with patch("marketing_web_analytics.server.acquisition_api.subprocess.Popen",
                       return_value=process):
                job = self.manager.start(AcquisitionRequest(**self.body))
            result = self.manager.start(AcquisitionRequest(site_id="alpha", kind="cancel",
                                        job_id=job["id"], confirm_authorized=True))
            self.assertEqual(result["state"], "cancelled")
            self.assertIsNotNone(process.poll())
            with acquisition_lock(self.workspace.root):
                pass
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
            self.manager.close()

    def test_remote_collect_requires_service_account(self) -> None:
        from marketing_web_analytics.server.acquisition_api import AcquisitionRequest
        from fastapi import HTTPException
        spec = AcquisitionRequest(site_id="alpha", kind="collect", confirm_authorized=True)
        with patch.object(self.manager, "_google_mode", return_value="desktop"):
            self.assertTrue(self.manager.capabilities()["alpha"]["collect"])
            self.assertFalse(self.manager.capabilities(remote=True)["alpha"]["collect"])
            with self.assertRaises(HTTPException) as exc:
                self.manager.start(spec, remote=True)
            self.assertEqual(exc.exception.status_code, 403)
        with patch.object(self.manager, "_google_mode", return_value="service_account"):
            self.assertTrue(self.manager.capabilities(remote=True)["alpha"]["collect"])

    def test_remote_requires_separate_permission(self) -> None:
        from fastapi.testclient import TestClient
        from marketing_web_analytics.server.sites_gateway import (
            Gateway, GatewayConfig, create_gateway, route_operation)
        from fastapi.responses import JSONResponse

        self.assertEqual(route_operation("GET", "/api/v1/acquisition"), "read")
        self.assertEqual(route_operation("POST", "/api/v1/acquisition"), "acquisition")
        token = "t" * 43
        headers = {"Authorization": "Bearer " + token, "X-MWA-Request": "acquisition",
                   "X-MWA-Site-Actor": "a" * 32}
        with patch.object(Gateway, "forward", return_value=JSONResponse({}, status_code=202)) as forward:
            for actions, acquisition in ((False, False), (True, False), (False, True)):
                config = GatewayConfig(8000, "operator", "p" * 32, token,
                                       allow_actions=actions, allow_acquisition=acquisition)
                with TestClient(create_gateway(config)) as client:
                    self.assertEqual(client.post("/api/v1/acquisition", headers=headers,
                                                 json=self.body).status_code, 403)
            forward.assert_not_called()
            config = GatewayConfig(8000, "operator", "p" * 32, token,
                                   allow_actions=True, allow_acquisition=True)
            with TestClient(create_gateway(config)) as client:
                self.assertEqual(client.post("/api/v1/acquisition", headers=headers,
                                             json=self.body).status_code, 202)
            forward.assert_called_once()
            self.assertEqual(forward.call_args.args[-2:], ("acquisition", "a" * 32))


if __name__ == "__main__":
    unittest.main()
