"""Ensure interrupted collection reaps a real blocked process."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from marketing_web_analytics.cli import main
from marketing_web_analytics.gsc_process import wait_for_worker


class CollectionProcessTests(unittest.TestCase):
    def test_interrupt_stops_real_blocked_child(self) -> None:
        with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"]) as child:
            with patch("marketing_web_analytics.gsc_process.sleep", side_effect=KeyboardInterrupt):
                self.assertEqual(wait_for_worker(child), 130)
            self.assertIsNotNone(child.poll())

    def test_cli_delegates_to_interruptible_worker(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            args = ["collect-gsc", "--database", str(Path(root)/"analytics.sqlite"),
                    "--client-secrets", str(Path(root)/"secret.json"), "--property",
                    "sc-domain:example.com", "--start", "2026-11-01", "--end",
                    "2026-11-02", "--confirm-authorized", "--verbose"]
            with patch("marketing_web_analytics.cli.run_worker", return_value=130) as run:
                self.assertEqual(main(args), 130)
                run.assert_called_once_with(args)

    def test_log_file_safe_and_no_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            log = Path(root)/"run.log"
            args = ["collect-gsc", "--database", str(Path(root)/"analytics.sqlite"),
                    "--client-secrets", str(Path(root)/"secret.json"), "--property",
                    "sc-domain:example.com", "--start", "2026-11-01", "--end",
                    "2026-11-02", "--confirm-authorized", "--verbose", "--log-file", str(log)]
            from contextlib import contextmanager
            @contextmanager
            def fixture(path: Path):
                yield lambda prop, body: {"responseAggregationType": "byPage"}
            with patch("marketing_web_analytics.cli.open_google_query", fixture):
                self.assertEqual(main(args, _collection_worker=True), 0)
                data = log.read_text(encoding="utf-8")
                self.assertIn("HTTP request 1/200", data)
                self.assertIn("Day 2026-11-02 saved", data)
                self.assertNotIn("example.com", data)
                self.assertNotIn("secret.json", data)
                self.assertEqual(main(args, _collection_worker=True), 2)
                self.assertEqual(log.read_text(encoding="utf-8"), data)
