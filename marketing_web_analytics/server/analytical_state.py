"""Ephemeral server-owned cohort handles; never expose storage to providers."""

from dataclasses import dataclass
from pathlib import Path
from secrets import token_urlsafe
from time import monotonic
from typing import Literal

from .analytical_plan import CompiledPlan
from .populations import IdentityMode, PagePopulation
from .settings import Dataset
from .temporal_analytics import DateInterval

Remember = Literal["population", "window"]
MAX_HANDLES = 8
MAX_STATE_BYTES = 32 * 1024**2
TTL_SECONDS = 900
Revision = tuple[tuple[int, ...] | None, ...]


def _signature(path: Path) -> tuple[int, ...] | None:
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _revision(dataset: Dataset) -> Revision:
    if dataset.database is None:
        raise ValueError("Dataset has no analytics source")
    return (
        _signature(dataset.graph),
        _signature(dataset.database),
        _signature(dataset.database.with_name(dataset.database.name + "-wal")),
    )


@dataclass(frozen=True)
class _SavedCohort:
    members: frozenset[str]
    interval: DateInterval
    revision: Revision
    created: float
    size: int
    kind: Remember


class AnalyticalSession:
    """One trusted conversation, dataset and identity policy.

    Instantiate and retain this object only in the authorized server context.
    Calls are serialized by its owner. Handles are opaque, instance-local,
    expiring references, not bearer authorization or provider-visible data.
    Source file signatures conservatively invalidate changed snapshots; they
    are not cryptographic revisions or a replacement for authorization.
    """

    def __init__(self, dataset: Dataset, *, identity_mode: IdentityMode = "logical") -> None:
        if identity_mode not in ("raw", "logical"):
            raise ValueError("Invalid page identity mode")
        self._dataset = dataset
        self._identity_mode = identity_mode
        self._saved: dict[str, _SavedCohort] = {}

    def _prune(self, revision: Revision, now: float) -> None:
        self._saved = {
            handle: saved for handle, saved in self._saved.items()
            if saved.revision == revision and now - saved.created < TTL_SECONDS
        }

    def run(
        self, compiled: CompiledPlan, interval: DateInterval, *,
        prior: str | None = None, remember: Remember | None = None,
    ) -> dict:
        """Execute using a trusted resolved interval and optional prior membership.

        Prior membership is fixed, not a replay of earlier lexical predicates.
        A changed interval re-evaluates metrics only for those saved keys with
        observations in the new interval. The output reports missing members.
        Window capture is explicit and restricted to a page ranking.
        """
        if type(compiled) is not CompiledPlan or type(interval) is not DateInterval:
            raise ValueError("Invalid analytical session request")
        if remember not in (None, "population", "window") or (
            remember == "window" and (
                compiled.plan.entity != "page" or compiled.plan.operation != "rank"
            )
        ):
            raise ValueError("Invalid cohort capture")
        if prior is not None and (type(prior) is not str or len(prior) > 128):
            raise ValueError("Invalid cohort handle")
        revision = _revision(self._dataset)
        self._prune(revision, monotonic())
        saved = self._saved.get(prior) if prior is not None else None
        if prior is not None and saved is None:
            raise ValueError("Unknown, expired or stale cohort handle")
        members: frozenset[str] = frozenset()
        missing = 0

        def select(universe: PagePopulation) -> PagePopulation:
            nonlocal members, missing
            if saved is not None:
                missing = len(saved.members - universe.members)
                universe = universe.restrict(saved.members)
            selected = compiled.select(universe)
            members = selected.members
            return selected

        result = compiled._execute_selected(
            self._dataset, interval.start, interval.end, self._identity_mode, select,
        )
        if _revision(self._dataset) != revision:
            self._saved.clear()
            raise ValueError("Analytical sources changed during session execution")
        if saved is not None:
            result["prior_population_count"] = len(saved.members)
            result["prior_missing_count"] = missing
            result["prior_interval"] = {
                "start": saved.interval.start.isoformat(), "end": saved.interval.end.isoformat(),
            }
            result["prior_kind"] = saved.kind
        if remember is not None:
            if remember == "window":
                members = frozenset(row["key"] for row in result["items"])
            size = sum(len(key.encode("utf-8")) + 64 for key in members)
            if size > MAX_STATE_BYTES:
                raise ValueError("Cohort exceeds session storage bound")
            while self._saved and (
                len(self._saved) >= MAX_HANDLES
                or sum(item.size for item in self._saved.values()) + size > MAX_STATE_BYTES
            ):
                del self._saved[next(iter(self._saved))]
            handle = token_urlsafe(24)
            self._saved[handle] = _SavedCohort(members, interval, revision, monotonic(), size, remember)
            result["cohort_handle"] = handle
            result["saved_population_count"] = len(members)
            result["saved_kind"] = remember
        return result
