"""Opt-in, bounded web launch of the existing workspace acquisition CLI."""
import importlib.util
import os
import signal
import subprocess
import sys
from datetime import datetime, timezone
from threading import Lock
from typing import Callable, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from ..workspace import Workspace
from .request_body import read_json_body

Kind = Literal["collect", "crawl"]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class AcquisitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    site_id: str
    kind: Kind
    confirm_authorized: Literal[True]


class AcquisitionManager:
    """One local child; no browser-supplied paths, URLs, flags or credentials."""

    def __init__(self, workspace: Workspace, registered: tuple[str, ...]) -> None:
        self.workspace = workspace
        self.registered = frozenset(registered)
        self._lock = Lock()
        self._process: subprocess.Popen | None = None
        self._job: dict | None = None
        self._closing = False

    def capabilities(self) -> dict:
        google = self.workspace.google
        collect_ready = bool(google and google.client_secrets.is_file()
                             and importlib.util.find_spec("google_auth_oauthlib") is not None
                             and importlib.util.find_spec("google.auth") is not None)
        return {site.id: {"crawl": True, "collect": bool(collect_ready and site.property)}
                for site in self.workspace.sites if site.id in self.registered}

    def _refresh(self) -> None:
        if self._process is None:
            return
        code = self._process.poll()
        if code is None:
            return
        assert self._job is not None
        self._job.update(state={0: "completed", 1: "partial", 130: "cancelled"}.get(code, "failed"),
                         finished_at=_now(), exit_code=code)
        self._process = None

    def status(self) -> dict:
        with self._lock:
            self._refresh()
            return {"enabled": not self._closing, "sites": self.capabilities(),
                    "job": dict(self._job) if self._job else None}

    def start(self, spec: AcquisitionRequest) -> dict:
        with self._lock:
            self._refresh()
            if self._closing:
                raise HTTPException(503, "Acquisition supervisor stopping")
            if self._process is not None:
                raise HTTPException(409, "Another acquisition is running")
            if not self.capabilities().get(spec.site_id, {}).get(spec.kind, False):
                raise HTTPException(403, "Acquisition not enabled for this site")
            # The configuration is administrator-owned. Changing it while
            # serving requires a restart, as with the existing catalog.
            if self.workspace.raw != self._current_config():
                raise HTTPException(409, "Workspace changed; restart server")
            args = [sys.executable, "-m", "marketing_web_analytics._acquisition_worker",
                    spec.kind, "--config", str(self.workspace.path),
                    "--site", spec.site_id, "--confirm-authorized"]
            options = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
                       if os.name == "nt" else {"start_new_session": True})
            # Acquisition does not use inference or operator credentials.
            env = {k: v for k, v in os.environ.items()
                   if k.upper() not in {"OPENAI_API_KEY", "MWA_OPERATOR_PASSWORD",
                                       "MWA_LLAMA_API_KEY", "MWA_SITE_API_TOKEN"}}
            try:
                process = subprocess.Popen(args, stdin=subprocess.DEVNULL,
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                           env=env, **options)
            except OSError:
                raise HTTPException(503, "Unable to start acquisition") from None
            self._process = process
            self._job = {"id": uuid4().hex, "site_id": spec.site_id, "kind": spec.kind,
                         "state": "running", "started_at": _now(), "finished_at": None,
                         "exit_code": None}
            return dict(self._job)

    def _current_config(self) -> dict:
        from ..workspace import read_config
        try:
            return read_config(self.workspace.path)
        except (OSError, ValueError):
            raise HTTPException(409, "Workspace unavailable; restart server") from None

    def close(self) -> None:
        with self._lock:
            self._closing = True
            self._refresh()
            process = self._process
            if process is None:
                return
            try:
                process.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT)
                process.wait(timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
            self._refresh()


def acquisition_router(manager: AcquisitionManager | None,
                       authenticate: Callable[..., None]) -> APIRouter:
    router = APIRouter(prefix="/api/v1/acquisition", dependencies=[Depends(authenticate)])

    @router.get("")
    def status() -> dict:
        return manager.status() if manager else {"enabled": False, "sites": {}, "job": None}

    @router.post("", status_code=202)
    async def start(request: Request) -> dict:
        if manager is None:
            raise HTTPException(403, "Web acquisition disabled")
        spec = await read_json_body(request, AcquisitionRequest, operation="acquisition",
                                    max_bytes=1024)
        if spec.confirm_authorized is not True:
            raise HTTPException(400, "Explicit authorization required")
        from starlette.concurrency import run_in_threadpool
        return await run_in_threadpool(manager.start, spec)

    return router
