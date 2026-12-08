import tempfile
import unittest
from pathlib import Path

from marketing_web_analytics.cli import _operational_config, _pilot_config
from marketing_web_analytics.config import Config, CrawlLimits, load_config


class ConfigTests(unittest.TestCase):
    def load(self, content: str) -> Config:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            path.write_text(content, encoding="utf-8")
            return load_config(path)

    def test_example(self) -> None:
        config = load_config(Path("examples/legacy/config.example.toml"))
        self.assertEqual(config.allowed_host, "example.com")
        self.assertEqual(config.limits.max_pages, 1000)
        self.assertEqual(config.output_directory, Path("examples/legacy/data/output"))

    def test_defaults_and_paths(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            path.write_text('[site]\nstart_url = "HTTPS://Example.com:443/a#x"\n',
                            encoding="utf-8")
            config = load_config(path)
            self.assertEqual(config.start_url, "https://example.com/a")
            self.assertEqual(config.output_directory, path.parent / "data/output")
            self.assertEqual(config.limits, CrawlLimits())
            self.assertFalse(config.output_directory.exists())

    def test_operator_budgets_are_not_silently_clamped(self) -> None:
        from dataclasses import replace
        limits = CrawlLimits(max_pages=100_000, max_requests=1_000_000,
                             max_discovered_urls=1_000_000, max_links=2_000_000,
                             max_total_response_bytes=64 * 1024**3,
                             max_duration_seconds=604800, download_delay=0.1)
        config = Config("https://example.com/", limits, Path("data"))
        self.assertEqual(_operational_config(config).limits,
                         replace(limits, download_delay=1.0))
        pilot = _pilot_config(config).limits
        self.assertEqual(pilot.max_pages, 25)
        self.assertEqual(pilot.max_links, 5000)
        self.assertEqual(pilot.max_duration_seconds, 120)
        self.assertEqual(pilot.download_delay, 1.0)

    def test_invalid_config(self) -> None:
        valid = '[site]\nstart_url = "https://example.com/"\n'
        for content in (
            "",
            '[site]\nstart_url = 123',
            '[site]\nstart_url = "file:///tmp/x"',
            '[site]\nstart_url = "https://127.0.0.1/"',
            valid + "[crawler]\nmax_pages = true",
            valid + "[crawler]\nmax_pages = 0",
            valid + "[crawler]\nmax_pages = 100001",
            valid + "[crawler]\nmax_requests = 1",
            valid + "[crawler]\nrespect_robots_txt = false",
            valid + "[crawler]\ntimeout_seconds = nan",
            valid + "[crawler]\ndownload_delay = inf",
            valid + "[crawler]\nmax_response_bytes = 100",
            valid + "[crawler]\nmax_pgaes = 3",
            valid + "[output]\ndirectory = 123",
            valid + "[search_console]\nproperty = 'x'",
        ):
            with self.subTest(content=content), self.assertRaises(ValueError):
                self.load(content)
