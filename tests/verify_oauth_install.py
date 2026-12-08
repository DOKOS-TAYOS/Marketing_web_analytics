"""Verify optional installed Google library contracts without credentials or network."""
import inspect
import unittest

from google.auth.credentials import AnonymousCredentials

from marketing_web_analytics.gsc import READONLY_SCOPE
from marketing_web_analytics.gsc_oauth import AUTH, TOKEN, _dependencies


def main() -> None:
    flow_type, session_type = _dependencies()
    flow = flow_type.from_client_config({"installed": {
        "client_id": "synthetic.apps.googleusercontent.com",
        "client_secret": "fixture",
        "auth_uri": AUTH[1],
        "token_uri": TOKEN,
        "redirect_uris": ["http://127.0.0.1"],
    }}, scopes=[READONLY_SCOPE], autogenerate_code_verifier=True)
    try:
        # Bind the actual method signature; do not invoke OAuth or open a browser.
        inspect.signature(flow.run_local_server).bind(
            host="127.0.0.1", port=0, open_browser=True,
            timeout_seconds=180, authorization_prompt_message=None,
            access_type="online", include_granted_scopes="false")
        if set(flow.oauth2session.scope) != {READONLY_SCOPE}:
            raise RuntimeError("Unexpected OAuth scope")
    finally:
        flow.oauth2session.close()
    with session_type(AnonymousCredentials(), max_refresh_attempts=0,
                      refresh_timeout=15) as session:
        inspect.signature(session.request).bind(
            "POST", "https://www.googleapis.com/webmasters/v3/sites/example/searchAnalytics/query",
            stream=True, allow_redirects=False, timeout=(5, 10), max_allowed_time=30)
    from test_gsc_oauth import OAuthTests
    result = unittest.TextTestRunner(verbosity=2).run(
        unittest.defaultTestLoader.loadTestsFromTestCase(OAuthTests))
    if not result.wasSuccessful() or result.skipped:
        raise RuntimeError("Google authentication regression checks failed or were skipped")
    print("Optional Google library construction and request signatures passed")


if __name__ == "__main__":
    main()
