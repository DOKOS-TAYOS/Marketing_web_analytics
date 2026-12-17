"""Reproducible page-level CTR change signals, not causal inference."""

import math

from .analytical_plan import CompiledPlan
from .analytical_state import _revision
from .classification_analytics import ClassificationContext, _Evidence
from .populations import IdentityMode, MAX_WINDOW, MAX_POPULATION_PAGES, _population_session, _read_population
from .settings import Dataset
from .temporal_analytics import DateInterval


def detect_page_anomalies(
    compiled: CompiledPlan, dataset: Dataset, previous: DateInterval, current: DateInterval,
    *, min_impressions: int = 100, min_abs_change: float = .02, z_threshold: float = 3.0,
    limit: int = 50, offset: int = 0, identity_mode: IdentityMode = "logical",
    context: ClassificationContext | None = None,
) -> dict:
    """Screen paired pages by absolute CTR change and pooled two-proportion score.

    Equal-duration non-overlapping windows and complete visible coverage are
    required. Both windows use the same read snapshot and identity mapping.
    The score is a descriptive heuristic, not a calibrated significance test:
    search observations are not independent Bernoulli trials.
    """
    if (
        type(compiled) is not CompiledPlan or compiled.plan.entity != "page"
        or compiled.plan.operation != "count" or compiled.plan.query_categories_all
        or type(previous) is not DateInterval or type(current) is not DateInterval
        or previous.end >= current.start or previous.days != current.days
        or type(min_impressions) is not int or not 1 <= min_impressions <= 10**9
        or type(min_abs_change) not in (int, float) or not 0 < min_abs_change <= 1
        or type(z_threshold) not in (int, float) or not 0 < z_threshold <= 100
        or type(limit) is not int or not 1 <= limit <= MAX_WINDOW
        or type(offset) is not int or not 0 <= offset <= MAX_POPULATION_PAGES
    ):
        raise ValueError("Invalid page anomaly request")
    required = {category for clause in compiled.plan.any_of for category in clause.categories_all}
    if required and type(context) is not ClassificationContext:
        raise ValueError("Classification context required for page anomaly cohort")
    if context is not None and type(context) is not ClassificationContext:
        raise ValueError("Invalid classification context")
    evidence = _Evidence(dataset, context, identity_mode) if required else None
    if evidence is not None:
        evidence.validate_categories(required)
    revision = _revision(dataset) if evidence is not None else None
    with _population_session(dataset, identity_mode) as (connection, prop):
        before = _read_population(connection, dataset, prop, previous.start, previous.end, identity_mode)
        after = _read_population(connection, dataset, prop, current.start, current.end, identity_mode)
    categories = evidence.pages(before.members | after.members, required) if evidence is not None else None
    if evidence is not None and _revision(dataset) != revision:
        raise ValueError("Analytical sources changed during classification")
    keys = (
        compiled.select(before, category_members=categories).members
        | compiled.select(after, category_members=categories).members
    )
    before, after = before.restrict(keys), after.restrict(keys)
    paired = before.members & after.members
    old_meta, new_meta = before.metadata(), after.metadata()
    complete = old_meta["visible_coverage_complete"] and new_meta["visible_coverage_complete"]
    eligible = 0
    rows = []
    if complete:
        for key in paired:
            old, new = before._snapshot.rows[key], after._snapshot.rows[key]
            if min(old.impressions, new.impressions) < min_impressions:
                continue
            eligible += 1
            old_ctr = old.clicks / old.impressions
            new_ctr = new.clicks / new.impressions
            change = new_ctr - old_ctr
            pooled = (old.clicks + new.clicks) / (old.impressions + new.impressions)
            variance = pooled * (1 - pooled) * (1 / old.impressions + 1 / new.impressions)
            if variance <= 0:
                continue
            score = change / math.sqrt(variance)
            if abs(change) >= min_abs_change and abs(score) >= z_threshold:
                rows.append({
                    "key": key, "previous_clicks": old.clicks, "previous_impressions": old.impressions,
                    "current_clicks": new.clicks, "current_impressions": new.impressions,
                    "previous_ctr": old_ctr, "current_ctr": new_ctr, "ctr_change": change, "score": score,
                })
    rows.sort(key=lambda row: (-abs(row["score"]), row["key"]))
    result = {
        "plan_version": 1, "operation": "anomaly", "entity": "page", "metric": "ctr",
        "method": "paired-ctr-screen-v1", "dataset_id": dataset.id, "identity_mode": identity_mode,
        "previous": old_meta, "current": new_meta, "population_count": len(keys),
        "paired_count": len(paired), "previous_only_count": len(before.members - after.members),
        "current_only_count": len(after.members - before.members),
        "visible_coverage_complete": complete, "eligible_count": eligible if complete else None,
        "parameters": {"min_impressions": min_impressions, "min_abs_change": min_abs_change,
                       "z_threshold": z_threshold},
        "total_count": len(rows) if complete and eligible else None, "offset": offset,
        "has_next": offset + limit < len(rows), "items": rows[offset:offset + limit],
    }
    if evidence is not None:
        result["classification"] = evidence.metadata(result, required, set())
    return result
