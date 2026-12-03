"""Bounded in-process counters and sanitized structured operational logging."""

import logging
from collections import Counter
from threading import Lock
from time import monotonic

_LOG = logging.getLogger("uvicorn.error")


class Observability:
    def __init__(self) -> None:
        self.started = monotonic()
        self.lock = Lock()
        self.counts = Counter()
        self.elapsed_ms = 0.0

    def record(self, method: str, route: str, status: int, elapsed: float) -> None:
        group = f"{status // 100}xx"
        with self.lock:
            self.counts[group] += 1
            self.elapsed_ms += elapsed * 1000
        # The route is the registered template, never the URL or query string.
        if route not in {"/health", "/ready", "/api/v1/status"}:
            _LOG.info("request method=%s route=%s status=%d elapsed_ms=%.1f",
                      method, route, status, elapsed * 1000)

    def summary(self) -> dict:
        with self.lock:
            count = sum(self.counts.values())
            return {"uptime_seconds": int(monotonic() - self.started),
                    "requests_by_status": dict(self.counts),
                    "mean_request_ms": round(self.elapsed_ms / count, 2) if count else None,
                    "scope": "current_process"}
