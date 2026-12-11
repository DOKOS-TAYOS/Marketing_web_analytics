"""Optional loopback gateway for a trusted, separately hosted Site.

The normal application and its single worker remain unchanged. Only the
gateway port may be tunneled; the operator password never leaves loopback.
"""
import argparse
import base64
import hmac
import http.client
import logging
import os
import re
from dataclasses import dataclass, field
from threading import BoundedSemaphore
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

Operation = Literal["read", "chat", "analysis", "acquisition"]
MAX_BODY = 32 * 1024
MAX_QUERY = 64 * 1024
MAX_RESPONSE = 64 * 1024 * 1024
_TOKEN = re.compile(r"[A-Za-z0-9_-]{32,256}")
_ACTOR = re.compile(r"[0-9a-f]{32,64}")
_PROGRESS_ID = re.compile(r"[0-9a-f]{32}")
_PROGRESS_PATH = "/api/v1/chat/progress"
_READ = frozenset({
    "/", "/health", "/ready", "/assets/portable.css", "/assets/server.css",
    "/assets/viewer.js", "/api/v1/sites", "/api/v1/ai/providers",
    "/api/v1/analysis/config", "/api/v1/jobs", "/api/v1/acquisition",
    _PROGRESS_PATH,
})
_DATASET = re.compile(
    r"/api/v1/sites/[a-z0-9_-]{1,64}/"
    r"(?:graph|reconciliation|dates|viewer-data|viewer-records|metrics)"
)
_JOB = re.compile(r"/api/v1/jobs/[0-9a-f]{32}")
_LOG = logging.getLogger(__name__)


def route_operation(method: str, path: str) -> Operation | None:
    """A closed, method-specific allowlist, not a generic reverse proxy."""
    if method == "GET":
        if path in _READ or _DATASET.fullmatch(path) or _JOB.fullmatch(path):
            return "read"
    if method == "POST":
        if path == "/api/v1/acquisition":
            return "acquisition"
        if path == "/api/v1/chat":
            return "chat"
        if path in {"/api/v1/jobs", "/api/v1/analysis/review"} or (
                path.endswith("/cancel") and _JOB.fullmatch(path[:-7])):
            return "analysis"
    return None


@dataclass(frozen=True)
class GatewayConfig:
    backend_port: int
    username: str
    password: str = field(repr=False)
    token: str = field(repr=False)
    allow_actions: bool = False
    timeout: int = 300
    allow_acquisition: bool = False

    def __post_init__(self) -> None:
        if not 1 <= self.backend_port <= 65535 or not 1 <= self.timeout <= 600:
            raise ValueError("Invalid gateway port or timeout")
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", self.username):
            raise ValueError("Invalid operator name")
        if (not 24 <= len(self.password) <= 256
                or self.password == "REPLACE_WITH_A_RANDOM_PASSWORD"
                or any(not 33 <= ord(c) <= 126 for c in self.password)):
            raise ValueError("Configure the existing operator password")
        if (not _TOKEN.fullmatch(self.token)
                or hmac.compare_digest(self.token, self.password)):
            raise ValueError("Configure an independent random MWA_SITE_API_TOKEN")


def _secure(response: Response) -> Response:
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    if "Content-Security-Policy" not in response.headers:
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
    return response


def _error(status: int, detail: str, headers: dict[str, str] | None = None) -> Response:
    return _secure(JSONResponse({"detail": detail}, status_code=status, headers=headers))


