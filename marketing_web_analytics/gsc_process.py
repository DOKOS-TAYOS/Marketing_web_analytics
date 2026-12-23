"""Interruptible parent for the blocking desktop OAuth and collection worker."""
import logging
import os
import subprocess
import sys
from time import monotonic, sleep
from threading import Event

_LOG = logging.getLogger(__name__)
MAX_COLLECTION_SECONDS = 60300


def wait_for_worker(process: subprocess.Popen, *, cancel: Event | None = None) -> int:
    """Poll rather than block in a Windows socket or subprocess wait."""
    started = monotonic()
    next_notice = started + 10
    try:
        while process.poll() is None:
            if cancel is not None and cancel.is_set():
                _LOG.warning("Stopping collection; completed SQLite transactions are retained")
                return 130
            now = monotonic()
            if now - started >= MAX_COLLECTION_SECONDS:
                _LOG.error("Collection deadline exceeded; completed days retained")
                return 2
            if now >= next_notice:
                _LOG.info("Collection still running (%.0fs elapsed; Ctrl+C to stop)", now - started)
                next_notice = now + 10
            sleep(0.1)
    except KeyboardInterrupt:
        _LOG.warning("Stopping collection; completed SQLite transactions are retained")
        return 130
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
    if process.returncode == 124:
        _LOG.error("Google authorization deadline exceeded; retry after checking account")
    return process.returncode if process.returncode in (0, 1, 2, 130) else 2


def gsc_worker_command(arguments: list[str]) -> list[str]:
    """Use the frozen desktop dispatcher while preserving source invocation."""
    worker = ["--mwa-gsc-worker"] if getattr(sys, "frozen", False) else ["-m", "marketing_web_analytics._gsc_worker"]
    return [sys.executable, *worker, *arguments]


def run_worker(arguments: list[str], *, cancel: Event | None = None) -> int:
    options = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
               if os.name == "nt" else {"start_new_session": True})
    if cancel is not None and cancel.is_set():
        return 130
    with subprocess.Popen(
        gsc_worker_command(arguments),
        stdin=subprocess.DEVNULL, **options,
    ) as process:
        return wait_for_worker(process) if cancel is None else wait_for_worker(process, cancel=cancel)
