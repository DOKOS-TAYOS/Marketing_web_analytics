import json
import subprocess
import sys
import unittest
from threading import Event, Timer
from time import monotonic
from unittest.mock import patch

from marketing_web_analytics.config import CrawlLimits
from marketing_web_analytics.network import NetworkPolicy, NetworkPolicyError
from marketing_web_analytics.transport import (
    AcquisitionFailure, AttemptDeadlineExceeded, CrawlCancelled, HttpTransport,
    ResponseBudgetExceeded, ResponseTooLarge, TransportError,
)


class WorkerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = "https://example.com/"
        self.transport = HttpTransport(NetworkPolicy(self.root), CrawlLimits(
            max_response_bytes=1024))
        self.types = frozenset({"text/html"})

    def test_worker_validates_url_before_network_io(self) -> None:
        # A real child process, but an invalid target that must never resolve.
        with self.assertRaises(NetworkPolicyError):
            self.transport._run_hop("https://other.example/", self.types, monotonic() + 10)

    def test_worker_result_and_payload(self) -> None:
        completed = subprocess.CompletedProcess([], 0, stdout=json.dumps(
            {"result": [200, "text/html", "utf-8", "YWJj", None]}).encode())
        with patch("marketing_web_analytics.transport.subprocess.run",
                   return_value=completed) as run:
            result = self.transport._run_hop(self.root, self.types, monotonic() + 5)
        self.assertEqual(result, (200, "text/html", "utf-8", b"abc", None))
        self.assertEqual(run.call_args.args[0],
                         [sys.executable, "-m", "marketing_web_analytics._http_worker"])
        payload = json.loads(run.call_args.kwargs["input"])
        self.assertEqual(payload["url"], self.root)
        self.assertEqual(payload["max_response_bytes"], 1024)
        self.assertGreater(run.call_args.kwargs["timeout"], 0)

    def test_worker_rejects_bad_response(self) -> None:
        for output in (b"not json", b"{}", b'{"result":[]}',
                       b'{"result":[200,null,null,"??",null]}',
                       json.dumps({"result": [200, None, None, "A" * 1400, None]}).encode()):
            with self.subTest(output=output[:40]), patch(
                "marketing_web_analytics.transport.subprocess.run",
                return_value=subprocess.CompletedProcess([], 0, stdout=output),
            ), self.assertRaises(TransportError):
                self.transport._run_hop(self.root, self.types, monotonic() + 5)

    def test_real_blocking_child_is_terminated(self) -> None:
        # Exercise subprocess timeout/cleanup without DNS, sockets or public sites.
        real_run = subprocess.run

        def blocked(_args: list[str], **kwargs: object) -> subprocess.CompletedProcess:
            return real_run([sys.executable, "-c", "import time; time.sleep(60)"], **kwargs)

        with patch("marketing_web_analytics.transport.subprocess.run", side_effect=blocked):
            start = monotonic()
            with self.assertRaises(AttemptDeadlineExceeded):
                self.transport._run_hop(self.root, self.types, start + 0.5)
            self.assertLess(monotonic() - start, 10.0)

    def test_expired_deadline_does_not_spawn(self) -> None:
        with patch("marketing_web_analytics.transport.subprocess.run") as run:
            with self.assertRaises(AttemptDeadlineExceeded):
                self.transport._run_hop(self.root, self.types, monotonic() - 1)
            run.assert_not_called()

    def test_cancelled_before_worker_start(self) -> None:
        cancelled = Event()
        cancelled.set()
        transport = HttpTransport(NetworkPolicy(self.root), CrawlLimits(),
                                  cancellation=cancelled)
        with patch("marketing_web_analytics.transport.subprocess.Popen") as popen:
            with self.assertRaises(CrawlCancelled):
                transport.get(self.root, allow=lambda url: True)
            popen.assert_not_called()
        self.assertEqual(transport.attempts, 0)

    def test_cancel_active_child_reaps_process(self) -> None:
        cancelled = Event()
        transport = HttpTransport(NetworkPolicy(self.root), CrawlLimits(),
                                  cancellation=cancelled)
        real_popen = subprocess.Popen
        children = []
        timers = []

        def blocked(_args: list[str], **kwargs: object) -> subprocess.Popen:
            child = real_popen([sys.executable, "-c", "import time; time.sleep(60)"], **kwargs)
            children.append(child)
            timer = Timer(0.5, cancelled.set)
            timers.append(timer)
            timer.start()
            return child

        try:
            with patch("marketing_web_analytics.transport.subprocess.Popen", side_effect=blocked):
                with self.assertRaises(CrawlCancelled):
                    transport.get(self.root, allow=lambda url: True)
        finally:
            for timer in timers:
                timer.cancel()
                timer.join()
        self.assertEqual(len(children), 1)
        self.assertIsNotNone(children[0].poll())

    def test_total_accepted_body_budget_clamps_worker_and_stops(self) -> None:
        transport = HttpTransport(NetworkPolicy(self.root), CrawlLimits(
            max_response_bytes=2048, max_total_response_bytes=1500))
        completed = subprocess.CompletedProcess([], 0, stdout=json.dumps(
            {"result": [200, "text/html", "utf-8", "YWJj", None]}).encode())
        with patch("marketing_web_analytics.transport.subprocess.run", return_value=completed) as run:
            transport.get(self.root, allow=lambda url: True)
        self.assertEqual(json.loads(run.call_args.kwargs["input"])["max_response_bytes"], 1500)
        self.assertEqual(transport.body_bytes, 3)
        with patch.object(transport, "_run_hop", return_value=(200, "text/html", None,
                                                               b"x" * 1000, None)):
            transport.get(self.root, allow=lambda url: True)
        self.assertEqual(transport.body_bytes, 1003)
        with patch.object(transport, "_run_hop") as hop:
            with self.assertRaises(ResponseBudgetExceeded):
                transport.get(self.root, allow=lambda url: True)
            hop.assert_not_called()
        self.assertEqual(transport.attempts, 2)


    def test_conditional_worker_result_and_payload(self) -> None:
        completed = subprocess.CompletedProcess([], 0, stdout=json.dumps(
            {"result": [304, None, None, None, None, '"tag"']}).encode())
        with patch("marketing_web_analytics.transport.subprocess.run",
                   return_value=completed) as run:
            result = self.transport.get(self.root, allow=lambda url: True,
                                        capture_etag=True, etag='"tag"')
        self.assertEqual((result.status, result.etag, result.body), (304, '"tag"', None))
        payload = json.loads(run.call_args.kwargs["input"])
        self.assertTrue(payload["capture_etag"])
        self.assertEqual(payload["etag"], '"tag"')
        self.assertEqual(self.transport.body_bytes, 0)


    def test_worker_preserves_diagnostic_codes(self) -> None:
        for code in AcquisitionFailure.CODES:
            result = subprocess.CompletedProcess([], 0, stdout=json.dumps({"error": code}).encode())
            with self.subTest(code=code), patch("marketing_web_analytics.transport.subprocess.run",
                                                return_value=result):
                with self.assertRaises(AcquisitionFailure) as caught:
                    self.transport._run_hop(self.root, self.types, monotonic() + 5)
                self.assertEqual(caught.exception.code, code)
        result = subprocess.CompletedProcess([], 0, stdout=b'{"error":"timeout"}')
        with patch("marketing_web_analytics.transport.subprocess.run", return_value=result):
            with self.assertRaises(AttemptDeadlineExceeded):
                self.transport._run_hop(self.root, self.types, monotonic() + 5)

    def test_worker_size_error_distinguishes_remaining_budget(self) -> None:
        result = subprocess.CompletedProcess([], 0, stdout=b'{"error":"response_too_large"}')
        with patch("marketing_web_analytics.transport.subprocess.run", return_value=result):
            with self.assertRaises(ResponseTooLarge):
                self.transport._run_hop(self.root, self.types, monotonic() + 5)
            bounded = HttpTransport(NetworkPolicy(self.root), CrawlLimits(
                max_response_bytes=2048, max_total_response_bytes=1500))
            with self.assertRaises(ResponseBudgetExceeded):
                bounded._run_hop(self.root, self.types, monotonic() + 5)