class Gateway:
    def __init__(self, config: GatewayConfig) -> None:
        self.config = config
        self._slots = BoundedSemaphore(4)
        self._basic = "Basic " + base64.b64encode(
            f"{config.username}:{config.password}".encode("ascii")
        ).decode("ascii")

    def forward(self, method: str, path: str, query: str, body: bytes,
                operation: Operation, actor: str | None, *,
                progress_id: str | None = None) -> Response:
        """One fixed loopback request. Never follow redirects or retry actions."""
        if not self._slots.acquire(blocking=False):
            return _error(429, "Gateway busy", {"Retry-After": "2"})
        try:
            if progress_id is None:
                response = self._forward(method, path, query, body, operation)
            else:
                response = self._forward(method, path, query, body, operation,
                                         actor=actor, progress_id=progress_id)
            if operation != "read":
                # Only a pseudonymous ID from the trusted Site server, never
                # browser headers, question text, query strings or secrets.
                request_id = response.headers.get("X-MWA-Request-ID", "")
                if not re.fullmatch(r"[0-9a-f]{32}", request_id):
                    request_id = "unavailable"
                _LOG.warning("site_action actor=%s operation=%s status=%s request_id=%s",
                             actor, operation, response.status_code, request_id)
            return response
        finally:
            self._slots.release()

    def _forward(self, method: str, path: str, query: str, body: bytes,
                 operation: Operation, actor: str | None = None,
                 progress_id: str | None = None) -> Response:
        headers = {"Authorization": self._basic, "Accept-Encoding": "identity",
                   "Connection": "close"}
        if path == "/api/v1/acquisition":
            headers["X-MWA-Remote"] = "sites"
        if (path in {"/api/v1/chat", _PROGRESS_PATH} and actor is not None
                and progress_id is not None):
            headers["X-MWA-Chat-Progress"] = progress_id
            headers["X-MWA-Progress-Actor"] = actor
        if operation != "read":
            headers["X-MWA-Request"] = operation
            if not path.endswith("/cancel"):
                headers["Content-Type"] = "application/json"
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.config.backend_port, timeout=self.config.timeout)
        try:
            target = path + ("?" + query if query else "")
            connection.request(method, target, body=body if method == "POST" else None,
                               headers=headers)
            upstream = connection.getresponse()
            if upstream.status < 200 or 300 <= upstream.status < 400:
                return _error(502, "Unexpected backend response")
            if upstream.status == 401:
                return _error(502, "Backend operator authentication failed")
            if upstream.getheader("Content-Encoding", "identity").lower() != "identity":
                return _error(502, "Unexpected backend content encoding")
            length = upstream.getheader("Content-Length")
            if length is not None and (not length.isdecimal() or int(length) > MAX_RESPONSE):
                return _error(502, "Backend response exceeds gateway limit")
            payload = upstream.read(MAX_RESPONSE + 1)
            if len(payload) > MAX_RESPONSE:
                return _error(502, "Backend response exceeds gateway limit")
            if length is not None and len(payload) != int(length):
                return _error(502, "Incomplete backend response")
            forwarded = {}
            for name in ("Content-Type", "Content-Security-Policy",
                         "X-MWA-Request-ID", "Retry-After"):
                value = upstream.getheader(name)
                if value is not None:
                    forwarded[name] = value
            return _secure(Response(payload, status_code=upstream.status, headers=forwarded))
        except TimeoutError:
            return _error(504, "Backend timeout; the original action may still be running")
        except (OSError, http.client.HTTPException, ValueError):
            return _error(502, "Backend unavailable or response interrupted; do not retry actions automatically")
        finally:
            connection.close()


