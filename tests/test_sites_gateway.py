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
        self.assertEqual(route_operation("GET", "/api/v1/chat/progress"), "read")
        self.assertEqual(route_operation("GET", "/api/v1/sites/demo/reconciliation"), "read")
        self.assertEqual(route_operation("POST", "/api/v1/jobs/" + ACTOR + "/cancel"), "analysis")
        for method, path in (("GET", "/api/v1/chat"), ("POST", "/assets/viewer.js"),
                             ("GET", "/assets/secret.txt"), ("GET", "/api/v1/sites/a/b/graph"),
                             ("GET", "/openapi.json"), ("PUT", "/api/v1/jobs")):
            self.assertIsNone(route_operation(method, path))

    def test_operator_diagnostics_never_forwarded_to_sites(self) -> None:
        from fastapi.testclient import TestClient
        from marketing_web_analytics.server.sites_gateway import Gateway, create_gateway, route_operation

        private_paths = ("/api/v1/status", "/api/v1/diagnostics",
                         "/api/v1/diagnostics/events", "/api/v1/ai/usage")
        for actions in (False, True):
            with TestClient(create_gateway(self.config(actions=actions))) as client, patch.object(Gateway, "forward") as forward:
                for path in private_paths:
                    self.assertIsNone(route_operation("GET", path))
                    self.assertEqual(client.get(path, headers=AUTH).status_code, 404)
                    self.assertEqual(client.get(path + "?identifier=" + ACTOR,
                                                headers=CHAT).status_code, 404)
                forward.assert_not_called()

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
                    for path in ("/api/v1/status", "/api/v1/diagnostics",
                                 "/api/v1/diagnostics/events", "/api/v1/ai/usage"):
                        self.assertEqual(local.get(path).status_code, 200)
                        self.assertEqual(remote.get(path, headers=AUTH).status_code, 404)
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
            self.assertEqual(client.get("/api/v1/chat/progress", headers={**AUTH,
                "X-MWA-Site-Actor": ACTOR, "X-MWA-Chat-Progress": "c" * 32}).status_code, 403)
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

        @stub.get("/ready")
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
            self.assertEqual(client.get("/ready", headers=AUTH).status_code, 502)

    def test_chat_progress_real_backend_and_gateway(self) -> None:
        """Poll live metadata through both transports without changing inference."""
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from uuid import uuid4

        import httpx
        from marketing_web_analytics.ai.agent import LocalPlanStep
        from marketing_web_analytics.ai.chat import ChatPlan
        from marketing_web_analytics.ai.config import AIConfig, Profile
        from marketing_web_analytics.ai.providers import StructuredProvider, StructuredRequest, Usage
        from marketing_web_analytics.ai.usage import Rates
        from marketing_web_analytics.demo import create_demo
        from marketing_web_analytics.server.app import create_app
        from marketing_web_analytics.server.settings import Dataset, Settings
        from marketing_web_analytics.server.sites_gateway import create_gateway

        with TemporaryDirectory() as directory:
            root = Path(directory)
            demo = root / "demo"
            create_demo(demo)
            dataset = Dataset("demo", "Demo", demo / "graph.json",
                              demo / "analytics.sqlite", "sc-domain:example.com")
            ai = AIConfig(root, (
                Profile("llama_cpp", "synthetic", "v1", "http://127.0.0.1:8080/v1", ""),
                Profile("openai", "synthetic", "v1", "https://api.openai.com/v1",
                        "synthetic-key", rates=Rates(100, 500)),
            ), 100_000_000, 10_000_000, False)
            app = create_app(Settings((dataset,), ("127.0.0.1",), "operator", PASSWORD, ai))
            plan = ChatPlan(operation="metrics", group="query", sort="clicks",
                            page=None, query=None, limit=10)
            captured: list[tuple[str, bytes]] = []
            entered, release = Event(), Event()
            entered_next, release_next = Event(), Event()
            delay = False
            fail = False

            def generate(provider: StructuredProvider, model: str,
                         request: StructuredRequest) -> tuple:
                from marketing_web_analytics.ai.providers import ProviderError
                captured.append(provider.encode(model, request))
                if delay and len(captured) == 1:
                    entered.set()
                    if not release.wait(10):
                        raise RuntimeError("Progress test did not release inference")
                if delay and len(captured) == 2:
                    entered_next.set()
                    if not release_next.wait(10):
                        raise RuntimeError("Progress test did not release second inference")
                if fail:
                    raise ProviderError("Synthetic failure", code="transport")
                if request.name == "chat_plan":
                    return plan, Usage(10, 5, 0)
                if issubclass(request.schema, LocalPlanStep):
                    return request.schema.model_validate({
                        "step": {"tool": "top_queries", "sort": "clicks", "page": None,
                                 "query": None, "limit": 10},
                        "presentation": "table", "language": "en",
                        "interpret": provider.kind == "openai",
                    }), Usage(10, 5, 0)
                if request.schema.__name__ == "InterpretationStep":
                    return request.schema.model_validate({"step": {"content": "Verified query ranking."}}), Usage(10, 5, 0)
                step = ({"tool": "metrics", "group": "query", "sort": "clicks",
                         "page": None, "query": None, "limit": 10}
                        if not request.data["results"] else
                        {"tool": "finish", "blocks": [{"type": "result", "ref": "r1"}]})
                return request.schema.model_validate({"step": step}), Usage(10, 5, 0)

            def stable(result: dict) -> dict:
                # The agent generates its own trace IDs and measured durations.
                result = dict(result)
                result.pop("agent_id", None)
                if "tools" in result:
                    result["tools"] = [{k: v for k, v in row.items()
                                        if k not in {"agent_id", "elapsed_ms"}}
                                       for row in result["tools"]]
                return result

            progress_path = "/api/v1/chat/progress"
            header = "X-MWA-Chat-Progress"
            local_headers = {"X-MWA-Request": "chat"}
            read_headers = {**AUTH, "X-MWA-Site-Actor": ACTOR}
            with running_server(app) as port, running_server(
                    create_gateway(self.config(port, True))) as remote_port, \
                    httpx.Client(base_url=f"http://127.0.0.1:{port}",
                                 auth=("operator", PASSWORD), trust_env=False, timeout=15) as local, \
                    httpx.Client(base_url=f"http://127.0.0.1:{remote_port}",
                                 trust_env=False, timeout=15) as remote, \
                    ThreadPoolExecutor(max_workers=1) as pool, \
                    patch.object(StructuredProvider, "generate", autospec=True,
                                 side_effect=generate):
                self.assertEqual(remote.get(progress_path).status_code, 401)
                self.assertEqual(remote.get(progress_path, headers=AUTH).status_code, 403)
                self.assertEqual(remote.get(progress_path, headers=read_headers).status_code, 400)
                self.assertEqual(local.get(progress_path).json(), {"stages": []})

                for provider in ("llama_cpp", "openai"):
                    for advanced in (False, True):
                        with self.subTest(provider=provider, advanced=advanced):
                            cloud = provider == "openai"
                            body = {"provider": provider, "site_id": "demo", "start": "2026-11-02",
                                    "end": "2026-11-02", "question": ("Top queries by clicks and explain their differences"
                                        if cloud and advanced else "Top queries by clicks"),
                                    "advanced": advanced, "allow_cloud": cloud,
                                    "allow_cloud_results": cloud and advanced}
                            delay = False
                            captured.clear()
                            baseline = local.post("/api/v1/chat", headers=local_headers, json=body)
                            self.assertEqual(baseline.status_code, 200, baseline.text)
                            expected_requests = captured.copy()
                            self.assertEqual(len(expected_requests), 2 if cloud and advanced else 1)

                            for via_site in (False, True):
                                captured.clear()
                                entered.clear()
                                release.clear()
                                entered_next.clear()
                                release_next.clear()
                                delay = True
                                ident = uuid4().hex
                                client = remote if via_site else local
                                post_headers = CHAT if via_site else local_headers
                                poll_headers = read_headers if via_site else {}
                                future = pool.submit(client.post, "/api/v1/chat",
                                                     headers={**post_headers, header: ident}, json=body)
                                try:
                                    self.assertTrue(entered.wait(10), "Inference did not start")
                                    live = client.get(progress_path, headers={**poll_headers, header: ident})
                                    self.assertEqual(live.status_code, 200, live.text)
                                    self.assertEqual(live.json(), {"stages": ["preparing", "planning"]})
                                    self.assertEqual(live.headers["cache-control"], "no-store")
                                    other = client.get(progress_path, headers={**poll_headers, header: "0" * 32})
                                    self.assertEqual(other.json(), {"stages": []})
                                    if via_site:
                                        other = remote.get(progress_path, headers={**read_headers,
                                            "X-MWA-Site-Actor": "b" * 32, header: ident,
                                            "X-MWA-Progress-Actor": ACTOR})
                                        self.assertEqual(other.json(), {"stages": []})
                                        self.assertEqual(local.get(progress_path,
                                            headers={header: ident}).json(), {"stages": []})
                                    self.assertEqual(len(captured), 1)
                                    release.set()
                                    if cloud and advanced:
                                        self.assertTrue(entered_next.wait(10), "Second inference did not start")
                                        next_progress = client.get(progress_path,
                                            headers={**poll_headers, header: ident}).json()
                                        self.assertEqual(next_progress, {"stages": [
                                            "preparing", "planning", "metrics", "interpretation"]})
                                finally:
                                    release.set()
                                    release_next.set()
                                result = future.result(timeout=15)
                                self.assertEqual(result.status_code, 200, result.text)
                                self.assertEqual(stable(result.json()), stable(baseline.json()))
                                self.assertEqual(captured, expected_requests)
                                self.assertEqual(client.get(progress_path,
                                    headers={**poll_headers, header: ident}).json(), {"stages": []})

                # Failure must release the progress state and the original inference gate.
                delay = False
                fail = True
                ident = "c" * 32
                failed = remote.post("/api/v1/chat", headers={**CHAT, header: ident}, json={
                    "provider": "llama_cpp", "site_id": "demo", "start": "2026-11-02",
                    "end": "2026-11-02", "question": "Top queries by clicks"})
                self.assertEqual(failed.status_code, 502)
                self.assertEqual(remote.get(progress_path,
                    headers={**read_headers, header: ident}).json(), {"stages": []})
                fail = False
                self.assertEqual(local.post("/api/v1/chat", headers=local_headers, json={
                    "provider": "llama_cpp", "site_id": "demo", "start": "2026-11-02",
                    "end": "2026-11-02", "question": "Top queries by clicks"}).status_code, 200)

    def test_response_limit_and_offline_no_retry(self) -> None:
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from marketing_web_analytics.server.sites_gateway import Gateway, create_gateway

        stub = FastAPI()

        @stub.get("/ready")
        def status() -> dict:
            return {"synthetic": "x" * 64}

        with running_server(stub) as port, TestClient(create_gateway(self.config(port))) as client:
            with patch("marketing_web_analytics.server.sites_gateway.MAX_RESPONSE", 32):
                self.assertEqual(client.get("/ready", headers=AUTH).status_code, 502)
        with patch("marketing_web_analytics.server.sites_gateway.http.client.HTTPConnection") as factory:
            connection = factory.return_value
            connection.request.side_effect = TimeoutError
            result = Gateway(self.config()).forward("POST", "/api/v1/chat", "", b"{}", "chat", ACTOR)
            self.assertEqual(result.status_code, 504)
            connection.request.assert_called_once()
            connection.close.assert_called_once()


if __name__ == "__main__":
    unittest.main()
