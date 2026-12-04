"""Periodic aggregate-only progress reporting for the sequential crawler."""

import logging
import shutil
from threading import Event, Lock, Thread
from time import monotonic
from types import TracebackType
from typing import TextIO

from .crawl import Acquisition


_LOG = logging.getLogger(__name__)


class CrawlProgress:
    """A read-only reporting thread; never schedules or performs HTTP requests."""

    def __init__(self, max_pages: int, max_requests: int, *, interval: float = 1.5,
                 stream: TextIO | None = None) -> None:
        self._max_pages = max_pages
        self._max_requests = max_requests
        self._interval = interval
        self._stream = stream
        self._width = 0
        self._lock = Lock()
        self._done = Event()
        self._phase = "robots"
        self._requests = self._acquisitions = self._errors = 0
        self._start = self._last = 0.0
        self._last_count = 0
        self._thread = Thread(target=self._report_loop, name="crawl-progress", daemon=True)

    def set_phase(self, phase: str) -> None:
        with self._lock:
            self._phase = phase

    def request_started(self) -> None:
        with self._lock:
            self._requests += 1

    def acquisition_finished(self, acquisition: Acquisition) -> None:
        with self._lock:
            self._acquisitions += 1
            self._errors += int(acquisition.error is not None)

    def _emit(self, *, final: bool = False) -> None:
        with self._lock:
            now = monotonic()
            elapsed = max(0.0, now - self._start)
            interval = max(0.0, now - self._last)
            count = self._acquisitions
            recent = (count - self._last_count) / interval if interval else 0.0
            average = count / elapsed if elapsed else 0.0
            self._last, self._last_count = now, count
            phase, requests, errors = self._phase, self._requests, self._errors
        if self._stream is not None and not final:
            message = (f"Crawl {phase} {elapsed:.1f}s | {count}/{self._max_pages} acq | "
                       f"{requests}/{self._max_requests} requests | {average:.2f}/s avg "
                       f"{recent:.2f}/s recent | {errors} errors")
            width = max(1, shutil.get_terminal_size((120, 24)).columns - 1)
            message = message[:width]
            self._stream.write("\r" + message.ljust(min(width, max(self._width, len(message)))))
            self._stream.flush()
            self._width = len(message)
            return
        if self._stream is not None:
            self._stream.write("\r" + " " * self._width + "\r")
            self._stream.flush()
        _LOG.info(
            "Crawl [%s] %.1fs | acquisitions %d/%d (limit) | requests %d/%d (limit)"
            " | %.2f acquisitions/s avg, %.2f/s recent | acquisition errors %d",
            phase, elapsed, count, self._max_pages, requests, self._max_requests,
            average, recent, errors,
        )

    def _report_loop(self) -> None:
        while not self._done.wait(self._interval):
            self._emit()

    def __enter__(self) -> "CrawlProgress":
        self._start = self._last = monotonic()
        self._emit()
        self._thread.start()
        return self

    def __exit__(self, exc_type: type[BaseException] | None, exc: BaseException | None,
                 traceback: TracebackType | None) -> None:
        self._done.set()
        self._thread.join()
        if exc is not None:
            self.set_phase("interrupted" if isinstance(exc, KeyboardInterrupt) else "failed")
        elif self._phase != "cancelled":
            self.set_phase("finished")
        self._emit(final=True)
