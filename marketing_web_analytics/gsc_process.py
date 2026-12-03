"""Interruptible parent for the blocking desktop OAuth and collection worker."""
import logging
import os
import subprocess
import sys
from time import monotonic, sleep

_LOG = logging.getLogger(__name__)


def wait_for_worker(process: subprocess.Popen) -> int:
    """Poll rather than block in a Windows socket or subprocess wait."""
    started = monotonic()
    next_notice = started + 10
    try:
        while process.poll() is None:
            now = monotonic()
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
    return process.returncode if process.returncode in (0, 1, 2, 130) else 2


def run_worker(arguments: list[str]) -> int:
    options = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
               if os.name == "nt" else {"start_new_session": True})
    with subprocess.Popen(
        [sys.executable, "-m", "marketing_web_analytics._gsc_worker", *arguments],
        stdin=subprocess.DEVNULL, **options,
    ) as process:
        return wait_for_worker(process)
