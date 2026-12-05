"""Historical source reuse is local, property-specific and non-mutating."""
import tempfile
import unittest
from datetime import date
from pathlib import Path

from marketing_web_analytics.analytics import store_day
from marketing_web_analytics.collected_urls import UrlCandidate, search_console_urls
from marketing_web_analytics.gsc import SearchDay, SearchRow


class CollectedUrlsTests(unittest.TestCase):
    def test_missing_database_does_not_create_file(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "missing.sqlite"
            self.assertEqual(search_console_urls(database, "sc-domain:example.com"), ())
            self.assertFalse(database.exists())

    def test_history_deduplicates_raw_urls_and_filters_exact_property(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "history.sqlite"
            prop = "sc-domain:example.com"
            url = "https://example.com/old"
            for day, rows in (
                (date(2025, 1, 1), (SearchRow(url, "a", 1, 2, 1.0),)),
                (date(2026, 1, 1), (SearchRow(url, "b", 0, 4, 2.0),
                                    SearchRow(url, "c", 0, 1, 1.0))),
            ):
                store_day(database, SearchDay(prop, day, rows, 1, "visible_exhausted"))
            store_day(database, SearchDay("sc-domain:other.example", date(2026, 1, 1),
                      (SearchRow("https://other.example/", "a", 1, 1, 1.0),),
                      1, "visible_exhausted"))
            original = database.read_bytes()
            self.assertEqual(search_console_urls(database, prop),
                             (UrlCandidate(url, "search_console", "2026-01-01", "2025-01-01", 1, 7),))
            self.assertEqual(database.read_bytes(), original)
