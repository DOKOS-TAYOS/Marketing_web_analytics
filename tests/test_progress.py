"""Progress updates reflect acquisition results and include idle time."""

import unittest
from io import StringIO
from threading import Event
from unittest.mock import patch

from marketing_web_analytics.crawl import Acquisition
from marketing_web_analytics.progress import CrawlProgress


class ProgressTests(unittest.TestCase):
    def test_periodic_reporting_during_idle_and_final_counts(self) -> None:
        received = Event()
        messages = []

        def capture(message: str, *args: object) -> None:
            messages.append(message % args)
            if len(messages) >= 2:
                received.set()

        with patch("marketing_web_analytics.progress._LOG.info", side_effect=capture):
            with CrawlProgress(15, 50, interval=0.02) as progress:
                progress.request_started()
                progress.set_phase("pages")
                progress.request_started()
                progress.acquisition_finished(Acquisition("https://example.com/", None, None,
                                                          "acquisition_failed"))
                self.assertTrue(received.wait(3))
                # No additional acquisition completes during this period.
            self.assertFalse(progress._thread.is_alive())
        self.assertIn("acquisitions 0/15", messages[0])
        self.assertIn("Crawl [finished]", messages[-1])
        self.assertIn("acquisitions 1/15", messages[-1])
        self.assertIn("requests 2/50", messages[-1])
        self.assertIn("acquisition errors 1", messages[-1])
        self.assertIn("acquisitions/s avg", messages[-1])
        self.assertNotIn("example.com", "".join(messages))

    def test_reporting_thread_stops_on_exception(self) -> None:
        with patch("marketing_web_analytics.progress._LOG.info"):
            with self.assertRaises(RuntimeError):
                with CrawlProgress(1, 2) as progress:
                    raise RuntimeError("fixture")
            self.assertFalse(progress._thread.is_alive())

    def test_interactive_updates_reuse_one_line(self) -> None:
        stream = StringIO()
        with patch("marketing_web_analytics.progress._LOG.info") as log:
            with CrawlProgress(10, 20, stream=stream) as progress:
                progress.request_started()
                progress._emit()
            self.assertEqual(log.call_count, 1)
        self.assertIn("1/20 requests", stream.getvalue())
        self.assertNotIn("\n", stream.getvalue())
        self.assertGreaterEqual(stream.getvalue().count("\r"), 3)
