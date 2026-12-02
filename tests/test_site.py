import unittest
from pathlib import Path
from unittest.mock import patch

from marketing_web_analytics.config import Config, CrawlLimits
from marketing_web_analytics.network import NetworkPolicy
from marketing_web_analytics.robots import parse_robots
from marketing_web_analytics.site import SiteSession
from marketing_web_analytics.transport import (
    HttpTransport, RequestDenied, Response, SessionDeadlineExceeded, TransportError,
)


ROOT = "https://example.com"


class SiteTests(unittest.TestCase):
    def test_policy_is_required_and_delay_only_increases(self) -> None:
        limits = CrawlLimits(download_delay=0.5)
        config = Config(ROOT, limits, Path("data"))
        robots = parse_robots(ROOT, b"User-agent: *\nDisallow: /private\nCrawl-delay: 2")
        with patch("marketing_web_analytics.site.load_robots", return_value=robots):
            session = SiteSession(config)
        with patch.object(session.transport, "get") as get:
            get.return_value = Response(ROOT + "/", 200, "text/html", None, b"", ())
            session.get(ROOT, media_types=frozenset({"text/html"}))
            with self.assertRaises(RequestDenied):
                session.get(ROOT + "/private", media_types=frozenset({"text/html"}))
            get.assert_called_once()
            allow = get.call_args.kwargs["allow"]
            self.assertTrue(allow(ROOT + "/"))
            self.assertFalse(allow(ROOT + "/private"))
            self.assertFalse(allow("http://example.com/"))
        self.assertEqual(session.transport._delay, 2)
        session.transport.require_delay(0)
        self.assertEqual(session.transport._delay, 2)

    def test_http_origin_cannot_use_https_without_policy(self) -> None:
        root = "http://example.com"
        config = Config(root, CrawlLimits(), Path("data"))
        with patch("marketing_web_analytics.site.load_robots", return_value=parse_robots(root, b"")):
            session = SiteSession(config)
        with patch.object(session.transport, "get") as get:
            with self.assertRaises(RequestDenied):
                session.get(ROOT, media_types=frozenset({"text/html"}))
            get.assert_not_called()

    def test_throttling_stops_session(self) -> None:
        config = Config(ROOT, CrawlLimits(), Path("data"))
        with patch("marketing_web_analytics.site.load_robots", return_value=parse_robots(ROOT, b"")):
            session = SiteSession(config)
        with patch.object(session.transport, "get") as get:
            get.return_value = Response(ROOT + "/", 429, None, None, None, ())
            session.get(ROOT, media_types=frozenset({"text/html"}))
            self.assertTrue(session.stopped)
            with self.assertRaises(TransportError):
                session.get(ROOT, media_types=frozenset({"text/html"}))
            get.assert_called_once()

    def test_session_deadline_prevents_sleep_and_new_attempt(self) -> None:
        transport = HttpTransport(NetworkPolicy(ROOT), CrawlLimits(max_duration_seconds=1))
        with (
            patch("marketing_web_analytics.transport.monotonic", return_value=0.0),
            patch("marketing_web_analytics.transport.sleep") as wait,
        ):
            self.assertEqual(transport._begin_attempt(), 1.0)
            transport.require_delay(2)
            with self.assertRaises(SessionDeadlineExceeded):
                transport._begin_attempt()
            wait.assert_not_called()
        self.assertEqual(transport.attempts, 1)

    def test_session_deadline_after_elapsed_time(self) -> None:
        transport = HttpTransport(NetworkPolicy(ROOT), CrawlLimits(max_duration_seconds=1))
        with patch("marketing_web_analytics.transport.monotonic", return_value=0.0):
            transport._begin_attempt()
        with patch("marketing_web_analytics.transport.monotonic", return_value=1.0):
            with self.assertRaises(SessionDeadlineExceeded):
                transport.check_deadline()
