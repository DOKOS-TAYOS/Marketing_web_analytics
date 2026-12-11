"""Offline regression for optional, bounded chat progress metadata."""

import unittest
from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor

from marketing_web_analytics.chat_progress import (
    ChatProgress, MAX_ACTIVE, MAX_STAGES, report_progress,
)


class ChatProgressTests(unittest.TestCase):
    def test_scoped_bounded_and_ephemeral(self) -> None:
        progress = ChatProgress()
        first, second = ("a", "1"), ("b", "1")
        report_progress("planning")
        self.assertEqual(progress.snapshot(first), [])
        with progress.track(first):
            report_progress("planning")
            report_progress("planning")
            report_progress("private question or SQL")
            self.assertEqual(progress.snapshot(first), ["preparing", "planning"])
            self.assertEqual(progress.snapshot(second), [])
            with ThreadPoolExecutor(max_workers=1) as pool:
                pool.submit(report_progress, "sql").result()
                self.assertEqual(progress.snapshot(first), ["preparing", "planning"])
            for _ in range(MAX_STAGES):
                report_progress("metrics")
                report_progress("reasoning")
            self.assertEqual(len(progress.snapshot(first)), MAX_STAGES)
            self.assertEqual(progress.snapshot(first)[-1], "reasoning")
        self.assertEqual(progress.snapshot(first), [])
        with self.assertRaises(RuntimeError), progress.track(second):
            report_progress("planning")
            raise RuntimeError("synthetic")
        self.assertEqual(progress.snapshot(second), [])

    def test_active_capacity_and_no_registration_without_identifier(self) -> None:
        progress = ChatProgress()
        with progress.track(None):
            report_progress("planning")
            self.assertEqual(progress.snapshot(None), [])
        with ExitStack() as stack:
            for index in range(MAX_ACTIVE):
                stack.enter_context(progress.track(("actor", str(index))))
            extra = ("actor", "extra")
            with progress.track(extra):
                self.assertEqual(progress.snapshot(extra), [])
        self.assertEqual(progress.snapshot(("actor", "0")), [])


if __name__ == "__main__":
    unittest.main()
