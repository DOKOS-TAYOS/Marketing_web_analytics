"""Explicit calendar resolution and deterministic two-interval comparisons."""

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from .analytical_plan import CompiledPlan
from .populations import IdentityMode, _population_session, _read_population
from .settings import Dataset

MAX_INTERVAL_DAYS = 3660
Period = Literal["selected", "last_month", "month_before_last", "previous_period", "explicit"]
Direction = Literal["gains", "losses", "all"]


@dataclass(frozen=True)
class DateInterval:
    start: date
    end: date

    def __post_init__(self) -> None:
        if type(self.start) is not date or type(self.end) is not date or not 1 <= self.days <= MAX_INTERVAL_DAYS:
            raise ValueError("Invalid or excessive calendar interval")

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1


def resolve_period(
    period: Period, selected: DateInterval, reference: date, *,
    explicit: DateInterval | None = None, allow_override: bool = False,
) -> DateInterval:
    """Resolve a typed period against a trusted calendar date and UI interval.

    No natural-language parsing or implicit permission to override the UI.
    Reference is supplied by the caller in the chosen analytics calendar.
    """
    if type(selected) is not DateInterval or type(reference) is not date or type(allow_override) is not bool:
        raise ValueError("Invalid trusted temporal context")
    if period not in ("selected", "last_month", "month_before_last", "previous_period", "explicit"):
        raise ValueError("Unsupported relative period")
    if (period == "explicit") != (explicit is not None) or (
        explicit is not None and type(explicit) is not DateInterval
    ):
        raise ValueError("Invalid explicit interval")
    try:
        if period == "selected":
            resolved = selected
        elif period == "explicit":
            assert explicit is not None
            resolved = explicit
        elif period == "previous_period":
            resolved = DateInterval(
                selected.start - timedelta(days=selected.days),
                selected.start - timedelta(days=1),
            )
        else:
            end = reference.replace(day=1) - timedelta(days=1)
            if period == "month_before_last":
                end = end.replace(day=1) - timedelta(days=1)
            resolved = DateInterval(end.replace(day=1), end)
    except OverflowError as exc:
        raise ValueError("Calendar interval outside supported dates") from exc
    if resolved != selected and not allow_override:
        raise ValueError("Requested period differs from the authorized selected interval")
    return resolved


def compare_intervals(
    compiled: CompiledPlan, dataset: Dataset, previous: DateInterval, current: DateInterval,
    *, direction: Direction = "all", identity_mode: IdentityMode = "logical",
) -> dict:
    """Rank page-level changes for two chronological, non-overlapping intervals.

    The validated rank plan defines the metric, population and result window.
    Its clauses are evaluated in each interval; the union of matching keys is
    the fixed comparison cohort. Both reads share a transaction and identity.
    Per-page deltas require observations in both periods and complete visible
    collection coverage. Missing page observations are never zero-filled.
    """
    if (
        type(compiled) is not CompiledPlan
        or compiled.plan.entity != "page" or compiled.plan.operation != "rank"
        or type(previous) is not DateInterval or type(current) is not DateInterval
        or previous.end >= current.start
        or direction not in ("gains", "losses", "all")
    ):
        raise ValueError("Invalid interval comparison")
    plan = compiled.plan
    assert plan.metric is not None and plan.limit is not None
    metric = plan.metric
    with _population_session(dataset, identity_mode) as (connection, prop):
        before = _read_population(connection, dataset, prop, previous.start, previous.end, identity_mode)
        after = _read_population(connection, dataset, prop, current.start, current.end, identity_mode)
    keys = compiled.select(before).members | compiled.select(after).members
    before, after = before.restrict(keys), after.restrict(keys)
    paired = before.members & after.members
    old_metadata, new_metadata = before.metadata(), after.metadata()
    complete = old_metadata["visible_coverage_complete"] and new_metadata["visible_coverage_complete"]
    old_total, new_total = before.totals(), after.totals()
    visible_delta = None
    if complete and old_total is not None and new_total is not None:
        visible_delta = new_total[metric] - old_total[metric]
    rows = []
    if complete:
        for key in paired:
            old = getattr(before._snapshot.rows[key], metric)
            new = getattr(after._snapshot.rows[key], metric)
            delta = new - old
            if (direction == "gains" and delta <= 0) or (direction == "losses" and delta >= 0):
                continue
            rows.append({
                "key": key, "previous": old, "current": new, "delta": delta,
                "percent_change": 100.0 * delta / old if old else None,
            })
    rows.sort(key=lambda row: (row["delta"] if direction == "losses" else -row["delta"], row["key"]))
    return {
        "plan_version": 1, "operation": "compare", "entity": "page",
        "metric": metric, "direction": direction, "identity_mode": identity_mode,
        "dataset_id": dataset.id, "previous": old_metadata, "current": new_metadata,
        "population_count": len(keys), "paired_count": len(paired),
        "previous_only_count": len(before.members - after.members),
        "current_only_count": len(after.members - before.members),
        "visible_coverage_complete": complete,
        "comparison_available": complete and bool(paired),
        "previous_visible_total": None if old_total is None else old_total[metric],
        "current_visible_total": None if new_total is None else new_total[metric],
        "visible_total_delta": visible_delta,
        "total_count": len(rows) if complete else None, "offset": plan.offset,
        "has_next": plan.offset + plan.limit < len(rows),
        "items": rows[plan.offset:plan.offset + plan.limit],
    }
