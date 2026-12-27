import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from marketing_web_analytics.gsc import READONLY_SCOPE
from marketing_web_analytics.gsc_oauth import AUTH, TOKEN, load_client_config, make_query, open_google_query, load_service_account, credential_mode
from marketing_web_analytics.gsc_runner import GscError


class OAuthTests(unittest.TestCase):
    def client(self, root, token=TOKEN):
        path = Path(root) / "client_secret.json"
        path.write_text(json.dumps({"installed": {"client_id": "test", "client_secret": "fixture",
                        "auth_uri": AUTH[0], "token_uri": token}}), encoding="utf-8")
        return path

    def test_reject_unexpected_endpoint(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(ValueError):
                load_client_config(self.client(root, "https://example.com/token"))

    def test_desktop_flow_read_only_no_persistence(self):
        flow_type, session_type = MagicMock(), MagicMock()
        flow = flow_type.from_client_config.return_value
        flow.run_local_server.return_value.granted_scopes = [READONLY_SCOPE]
        with tempfile.TemporaryDirectory() as root:
            path = self.client(root)
            with patch("marketing_web_analytics.gsc_oauth._dependencies",
                       return_value=(flow_type, session_type)):
                with open_google_query(path) as query:
                    self.assertTrue(callable(query))
            self.assertEqual(list(Path(root).iterdir()), [path])
        self.assertEqual(flow_type.from_client_config.call_args.kwargs["scopes"], [READONLY_SCOPE])
        self.assertTrue(flow_type.from_client_config.call_args.kwargs["autogenerate_code_verifier"])
        self.assertEqual(flow.run_local_server.call_args.kwargs["host"], "127.0.0.1")
        self.assertEqual(flow.run_local_server.call_args.kwargs["prompt"], "select_account")
        self.assertFalse(session_type.return_value.trust_env)
        session_type.return_value.close.assert_called_once()

    def test_service_account_selects_noninteractive_readonly_flow(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "service-account.json"
            # Synthetic project marker; the validator requires the Google service-account suffix.
            data = {"type": "service_account",
                    "client_email": "fixture-service@example.invalid.iam.gserviceaccount.com",
                    "private_key": "-----BEGIN PRIVATE KEY-----\nfixture",
                    "token_uri": TOKEN, "private_key_id": "test"}
            path.write_text(json.dumps(data), encoding="utf-8")
            self.assertEqual(credential_mode(path), "service_account")
            self.assertEqual(load_service_account(path), data)
            try:
                from google.oauth2.service_account import Credentials
                from google.auth.transport.requests import AuthorizedSession
            except ImportError:
                self.skipTest("Google optional dependencies unavailable")
            with patch.object(Credentials, "from_service_account_info") as credentials, patch(
                    "google.auth.transport.requests.AuthorizedSession") as session, patch(
                    "marketing_web_analytics.gsc_oauth._dependencies") as desktop:
                with open_google_query(path) as query:
                    self.assertTrue(callable(query))
                self.assertEqual(credentials.call_args.kwargs["scopes"], [READONLY_SCOPE])
                self.assertFalse(session.return_value.trust_env)
                transport = session.call_args.kwargs["auth_request"].session
                self.assertFalse(transport.trust_env)
                with patch("requests.Session.request") as request:
                    transport.post(TOKEN, allow_redirects=True, timeout=999)
                    self.assertFalse(request.call_args.kwargs["allow_redirects"])
                    self.assertEqual(request.call_args.kwargs["timeout"], (5, 15))
                    with self.assertRaises(ValueError):
                        transport.post("https://example.com/token")
                    request.assert_called_once()
                session.return_value.close.assert_called_once()
                desktop.assert_not_called()
            for updates in ({"token_uri": "https://example.com/token"},
                            {"universe_domain": "example.com"}, {"installed": {}}):
                path.write_text(json.dumps({**data, **updates}), encoding="utf-8")
                with self.assertRaises(ValueError):
                    credential_mode(path)

    def test_worker_authorization_deadline_exits_blocked_child(self):
        code = ("import time; import marketing_web_analytics.gsc_oauth as oauth; "
                "oauth.enable_worker_auth_deadline(); oauth.AUTH_DEADLINE_SECONDS=0.1; "
                "exec('with oauth._authorization_deadline():\\n time.sleep(120)')")
        result = subprocess.run([sys.executable, "-c", code], timeout=10)
        self.assertEqual(result.returncode, 124)

    def test_fixed_endpoint_and_no_redirects(self):
        session = MagicMock()
        response = session.post.return_value.__enter__.return_value
        response.status_code = 200
        response.headers = {"Content-Type": "application/json"}
        response.iter_content.return_value = [b'{"responseAggregationType":"byPage"}']
        self.assertEqual(make_query(session)("https://example.com/path/", {})["responseAggregationType"],
                         "byPage")
        args, kwargs = session.post.call_args
        self.assertEqual(args[0], "https://www.googleapis.com/webmasters/v3/sites/"
                         "https%3A%2F%2Fexample.com%2Fpath%2F/searchAnalytics/query")
        self.assertFalse(kwargs["allow_redirects"])
        response.status_code = 429
        with self.assertRaisesRegex(GscError, "quota_or_permission"):
            make_query(session)("sc-domain:example.com", {})

    @patch("marketing_web_analytics.gsc_oauth.MAX_RESPONSE_BYTES", 4)
    def test_response_cap(self):
        session = MagicMock()
        response = session.post.return_value.__enter__.return_value
        response.status_code = 200
        response.headers = {"Content-Type": "application/json"}
        response.iter_content.return_value = [b"12345"]
        with self.assertRaisesRegex(GscError, "invalid_response"):
            make_query(session)("sc-domain:example.com", {})
