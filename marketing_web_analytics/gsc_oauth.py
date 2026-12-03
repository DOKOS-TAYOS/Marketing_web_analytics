"""Opt-in desktop OAuth; fixed Google endpoints, no saved tokens."""
import json
import logging
from contextlib import contextmanager
from pathlib import Path
from time import monotonic
from urllib.parse import quote

from .gsc import READONLY_SCOPE, validate_property
from .gsc_runner import GscError

_LOG = logging.getLogger(__name__)

MAX_RESPONSE_BYTES = 32 * 1024**2
API = "https://www.googleapis.com/webmasters/v3/sites/"
TOKEN = "https://oauth2.googleapis.com/token"
AUTH = ("https://accounts.google.com/o/oauth2/auth",
        "https://accounts.google.com/o/oauth2/v2/auth")


def load_client_config(path: Path) -> dict:
    with path.open("rb") as stream:
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise ValueError("Client configuration too large")
    config = json.loads(raw.decode("utf-8"))
    installed = config.get("installed") if isinstance(config, dict) else None
    if not isinstance(installed, dict) or "web" in config:
        raise ValueError("Desktop client configuration required")
    if installed.get("auth_uri") not in AUTH or installed.get("token_uri") != TOKEN:
        raise ValueError("Unexpected OAuth endpoint")
    for key in ("client_id", "client_secret"):
        value = installed.get(key)
        if (not isinstance(value, str) or not 0 < len(value) <= 4096
                or any(ord(c) <= 32 or ord(c) == 127 for c in value)):
            raise ValueError("Invalid desktop client configuration")
    return {"installed": {**{k: installed[k] for k in
                             ("client_id", "client_secret", "auth_uri", "token_uri")},
                          "redirect_uris": ["http://127.0.0.1"]}}


def _dependencies():
    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
        from google.auth.transport.requests import AuthorizedSession
    except ImportError:
        raise GscError("optional_dependency_missing") from None
    return InstalledAppFlow, AuthorizedSession


@contextmanager
def _quiet():
    # The desktop callback may contain an authorization code in access logs.
    # This command is sequential; restore the process-wide logging level.
    previous = logging.root.manager.disable
    logging.disable(logging.CRITICAL)
    try:
        yield
    finally:
        logging.disable(previous)


def make_query(session):
    def query(property_id: str, body: dict) -> dict:
        validate_property(property_id)
        url = API + quote(property_id, safe="") + "/searchAnalytics/query"
        deadline = monotonic() + 30
        try:
            with _quiet(), session.post(
                url, json=body, headers={"Accept": "application/json",
                                         "Accept-Encoding": "identity"},
                stream=True, allow_redirects=False, timeout=(5, 10),
                max_allowed_time=30,
            ) as response:
                if response.status_code in (403, 429):
                    raise GscError("quota_or_permission")
                if response.status_code == 401:
                    raise GscError("authorization_failed")
                if response.status_code != 200:
                    raise GscError("http_error")
                if (response.headers.get("Content-Encoding", "identity").lower() != "identity"
                        or response.headers.get("Content-Type", "").split(";")[0].strip().lower()
                        != "application/json"):
                    raise GscError("invalid_response")
                raw = bytearray()
                for chunk in response.iter_content(chunk_size=65536):
                    if monotonic() >= deadline or len(raw) + len(chunk) > MAX_RESPONSE_BYTES:
                        raise GscError("invalid_response")
                    raw.extend(chunk)
                if monotonic() >= deadline:
                    raise GscError("transport_error")
                result = json.loads(raw.decode("utf-8"))
                if not isinstance(result, dict):
                    raise GscError("invalid_response")
                return result
        except GscError:
            raise
        except (ValueError, UnicodeError):
            raise GscError("invalid_response") from None
        except Exception:
            # Third-party exception text can carry authorization or query data.
            raise GscError("transport_error") from None
    return query


@contextmanager
def open_google_query(client_path: Path):
    _LOG.debug("Validating desktop client configuration")
    config = load_client_config(client_path)
    flow_type, session_type = _dependencies()
    _LOG.info("Opening Google authorization in your browser (180s callback limit; Ctrl+C to cancel)")
    flow = session = None
    try:
        try:
            with _quiet():
                flow = flow_type.from_client_config(
                    config, scopes=[READONLY_SCOPE], autogenerate_code_verifier=True)
                flow.oauth2session.trust_env = False
                credentials = flow.run_local_server(
                    host="127.0.0.1", port=0, open_browser=True,
                    timeout_seconds=180, authorization_prompt_message=None,
                    access_type="online", include_granted_scopes="false", prompt="select_account")
                scopes = credentials.granted_scopes or credentials.scopes or ()
                if set(scopes) != {READONLY_SCOPE}:
                    raise GscError("authorization_failed")
                session = session_type(credentials, max_refresh_attempts=0, refresh_timeout=15)
                session.trust_env = False
        except Exception as exc:
            if type(exc).__name__ == "WSGITimeoutError":
                raise GscError("authorization_timeout") from None
            raise GscError("authorization_failed") from None
        _LOG.info("Google authorization completed; collecting read-only Search Console data")
        yield make_query(session)
    finally:
        with _quiet():
            if session is not None:
                session.close()
            if flow is not None:
                flow.oauth2session.close()
