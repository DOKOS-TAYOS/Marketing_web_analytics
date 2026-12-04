"""Operational telemetry is bounded, sanitized and independent of billing."""

import json
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from marketing_web_analytics.intelligence.jobs import JobRunner, JobStore
from marketing_web_analytics.server.observability import Observability, process_resources
from marketing_web_analytics.telemetry import Telemetry, correlation


class TelemetryTests(unittest.TestCase):
    def test_retention_and_restart(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "telemetry.sqlite"
            telemetry = Telemetry(path, max_events=3)
            for i in range(5):
                with correlation(request_id=str(i)):
                    telemetry.emit("http", method="GET", route="/api/v1/sites/{site_id}/graph",
                                   status=200, elapsed_ms=1.5)
            restarted = Telemetry(path, max_events=3)
            self.assertEqual([e["request_id"] for e in restarted.recent(3)], ["4", "3", "2"])
            self.assertNotEqual(telemetry.instance, restarted.instance)
            self.assertEqual(restarted.summary()["retained_events"], 3)
            with patch.object(Telemetry, "connect", side_effect=sqlite3.OperationalError("private secret")):
                telemetry.emit("service", outcome="started")
            self.assertEqual(telemetry.summary()["write_failures_current_process"], 1)
            self.assertNotIn("private secret", json.dumps(telemetry.recent(3)))

    def test_allowlist_and_http_metrics(self) -> None:
        telemetry = Telemetry()
        observation = Observability(telemetry)
        with correlation(request_id="generated"):
            observation.begin()
            observation.record("GET", "/health", 200, .001)
            observation.record("GET", "/api/v1/sites/{site_id}/metrics", 503, .125)
            observation.end()
        telemetry.emit("http", method="GET", route="/", status=200, prompt="private prompt")
        self.assertEqual(telemetry.summary()["write_failures_current_process"], 1)
        self.assertEqual(len(telemetry.recent()), 1)
        self.assertNotIn("private prompt", json.dumps(telemetry.recent()))
        metrics = observation.summary()
        self.assertEqual(metrics["active_requests"], 0)
        self.assertEqual(metrics["peak_active_requests"], 1)
        self.assertEqual(metrics["requests_by_status"], {"2xx": 1, "5xx": 1})
        self.assertEqual(sum(sum(row["latency_buckets"]) for row in metrics["routes"]), 2)
        self.assertGreaterEqual(process_resources(None)["cpu_seconds"], 0)

    def test_job_context_survives_thread_boundary(self) -> None:
        with TemporaryDirectory() as directory:
            telemetry = Telemetry(Path(directory) / "telemetry.sqlite")
            runner = JobRunner(JobStore(Path(directory) / "jobs.sqlite"), telemetry)

            def operation(checkpoint) -> dict:
                checkpoint(1, 1)
                telemetry.emit("service", outcome="test")
                return {"sensitive": "never in event"}

            with correlation(request_id="request-test"):
                identifier = runner.submit({"kind": "report"}, operation)
            runner.executor.shutdown(wait=True)
            events = telemetry.recent()
            self.assertEqual({e["job_id"] for e in events}, {identifier})
            self.assertEqual({e["request_id"] for e in events}, {"request-test"})
            self.assertEqual({e["outcome"] for e in events}, {"queued", "running", "test", "completed"})
            self.assertNotIn("never in event", json.dumps(events))
