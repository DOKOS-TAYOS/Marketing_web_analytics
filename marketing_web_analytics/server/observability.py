"""Bounded request metrics and portable process diagnostics."""

import sys
from collections import Counter
from math import ceil
from pathlib import Path
from shutil import disk_usage
from threading import Lock
from time import monotonic, process_time

from ..telemetry import Telemetry

_BUCKETS_MS = (10, 50, 100, 250, 500, 1000, 5000, 30000)


def _windows_memory() -> tuple[int | None, int | None]:
    """Get process working-set counters using the native Windows API."""
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    if psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        return counters.WorkingSetSize, counters.PeakWorkingSetSize
    return None, None


def process_resources(state: Path | None) -> dict:
    """Unavailable platform counters are null, not zero."""
    peak = current = free = None
    try:
        import resource
        raw = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        peak = int(raw if sys.platform == "darwin" else raw * 1024)
    except (ImportError, OSError):
        pass
    if sys.platform == "win32":
        try:
            current, peak = _windows_memory()
        except (OSError, AttributeError):
            pass
    if sys.platform.startswith("linux"):
        try:
            for line in Path("/proc/self/status").read_text(encoding="ascii").splitlines():
                if line.startswith("VmRSS:"):
                    current = int(line.split()[1]) * 1024
                    break
        except (OSError, ValueError, UnicodeError):
            pass
    if state is not None:
        try:
            free = disk_usage(state).free
        except OSError:
            pass
    return {"cpu_seconds": round(process_time(), 3),
            "rss_bytes": current, "peak_rss_bytes": peak,
            "state_filesystem_free_bytes": free, "platform": sys.platform}


class Observability:
    def __init__(self, telemetry: Telemetry | None = None) -> None:
        self.telemetry = telemetry
        self.started = monotonic()
        self.lock = Lock()
        self.counts = Counter()
        self.elapsed_ms = 0.0
        self.routes: dict[str, dict] = {}
        self.active = self.peak_active = 0

    def begin(self) -> None:
        with self.lock:
            self.active += 1
            self.peak_active = max(self.peak_active, self.active)

    def end(self) -> None:
        with self.lock:
            self.active -= 1

    def record(self, method: str, route: str, status: int, elapsed: float) -> None:
        group = f"{status // 100}xx"
        ms = elapsed * 1000
        with self.lock:
            self.counts[group] += 1
            self.elapsed_ms += ms
            row = self.routes.setdefault(f"{method} {route}", {
                "count": 0, "errors": 0, "elapsed_ms": 0.0, "max_ms": 0.0,
                "latency_buckets": [0] * (len(_BUCKETS_MS) + 1),
            })
            row["count"] += 1
            row["errors"] += int(status >= 400)
            row["elapsed_ms"] += ms
            row["max_ms"] = max(row["max_ms"], ms)
            bucket = next((i for i, bound in enumerate(_BUCKETS_MS) if ms <= bound),
                          len(_BUCKETS_MS))
            row["latency_buckets"][bucket] += 1
        quiet = {"/health", "/ready", "/api/v1/status", "/api/v1/diagnostics",
                 "/api/v1/diagnostics/events", "/api/v1/jobs", "/api/v1/jobs/{identifier}",
                 "/api/v1/chat/progress"}
        if self.telemetry is not None and (status >= 400 or route not in quiet or method != "GET"):
            self.telemetry.emit("http", method=method, route=route, status=status,
                                elapsed_ms=round(ms, 2))

    def summary(self) -> dict:
        with self.lock:
            count = sum(self.counts.values())
            routes = []
            for name, row in sorted(self.routes.items()):
                target = ceil(.95 * row["count"])
                cumulative = 0
                p95 = None
                for index, count_in_bucket in enumerate(row["latency_buckets"]):
                    cumulative += count_in_bucket
                    if cumulative >= target:
                        p95 = _BUCKETS_MS[index] if index < len(_BUCKETS_MS) else None
                        break
                routes.append({"route": name, "count": row["count"], "errors": row["errors"],
                               "p95_bucket_upper_ms": p95,
                               "mean_ms": round(row["elapsed_ms"] / row["count"], 2),
                               "max_ms": round(row["max_ms"], 2),
                               "latency_buckets": list(row["latency_buckets"])})
            return {"uptime_seconds": int(monotonic() - self.started),
                    "requests_by_status": dict(self.counts),
                    "mean_request_ms": round(self.elapsed_ms / count, 2) if count else None,
                    "active_requests": self.active, "peak_active_requests": self.peak_active,
                    "latency_bucket_upper_ms": [*_BUCKETS_MS, None],
                    "routes": routes, "scope": "current_process"}
