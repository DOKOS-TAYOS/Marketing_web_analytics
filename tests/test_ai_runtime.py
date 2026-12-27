"""Synthetic chat, cache and budget integration tests; no external inference."""

import importlib.util
import os
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from marketing_web_analytics.analytics import store_day
from marketing_web_analytics.gsc import SearchDay, SearchRow

OPTIONAL = all(importlib.util.find_spec(module) is not None
               for module in ("fastapi", "httpx", "pydantic"))


@unittest.skipUnless(OPTIONAL, "Install the server and ai extras")
class RuntimeTests(unittest.TestCase):
    def setUp(self) -> None:
        from marketing_web_analytics.ai.config import AIConfig, Profile
        from marketing_web_analytics.ai.usage import Rates
        from marketing_web_analytics.server.settings import Dataset, Settings

        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        db = root / "source.sqlite"
        prop = "sc-domain:example.com"
        for day, clicks, impressions, position in ((1, 2, 10, 4), (2, 6, 30, 8)):
            store_day(db, SearchDay(prop, date(2026, 11, day),
                                     (SearchRow("https://example.com/a", "example product",
                                                clicks, impressions, position),),
                                     1, "visible_exhausted"))
        self.dataset = Dataset("demo", "Demo", root / "graph.json", db, prop)
        self.ai = AIConfig(root, (
            Profile("openai", "gpt-6-luna", "test1", "https://api.openai.com/v1",
                    "synthetic", 512, 60, Rates(100, 500)),
            Profile("llama_cpp", "gguf-test", "test1", "http://127.0.0.1:8080/v1",
                    "", 512, 60),
        ), 100_000_000, 10_000_000, True)
        self.settings = Settings((self.dataset,), ("testserver",), "operator",
                                 "x" * 24, self.ai)
        self.body = {"provider": "openai", "site_id": "demo", "start": "2026-11-02",
                     "end": "2026-11-02", "question": "Compare with previous period",
                     "allow_cloud": True}
        self.headers = {"X-MWA-Request": "chat", "Origin": "http://testserver"}
        self.auth = ("operator", "x" * 24)

    @staticmethod
    def plan(operation: str = "compare_previous", group: str = "total",
             query: str | None = None):
        from marketing_web_analytics.ai.chat import ChatPlan
        return ChatPlan(operation=operation, group=group, sort="impressions",
                        page=None, query=query, limit=10)

    def test_agent_settings_and_reasoning_payload(self) -> None:
        import json
        from marketing_web_analytics.ai.config import load_ai_config
        from marketing_web_analytics.ai.providers import StructuredRequest
        from marketing_web_analytics.ai.chat import ChatPlan
        from marketing_web_analytics.ai.runtime import build_engines
        config = {"state_directory": ".", "monthly_budget_nanos": 10_000_000,
                  "per_call_budget_nanos": 1_000_000, "cache": False,
                  "agent_budget_nanos": 5_000_000, "agent_max_calls": 16,
                  "agent_timeout_seconds": 400,
                  "openai": {"model": "synthetic", "revision": "v1", "max_output_tokens": 16384,
                             "timeout_seconds": 120, "input_rate": 1, "output_rate": 1,
                             "reasoning_effort": "low", "classification_batch_size": 24,
                             "classification_max_output_tokens": 4096}}
        with patch.dict(os.environ, {"OPENAI_API_KEY": "synthetic"}):
            ai = load_ai_config(config, Path(self.temp.name))
            engine = build_engines(ai)["openai"]
            self.assertEqual((engine.agent_budget_nanos, engine.agent_max_calls,
                              engine.agent_timeout_seconds), (5_000_000, 16, 400))
            _, encoded = engine.provider.encode(engine.model, StructuredRequest("test", {}, ChatPlan, "chat_plan"))
            self.assertEqual(json.loads(encoded)["reasoning"], {"effort": "low"})
            self.assertEqual((engine.classification_batch_size, engine.classification_max_output_tokens),
                             (24, 4096))
            for invalid in ({"agent_budget_nanos": 10_000_001}, {"agent_max_calls": 25},
                            {"agent_timeout_seconds": 601}):
                with self.assertRaises(ValueError):
                    load_ai_config({**config, **invalid}, Path(self.temp.name))
            with self.assertRaises(ValueError):
                load_ai_config({**config, "openai": {**config["openai"], "reasoning_effort": "invalid"}},
                               Path(self.temp.name))
            for invalid in ({"classification_batch_size": 49},
                            {"classification_max_output_tokens": 16385}):
                with self.assertRaises(ValueError):
                    load_ai_config({**config, "openai": {**config["openai"], **invalid}},
                                   Path(self.temp.name))

    def test_structured_provider_distinguishes_safe_failure_reasons(self) -> None:
        import httpx
        from marketing_web_analytics.ai.chat import ChatPlan
        from marketing_web_analytics.ai.providers import ProviderError, StructuredProvider, StructuredRequest

        provider = StructuredProvider("llama_cpp", "http://127.0.0.1:8080/v1", "")
        request = StructuredRequest("test", {}, ChatPlan, "chat_plan")
        cases = (
            ("length", {"content": "PRIVATE"}, "incomplete", "token_limit"),
            ("stop", {"content": "", "reasoning_content": "PRIVATE"}, "invalid_response", "reasoning_only"),
            ("stop", {"content": ""}, "invalid_response", "empty_content"),
            ("stop", {"content": "not JSON PRIVATE"}, "invalid_response", "invalid_json"),
            ("stop", {"content": '{"private":"PRIVATE"}'}, "invalid_response", "schema_mismatch"),
        )
        for finish, message, code, reason in cases:
            with self.subTest(reason=reason):
                transport = httpx.MockTransport(lambda req: httpx.Response(200, json={
                    "choices": [{"finish_reason": finish, "message": message}]}))
                fake = httpx.Client(transport=transport)
                with patch("marketing_web_analytics.ai.providers.httpx.Client", return_value=fake):
                    with self.assertRaises(ProviderError) as error:
                        provider.generate("synthetic", request)
                self.assertEqual(error.exception.code, code)
                self.assertEqual(error.exception.reason, reason)
                self.assertNotIn("PRIVATE", str(error.exception))

    def test_api_returns_safe_provider_reason_for_current_request(self) -> None:
        from fastapi.testclient import TestClient
        from marketing_web_analytics.ai.providers import ProviderError
        from marketing_web_analytics.server.app import create_app

        with patch("marketing_web_analytics.ai.providers.StructuredProvider.generate",
                   side_effect=ProviderError("PRIVATE", code="invalid_response", reason="reasoning_only")):
            with TestClient(create_app(self.settings)) as client:
                body = {**self.body, "provider": "llama_cpp", "allow_cloud": False}
                failed = client.post("/api/v1/chat", auth=self.auth, headers=self.headers, json=body)
                self.assertEqual(failed.status_code, 502)
                self.assertEqual(failed.json()["detail"]["reason"], "reasoning_only")
                self.assertNotIn("PRIVATE", failed.text)
                identifier = failed.headers["X-MWA-Request-ID"]
                events = client.get("/api/v1/diagnostics/events", auth=self.auth,
                                    params={"identifier": identifier}).json()["events"]
                self.assertTrue(any(e.get("provider_reason") == "reasoning_only" for e in events))
                self.assertNotIn("PRIVATE", str(events))

    def test_api_comparison_and_exact_cache(self):
        from fastapi.testclient import TestClient
        from marketing_web_analytics.ai.providers import Usage
        from marketing_web_analytics.server.app import create_app

        with patch("marketing_web_analytics.ai.providers.StructuredProvider.generate",
                   return_value=(self.plan(), Usage(100, 20, 0))) as generate:
            with TestClient(create_app(self.settings)) as client:
                self.assertEqual(client.get("/api/v1/ai/providers").status_code, 401)
                providers = client.get("/api/v1/ai/providers", auth=self.auth).json()
                self.assertEqual(len(providers), 2)
                self.assertEqual(client.get("/api/v1/status", auth=self.auth).json()["providers"], providers)
                for bad_headers in ({}, {"X-MWA-Request": "chat", "Origin": "http://evil.example"}):
                    response = client.post("/api/v1/chat", json=self.body,
                                           auth=self.auth, headers=bad_headers)
                    self.assertEqual(response.status_code, 403)
                for update in ({"allow_cloud": False}, {"site_id": "other"},
                               {"question": "search test@example.com"}, {"provider": "other"}):
                    response = client.post("/api/v1/chat", json={**self.body, **update},
                                           auth=self.auth, headers=self.headers)
                    self.assertIn(response.status_code, (400, 404))
                self.assertEqual(generate.call_count, 0)
                response = client.post("/api/v1/chat", json=self.body,
                                       auth=self.auth, headers=self.headers)
                self.assertEqual(response.status_code, 200, response.text)
                data = response.json()
                self.assertEqual(data["data"]["delta"]["clicks"], 4)
                self.assertEqual(data["data"]["delta"]["position"], 4)
                self.assertEqual(data["cost_nanos"], 20_000)
                self.assertFalse(data["cached"])
                second = client.post("/api/v1/chat", json=self.body,
                                     auth=self.auth, headers=self.headers).json()
                self.assertTrue(second["cached"])
                self.assertEqual(second["cost_nanos"], 0)
                self.assertEqual(generate.call_count, 1)
                outbound = generate.call_args.args[1]
                self.assertEqual(set(outbound.data), {"question", "start", "end"})
                self.assertNotIn("example product", str(outbound.data))
                usage = client.get("/api/v1/ai/usage", auth=self.auth).json()["openai"]
                self.assertEqual(usage["settled_nanos"], 20_000)
                self.assertEqual(usage["held_nanos"], 0)
                local = client.post("/api/v1/chat", json={**self.body, "provider": "llama_cpp",
                                                          "allow_cloud": False},
                                    auth=self.auth, headers=self.headers)
                self.assertEqual(local.status_code, 200)
                self.assertEqual(local.json()["cost_nanos"], 0)
                self.assertEqual(generate.call_count, 2)
                self.assertEqual(client.get("/api/v1/ai/usage", auth=self.auth).json()["openai"],
                                 usage)

    def test_basic_topic_ranking_uses_current_dates(self) -> None:
        from fastapi.testclient import TestClient
        from marketing_web_analytics.ai.providers import Usage
        from marketing_web_analytics.server.app import create_app

        plan = self.plan("page_contains", "page", "/a")
        body = {**self.body, "question": "Rank pages matching /a"}
        with patch("marketing_web_analytics.server.data.graph_data", return_value={"nodes": []}), \
             patch("marketing_web_analytics.ai.providers.StructuredProvider.generate",
                   return_value=(plan, Usage(10, 5, 0))):
            with TestClient(create_app(self.settings)) as client:
                for start, clicks in (("2026-11-02", 6), ("2026-11-01", 8)):
                    response = client.post("/api/v1/chat", json={**body, "start": start},
                                           auth=self.auth, headers=self.headers)
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual(response.json()["data"]["items"][0]["clicks"], clicks)

    def test_conversation_context_and_privacy(self) -> None:
        from fastapi.testclient import TestClient
        from marketing_web_analytics.ai.providers import Usage
        from marketing_web_analytics.server.app import create_app

        plan = self.plan("metrics", "query", "example product")
        history = [{"question": "Metrics for example product", "plan": plan.model_dump()}]
        body = {**self.body, "question": "Now by clicks", "history": history}
        with patch("marketing_web_analytics.ai.providers.StructuredProvider.generate",
                   return_value=(plan, Usage(10, 5))) as generate:
            with TestClient(create_app(self.settings)) as client:
                def post(payload: dict):
                    return client.post("/api/v1/chat", json=payload, auth=self.auth,
                                       headers=self.headers)
                response = post(body)
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(response.json()["data"]["items"][0]["clicks"], 6)
                self.assertEqual(generate.call_args.args[1].data["history"], history)
                self.assertTrue(post(body).json()["cached"])
                self.assertEqual(generate.call_count, 1)
                for invalid in (
                    {**body, "history": history * 5},
                    {**body, "history": [{"question": "Invented", "plan": plan.model_dump()}]},
                    {**body, "history": [{"question": "Email person@example.com", "plan": None}]},
                    {**body, "history": [{"question": "Valid", "plan": None, "data": {"clicks": 6}}]},
                    {**body, "history": [{**history[0], "start": "2026-11-01"}]},
                    {**body, "history": [{**history[0], "start": "2026-11-02", "end": "2026-11-01"}]},
                    {**body, "allow_cloud": False},
                ):
                    self.assertIn(post(invalid).status_code, (400, 422))
                self.assertEqual(generate.call_count, 1)
                self.assertEqual(post({**body, "history": []}).status_code, 400)
                dated = [{**history[0], "start": "2026-11-01", "end": "2026-11-01"}]
                response = post({**body, "history": dated})
                self.assertEqual(response.status_code, 200, response.text)
                self.assertEqual(generate.call_args.args[1].data["history"], dated)
                self.assertEqual(response.json()["data"]["items"][0]["clicks"], 6)

    def test_basic_local_chat_accepts_complete_history_and_historical_dates(self) -> None:
        from fastapi.testclient import TestClient
        from marketing_web_analytics.ai.providers import Usage
        from marketing_web_analytics.server.app import create_app
        plan = self.plan("metrics","total")
        body = {**self.body,"provider":"llama_cpp","allow_cloud":False,
                "start":"2024-01-01","end":"2026-11-02","question":"Total del histórico",
                "history":[{"question":"Total anterior","plan":None,
                            "start":"2023-01-01","end":"2024-12-31"}]}
        with patch("marketing_web_analytics.ai.providers.StructuredProvider.generate",
                   return_value=(plan,Usage(10,5))) as generate:
            with TestClient(create_app(self.settings)) as client:
                response = client.post("/api/v1/chat",json=body,auth=self.auth,headers=self.headers)
                self.assertEqual(response.status_code,200,response.text)
                data = response.json()["data"]
                self.assertGreater(data["requested_days"],366)
                self.assertEqual(data["items"][0]["clicks"],8)
                self.assertEqual(data["items"][0]["impressions"],40)
                self.assertEqual(generate.call_args.args[1].data["start"],"2024-01-01")
                self.assertEqual(generate.call_args.args[1].data["history"][0]["start"],"2023-01-01")

    def test_budget_denial_failure_and_invented_filter(self):
        from dataclasses import replace
        from fastapi.testclient import TestClient
        from marketing_web_analytics.ai.providers import ProviderError, Usage
        from marketing_web_analytics.server.app import create_app

        with patch("marketing_web_analytics.ai.providers.StructuredProvider.generate") as generate:
            zero = replace(self.settings, ai=replace(self.ai, monthly_limit=0, per_call_limit=0))
            with TestClient(create_app(zero)) as client:
                self.assertEqual(client.post("/api/v1/chat", json=self.body, auth=self.auth,
                                             headers=self.headers).status_code, 429)
            generate.assert_not_called()
            with TestClient(create_app(self.settings)) as client:
                generate.side_effect = ProviderError("synthetic")
                failed = client.post("/api/v1/chat", json=self.body, auth=self.auth,
                                     headers=self.headers)
                self.assertEqual(failed.status_code, 502)
                self.assertEqual(failed.json()["detail"],{"message":"Provider failed","code":"provider"})
                self.assertGreater(client.get("/api/v1/ai/usage", auth=self.auth).json()
                                   ["openai"]["held_nanos"], 0)
                generate.side_effect = None
                generate.return_value = (self.plan("metrics", "query", "invented"), Usage(10, 10))
                bad = client.post("/api/v1/chat", json=self.body, auth=self.auth,
                                  headers=self.headers)
                self.assertEqual(bad.status_code, 400)
                large = client.post("/api/v1/chat", content=b"x" * 17000, auth=self.auth,
                                    headers={**self.headers, "Content-Type": "application/json"})
                self.assertEqual(large.status_code, 413)

    def test_config_does_not_read_keys_from_toml(self):
        from marketing_web_analytics.ai.config import load_ai_config

        config = {"state_directory": ".", "monthly_budget_nanos": 10_000_000,
                  "per_call_budget_nanos": 1_000_000, "cache": False,
                  "openai": {"model": "gpt-6-luna", "revision": "test1",
                             "max_output_tokens": 512, "timeout_seconds": 60,
                             "input_rate": 100, "output_rate": 500}}
        with patch.dict(os.environ, {"OPENAI_API_KEY": ""}):
            with self.assertRaises(ValueError):
                load_ai_config(config, Path(self.temp.name))
        with patch.dict(os.environ, {"OPENAI_API_KEY": "synthetic"}):
            self.assertEqual(load_ai_config(config, Path(self.temp.name)).profiles[0].model,
                             "gpt-6-luna")
            config["openai"]["api_key"] = "do-not-read"
            with self.assertRaises(ValueError):
                load_ai_config(config, Path(self.temp.name))


    def test_telemetry_cost_correlation_and_privacy(self) -> None:
        import json
        from fastapi.testclient import TestClient
        from marketing_web_analytics.ai.providers import ProviderError, Usage
        from marketing_web_analytics.server.app import create_app

        with patch("marketing_web_analytics.ai.providers.StructuredProvider.generate",
                   return_value=(self.plan(), Usage(100, 20, 0))) as generate:
            with TestClient(create_app(self.settings)) as client:
                self.assertEqual(client.get("/api/v1/diagnostics").status_code, 401)
                self.assertEqual(client.get("/api/v1/diagnostics/events").status_code, 401)
                body = {**self.body, "question": "Compare with previous period private phrase"}
                first = client.post("/api/v1/chat", json=body, auth=self.auth, headers=self.headers)
                self.assertEqual(first.status_code, 200, first.text)
                identifier = first.headers["X-MWA-Request-ID"]
                second = client.post("/api/v1/chat", json=body, auth=self.auth, headers=self.headers)
                self.assertEqual(second.status_code, 200)
                self.assertNotEqual(identifier, second.headers["X-MWA-Request-ID"])
                generate.side_effect = ProviderError("secret upstream body", code="timeout")
                failed = client.post("/api/v1/chat", json={**body, "question": "Other question"},
                                     auth=self.auth, headers=self.headers)
                self.assertEqual(failed.status_code, 502)
                events = client.get("/api/v1/diagnostics/events", auth=self.auth).json()["events"]
                related = [e for e in events if e["request_id"] == identifier]
                self.assertEqual({e["event"] for e in related}, {"http", "ai_started", "ai_finished"})
                filtered = client.get("/api/v1/diagnostics/events", auth=self.auth,
                                      params={"identifier": identifier}).json()["events"]
                self.assertEqual(filtered, related)
                self.assertEqual(client.get("/api/v1/diagnostics/events", auth=self.auth,
                                            params={"identifier": "invalid"}).status_code, 422)
                finished = next(e for e in related if e["event"] == "ai_finished")
                self.assertEqual(finished["cost_nanos"], 20_000)
                self.assertEqual(finished["input_tokens"], 100)
                self.assertIsNotNone(finished["reservation_id"])
                self.assertNotIn("private phrase", json.dumps(events))
                self.assertNotIn("secret upstream body", json.dumps(events))
                self.assertNotIn("example product", json.dumps(events))
                stats = client.get("/api/v1/diagnostics", auth=self.auth).json()
                row = stats["telemetry"]["ai"][0]
                self.assertEqual(row["provider_calls"], 2)
                self.assertEqual(row["cache_hits"], 1)
                self.assertEqual(row["failures"], 1)
                self.assertEqual(row["unknown_cost_calls"], 1)
                self.assertEqual(row["known_cost_nanos"], 20_000)
                self.assertEqual(stats["openai_budget"]["settled_nanos"], 20_000)
                self.assertGreater(stats["openai_budget"]["held_nanos"], 0)
                self.assertEqual(stats["openai_budget"]["history"][0]["unknown"], 1)
                budget = client.get("/api/v1/ai/usage", auth=self.auth).json()["openai"]
                self.assertEqual({key: stats["openai_budget"][key] for key in budget}, budget)
            with TestClient(create_app(self.settings)) as restarted:
                stats = restarted.get("/api/v1/diagnostics", auth=self.auth).json()
                self.assertEqual(stats["telemetry"]["ai"][0]["provider_calls"], 2)
