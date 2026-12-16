"""Synthetic authenticated integration using the real pipeline and mocked inference."""

from dataclasses import replace
from datetime import date
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from marketing_web_analytics.analytics import store_day
from marketing_web_analytics.graph import Page, build_graph, write_snapshot
from marketing_web_analytics.gsc import SearchDay, SearchRow

OPTIONAL = all(importlib.util.find_spec(m) is not None for m in ("fastapi", "httpx", "pydantic"))
ROOT = "https://example.com/"
PROP = "sc-domain:example.com"


def intent(operation="count", entity="page", *, mode="selected", clause=None, **fields):
    population = {"url_all": [], "url_none": [], "exact_keys": None, "exclude_keys": [],
                  "min_clicks": None, "max_clicks": None, "min_impressions": None,
                  "categories_all": []}
    return {"mode": mode, "plan": {
        "operation": operation, "entity": entity, "any_of": [{**population, **(clause or {})}],
        "metric": "clicks" if operation != "count" else None,
        "limit": 10 if operation in ("rank", "series") else None,
        "offset": 0, "query_categories_all": [],
    }, "change_direction": None, "anomaly_limit": None, "anomaly_offset": 0, **fields}


@unittest.skipUnless(OPTIONAL, "Install the server and ai extras")
class CompositionalChatTests(unittest.TestCase):
    def setUp(self):
        from marketing_web_analytics.ai.config import AIConfig, Profile
        from marketing_web_analytics.ai.usage import Rates
        from marketing_web_analytics.server.settings import Dataset, Settings

        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        graph, db, taxonomy = root / "graph.json", root / "source.sqlite", root / "taxonomy.toml"
        write_snapshot(graph, build_graph(ROOT, "synthetic-chat", [
            Page(ROOT, 200, "Home"),
            Page(ROOT + "a", 200, "Robotics PRIVATE_CLASS_LABEL"),
            Page(ROOT + "b", 200, "Other"),
            Page(ROOT + "error", 404, "Error"),
        ], []))
        taxonomy.write_text('version="v1"\n[[categories]]\nid="robotics"\ndimension="topic"\n'
                            'label="PRIVATE_CLASS_LABEL"\naliases=["robotics", "robotica"]\n'
                            '[[categories]]\nid="commercial"\ndimension="intent"\n'
                            'label="Commercial"\naliases=["quote"]\n', encoding="utf-8")
        for day, clicks in ((1, 0), (2, 100)):
            rows = [SearchRow(ROOT + "a", "PRIVATE_QUERY", clicks, 200, 1),
                    SearchRow(ROOT + "b", "quote", 1, 200, 2)]
            rows.extend(SearchRow(ROOT + f"item-{i:02}", f"q{i}", 0, 10, 4)
                        for i in range(60))
            store_day(db, SearchDay(PROP, date(2026, 2, day), tuple(rows), 1, "visible_exhausted"))
        store_day(db, SearchDay("sc-domain:other.example", date(2026, 2, 2), (
            SearchRow(ROOT + "foreign", "foreign", 100, 100, 1),
        ), 1, "visible_exhausted"))
        self.dataset = Dataset("demo", "Demo", graph, db, PROP)
        ai = AIConfig(root, (
            Profile("openai", "synthetic", "v1", "https://api.openai.com/v1",
                    "synthetic-key", 1024, 60, Rates(100, 500)),
            Profile("llama_cpp", "synthetic-local", "v1", "http://127.0.0.1:8080/v1",
                    "", 1024, 60),
        ), 100_000_000, 10_000_000, False)
        self.settings = Settings((self.dataset,), ("testserver",), "operator", "x" * 24,
                                 ai, taxonomy, root, compositional_chat=True)
        self.auth = ("operator", "x" * 24)
        self.headers = {"X-MWA-Request": "chat", "Origin": "http://testserver"}
        self.body = {"provider": "llama_cpp", "site_id": "demo", "start": "2026-02-02",
                     "end": "2026-02-02", "question": "Count all observed pages",
                     "compositional": True}

    def client(self, settings=None):
        from fastapi.testclient import TestClient
        from marketing_web_analytics.server.app import create_app
        return TestClient(create_app(settings or self.settings))

    def post(self, client, **updates):
        return client.post("/api/v1/chat", auth=self.auth, headers=self.headers,
                           json={**self.body, **updates})

    def fake(self, payload):
        from marketing_web_analytics.ai.providers import Usage
        def generate(model, request):
            self.assertEqual(request.name, "compositional_plan")
            self.assertEqual(set(request.data), {"question", "start", "end", "previous_period_allowed"})
            self.assertNotIn("PRIVATE_", json.dumps(request.data))
            return request.schema.model_validate(payload, strict=True), Usage(100, 20, 0)
        return patch("marketing_web_analytics.ai.providers.StructuredProvider.generate", side_effect=generate)

    def test_auth_consent_scope_and_rollback(self):
        with self.fake(intent()) as generate, self.client() as client:
            self.assertEqual(client.post("/api/v1/chat", headers=self.headers, json=self.body).status_code, 401)
            self.assertEqual(client.post("/api/v1/chat", auth=self.auth, json=self.body).status_code, 403)
            for updates in ({"site_id": "other"}, {"provider": "openai"},
                            {"provider": "openai", "allow_cloud": True, "question": "mail x@example.com"},
                            {"advanced": True}, {"allow_cloud_results": True},
                            {"history": [{"question": "Earlier question"}]}):
                self.assertIn(self.post(client, **updates).status_code, (400, 404, 422))
            self.assertEqual(generate.call_count, 0)
            profiles = client.get("/api/v1/ai/providers", auth=self.auth).json()
            self.assertTrue(all(p["compositional"] for p in profiles))
        with self.fake(intent()) as generate, self.client(replace(self.settings, compositional_chat=False)) as client:
            self.assertEqual(self.post(client).status_code, 400)
            self.assertEqual(generate.call_count, 0)
            self.assertTrue(all("compositional" not in p for p in
                                client.get("/api/v1/ai/providers", auth=self.auth).json()))

    def test_both_providers_count_exact_population_and_private_payload(self):
        for provider in ("llama_cpp", "openai"):
            with self.subTest(provider=provider), self.fake(intent()) as generate, self.client() as client:
                response = self.post(client, provider=provider, allow_cloud=provider == "openai")
                self.assertEqual(response.status_code, 200, response.text)
                data = response.json()
                self.assertEqual(data["execution_mode"], "compositional")
                self.assertEqual(data["termination"], "completed")
                self.assertIn("páginas observadas: 62", data["blocks"][0]["lines"])
                self.assertNotIn("PRIVATE_QUERY", response.text)
                self.assertEqual(generate.call_count, 1)
                self.assertEqual(data["cost_nanos"], 20_000 if provider == "openai" else 0)

    def test_rank_chart_and_classification(self):
        payload = intent("rank", clause={"categories_all": ["robotica"]})
        with self.fake(payload) as generate, self.client() as client:
            response = self.post(client, provider="openai", allow_cloud=True,
                                 question="Rank robotica pages by clicks")
            self.assertEqual(response.status_code, 200, response.text)
            blocks = response.json()["blocks"]
            table, chart = blocks[1]["value"], blocks[2]["value"]
            self.assertEqual(table["rows"][0][:3], [ROOT + "a", 100, 200])
            self.assertEqual(chart["x"], [ROOT + "a"])
            self.assertEqual(chart["series"][0]["values"], [100])
            self.assertEqual(blocks[3]["type"], "classification_evidence")
            self.assertEqual(generate.call_count, 1)
        payload = intent("rank", "query")
        payload["plan"]["query_categories_all"] = ["commercial"]
        with self.fake(payload), self.client() as client:
            response = self.post(client, question="Rank commercial queries by clicks")
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["blocks"][1]["value"]["rows"][0][:3], ["quote", 1, 200])

    def test_graph_status_and_previous_period_anomaly(self):
        payload = {"mode": "selected", "plan": {
            "operation": "count", "entity": "graph_url", "root": None, "direction": None,
            "statuses": [404], "observed": None, "limit": None, "offset": 0,
        }, "change_direction": None, "anomaly_limit": None, "anomaly_offset": 0}
        with self.fake(payload), self.client() as client:
            response = self.post(client, question="Count 404 URLs")
            self.assertEqual(response.status_code, 200, response.text)
            self.assertIn("URL del grafo: 1", response.json()["blocks"][0]["lines"])
        payload = intent(mode="anomaly", anomaly_limit=10)
        with self.fake(payload) as generate, self.client() as client:
            self.assertEqual(self.post(client, question="CTR anomalies").status_code, 400)
            self.assertEqual(generate.call_count, 1)
            response = self.post(client, question="CTR anomalies", allow_previous_period=True)
            self.assertEqual(response.status_code, 200, response.text)
            blocks = response.json()["blocks"]
            self.assertEqual(blocks[1]["value"]["rows"][0][:5], [ROOT + "a", 0, 200, 100, 200])
            self.assertEqual(blocks[2]["value"]["series"][0]["values"], [0.0])
            self.assertEqual(blocks[2]["value"]["series"][1]["values"], [0.5])
            self.assertEqual(generate.call_count, 2)

    def test_unsupported_invalid_and_budget_never_fallback(self):
        unsupported = {"mode": "unsupported", "plan": None, "change_direction": None,
                       "anomaly_limit": None, "anomaly_offset": 0}
        with self.fake(unsupported) as generate, self.client() as client:
            response = self.post(client)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["termination"], "unsupported")
            self.assertEqual(generate.call_count, 1)
        with self.fake(intent(clause={"exact_keys": [ROOT + "invented"]})) as generate, self.client() as client:
            self.assertEqual(self.post(client).status_code, 400)
            self.assertEqual(generate.call_count, 1)
        small = replace(self.settings.ai, monthly_limit=1, per_call_limit=1)
        with self.fake(intent()) as generate, self.client(replace(self.settings, ai=small)) as client:
            response = self.post(client, provider="openai", allow_cloud=True)
            self.assertEqual(response.status_code, 429, response.text)
            self.assertEqual(generate.call_count, 0)

    def test_legacy_route_remains_available(self):
        from marketing_web_analytics.ai.chat import ChatPlan
        from marketing_web_analytics.ai.providers import Usage
        plan = ChatPlan(operation="metrics", group="page", sort="clicks",
                        page=None, query=None, limit=1)
        with patch("marketing_web_analytics.ai.providers.StructuredProvider.generate",
                   return_value=(plan, Usage(10, 5))) as generate, self.client() as client:
            result = self.post(client, compositional=False)
            self.assertEqual(result.status_code, 200, result.text)
            self.assertEqual(result.json()["data"]["items"][0]["clicks"], 100)
            self.assertEqual(generate.call_count, 1)


if __name__ == "__main__":
    unittest.main()
