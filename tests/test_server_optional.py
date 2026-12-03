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
