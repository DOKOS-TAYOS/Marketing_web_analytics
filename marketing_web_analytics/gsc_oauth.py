"""Desktop or explicitly configured service-account OAuth; no saved access tokens."""
import json
import logging
import os
from threading import Lock, Timer
from contextlib import contextmanager
from collections.abc import Iterator
from functools import partial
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
_AUTH_WORKER = False
AUTH_DEADLINE_SECONDS = 240


def enable_worker_auth_deadline() -> None:
    """Only private, disposable collection child entry points may enable this."""
    global _AUTH_WORKER
    _AUTH_WORKER = True


@contextmanager
def _authorization_deadline() -> Iterator[None]:
    if not _AUTH_WORKER:
        yield
        return
    lock = Lock()
    finished = False

    def expire() -> None:
        with lock:
            if not finished:
                # No collection or SQLite writes have started. The parent
                # reaps this dedicated worker and releases the OS lock.
                os._exit(124)

    timer = Timer(AUTH_DEADLINE_SECONDS, expire)
    timer.daemon = True
    timer.start()
    try:
        yield
    finally:
        with lock:
            finished = True
            timer.cancel()


def _read_credentials(path: Path) -> dict:
    with path.open("rb") as stream:
        raw = stream.read(65537)
    if len(raw) > 65536:
        raise ValueError("Client configuration too large")
    config = json.loads(raw.decode("utf-8-sig"))
    if not isinstance(config, dict):
        raise ValueError("Invalid Google credential file")
    return config


def load_client_config(path: Path) -> dict:
    config = _read_credentials(path)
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


def load_service_account(path: Path) -> dict:
    """Accept only a dedicated Google service account with the fixed token endpoint."""
    config = _read_credentials(path)
    if (config.get("type") != "service_account" or config.get("token_uri") != TOKEN
            or config.get("universe_domain", "googleapis.com") != "googleapis.com"
            or "installed" in config or "web" in config):
        raise ValueError("Invalid service account configuration")
    email, key = config.get("client_email"), config.get("private_key")
    if (not isinstance(email, str) or not email.endswith(".gserviceaccount.com")
            or any(ord(c) <= 32 or ord(c) == 127 for c in email)
            or not isinstance(key, str) or not key.startswith("-----BEGIN PRIVATE KEY-----")):
        raise ValueError("Invalid service account configuration")
    result = {"type": "service_account", "client_email": email, "private_key": key,
              "token_uri": TOKEN}
    key_id = config.get("private_key_id")
    if isinstance(key_id, str):
        result["private_key_id"] = key_id
    return result


def credential_mode(path: Path) -> str:
    """Determine mode from the explicit private file; never discover ambient credentials."""
    if _read_credentials(path).get("type") == "service_account":
        load_service_account(path)
        return "service_account"
    load_client_config(path)
    return "desktop"


@contextmanager
def _service_query(path: Path):
    try:
        from google.oauth2.service_account import Credentials
        from google.auth.transport.requests import AuthorizedSession, Request
        from requests import Session
    except ImportError:
        raise GscError("optional_dependency_missing") from None

    class TokenSession(Session):
        def request(self, method: str, url: str, **kwargs: object):
            if url != TOKEN:
                raise ValueError("Unexpected token endpoint")
            kwargs["allow_redirects"] = False
            kwargs["timeout"] = (5, 15)
            return super().request(method, url, **kwargs)

    with TokenSession() as transport:
        transport.trust_env = False
        session = None
        try:
            with _quiet():
                credentials = Credentials.from_service_account_info(
                    load_service_account(path), scopes=[READONLY_SCOPE])
                session = AuthorizedSession(credentials, auth_request=Request(session=transport),
                                            max_refresh_attempts=0, refresh_timeout=15)
                session.trust_env = False
            _LOG.info("Using dedicated read-only Google service account")
        except Exception:
            raise GscError("authorization_failed") from None
        try:
            yield make_query(session)
        finally:
            with _quiet():
                session.close()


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
    if credential_mode(client_path) == "service_account":
        with _service_query(client_path) as query:
            yield query
        return
    _LOG.debug("Validating desktop client configuration")
    config = load_client_config(client_path)
    flow_type, session_type = _dependencies()
    _LOG.info("Opening Google authorization in your browser (180s callback limit; Ctrl+C to cancel)")
    flow = session = None
    try:
        try:
            with _authorization_deadline(), _quiet():
                flow = flow_type.from_client_config(
                    config, scopes=[READONLY_SCOPE], autogenerate_code_verifier=True)
                flow.oauth2session.trust_env = False
                flow.fetch_token = partial(flow.fetch_token, timeout=15)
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