def create_gateway(config: GatewayConfig) -> FastAPI:
    gateway = Gateway(config)
    app = FastAPI(title="Marketing Sites Gateway", docs_url=None,
                  redoc_url=None, openapi_url=None)

    @app.api_route("/{path:path}", methods=["GET", "POST"])
    async def proxy(request: Request, path: str) -> Response:
        supplied = request.headers.getlist("authorization")
        if len(supplied) != 1:
            return _error(401, "Site authentication required", {"WWW-Authenticate": "Bearer"})
        scheme, _, token = supplied[0].partition(" ")
        if (scheme.lower() != "bearer" or not _TOKEN.fullmatch(token)
                or not hmac.compare_digest(token, config.token)):
            return _error(401, "Site authentication required", {"WWW-Authenticate": "Bearer"})
        # The Site must call us from its server, not from its browser. The
        # Site itself is responsible for authenticating visitors and CSRF.
        if "origin" in request.headers or "sec-fetch-site" in request.headers:
            return _error(403, "Server-to-server requests only")
        target = "/" + path
        raw_path = request.scope.get("raw_path")
        if not target.isascii() or (raw_path is not None and raw_path != target.encode("ascii")):
            return _error(404, "Unknown gateway route")
        operation = route_operation(request.method, target)
        if operation is None:
            return _error(404, "Unknown gateway route")
        raw_query = request.scope.get("query_string", b"")
        if (len(raw_query) > MAX_QUERY or any(
                c <= 32 or c >= 127 or c == 35 for c in raw_query)):
            return _error(400, "Invalid gateway query")
        if (operation != "read" or target == _PROGRESS_PATH) and raw_query:
            return _error(400, "Unexpected action query")
        actor = None
        progress_id = None
        if target == _PROGRESS_PATH:
            if not config.allow_actions:
                return _error(403, "Remote actions disabled")
            actors = request.headers.getlist("x-mwa-site-actor")
            ids = request.headers.getlist("x-mwa-chat-progress")
            if len(actors) != 1 or not _ACTOR.fullmatch(actors[0]):
                return _error(403, "Verified Site actor required")
            if len(ids) != 1 or not _PROGRESS_ID.fullmatch(ids[0]):
                return _error(400, "Invalid progress identifier")
            actor, progress_id = actors[0], ids[0]
        body = bytearray()
        if operation != "read":
            if operation == "acquisition" and not config.allow_acquisition:
                return _error(403, "Remote acquisition disabled")
            if not config.allow_actions:
                return _error(403, "Remote actions disabled")
            actors = request.headers.getlist("x-mwa-site-actor")
            if len(actors) != 1 or not _ACTOR.fullmatch(actors[0]):
                return _error(403, "Verified Site actor required")
            actor = actors[0]
            if operation == "chat":
                ids = request.headers.getlist("x-mwa-chat-progress")
                if len(ids) == 1 and _PROGRESS_ID.fullmatch(ids[0]):
                    progress_id = ids[0]
            if request.headers.getlist("x-mwa-request") != [operation]:
                return _error(403, "Invalid action header")
            cancel = target.endswith("/cancel")
            types = request.headers.getlist("content-type")
            if not cancel and (len(types) != 1 or
                    types[0].split(";", 1)[0].strip().lower() != "application/json"):
                return _error(415, "JSON required")
            async for chunk in request.stream():
                if len(body) + len(chunk) > MAX_BODY:
                    return _error(413, "Request too large")
                body.extend(chunk)
            if cancel and body:
                return _error(400, "Unexpected cancellation body")
        if progress_id is not None:
            return await run_in_threadpool(gateway.forward, request.method, target,
                                           raw_query.decode("ascii"), bytes(body), operation,
                                           actor, progress_id=progress_id)
        return await run_in_threadpool(gateway.forward, request.method, target,
                                       raw_query.decode("ascii"), bytes(body), operation, actor)

    return app


def main(argv: list[str] | None = None) -> None:
    """Start an opt-in gateway, with the original backend already running."""
    import uvicorn
    from pathlib import Path
    from ..workspace import load_secrets

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8001)
    parser.add_argument("--backend-port", type=int, default=8000)
    parser.add_argument("--username", default="operator")
    parser.add_argument("--env-file", type=Path, help="Read only operator password and Site token from a private workspace secrets file")
    parser.add_argument("--allow-actions", action="store_true",
                        help="Enable chat and analysis mutations on an authorized synthetic pilot")
    parser.add_argument("--allow-acquisition", action="store_true",
                        help="Also enable remote acquisition for authorized operators")
    parser.add_argument("--timeout", type=int, default=300,
                        help="Loopback socket timeout in seconds (1-600)")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535 or args.port == args.backend_port:
        parser.error("Use a separate valid gateway port")
    try:
        with load_secrets(args.env_file, keys=frozenset({"MWA_OPERATOR_PASSWORD", "MWA_SITE_API_TOKEN"})):
            config = GatewayConfig(args.backend_port, args.username,
                                   os.environ.get("MWA_OPERATOR_PASSWORD", ""),
                                   os.environ.get("MWA_SITE_API_TOKEN", ""),
                                   args.allow_actions, args.timeout, args.allow_acquisition)
    except OSError:
        parser.error("Unable to read private secrets file")
    except ValueError as exc:
        parser.error(str(exc))
    uvicorn.run(create_gateway(config), host="127.0.0.1", port=args.port,
                access_log=False, proxy_headers=False, workers=1,
                limit_concurrency=8, timeout_keep_alive=5, timeout_graceful_shutdown=30)


if __name__ == "__main__":
    main()
