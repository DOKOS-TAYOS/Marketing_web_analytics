"""Regression tests for the shared atomic publication helper."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from marketing_web_analytics._atomic import atomic_output


class AtomicOutputTests(unittest.TestCase):
    def test_text_and_binary_modes(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "output"
            target.write_bytes(b"old")
            with atomic_output(target, newline="\n") as stream:
                stream.write("café\n")
                self.assertEqual(target.read_bytes(), b"old")
            self.assertEqual(target.read_bytes(), "café\n".encode("utf-8"))
            with atomic_output(target, mode="wb") as stream:
                stream.write(b"\x00\xff")
            self.assertEqual(target.read_bytes(), b"\x00\xff")
            self.assertEqual(list(target.parent.iterdir()), [target])

    def test_failures_preserve_destination_and_remove_temporary_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "output"
            target.write_bytes(b"old")
            for failure in ("write", "fsync", "replace"):
                with self.subTest(failure=failure):
                    if failure == "write":
                        with self.assertRaises(RuntimeError):
                            with atomic_output(target) as stream:
                                stream.write("partial")
                                raise RuntimeError("write failed")
                    else:
                        with patch(f"marketing_web_analytics._atomic.os.{failure}",
                                   side_effect=OSError("publication failed")):
                            with self.assertRaises(OSError):
                                with atomic_output(target) as stream:
                                    stream.write("new")
                    self.assertEqual(target.read_bytes(), b"old")
                    self.assertEqual(list(target.parent.iterdir()), [target])
