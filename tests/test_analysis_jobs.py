"""Durable job state, cooperative cancellation and authenticated analysis API."""

import importlib.util
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from marketing_web_analytics.intelligence.jobs import JobBusy, JobRunner, JobStore


def wait_for(store, identifier, states):
    for _ in range(200):
        value = store.get(identifier)
        if value["state"] in states:
            return value
        time.sleep(.025)
    raise AssertionError("Job did not reach expected state")


class JobTests(unittest.TestCase):
    def test_persistence_cancel_and_recover(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "jobs.sqlite"
            store = JobStore(path)
            orphan = store.create({"kind": "report"})
            store.recover()
            self.assertEqual(store.get(orphan)["state"], "interrupted")
            runner = JobRunner(store)
            entered, release = Event(), Event()

            def operation(checkpoint):
                checkpoint(0, 2)
                entered.set()
                if not release.wait(5):
                    raise RuntimeError("Test timeout")
                checkpoint(1, 2)
                return {"ok": True}

            try:
                identifier = runner.submit({"kind": "classify"}, operation)
                self.assertTrue(entered.wait(5))
                with self.assertRaises(JobBusy):
                    runner.submit({"kind": "report"}, operation)
                self.assertTrue(store.cancel(identifier))
                release.set()
                result = wait_for(store, identifier, {"cancelled"})
                self.assertIsNone(result["result"])
                done = runner.submit({"kind": "report"}, lambda checkpoint: {"ok": True})
                self.assertEqual(wait_for(store, done, {"completed"})["result"], {"ok": True})
                self.assertEqual(JobStore(path).get(done)["state"], "completed")
            finally:
                release.set()
                runner.close()


@unittest.skipUnless(importlib.util.find_spec("fastapi") and importlib.util.find_spec("httpx"),
                     "Optional web dependencies")
class JobHTTPTests(unittest.TestCase):
    def test_report_and_boundaries_without_ai(self):
        from fastapi.testclient import TestClient
        from marketing_web_analytics.demo import create_demo
        from marketing_web_analytics.server.app import create_app
        from marketing_web_analytics.server.settings import Dataset, Settings

        with TemporaryDirectory() as directory:
            root = Path(directory)
            demo = root / "demo"
            create_demo(demo)
            taxonomy = root / "taxonomy.toml"
            taxonomy.write_text('version="test"\n[[categories]]\nid="product"\ndimension="topic"\n'
                                'label="Product"\naliases=["product"]\n', encoding="utf-8")
            dataset = Dataset("demo", "Demo", demo / "graph.json",
                              demo / "analytics.sqlite", "sc-domain:example.com")
            settings = Settings((dataset,), ("testserver",), "operator", "x" * 24,
                                taxonomy=taxonomy, analysis_state=root)
            auth = ("operator", "x" * 24)
            headers = {"X-MWA-Request": "analysis", "Origin": "http://testserver"}
            payload = {"kind": "report", "site_id": "demo", "start": "2026-11-02", "end": "2026-11-02"}
            with TestClient(create_app(settings)) as client:
                self.assertEqual(client.get("/api/v1/jobs").status_code, 401)
                self.assertEqual(client.post("/api/v1/jobs", auth=auth, json=payload).status_code, 403)
                self.assertEqual(client.post("/api/v1/jobs", auth=auth, headers=headers,
                                             json={**payload, "site_id": "unknown"}).status_code, 404)
                self.assertEqual(client.post("/api/v1/jobs", auth=auth, headers=headers,
                                             json={**payload, "kind": "classify", "provider": "openai"}).status_code, 400)
                response = client.post("/api/v1/jobs", auth=auth, headers=headers, json=payload)
                self.assertEqual(response.status_code, 202, response.text)
                identifier = response.json()["id"]
                store = JobStore(root / "analysis-jobs.sqlite")
                result = wait_for(store, identifier, {"completed", "failed"})
                self.assertEqual(result["state"], "completed", result)
                self.assertEqual(result["result"]["taxonomy"]["version"], "test")
                self.assertEqual(client.get("/api/v1/jobs/" + identifier, auth=auth).status_code, 200)
                recent = client.get("/api/v1/jobs", auth=auth).json()
                self.assertNotIn("result", recent[0])
                self.assertEqual(client.post("/api/v1/jobs/" + identifier + "/cancel",
                                             auth=auth, headers=headers).status_code, 409)

                term = next(t["query"] for t in result["result"]["terms"] if t["current"])
                revision = result["result"]["taxonomy"]["revision"]
                review = {"site_id": "demo", "start": payload["start"], "end": payload["end"],
                          "term": term, "revision": revision, "labels": []}
                self.assertEqual(client.post("/api/v1/analysis/review", auth=auth, json=review).status_code, 403)
                self.assertEqual(client.post("/api/v1/analysis/review", auth=auth, headers=headers,
                                             json={**review, "revision": "old"}).status_code, 409)
                self.assertEqual(client.post("/api/v1/analysis/review", auth=auth, headers=headers,
                                             json=review).status_code, 200)
                new = client.post("/api/v1/jobs", auth=auth, headers=headers, json=payload).json()["id"]
                updated = wait_for(store, new, {"completed", "failed"})["result"]
                self.assertEqual(updated["taxonomy"]["manual_current_terms"], 1)
