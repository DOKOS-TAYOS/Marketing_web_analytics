"""Offline optional server/provider contracts; no paid or live calls."""

import importlib.util
import unittest
from pathlib import Path

OPTIONAL = all(importlib.util.find_spec(module) is not None
               for module in ("fastapi", "httpx", "pydantic"))


@unittest.skipUnless(OPTIONAL, "Install the server and ai extras")
class ServerOptionalTests(unittest.TestCase):
    def test_authentication_and_dataset_ids(self):
        from fastapi.testclient import TestClient
        from marketing_web_analytics.server.app import create_app
        from marketing_web_analytics.server.settings import Dataset, Settings

        ds = Dataset("demo", "Demo", Path("private/graph.json"), None, None)
        settings = Settings((ds,), ("testserver",), "operator", "x" * 24)
        with TestClient(create_app(settings)) as client:
            self.assertEqual(client.get("/health").status_code, 200)
            self.assertEqual(client.get("/api/v1/sites").status_code, 401)
            self.assertEqual(client.get("/api/v1/sites", auth=("operator", "bad")).status_code, 401)
            response = client.get("/api/v1/sites", auth=("operator", "x" * 24))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), [{"id": "demo", "label": "Demo",
                             "property": None, "has_analytics": False}])
            self.assertEqual(response.headers["cache-control"], "no-store")
            self.assertEqual(client.get("/api/v1/sites/missing/graph",
                                       auth=("operator", "x" * 24)).status_code, 404)
            self.assertEqual(client.get("/health", headers={"Host": "evil.example"}).status_code, 400)

    def test_provider_boundaries(self):
        from marketing_web_analytics.ai.providers import StructuredProvider
        for url in ("http://192.168.1.1:8080/v1", "http://localhost:8080/v1",
                    "https://host.example/v1?secret=yes", "https://u:p@host.example/v1"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                StructuredProvider("llama_cpp", url, "")
        StructuredProvider("llama_cpp", "http://127.0.0.1:8080/v1", "")
        StructuredProvider("llama_cpp", "https://inference.example/v1", "")
        with self.assertRaises(ValueError):
            StructuredProvider("openai", "https://other.example/v1", "secret")


    def test_provider_payloads_and_no_redirects(self):
        import json
        from unittest.mock import patch

        import httpx
        from pydantic import BaseModel, ConfigDict
        from marketing_web_analytics.ai.providers import (
            ProviderError, StructuredProvider, StructuredRequest, Usage,
        )

        class Result(BaseModel):
            model_config = ConfigDict(extra="forbid")
            label: str

        request = StructuredRequest("Classify only.", {"text": "synthetic"}, Result, "classification")
        calls = []

        def handler(req: httpx.Request) -> httpx.Response:
            calls.append(req)
            body = json.loads(req.content)
            if req.url.path.endswith("/responses"):
                self.assertIs(body["store"], False)
                self.assertEqual(body["model"], "gpt-6-luna")
                self.assertEqual(body["text"]["format"]["type"], "json_schema")
                return httpx.Response(200, json={
                    "status": "completed", "output": [{"type": "message", "content": [
                        {"type": "output_text", "text": '{"label":"ok"}'}]}],
                    "usage": {"input_tokens": 12, "output_tokens": 3,
                              "input_tokens_details": {"cached_tokens": 2}}})
            self.assertEqual(body["max_tokens"], 1024)
            self.assertFalse(body["stream"])
            self.assertNotIn("authorization", req.headers)
            return httpx.Response(200, json={"choices": [{"finish_reason": "stop",
                "message": {"content": '{"label":"ok"}'}}],
                "usage": {"prompt_tokens": 7, "completion_tokens": 2}})

        real_client = httpx.Client
        for kind, url, key, model, expected in (
            ("openai", "https://api.openai.com/v1", "synthetic-key", "gpt-6-luna", Usage(12, 3, 2)),
            ("llama_cpp", "http://127.0.0.1:8080/v1", "", "gguf-test", Usage(7, 2)),
        ):
            with patch("marketing_web_analytics.ai.providers.httpx.Client",
                       return_value=real_client(transport=httpx.MockTransport(handler))) as factory:
                result, usage = StructuredProvider(kind, url, key).generate(model, request)
                self.assertEqual(result.label, "ok")
                self.assertEqual(usage, expected)
                self.assertFalse(factory.call_args.kwargs["follow_redirects"])
                self.assertFalse(factory.call_args.kwargs["trust_env"])
        self.assertEqual(len(calls), 2)

        def redirect(req: httpx.Request) -> httpx.Response:
            return httpx.Response(302, headers={"Location": "https://elsewhere.example/"})

        with patch("marketing_web_analytics.ai.providers.httpx.Client",
                   return_value=real_client(transport=httpx.MockTransport(redirect))):
            with self.assertRaises(ProviderError):
                StructuredProvider("openai", "https://api.openai.com/v1", "key").generate(
                    "gpt-6-luna", request)


    def test_refused_or_invalid_model_output(self):
        from unittest.mock import patch
        import httpx
        from marketing_web_analytics.ai.chat import ChatPlan
        from marketing_web_analytics.ai.providers import ProviderError, StructuredProvider, StructuredRequest

        request = StructuredRequest("Plan only.", {}, ChatPlan, "chat_plan")
        provider = StructuredProvider("openai", "https://api.openai.com/v1", "synthetic")
        plan = ChatPlan(operation="unsupported", group="total", sort="clicks",
                        page=None, query=None, limit=1)
        valid = {"type": "output_text", "text": plan.model_dump_json()}
        bodies = [
            {"status": "incomplete", "output": []},
            {"status": "completed", "output": [{"type": "message",
                "content": [valid, {"type": "refusal", "refusal": "synthetic"}]}]},
            {"status": "completed", "output": [{"type": "message",
                "content": [{"type": "output_text", "text": '{"operation":"sql"}'}]}]},
        ]
        for body in bodies:
            with self.subTest(body=body["status"]), patch(
                "marketing_web_analytics.ai.providers.httpx.Client",
                return_value=httpx.Client(transport=httpx.MockTransport(
                    lambda req: httpx.Response(200, json=body)))):
                with self.assertRaises(ProviderError):
                    provider.generate("synthetic", request)


    def test_shared_mutation_boundary(self) -> None:
        from datetime import date
        from fastapi import FastAPI, Request
        from fastapi.testclient import TestClient
        from pydantic import BaseModel, ConfigDict
        from marketing_web_analytics.server.request_body import read_json_body

        class Payload(BaseModel):
            model_config = ConfigDict(extra="forbid", strict=True)
            day: date
            count: int

        app = FastAPI()

        @app.post("/chat")
        async def chat(request: Request) -> dict:
            value = await read_json_body(request, Payload, operation="chat", max_bytes=64)
            return value.model_dump(mode="json")

        @app.post("/analysis")
        async def analysis(request: Request) -> dict:
            value = await read_json_body(request, Payload, operation="analysis", max_bytes=128)
            return value.model_dump(mode="json")

        with TestClient(app) as client:
            for operation, maximum in (("chat", 64), ("analysis", 128)):
                url = "/" + operation
                headers = {"X-MWA-Request": operation, "Origin": "http://testserver"}
                body = {"day": "2026-11-02", "count": 1}
                self.assertEqual(client.post(url, json=body, headers=headers).json(), body)
                for bad_headers in ({}, {**headers, "Origin": "https://foreign.example"},
                                    {**headers, "Sec-Fetch-Site": "cross-site"}):
                    response = client.post(url, json=body, headers=bad_headers)
                    self.assertEqual(response.status_code, 403)
                    self.assertEqual(response.json()["detail"], f"Same-origin {operation} request required")
                self.assertEqual(client.post(url, content="{}", headers=headers).status_code, 415)
                response = client.post(url, content="x" * (maximum + 1),
                                       headers={**headers, "Content-Type": "application/json"})
                self.assertEqual(response.status_code, 413)
                response = client.post(url, json={**body, "count": "1"}, headers=headers)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["detail"], f"Invalid {operation} request")
