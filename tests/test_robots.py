import unittest
from unittest.mock import Mock

from marketing_web_analytics.network import NetworkPolicy
from marketing_web_analytics.robots import RobotsError, load_robots, parse_robots
from marketing_web_analytics.transport import Response, TransportError


ROOT = "https://example.com"


class RobotsTests(unittest.TestCase):
    def test_group_selection_merge_and_longest_match(self) -> None:
        policy = parse_robots(ROOT, b"""
User-agent: *
Disallow: /
User-agent: MarketingWebAnalytics
Disallow: /private
Allow: /private/public
User-agent: marketingwebanalytics
Disallow: /secret
Allow: /secret
""")
        self.assertTrue(policy.allows(ROOT + "/"))
        self.assertFalse(policy.allows(ROOT + "/private/a"))
        self.assertTrue(policy.allows(ROOT + "/private/public/a"))
        self.assertTrue(policy.allows(ROOT + "/secret"))

    def test_wildcards_anchor_query_and_encoding(self) -> None:
        policy = parse_robots(ROOT, """
User-agent: *
Disallow: /*.pdf$
Disallow: /search?token=*
Disallow: /café
Disallow: /%7eprivate
Disallow: /a%2fb
""".encode())
        for path in ("/a.pdf", "/dir/b.pdf", "/search?token=x", "/caf%C3%A9",
                     "/~private", "/a%2Fb"):
            with self.subTest(path=path):
                self.assertFalse(policy.allows(ROOT + path))
        for path in ("/a.pdf?x=1", "/search?q=x", "/a/b"):
            self.assertTrue(policy.allows(ROOT + path))

    def test_origin_binding(self) -> None:
        policy = parse_robots(ROOT, b"")
        self.assertTrue(policy.allows(ROOT + "/"))
        self.assertFalse(policy.allows("http://example.com/"))
        self.assertFalse(policy.allows("https://sub.example.com/"))
        policy = parse_robots("http://example.com", b"")
        self.assertFalse(policy.allows(ROOT + "/"))

    def test_delay_and_sitemap(self) -> None:
        policy = parse_robots(ROOT, b"""
User-agent: *
Crawl-delay: 2.5
Sitemap: https://example.com/sitemap.xml
Crawl-delay: 3
Sitemap: https://example.com/sitemap.xml
""")
        self.assertEqual(policy.crawl_delay, 3)
        self.assertEqual(policy.sitemaps, (ROOT + "/sitemap.xml",))

    def test_invalid_or_unsupported_policy_fails_closed(self) -> None:
        for body in (b"\xff", b"x" * (512 * 1024 + 1), b"Disallow: /",
                     b"User-agent: *\nDisallow: /bad%",
                     b"User-agent: *\nDisallow: /x\x00",
                     b"User-agent: *\nRequest-rate: 1/5",
                     b"User-agent: *\nCrawl-delay: -1"):
            with self.subTest(body=body[:40]), self.assertRaises(RobotsError):
                parse_robots(ROOT, body)

    def test_acquisition_status_and_callback(self) -> None:
        transport = Mock()
        transport.policy = NetworkPolicy(ROOT)
        target = ROOT + "/robots.txt"
        transport.get.return_value = Response(
            target, 200, "text/plain", "utf-8", b"User-agent: *\nDisallow: /x", ())
        self.assertFalse(load_robots(transport, ROOT).allows(ROOT + "/x"))
        self.assertEqual(transport.get.call_args.args, (target,))
        allow = transport.get.call_args.kwargs["allow"]
        self.assertTrue(allow(target))
        self.assertFalse(allow(ROOT + "/other"))
        for status in (404, 410, 401, 403, 429, 500, 200):
            transport.get.return_value = Response(target, status, None, None, None, ())
            if status in (404, 410):
                self.assertTrue(load_robots(transport, ROOT).allows(ROOT + "/x"))
            else:
                with self.assertRaises(RobotsError):
                    load_robots(transport, ROOT)
        transport.get.side_effect = TransportError("test")
        with self.assertRaises(RobotsError):
            load_robots(transport, ROOT)

    def test_equivalent_and_overlapping_rules(self) -> None:
        policy = parse_robots(ROOT, b"User-agent: *\nDisallow: /a**b\nAllow: /a*b\n")
        self.assertTrue(policy.allows(ROOT + "/axxb"))
        policy = parse_robots(ROOT, b"User-agent: *\nDisallow: /a*c\nAllow: /ab*\n")
        self.assertFalse(policy.allows(ROOT + "/abc"))

    def test_unknown_records_do_not_split_groups(self) -> None:
        policy = parse_robots(ROOT, b"User-agent: *\nDisallow: /one\n"
                              b"Sitemap: https://example.com/sitemap.xml\nDisallow: /two\n")
        self.assertFalse(policy.allows(ROOT + "/one"))
        self.assertFalse(policy.allows(ROOT + "/two"))

    def test_encoded_allow_does_not_override_longer_octet_rule(self) -> None:
        policy = parse_robots(ROOT, "User-agent: *\nDisallow: /café/priv\nAllow: /café/*\n".encode())
        self.assertFalse(policy.allows(ROOT + "/caf%C3%A9/private"))
