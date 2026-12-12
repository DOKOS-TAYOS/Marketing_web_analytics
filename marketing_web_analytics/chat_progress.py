"""Ephemeral, per-turn chat progress; never contains questions or results."""

from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock
from typing import Callable, Iterator

ProgressKey = tuple[str, str]
STAGES = frozenset({
    "preparing", "local_model", "planning", "reasoning", "interpretation", "finish",
    "metrics", "query_contains", "page_contains", "topic_pages", "traffic_quartiles", "filtered_quartiles", "metric_batch", "compare_previous",
    "graph_overview", "search_content", "schema", "sql", "calculate",
    "statistics", "graph", "search_pages", "route", "chart",
    "traffic_changes", "seo_opportunities", "structure_issues", "daily_analysis",
})
MAX_STAGES = 32
MAX_ACTIVE = 8
_sink: ContextVar[Callable[[str], None] | None] = ContextVar(
    "mwa_chat_progress_sink", default=None)


def report_progress(stage: str) -> None:
    """Best-effort observation, independent of inference and telemetry."""
    sink = _sink.get()
    if sink is not None and isinstance(stage, str) and stage in STAGES:
        try:
            sink(stage)
        except Exception:
            # Progress is optional; its failure must never fail an analysis.
            pass


class ChatProgress:
    """Bounded, in-memory state, scoped to active authenticated requests."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._active: dict[ProgressKey, list[str]] = {}

    @contextmanager
    def track(self, key: ProgressKey | None) -> Iterator[None]:
        stages = ["preparing"]
        registered = False
        if key is not None:
            with self._lock:
                if key not in self._active and len(self._active) < MAX_ACTIVE:
                    self._active[key] = stages
                    registered = True
        if not registered:
            yield
            return

        def publish(stage: str) -> None:
            with self._lock:
                if stages[-1] != stage:
                    stages.append(stage)
                    del stages[:-MAX_STAGES]

        token = _sink.set(publish)
        try:
            yield
        finally:
            _sink.reset(token)
            with self._lock:
                self._active.pop(key, None)

    def snapshot(self, key: ProgressKey | None) -> list[str]:
        if key is None:
            return []
        with self._lock:
            return list(self._active.get(key, ()))
