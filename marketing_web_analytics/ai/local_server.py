"""Application-owned, lazy llama.cpp process inside an existing WSL distribution.

No installation, privilege elevation, shell expansion, external endpoint fallback
or model invocation occurs at construction. Only trusted TOML controls launch.
"""

import atexit
import logging
import os
import secrets
import socket
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from threading import Event, RLock, Timer
from time import monotonic
from urllib.parse import urlsplit

import httpx

from .config import LocalLaunch

_LOG = logging.getLogger(__name__)
_PORT_PROBE_TIMEOUT_SECONDS = 10.0
_READINESS_PROBE_TIMEOUT_SECONDS = 5.0


class LocalServerError(RuntimeError):
    """Sanitized local startup or ownership failure."""


# WSL's host process is not sufficient to manage a Linux process group. A
# supervisor owns the child and watches a dedicated control pipe. The ephemeral
# API key travels through stdin, not command line arguments or persistent files.
_SUPERVISOR = r"""
import os
import signal
import subprocess
import sys
import threading

key = sys.stdin.readline().strip()
if not key:
    sys.exit(2)
# Prefer the isolated build made by the optional repository installer.
if sys.argv[1] == "llama-server":
    managed = os.path.expanduser("~/.local/share/mwa/llama.cpp/build-mwa/bin/llama-server")
    if os.access(managed, os.X_OK):
        sys.argv[1] = managed
env = {k: v for k, v in os.environ.items()
       if not k.startswith(("LLAMA_ARG_", "MWA_"))
       and k not in {"LLAMA_API_KEY", "OPENAI_API_KEY"}}
env["LLAMA_API_KEY"] = key
layers = int(sys.argv[sys.argv.index("-ngl") + 1])
if layers > 0:
    import re
    result = subprocess.run([sys.argv[1], "--list-devices"], env=env,
                            stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
    if result.returncode or not re.search(rb"CUDA[0-9]+:", result.stdout + result.stderr):
        sys.exit(3)
child = subprocess.Popen(sys.argv[1:], stdin=subprocess.DEVNULL,
                         start_new_session=True, env=env)

def stop():
    if child.poll() is not None:
        return
    try:
        os.killpg(child.pid, signal.SIGTERM)
        child.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    except ProcessLookupError:
        pass

def watch():
    try:
        sys.stdin.read(1)
    finally:
        stop()

threading.Thread(target=watch, daemon=True).start()
signal.signal(signal.SIGTERM, lambda *_: stop())
signal.signal(signal.SIGINT, lambda *_: stop())
try:
    sys.exit(child.wait())
finally:
    stop()
"""


def launch_command(config: LocalLaunch, model: str, port: int) -> list[str]:
    """Build argv without shell expansion, using the Linux-installed binary."""
    command = ["wsl.exe"]
    if config.distribution is not None:
        command.extend(["--distribution", config.distribution])
    command.extend(["--exec", "python3", "-c", _SUPERVISOR, config.executable])
    command.extend(["-m", config.model_path] if config.model_path is not None
                   else ["-hf", config.hf_repo or ""])
    command.extend(["--alias", model, "--host", "127.0.0.1", "--port", str(port),
                    "-c", str(config.context_size), "-ngl", str(config.gpu_layers),
                    "-t", str(config.threads), "-np", "1", "--jinja", "--no-mmproj",
                    "--reasoning-budget", "0", "--no-webui"])
    return command


