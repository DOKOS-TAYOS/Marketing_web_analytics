"""Synthetic Site gateway regressions; no tunnel or external inference."""
import importlib.util
import socket
import unittest
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep
from typing import Iterator
from unittest.mock import patch

OPTIONAL = all(importlib.util.find_spec(name) is not None
               for name in ("fastapi", "httpx", "uvicorn"))
TOKEN = "s" * 43
PASSWORD = "p" * 32
AUTH = {"Authorization": f"Bearer {TOKEN}"}
ACTOR = "a" * 32
CHAT = {**AUTH, "X-MWA-Request": "chat", "X-MWA-Site-Actor": ACTOR}


@contextmanager
def running_server(app: object) -> Iterator[int]:
    """Exercise the actual HTTP loopback boundary on an ephemeral port."""
    import uvicorn

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(
            app, log_level="error", access_log=False, proxy_headers=False))
        thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            deadline = monotonic() + 10
            while not server.started and thread.is_alive() and monotonic() < deadline:
                sleep(0.01)
            if not server.started:
                raise RuntimeError("Synthetic backend did not start")
            yield port
        finally:
            server.should_exit = True
            thread.join(10)
            if thread.is_alive():
                raise RuntimeError("Synthetic backend did not stop")


@unittest.skipUnless(OPTIONAL, "Install the server and ai extras")
class SitesGatewayTests(unittest.TestCase):
    def config(self, port: int = 8000, actions: bool = False):
        from marketing_web_analytics.server.sites_gateway import GatewayConfig

        return GatewayConfig(port, "operator", PASSWORD, TOKEN, actions)

    def test_independent_credentials_and_allowlist(self) -> None:
        from marketing_web_analytics.server.sites_gateway import GatewayConfig, route_operation

        for token in ("", "short", PASSWORD, " " * 43):
            with self.subTest(token_length=len(token)), self.assertRaises(ValueError):
                GatewayConfig(8000, "operator", PASSWORD, token)
        config = self.config()
        self.assertNotIn(TOKEN, repr(config))
        self.assertNotIn(PASSWORD, repr(config))
        self.assertEqual(route_operation("GET", "/"), "read")
        self.assertEqual(route_operation("GET", "/api/v1/sites/demo/reconciliation"), "read")
        self.assertEqual(route_operation("POST", "/api/v1/jobs/" + ACTOR + "/cancel"), "analysis")
        for method, path in (("GET", "/api/v1/chat"), ("POST", "/assets/viewer.js"),
                             ("GET", "/assets/secret.txt"), ("GET", "/api/v1/sites/a/b/graph"),
                             ("GET", "/openapi.json"), ("PUT", "/api/v1/jobs")):
            self.assertIsNone(route_operation(method, path))

    def test_exact_local_frontend_and_read_api(self) -> None:
        import httpx
        from fastapi.testclient import TestClient
        from marketing_web_analytics.demo import create_demo
        from marketing_web_analytics.server.app import create_app
        from marketing_web_analytics.server.settings import Dataset, Settings
        from marketing_web_analytics.server.sites_gateway import create_gateway

        with TemporaryDirectory() as directory:
            root = Path(directory) / "demo"
            create_demo(root)
            dataset = Dataset("demo", "Demo", root / "graph.json",
                              root / "analytics.sqlite", "sc-domain:example.com")
            app = create_app(Settings((dataset,), ("127.0.0.1",), "operator", PASSWORD))
            with running_server(app) as port, TestClient(create_gateway(self.config(port))) as remote:
                with httpx.Client(base_url=f"http://127.0.0.1:{port}",
                                  auth=("operator", PASSWORD), trust_env=False) as local:
                    paths = ("/", "/assets/portable.css", "/assets/server.css",
                             "/assets/viewer.js", "/ready", "/api/v1/sites",
                             "/api/v1/sites/demo/graph", "/api/v1/sites/demo/dates",
                             "/api/v1/sites/demo/reconciliation",
                             "/api/v1/sites/demo/viewer-records?start=2026-11-01&end=2026-11-02",
                             "/api/v1/ai/providers", "/api/v1/analysis/config")
                    for path in paths:
                        with self.subTest(path=path):
                            original = local.get(path)
                            result = remote.get(path, headers=AUTH)
                            self.assertEqual(original.status_code, 200)
                            self.assertEqual(result.status_code, original.status_code)
                            self.assertEqual(result.content, original.content)
                            for header in ("content-type", "content-security-policy",
                                           "cache-control", "x-frame-options"):
                                self.assertEqual(result.headers[header], original.headers[header])
                            self.assertIn("x-mwa-request-id", result.headers)
                            self.assertNotIn("access-control-allow-origin", result.headers)
                            self.assertNotIn(TOKEN.encode(), result.content)
                            self.assertNotIn(PASSWORD.encode(), result.content)

    def test_fail_closed_before_forwarding(self) -> None:
        from fastapi.testclient import TestClient
        from marketing_web_analytics.server.sites_gateway import Gateway, create_gateway

        with TestClient(create_gateway(self.config())) as client, patch.object(Gateway, "forward") as forward:
            for path in ("/", "/health", "/assets/viewer.js", "/api/v1/sites"):
                self.assertEqual(client.get(path).status_code, 401)
                self.assertEqual(client.get(path, headers={"Authorization": "Bearer " + "x" * 43}).status_code, 401)
            self.assertEqual(client.get("/health", headers=[("Authorization", AUTH["Authorization"]),
                                                            ("Authorization", AUTH["Authorization"])]).status_code, 401)
            self.assertEqual(client.get("/health", headers={**AUTH, "Origin": "https://site.example"}).status_code, 403)
            self.assertEqual(client.get("/health", headers={**AUTH, "Sec-Fetch-Site": "same-origin"}).status_code, 403)
            for path in ("/admin", "/assets/private", "/api/v1/sites/demo%2fgraph",
                         "/api/v1/sites/demo/unknown", "/api/v1/jobs/not-an-id"):
                self.assertEqual(client.get(path, headers=AUTH).status_code, 404)
            self.assertEqual(client.post("/api/v1/chat", headers=CHAT, json={}).status_code, 403)
            forward.assert_not_called()

    def test_mutation_checks_and_transport(self) -> None:
        from fastapi import FastAPI, Request
        from fastapi.responses import JSONResponse, RedirectResponse
        from fastapi.testclient import TestClient
        from marketing_web_analytics.server.sites_gateway import create_gateway

        stub = FastAPI()
        calls = []

        @stub.post("/api/v1/chat")
        async def chat(request: Request) -> JSONResponse:
            calls.append(await request.json())
            self.assertEqual(request.headers["authorization"], "Basic " +
                             __import__("base64").b64encode(f"operator:{PASSWORD}".encode()).decode())
            self.assertEqual(request.headers["x-mwa-request"], "chat")
            for name in ("origin", "cookie", "x-mwa-site-actor", "x-forwarded-host"):
                self.assertNotIn(name, request.headers)
            return JSONResponse({"detail": "busy"}, status_code=429, headers={
                "Retry-After": "3", "X-MWA-Request-ID": "b" * 32,
                "Set-Cookie": "synthetic=private"})

        @stub.get("/api/v1/status")
        def status() -> RedirectResponse:
            return RedirectResponse("http://127.0.0.1:1/should-not-be-requested")

        with running_server(stub) as port, TestClient(create_gateway(self.config(port, True))) as client:
            for headers in (AUTH, {**AUTH, "X-MWA-Request": "chat"},
                            {**CHAT, "X-MWA-Site-Actor": "person@example.com"},
                            {**CHAT, "X-MWA-Request": "analysis"}):
                self.assertEqual(client.post("/api/v1/chat", headers=headers, json={}).status_code, 403)
            self.assertEqual(client.post("/api/v1/chat", headers=CHAT, content="{}").status_code, 415)
            self.assertEqual(client.post("/api/v1/chat", headers={**CHAT, "Content-Type": "application/json"},
                                         content=b"x" * 32769).status_code, 413)
            self.assertEqual(client.post("/api/v1/chat?unexpected=1", headers=CHAT, json={}).status_code, 400)
            self.assertEqual(calls, [])
            with self.assertLogs("marketing_web_analytics.server.sites_gateway", level="WARNING") as logs:
                result = client.post("/api/v1/chat", headers={**CHAT, "Cookie": "private",
                                     "X-Forwarded-Host": "untrusted.example"}, json={"synthetic": True})
            self.assertEqual(result.status_code, 429)
            self.assertEqual(result.headers["retry-after"], "3")
            self.assertEqual(result.headers["x-mwa-request-id"], "b" * 32)
            self.assertNotIn("set-cookie", result.headers)
            self.assertEqual(calls, [{"synthetic": True}])
            self.assertIn(ACTOR, logs.output[0])
            self.assertNotIn(PASSWORD, logs.output[0])
            self.assertNotIn(TOKEN, logs.output[0])
            self.assertEqual(client.get("/api/v1/status", headers=AUTH).status_code, 502)

    def test_response_limit_and_offline_no_retry(self) -> None:
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from marketing_web_analytics.server.sites_gateway import Gateway, create_gateway

        stub = FastAPI()

        @stub.get("/api/v1/status")
        def status() -> dict:
            return {"synthetic": "x" * 64}

        with running_server(stub) as port, TestClient(create_gateway(self.config(port))) as client:
            with patch("marketing_web_analytics.server.sites_gateway.MAX_RESPONSE", 32):
                self.assertEqual(client.get("/api/v1/status", headers=AUTH).status_code, 502)
        with patch("marketing_web_analytics.server.sites_gateway.http.client.HTTPConnection") as factory:
            connection = factory.return_value
            connection.request.side_effect = TimeoutError
            result = Gateway(self.config()).forward("POST", "/api/v1/chat", "", b"{}", "chat", ACTOR)
            self.assertEqual(result.status_code, 502)
            connection.request.assert_called_once()
            connection.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
