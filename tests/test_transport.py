import io
import socket
import unittest
import ssl
from unittest.mock import Mock, patch

from marketing_web_analytics.config import CrawlLimits
from marketing_web_analytics.network import NetworkPolicy, NetworkPolicyError
from marketing_web_analytics.transport import (
    HttpTransport, RequestBudgetExceeded, RequestDenied, TransportError,
)


def wire(status: str = "200 OK", headers: bytes = b"", body: bytes = b"") -> bytes:
    return b"HTTP/1.1 " + status.encode("ascii") + b"\r\n" + headers + b"\r\n" + body


def fake_socket(data: bytes) -> Mock:
    stream = Mock()
    stream.makefile.return_value = io.BytesIO(data)
    return stream


def permit(url: str) -> bool:
    return True


class TransportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = "https://example.com/"
        self.policy = NetworkPolicy(self.root)
        self.limits = CrawlLimits(max_pages=1, max_requests=4,
                                  max_response_bytes=1024, download_delay=0.1)
        self.transport = HttpTransport(self.policy, self.limits)
        # Exercise real HTTP parsing with synthetic sockets in this process.
        patcher = patch.object(HttpTransport, "_run_hop", HttpTransport._fetch_once)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_request_and_response(self) -> None:
        stream = fake_socket(wire(headers=b"Content-Type: text/html; charset=utf-8\r\n"
                                 b"Content-Length: 3\r\n", body=b"abc"))
        with patch.object(NetworkPolicy, "connect", return_value=stream) as connect:
            response = self.transport.get(self.root + "a?", allow=permit)
        connect.assert_called_once_with(self.root + "a?", 15.0)
        self.assertEqual(response.body, b"abc")
        self.assertEqual(response.media_type, "text/html")
        self.assertEqual(response.charset, "utf-8")
        self.assertEqual(response.status, 200)
        request = b"".join(call.args[0] for call in stream.sendall.call_args_list)
        self.assertIn(b"GET /a? HTTP/1.1\r\n", request)
        self.assertIn(b"Host: example.com\r\n", request)
        self.assertIn(b"Accept-Encoding: identity\r\n", request)
        stream.close.assert_called()

    def test_redirect_authorization_and_pacing(self) -> None:
        first = fake_socket(wire("302 Found", b"Location: /dir/a//b?\r\n"))
        second = fake_socket(wire(headers=b"Content-Type: text/plain\r\n"
                                  b"Content-Length: 2\r\n", body=b"ok"))
        allow = Mock(return_value=True)
        with (
            patch.object(NetworkPolicy, "connect", side_effect=[first, second]) as connect,
            patch("marketing_web_analytics.transport.sleep") as wait,
            patch("marketing_web_analytics.transport.monotonic", return_value=1.0),
        ):
            response = self.transport.get(self.root, allow=allow)
        self.assertEqual(response.url, self.root + "dir/a//b?")
        self.assertEqual(response.body, b"ok")
        self.assertEqual(response.redirects[0].status, 302)
        self.assertEqual([call.args[0] for call in allow.call_args_list],
                         [self.root, response.url])
        self.assertEqual(connect.call_count, 2)
        wait.assert_called_once_with(0.1)
        self.assertEqual(self.transport.attempts, 2)

    def test_denied_redirect_never_connects(self) -> None:
        first = fake_socket(wire("301 Moved", b"Location: /denied\r\n"))
        with patch.object(NetworkPolicy, "connect", return_value=first) as connect:
            with self.assertRaises(RequestDenied):
                self.transport.get(self.root, allow=lambda url: url == self.root)
        self.assertEqual(connect.call_count, 1)
        self.assertEqual(self.transport.attempts, 1)

    def test_invalid_redirects(self) -> None:
        for location in ("https://other.example/", "http://example.com/"):
            stream = fake_socket(wire("302 Found", b"Location: " + location.encode()
                                      + b"\r\n"))
            with self.subTest(location=location), patch.object(
                NetworkPolicy, "connect", return_value=stream
            ) as connect:
                with self.assertRaises(NetworkPolicyError):
                    self.transport.get(self.root, allow=permit)
                connect.assert_called_once()

    def test_redirect_loop_and_limit(self) -> None:
        for limit, target in ((5, "/"), (0, "/other")):
            transport = HttpTransport(self.policy, CrawlLimits(
                max_pages=1, max_requests=2, max_redirects=limit))
            stream = fake_socket(wire("302 Found", b"Location: " + target.encode()
                                      + b"\r\n"))
            with self.subTest(limit=limit), patch.object(
                NetworkPolicy, "connect", return_value=stream
            ) as connect:
                with self.assertRaises(TransportError):
                    transport.get(self.root, allow=permit)
                connect.assert_called_once()

    def test_request_budget_counts_failed_attempts(self) -> None:
        transport = HttpTransport(self.policy, CrawlLimits(max_pages=1, max_requests=1))
        with patch.object(NetworkPolicy, "connect", side_effect=OSError("test")) as connect:
            with self.assertRaises(TransportError):
                transport.get(self.root, allow=permit)
            with self.assertRaises(RequestBudgetExceeded):
                transport.get(self.root, allow=permit)
            connect.assert_called_once()

    def test_body_limits_and_framing(self) -> None:
        content = b"Content-Type: text/html\r\n"
        cases = (
            (b"Content-Length: 1025\r\n", b""),
            (b"", b"x" * 1025),
            (b"Content-Length: 4\r\n", b"ab"),
            (b"Content-Length: 2\r\nContent-Length: 2\r\n", b"ab"),
            (b"Content-Encoding: gzip\r\n", b"compressed"),
            (b"Transfer-Encoding: chunked\r\nContent-Length: 2\r\n", b""),
            (b"Transfer-Encoding: chunked \r\n", b"3\r\nabc\r\n0\r\n\r\n"),
            (b"Transfer-Encoding: chunked\r\n", b"401\r\n" + b"x" * 1025 + b"\r\n0\r\n\r\n"),
        )
        for headers, body in cases:
            transport = HttpTransport(self.policy, self.limits)
            stream = fake_socket(wire(headers=content + headers, body=body))
            with self.subTest(headers=headers), patch.object(
                NetworkPolicy, "connect", return_value=stream
            ):
                with self.assertRaises(TransportError):
                    transport.get(self.root, allow=permit)
                stream.close.assert_called()

    def test_chunked_and_exact_limit(self) -> None:
        for headers, body, expected in (
            (b"Transfer-Encoding: chunked\r\n", b"3\r\nabc\r\n0\r\n\r\n", b"abc"),
            (b"Content-Length: 1024\r\n", b"x" * 1024, b"x" * 1024),
        ):
            transport = HttpTransport(self.policy, self.limits)
            stream = fake_socket(wire(headers=b"Content-Type: text/html\r\n" + headers,
                                      body=body))
            with self.subTest(headers=headers), patch.object(
                NetworkPolicy, "connect", return_value=stream
            ):
                self.assertEqual(transport.get(self.root, allow=permit).body, expected)

    def test_non_text_and_error_status_skip_body(self) -> None:
        for status, media in (("200 OK", b"image/png"), ("404 Not Found", b"text/html"),
                              ("206 Partial Content", b"text/html")):
            stream = fake_socket(wire(status, b"Content-Type: " + media +
                                      b"\r\nContent-Length: 999999\r\n"))
            with self.subTest(status=status), patch.object(
                NetworkPolicy, "connect", return_value=stream
            ):
                response = self.transport.get(self.root, allow=permit)
                self.assertIsNone(response.body)
                self.assertEqual(response.status, int(status[:3]))

    def test_denied_initial_url_uses_no_budget(self) -> None:
        with patch.object(NetworkPolicy, "connect") as connect:
            with self.assertRaises(RequestDenied):
                self.transport.get(self.root, allow=lambda url: False)
            connect.assert_not_called()
        self.assertEqual(self.transport.attempts, 0)

    def test_https_redirect_cannot_downgrade_http_seed(self) -> None:
        transport = HttpTransport(NetworkPolicy("http://example.com/"), self.limits)
        first = fake_socket(wire("301 Moved", b"Location: https://example.com/\r\n"))
        second = fake_socket(wire("302 Found", b"Location: http://example.com/again\r\n"))
        with patch.object(NetworkPolicy, "connect", side_effect=[first, second]) as connect:
            with self.assertRaises(NetworkPolicyError):
                transport.get("http://example.com/", allow=permit)
            self.assertEqual(connect.call_count, 2)

    def test_malformed_headers_and_redirect_location(self) -> None:
        for data in (
            wire(headers=b"Malformed header\r\nContent-Type: text/html\r\n"),
            wire("302 Found", b"Location: /first\r\n /second\r\n"),
            wire("302 Found", b"Location: /one\r\nLocation: /two\r\n"),
        ):
            transport = HttpTransport(self.policy, self.limits)
            stream = fake_socket(data)
            with self.subTest(data=data), patch.object(
                NetworkPolicy, "connect", return_value=stream
            ) as connect:
                with self.assertRaises(TransportError):
                    transport.get(self.root, allow=permit)
                connect.assert_called_once()

    def test_deadline_checked_after_headers(self) -> None:
        stream = fake_socket(wire(headers=b"Content-Type: text/html\r\n"))
        with (
            patch.object(NetworkPolicy, "connect", return_value=stream),
            patch("marketing_web_analytics.transport.monotonic",
                  side_effect=[0.0, 0.0, 0.0, 20.0]),
        ):
            with self.assertRaisesRegex(TransportError, "header deadline"):
                self.transport.get(self.root, allow=permit)
            stream.close.assert_called()

    def test_http_byte_budget_includes_headers(self) -> None:
        headers = b"".join(b"X-Padding: " + b"a" * 50_000 + b"\r\n" for _ in range(6))
        stream = fake_socket(wire(headers=headers + b"Content-Type: text/html\r\n"
                                 b"Content-Length: 1\r\n", body=b"x"))
        with patch.object(NetworkPolicy, "connect", return_value=stream):
            with self.assertRaisesRegex(TransportError, "HTTP byte budget"):
                self.transport.get(self.root, allow=permit)
        stream.close.assert_called()

    def test_http_byte_budget_includes_chunk_extensions(self) -> None:
        body = (b"1;" + b"a" * 50_000 + b"\r\nx\r\n") * 6 + b"0\r\n\r\n"
        stream = fake_socket(wire(headers=b"Content-Type: text/html\r\n"
                                 b"Transfer-Encoding: chunked\r\n", body=body))
        with patch.object(NetworkPolicy, "connect", return_value=stream):
            with self.assertRaisesRegex(TransportError, "HTTP byte budget"):
                self.transport.get(self.root, allow=permit)
        stream.close.assert_called()

    def test_redirect_trace_precedes_authorization(self) -> None:
        stream = fake_socket(wire("302 Found", b"Location: /denied\r\n"))
        trace = []
        with patch.object(NetworkPolicy, "connect", return_value=stream) as connect:
            with self.assertRaises(RequestDenied):
                self.transport.get(self.root, allow=lambda url: url == self.root,
                                   on_redirect=trace.append)
            connect.assert_called_once()
        self.assertEqual(len(trace), 1)
        self.assertEqual(trace[0].source, self.root)
        self.assertEqual(trace[0].target, self.root + "denied")
        self.assertEqual(trace[0].status, 302)

    def test_redirect_trace_preserved_at_limit(self) -> None:
        stream = fake_socket(wire("301 Moved", b"Location: /other\r\n"))
        transport = HttpTransport(self.policy, CrawlLimits(max_redirects=0))
        trace = []
        with patch.object(NetworkPolicy, "connect", return_value=stream) as connect:
            with self.assertRaises(TransportError):
                transport.get(self.root, allow=permit, on_redirect=trace.append)
            connect.assert_called_once()
        self.assertEqual(len(trace), 1)
        self.assertEqual(trace[0].status, 301)

    def test_local_socket_partial_headers_timeout(self) -> None:
        # A local socket pair, not a DNS lookup or connection to a public site.
        client, peer = socket.socketpair()
        try:
            client.settimeout(0.1)
            peer.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: text/html\r\n")
            with patch.object(NetworkPolicy, "connect", return_value=client):
                with self.assertRaises(TransportError):
                    self.transport.get(self.root, allow=permit)
        finally:
            client.close()
            peer.close()

    def test_local_socket_partial_body_timeout(self) -> None:
        client, peer = socket.socketpair()
        try:
            client.settimeout(0.1)
            peer.sendall(wire(headers=b"Content-Type: text/html\r\nContent-Length: 4\r\n",
                              body=b"a"))
            with patch.object(NetworkPolicy, "connect", return_value=client):
                with self.assertRaises(TransportError):
                    self.transport.get(self.root, allow=permit)
        finally:
            client.close()
            peer.close()

    def test_timing_separates_pacing_and_failed_attempts(self) -> None:
        transport = HttpTransport(self.policy, self.limits)
        with patch.object(transport, "_run_hop", side_effect=[
            (200, "text/html", None, b"ok", None), TransportError("fixture"),
        ]), patch("marketing_web_analytics.transport.monotonic", return_value=1.0), patch(
            "marketing_web_analytics.transport.sleep"
        ) as wait, patch("marketing_web_analytics.transport.perf_counter",
                         side_effect=[0.0, 0.3, 0.3, 0.4, 0.4, 1.1]):
            transport.get(self.root, allow=permit)
            with self.assertRaises(TransportError):
                transport.get(self.root+"failed", allow=permit)
        wait.assert_called_once_with(0.1)
        self.assertEqual(transport.attempts, 2)
        self.assertAlmostEqual(transport.pacing_seconds, 0.1)
        self.assertAlmostEqual(transport.hop_seconds, 1.0)
        self.assertAlmostEqual(transport.max_hop_seconds, 0.7)


    def test_conditional_revalidation_and_redirect_isolation(self) -> None:
        tag = '"abc"'
        response_304 = fake_socket(wire("304 Not Modified", b'ETag: "abc"\r\n'))
        with patch.object(NetworkPolicy, "connect", return_value=response_304):
            result = self.transport.get(self.root, allow=permit, capture_etag=True, etag=tag)
        self.assertEqual(result.status, 304)
        self.assertEqual(result.etag, tag)
        self.assertIsNone(result.body)
        self.assertEqual(self.transport.body_bytes, 0)
        self.assertIn(b'If-None-Match: "abc"\r\n', response_304.sendall.call_args.args[0])
        first = fake_socket(wire("302 Found", b"Location: /new\r\n"))
        second = fake_socket(wire(headers=b'Content-Type: text/html\r\nContent-Length: 2\r\nETag: "new"\r\n',
                                  body=b"ok"))
        with patch.object(NetworkPolicy, "connect", side_effect=[first, second]):
            result = self.transport.get(self.root, allow=permit, capture_etag=True, etag=tag)
        self.assertEqual(result.etag, '"new"')
        self.assertIn(b"If-None-Match:", first.sendall.call_args.args[0])
        self.assertNotIn(b"If-None-Match:", second.sendall.call_args.args[0])

    def test_invalid_304_requires_unconditional_retry(self) -> None:
        bad = fake_socket(wire("304 Not Modified", b'ETag: "different"\r\n'))
        fresh = fake_socket(wire(headers=b'Content-Type: text/html\r\nContent-Length: 2\r\nETag: "new"\r\n',
                                 body=b"ok"))
        with patch.object(NetworkPolicy, "connect", side_effect=[bad, fresh]):
            result = self.transport.get(self.root, allow=permit, capture_etag=True, etag='"old"')
        self.assertEqual((result.status, result.body, result.etag), (200, b"ok", '"new"'))
        self.assertNotIn(b"If-None-Match:", fresh.sendall.call_args.args[0])
        self.assertEqual(self.transport.attempts, 2)

    def test_weak_private_and_unsafe_validators_not_reused(self) -> None:
        for headers in (b'ETag: W/"weak"\r\n', b'ETag: "valid"\r\nCache-Control: no-store\r\n',
                        b'ETag: "valid"\r\nVary: Cookie\r\n'):
            stream = fake_socket(wire(headers=b"Content-Type: text/html\r\nContent-Length: 2\r\n"
                                      + headers, body=b"ok"))
            with patch.object(NetworkPolicy, "connect", return_value=stream):
                result = self.transport.get(self.root, allow=permit, capture_etag=True)
            self.assertIsNone(result.etag)
        with self.assertRaises(ValueError):
            self.transport.get(self.root, allow=permit, capture_etag=True, etag='"x"\r\nHost: other')


    def test_classified_network_failures(self) -> None:
        from marketing_web_analytics.transport import AcquisitionFailure, AttemptDeadlineExceeded
        for exc, code in ((socket.gaierror("private details"), "dns_error"),
                          (ssl.SSLError("private details"), "tls_error"),
                          (ConnectionResetError("private details"), "connection_error")):
            with self.subTest(code=code), patch.object(NetworkPolicy, "connect", side_effect=exc):
                with self.assertRaises(AcquisitionFailure) as caught:
                    self.transport.get(self.root, allow=permit)
                self.assertEqual(caught.exception.code, code)
                self.assertNotIn("private details", str(caught.exception))
        with patch.object(NetworkPolicy, "connect", side_effect=TimeoutError()):
            with self.assertRaises(AttemptDeadlineExceeded):
                self.transport.get(self.root, allow=permit)
