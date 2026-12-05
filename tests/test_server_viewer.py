"""Server viewer data and authenticated page contract (no external requests)."""

import importlib.util
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from history_fixture import create_history
from marketing_web_analytics.demo import create_demo
from marketing_web_analytics.graph import write_snapshot
from marketing_web_analytics.snapshot import load_snapshot
from marketing_web_analytics.server.data import reconciliation_data, viewer_dates, viewer_records
from marketing_web_analytics.server.settings import Dataset


class ViewerDataTests(unittest.TestCase):
    def test_reconciliation_companion_is_bound_to_graph_and_directory(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory) / "demo"
            create_demo(root)
            dataset = Dataset("demo", "Demo", root / "graph.json", None, None)
            self.assertIsNone(reconciliation_data(dataset))
            graph = load_snapshot(dataset.graph)
            graph["crawl_id"] = "a" * 32
            name = "reconciliation-20261205T120000.000000Z-" + graph["crawl_id"] + ".json"
            graph["crawl"] = {"supplemental": {"reconciliation": name}}
            write_snapshot(dataset.graph, graph)
            self.assertIsNone(reconciliation_data(dataset))
            report = {"schema_version": 1, "crawl_id": graph["crawl_id"], "site": graph["site"],
                      "candidate_count": 0, "candidates": []}
            write_snapshot(root / name, report)
            self.assertEqual(reconciliation_data(dataset), report)
            write_snapshot(root / name, {**report, "crawl_id": "different"})
            with self.assertRaises(ValueError):
                reconciliation_data(dataset)
            graph["crawl"]["supplemental"]["reconciliation"] = "../" + name
            write_snapshot(dataset.graph, graph)
            with self.assertRaises(ValueError):
                reconciliation_data(dataset)

    def test_records_and_dates(self):
        with TemporaryDirectory() as directory:
            root = Path(directory) / "demo"
            create_demo(root)
            dataset = Dataset("demo", "Demo", root / "graph.json",
                              root / "analytics.sqlite", "sc-domain:example.com")
            self.assertEqual(viewer_dates(dataset)["start"], "2026-11-01")
            result = viewer_records(dataset, date(2026, 11, 1), date(2026, 11, 2))
            self.assertEqual(result["days"], 2)
            self.assertEqual(len(result["records"]), 6)
            self.assertEqual(sum(r[4] for r in result["records"]), 570)
            self.assertEqual(len(result["coverage"]), 2)
            long_result = viewer_records(dataset, date(2024, 1, 1), date(2026, 11, 2))
            self.assertGreater(long_result["days"], 500)
            self.assertEqual(long_result["records"], result["records"])
            self.assertEqual(long_result["coverage"], result["coverage"])
            with self.assertRaises(ValueError):
                viewer_records(dataset, date(2026, 11, 2), date(2026, 11, 1))


    def test_full_history_over_previous_limits(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            db = root / "history.sqlite"
            first, last = create_history(db)
            dataset = Dataset("history", "History", root / "graph.json", db,
                              "sc-domain:example.com")
            result = viewer_records(dataset, first, last)
            self.assertEqual(result["days"], 502)
            self.assertEqual(len(result["coverage"]), 502)
            self.assertEqual(len(result["records"]), 502_000)
            self.assertEqual(sum(row[3] for row in result["records"]), 502_000)
            self.assertEqual(sum(row[4] for row in result["records"]), 1_004_000)
            self.assertEqual(result["records"][0][0], first.isoformat())
            self.assertEqual(result["records"][-1][0], last.isoformat())
            self.assertEqual(viewer_dates(dataset)["start"], first.isoformat())
            self.assertEqual(viewer_dates(dataset)["end"], last.isoformat())


@unittest.skipUnless(importlib.util.find_spec("fastapi") and importlib.util.find_spec("httpx"),
                     "Install optional server dependencies")
class ViewerHTTPTests(unittest.TestCase):
    def test_page_and_static_assets(self):
        from fastapi.testclient import TestClient
        from marketing_web_analytics.server.app import create_app
        from marketing_web_analytics.server.settings import Settings

        with TemporaryDirectory() as directory:
            root = Path(directory) / "demo"
            create_demo(root)
            dataset = Dataset("demo", "Demo", root / "graph.json",
                              root / "analytics.sqlite", "sc-domain:example.com")
            settings = Settings((dataset,), ("testserver",), "operator", "x" * 24)
            auth = ("operator", "x" * 24)
            with TestClient(create_app(settings)) as client:
                self.assertEqual(client.get("/").status_code, 401)
                self.assertEqual(client.get("/ready").status_code, 401)
                self.assertEqual(client.get("/ready", auth=auth).status_code, 200)
                self.assertEqual(client.get("/api/v1/status").status_code, 401)
                status = client.get("/api/v1/status", auth=auth).json()
                self.assertEqual(status["datasets"], 1)
                self.assertEqual(status["providers"], [])
                self.assertEqual(status["scope"], "current_process")
                self.assertEqual(client.get("/api/v1/ai/usage").status_code, 401)
                usage = client.get("/api/v1/ai/usage", auth=auth)
                self.assertEqual(usage.status_code, 200)
                self.assertEqual(usage.json(), {"openai": None})
                self.assertEqual(client.get("/assets/viewer.js").status_code, 401)
                page = client.get("/", auth=auth)
                self.assertEqual(page.status_code, 200, page.text[:300])
                self.assertIn("connect-src 'self'", page.headers["Content-Security-Policy"])
                self.assertNotIn("'unsafe-inline'", page.headers["Content-Security-Policy"])
                self.assertNotIn("__WASM__", page.text)
                self.assertIn('id="analysis-chat"', page.text)
                self.assertIn('id="backlinks-file"', page.text)
                self.assertIn('id="analysis-url-history"', page.text)
                endpoint = "/api/v1/sites/demo/reconciliation"
                self.assertEqual(client.get(endpoint).status_code, 401)
                self.assertIsNone(client.get(endpoint, auth=auth).json())
                self.assertIn('src="/assets/viewer.js"', page.text)
                self.assertEqual(client.get("/assets/viewer.js", auth=auth).status_code, 200)
                self.assertEqual(client.get("/assets/unknown", auth=auth).status_code, 404)
                self.assertEqual(client.get("/api/v1/sites/demo/dates", auth=auth).status_code, 200)
                response = client.get("/api/v1/sites/demo/viewer-records", auth=auth,
                                      params={"start": "2026-11-01", "end": "2026-11-02"})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(len(response.json()["records"]), 6)