class ManagedLlama:
    """Serialize startup, lease the process during inference, release on idle."""

    def __init__(self, config: LocalLaunch, base_url: str, model: str) -> None:
        self.config = config
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.port = urlsplit(base_url).port
        if self.port is None:
            raise ValueError("Managed WSL requires an explicit port")
        self._lock = RLock()
        self._process: subprocess.Popen | None = None
        self._key = ""
        self._active = 0
        self._generation = 0
        self._timer: Timer | None = None
        self._closed = False
        self._closing = Event()
        atexit.register(self.close)

    def _cancel_timer(self) -> None:
        self._generation += 1
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def _stop(self) -> None:
        process, self._process = self._process, None
        self._key = ""
        if process is None:
            return
        try:
            if process.stdin is not None:
                process.stdin.close()
        except OSError:
            pass
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)

    def _port_in_use(self, timeout: float = _PORT_PROBE_TIMEOUT_SECONDS) -> bool:
        # Windows can take about two seconds to refuse a loopback connection
        # even with no listener. A timeout is ambiguous, not evidence of a free port.
        try:
            with socket.create_connection(("127.0.0.1", self.port), timeout=timeout):
                return True
        except ConnectionRefusedError:
            return False
        except TimeoutError:
            raise LocalServerError("Dedicated llama.cpp port check timed out") from None
        except OSError:
            raise LocalServerError("Unable to verify the dedicated local port") from None

    def _ready(self, key: str, timeout: float) -> bool:
        try:
            with httpx.Client(timeout=timeout, trust_env=False, follow_redirects=False) as client:
                health = client.get(self.base_url.removesuffix("/v1") + "/health")
                if health.status_code != 200:
                    return False
                with client.stream("GET", self.base_url + "/models",
                                   headers={"Authorization": "Bearer " + key}) as response:
                    if response.status_code != 200:
                        return False
                    raw = bytearray()
                    for chunk in response.iter_bytes():
                        raw.extend(chunk)
                        if len(raw) > 1024 * 1024:
                            return False
                import json
                return any(item.get("id") == self.model for item in json.loads(raw)["data"])
        except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
            return False

    def _ensure(self, deadline: float | None) -> str:
        if self._closed or self._closing.is_set():
            raise LocalServerError("Local inference manager is closed")
        if self._process is not None and self._process.poll() is None:
            return self._key
        self._stop()
        if os.name != "nt":
            raise LocalServerError("Managed WSL inference requires a Windows host")
        started = monotonic()
        until = started + self.config.startup_timeout_seconds
        if deadline is not None:
            until = min(until, deadline)
        try:
            remaining = until - monotonic()
            if remaining <= 0:
                raise LocalServerError("Local startup deadline exhausted")
            if self._port_in_use(min(_PORT_PROBE_TIMEOUT_SECONDS, remaining)):
                raise LocalServerError("Dedicated llama.cpp port is already in use")
            if self._closing.is_set():
                raise LocalServerError("Local startup cancelled by shutdown")
            if until <= monotonic():
                raise LocalServerError("Local startup deadline exhausted")
            key = secrets.token_urlsafe(32)
            _LOG.info("Starting managed WSL llama.cpp (GPU layers=%d)", self.config.gpu_layers)
            self._process = subprocess.Popen(
                launch_command(self.config, self.model, self.port),
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            assert self._process.stdin is not None
            self._process.stdin.write((key + "\n").encode("ascii"))
            self._process.stdin.flush()
            while monotonic() < until and not self._closing.is_set():
                code = self._process.poll()
                if code is not None:
                    raise LocalServerError(f"WSL llama.cpp exited during startup (exit code {code})")
                remaining = until - monotonic()
                if remaining > 0 and self._ready(key, min(_READINESS_PROBE_TIMEOUT_SECONDS, remaining)):
                    if self._closing.is_set():
                        raise LocalServerError("Local startup cancelled by shutdown")
                    if monotonic() >= until:
                        raise LocalServerError("Local startup deadline exhausted")
                    if self._process.poll() is None:
                        self._key = key
                        _LOG.info("Managed WSL llama.cpp ready in %.1fs", monotonic() - started)
                        return key
                    raise LocalServerError("WSL llama.cpp exited during startup")
                self._closing.wait(min(0.25, max(0.0, until - monotonic())))
            if self._closing.is_set():
                raise LocalServerError("Local startup cancelled by shutdown")
            raise LocalServerError("WSL llama.cpp did not become ready before the startup deadline")
        except (OSError, LocalServerError) as exc:
            self._stop()
            if isinstance(exc, LocalServerError):
                _LOG.warning("%s", exc)
                raise
            _LOG.warning("Unable to start managed WSL llama.cpp (%s)", type(exc).__name__)
            raise LocalServerError("Unable to start WSL llama.cpp") from None

    def _idle(self, generation: int) -> None:
        with self._lock:
            if generation == self._generation and self._active == 0:
                self._timer = None
                self._stop()

    @contextmanager
    def session(self, deadline: float | None = None) -> Iterator[str]:
        with self._lock:
            self._cancel_timer()
            key = self._ensure(deadline)
            self._active += 1
        try:
            yield key
        finally:
            with self._lock:
                self._active -= 1
                if self._active == 0 and not self._closed:
                    self._cancel_timer()
                    self._timer = Timer(self.config.idle_timeout_seconds,
                                        self._idle, args=(self._generation,))
                    self._timer.daemon = True
                    self._timer.start()

    def close(self) -> None:
        # Interrupt an in-progress readiness loop before waiting for its lock.
        self._closing.set()
        with self._lock:
            self._closed = True
            self._cancel_timer()
            self._stop()
