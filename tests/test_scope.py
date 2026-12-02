import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from marketing_web_analytics.config import Config, CrawlLimits, load_config
from marketing_web_analytics.network import NetworkPolicyError
from marketing_web_analytics.scope import Scope


ROOT = "https://example.com"


class ScopeTests(unittest.TestCase):
    def test_explicit_hosts_and_dns_gate(self) -> None:
        policy = Scope(additional_hosts=("Blog.Example.com",)).policy(ROOT)
        self.assertEqual(policy.allowed_hosts, {"example.com", "blog.example.com"})
        self.assertEqual(policy.validate_url("https://blog.example.com/a"),
                         "https://blog.example.com/a")
        with patch("marketing_web_analytics.network.socket.getaddrinfo") as resolver:
            for url in ("https://other.example.com/", "https://blog.example.com.evil.test/",
                        "http://blog.example.com/"):
                with self.subTest(url=url), self.assertRaises(NetworkPolicyError):
                    policy.resolve(url)
            resolver.assert_not_called()
        for host in ("*.example.com", "127.0.0.1", "example.com/path", "example.com:443"):
            with self.subTest(host=host), self.assertRaises(ValueError):
                Scope(additional_hosts=(host,)).policy(ROOT)

    def test_route_and_query_filters_do_not_rewrite_identity(self) -> None:
        scope = Scope(include_paths=("/blog",), exclude_paths=("/blog/private",),
                      exclude_query_parameters=("utm_source",))
        policy = scope.policy(ROOT + "/blog")
        for path in ("/blog", "/blog/", "/blog/article?x=1", "/blog/article?"):
            self.assertTrue(scope.allows(policy, ROOT + path))
        for path in ("/blogger", "/blog/private/a", "/blog/../private",
                     "/blog/%2e%2e/private", "/blog//a", "/blog/a;x=1",
                     "/blog/a?utm_source=x", "/blog/a?%75tm_source=x"):
            self.assertFalse(scope.allows(policy, ROOT + path))
        self.assertEqual(policy.validate_url(ROOT + "/blog/a?x=1&x=2"),
                         ROOT + "/blog/a?x=1&x=2")

    def test_config_scope_is_strict(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.toml"
            path.write_text('[site]\nstart_url="https://example.com/blog"\n'
                            '[scope]\ninclude_paths=["/blog"]\n'
                            'additional_hosts=["blog.example.com"]\n', encoding="utf-8")
            self.assertEqual(load_config(path).scope.include_paths, ("/blog",))
            for value in ('"/blog"', '[1]', '["/../"]'):
                path.write_text('[site]\nstart_url="https://example.com/blog"\n'
                                '[scope]\ninclude_paths=' + value, encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_config(path)
        with self.assertRaises(ValueError):
            Config(ROOT, CrawlLimits(), Path("data"), Scope(include_paths=("/blog",)))

    def test_ambiguous_routes_rejected_without_path_filters(self) -> None:
        scope = Scope()
        policy = scope.policy(ROOT)
        for path in ("/a/../private", "/a/%2E%2e/private", "/a%2fb", "/a%252fb"):
            self.assertFalse(scope.allows(policy, ROOT + path))
        self.assertTrue(scope.allows(policy, ROOT + "/caf%C3%A9"))
