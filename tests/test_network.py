import socket
import unittest
from unittest.mock import patch

from marketing_web_analytics.network import NetworkPolicy, NetworkPolicyError


def answer(ip: str, port: int = 443) -> tuple:
    if ":" in ip:
        family = socket.AF_INET6
        sockaddr = (ip, port, 0, 0)
    else:
        family = socket.AF_INET
        sockaddr = (ip, port)
    return family, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", sockaddr


class NetworkTests(unittest.TestCase):
    def setUp(self) -> None:
        self.policy = NetworkPolicy("https://example.com/")

    def test_scope_and_downgrade(self) -> None:
        with patch("marketing_web_analytics.network.socket.getaddrinfo") as resolver:
            for url in (
                "https://other.example/",
                "https://sub.example.com/",
                "https://example.com.evil.example/",
                "http://example.com/",
                "https://user@example.com/",
                "https://example.com:8443/",
                "https://example.com/%zz",
                "https://example.com/%?aa",
                "https://example.com/" + "a" * 8192,
                "https://example.com/{}",
            ):
                with self.subTest(url=url), self.assertRaises(NetworkPolicyError):
                    self.policy.resolve(url)
            resolver.assert_not_called()
        self.assertEqual(self.policy.validate_url("HTTPS://EXAMPLE.COM:443/a#x"),
                         "https://example.com/a")
        self.assertEqual(NetworkPolicy("http://example.com").validate_url(
            "https://example.com"), "https://example.com/")

    def test_literal_and_alternative_numeric_hosts(self) -> None:
        for host in ("127.0.0.1", "2130706433", "0x7f000001", "127.1",
                     "0177.0.0.1", "[::1]", "localhost"):
            with self.subTest(host=host), self.assertRaises(NetworkPolicyError):
                NetworkPolicy("https://" + host + "/")

    def test_mixed_dns_answers_fail_closed(self) -> None:
        for ip in ("127.0.0.1", "10.0.0.1", "169.254.169.254", "192.168.1.1",
                   "100.64.0.1", "224.0.0.1", "240.0.0.1", "0.0.0.0",
                   "192.0.2.1", "192.0.0.9", "192.88.99.1",
                   "3fff::1", "::1", "fc00::1", "fe80::1", "ff02::1",
                   "::ffff:127.0.0.1", "64:ff9b::7f00:1", "2002:7f00:1::"):
            with self.subTest(ip=ip), patch(
                "marketing_web_analytics.network.socket.getaddrinfo",
                return_value=[answer("93.184.216.34"), answer(ip)],
            ), self.assertRaises(NetworkPolicyError):
                self.policy.resolve(self.policy.start_url)

    def test_public_dns_answers_are_pinned_and_deduplicated(self) -> None:
        records = [answer("93.184.216.34"), answer("93.184.216.34"),
                   answer("2606:4700:4700::1111")]
        with patch("marketing_web_analytics.network.socket.getaddrinfo",
                   return_value=records) as resolver:
            result = self.policy.resolve(self.policy.start_url)
        self.assertEqual([item.sockaddr for item in result],
                         [("93.184.216.34", 443), ("2606:4700:4700::1111", 443, 0, 0)])
        resolver.assert_called_once_with("example.com.", 443, family=socket.AF_UNSPEC,
                                         type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)

    def test_bad_dns_response(self) -> None:
        for records in ([], [answer("93.184.216.34", 80)],
                        [answer("93.184.216.34")] * 65):
            with self.subTest(records=records), patch(
                "marketing_web_analytics.network.socket.getaddrinfo",
                return_value=records,
            ), self.assertRaises(NetworkPolicyError):
                self.policy.resolve(self.policy.start_url)

    def test_connect_uses_numeric_endpoint_and_tls_hostname(self) -> None:
        with (
            patch("marketing_web_analytics.network.socket.getaddrinfo",
                  return_value=[answer("93.184.216.34")]) as resolver,
            patch("marketing_web_analytics.network.socket.socket") as constructor,
            patch("marketing_web_analytics.network.ssl.create_default_context") as tls,
        ):
            raw = constructor.return_value
            raw.getpeername.return_value = ("93.184.216.34", 443)
            result = self.policy.connect(self.policy.start_url, 15)
            raw.connect.assert_called_once_with(("93.184.216.34", 443))
            raw.settimeout.assert_called_once_with(15)
            tls.return_value.wrap_socket.assert_called_once_with(
                raw, server_hostname="example.com")
            self.assertIs(result, tls.return_value.wrap_socket.return_value)
            resolver.assert_called_once()
            raw.close.assert_not_called()

    def test_peer_mismatch_closes_socket(self) -> None:
        with (
            patch("marketing_web_analytics.network.socket.getaddrinfo",
                  return_value=[answer("93.184.216.34")]),
            patch("marketing_web_analytics.network.socket.socket") as constructor,
            patch("marketing_web_analytics.network.ssl.create_default_context") as tls,
        ):
            raw = constructor.return_value
            raw.getpeername.return_value = ("1.1.1.1", 443)
            with self.assertRaises(NetworkPolicyError):
                self.policy.connect(self.policy.start_url, 15)
            raw.close.assert_called_once()
            tls.assert_not_called()

    def test_tls_failure_closes_socket(self) -> None:
        with (
            patch("marketing_web_analytics.network.socket.getaddrinfo",
                  return_value=[answer("93.184.216.34")]),
            patch("marketing_web_analytics.network.socket.socket") as constructor,
            patch("marketing_web_analytics.network.ssl.create_default_context") as tls,
        ):
            raw = constructor.return_value
            raw.getpeername.return_value = ("93.184.216.34", 443)
            tls.return_value.wrap_socket.side_effect = OSError("TLS failure")
            with self.assertRaises(OSError):
                self.policy.connect(self.policy.start_url, 15)
            raw.close.assert_called_once()
