"""Regression tests for shared SQLite connection policies."""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from marketing_web_analytics._sqlite import connect_untrusted, read_analytics


class SQLitePolicyTests(unittest.TestCase):
    def test_private_store_policy(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "state.sqlite"
            with closing(connect_untrusted(path, timeout=0.25)) as connection, connection:
                self.assertEqual(connection.execute("PRAGMA trusted_schema").fetchone()[0], 0)
                self.assertEqual(connection.execute("PRAGMA busy_timeout").fetchone()[0], 250)
                connection.execute("CREATE TABLE state(value TEXT)")
                connection.execute("INSERT INTO state VALUES ('ok')")
            with closing(connect_untrusted(path)) as connection:
                self.assertEqual(connection.execute("SELECT value FROM state").fetchone(), ("ok",))

    def test_read_only_policy_and_connection_lifetime(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "analytics.sqlite"
            with closing(sqlite3.connect(path)) as connection, connection:
                connection.execute("PRAGMA user_version=1")
                connection.execute("CREATE TABLE metrics(value INTEGER)")
            uri = path.as_uri() + "?mode=ro"
            with read_analytics(uri, timeout=3.0, deadline_seconds=5) as connection:
                self.assertEqual(connection.execute("PRAGMA trusted_schema").fetchone()[0], 0)
                self.assertEqual(connection.execute("PRAGMA query_only").fetchone()[0], 1)
                self.assertEqual(connection.execute("PRAGMA busy_timeout").fetchone()[0], 3000)
                with self.assertRaises(sqlite3.OperationalError):
                    connection.execute("INSERT INTO metrics VALUES (1)")
            with self.assertRaises(sqlite3.ProgrammingError):
                connection.execute("SELECT 1")

    def test_rejects_missing_or_unsupported_database(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "analytics.sqlite"
            uri = path.as_uri() + "?mode=ro"
            with self.assertRaises(sqlite3.OperationalError):
                with read_analytics(uri):
                    self.fail("Missing database accepted")
            self.assertFalse(path.exists())
            with closing(sqlite3.connect(path)):
                pass
            with self.assertRaisesRegex(ValueError, "Unsupported analytics schema version"):
                with read_analytics(uri):
                    self.fail("Unsupported schema accepted")
