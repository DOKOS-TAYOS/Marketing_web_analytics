"""Validated, provider-neutral analytical intent and deterministic execution.

No model calls, generated SQL, external URLs fetched, or client-owned scope.
The JSON-compatible input is data only; the compiler owns the operations.
"""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Literal
from urllib.parse import urlsplit

from .graph_analytics import (
    GRAPH_ENTITIES,
    CompiledGraphPlan,
    GraphPlan,
    parse_graph_plan,
)
from .populations import (
    MAX_POPULATION_PAGES,
    MAX_WINDOW,
    RANK_EXPRESSIONS,
    IdentityMode,
    PagePopulation,
    RankMetric,
    RankOrder,
    aggregate_cohort,
    load_page_population,
)
from .settings import Dataset

Operation = Literal["count", "rank", "series", "total"]
Entity = Literal["page", "query", "day"]
MAX_CLAUSES = 8
MAX_TERMS = 8
MAX_KEYS = 64
MAX_KEY_BYTES = 16_384

_SUPPORTED = {
    ("count", "page"),
    ("count", "query"),
    ("rank", "page"),
    ("rank", "query"),
    ("series", "day"),
    ("total", "page"),
}


def _terms(values: tuple[str, ...]) -> None:
    if type(values) is not tuple or len(values) > MAX_TERMS:
        raise ValueError("Invalid literal filters")
    for value in values:
        if (
            type(value) is not str
            or not 1 <= len(value) <= 200
            or not value.strip()
            or any(ord(char) < 32 or ord(char) == 127 for char in value)
        ):
            raise ValueError("Invalid literal filter")


def _keys(values: tuple[str, ...]) -> None:
    if type(values) is not tuple or len(values) > MAX_KEYS:
        raise ValueError("Invalid exact page keys")
    size = 0
    for value in values:
        if (
            type(value) is not str
            or not 1 <= len(value) <= 8192
            or any(ord(char) <= 32 or ord(char) == 127 for char in value)
        ):
            raise ValueError("Invalid exact page key")
        parts = urlsplit(value)
        if (
            parts.scheme not in ("http", "https")
            or not parts.hostname
            or parts.username is not None
            or parts.password is not None
        ):
            raise ValueError("Invalid exact page key")
        size += len(value.encode("utf-8"))
        if size > MAX_KEY_BYTES:
            raise ValueError("Exact page keys exceed size limit")


def _categories(values: tuple[str, ...]) -> None:
    if (
        type(values) is not tuple
        or len(values) > MAX_TERMS
        or any(
            type(value) is not str
            or re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", value) is None
            for value in values
        )
    ):
        raise ValueError("Invalid category IDs")


@dataclass(frozen=True)
class PopulationClause:
    """Conjunction of literal filters and whole-page metric predicates.

    An absent exact_keys restriction differs from an explicitly empty one.
    URL keys match the chosen raw/logical representation exactly.
    """

    url_all: tuple[str, ...] = ()
    url_none: tuple[str, ...] = ()
    exact_keys: tuple[str, ...] | None = None
    exclude_keys: tuple[str, ...] = ()
    min_clicks: int | None = None
    max_clicks: int | None = None
    min_impressions: int | None = None
    categories_all: tuple[str, ...] = ()
    max_impressions: int | None = None

    def __post_init__(self) -> None:
        _terms(self.url_all)
        _terms(self.url_none)
        _categories(self.categories_all)
        if self.exact_keys is not None:
            _keys(self.exact_keys)
        _keys(self.exclude_keys)
        for value in (
            self.min_clicks,
            self.max_clicks,
            self.min_impressions,
            self.max_impressions,
        ):
            if value is not None and (
                type(value) is not int or not 0 <= value <= 2**53 - 1
            ):
                raise ValueError("Invalid aggregate threshold")
        if (
            self.min_clicks is not None
            and self.max_clicks is not None
            and self.min_clicks > self.max_clicks
        ):
            raise ValueError("Inconsistent click thresholds")
        if (
            self.min_impressions is not None
            and self.max_impressions is not None
            and self.min_impressions > self.max_impressions
        ):
            raise ValueError("Inconsistent impression thresholds")


@dataclass(frozen=True)
class AnalyticalPlan:
    """Union of bounded conjunctions, followed by one supported operation."""

    operation: Operation
    entity: Entity
    any_of: tuple[PopulationClause, ...]
    metric: RankMetric | None = None
    limit: int | None = None
    offset: int = 0
    query_categories_all: tuple[str, ...] = ()
    rank_order: RankOrder | None = None
    query_min_clicks: int | None = None
    query_max_clicks: int | None = None
    query_min_impressions: int | None = None
    query_max_impressions: int | None = None

    def __post_init__(self) -> None:
        if (
            type(self.operation) is not str
            or type(self.entity) is not str
            or (self.operation, self.entity) not in _SUPPORTED
        ):
            raise ValueError("Unsupported analytical operation or entity")
        if (
            type(self.any_of) is not tuple
            or not 1 <= len(self.any_of) <= MAX_CLAUSES
            or any(type(clause) is not PopulationClause for clause in self.any_of)
        ):
            raise ValueError("Expected bounded population clauses")
        _categories(self.query_categories_all)
        if self.query_categories_all and self.entity != "query":
            raise ValueError("Query categories require query analytics")
        query_bounds = (
            self.query_min_clicks,
            self.query_max_clicks,
            self.query_min_impressions,
            self.query_max_impressions,
        )
        if any(value is not None for value in query_bounds) and (
            self.entity != "query" or self.operation != "rank"
        ):
            raise ValueError("Query aggregate thresholds require query ranking")
        if any(
            value is not None
            and (type(value) is not int or not 0 <= value <= 2**53 - 1)
            for value in query_bounds
        ):
            raise ValueError("Invalid query aggregate threshold")
        if (
            self.query_min_clicks is not None
            and self.query_max_clicks is not None
            and self.query_min_clicks > self.query_max_clicks
        ) or (
            self.query_min_impressions is not None
            and self.query_max_impressions is not None
            and self.query_min_impressions > self.query_max_impressions
        ):
            raise ValueError("Inconsistent query aggregate thresholds")
        if self.operation == "count":
            if self.metric is not None:
                raise ValueError("A cardinality has no traffic metric")
        elif type(self.metric) is not str or self.metric not in (
            RANK_EXPRESSIONS if self.operation == "rank" else ("clicks", "impressions")
        ):
            raise ValueError("Unsupported analytical metric")
        if self.rank_order is not None and (
            self.operation != "rank" or self.rank_order not in ("asc", "desc")
        ):
            raise ValueError("Invalid rank direction")
        if type(self.offset) is not int or not 0 <= self.offset <= MAX_POPULATION_PAGES:
            raise ValueError("Invalid analytical offset")
        if self.operation in ("rank", "series"):
            if type(self.limit) is not int or not 1 <= self.limit <= MAX_WINDOW:
                raise ValueError("A ranked or daily window requires a bounded limit")
        elif self.limit is not None or self.offset:
            raise ValueError("Scalar operations do not accept pagination")


def _object(value: object, allowed: set[str], required: set[str]) -> dict:
    if type(value) is not dict or not required <= value.keys() <= allowed:
        raise ValueError("Unexpected or missing analytical fields")
    return value


def _parse_clause(value: object) -> PopulationClause:
    fields = {
        "url_all",
        "url_none",
        "exact_keys",
        "exclude_keys",
        "min_clicks",
        "max_clicks",
        "min_impressions",
        "max_impressions",
        "categories_all",
    }
    data = _object(value, fields, set()).copy()
    for key in ("url_all", "url_none", "exact_keys", "exclude_keys", "categories_all"):
        if key not in data:
            continue
        if key == "exact_keys" and data[key] is None:
            continue
        if type(data[key]) is not list:
            raise ValueError("Expected a JSON array")
        if len(data[key]) > (MAX_KEYS if key.endswith("keys") else MAX_TERMS):
            raise ValueError("Analytical array exceeds limit")
        data[key] = tuple(data[key])
    return PopulationClause(**data)


def parse_plan(value: object) -> AnalyticalPlan | GraphPlan:
    """Parse strict JSON-compatible data, without reading any dataset."""
    if (
        type(value) is dict
        and type(value.get("entity")) is str
        and value["entity"] in GRAPH_ENTITIES
    ):
        return parse_graph_plan(value)
    data = _object(
        value,
        {
            "operation",
            "entity",
            "any_of",
            "metric",
            "limit",
            "offset",
            "query_categories_all",
            "rank_order",
            "query_min_clicks",
            "query_max_clicks",
            "query_min_impressions",
            "query_max_impressions",
        },
        {"operation", "entity", "any_of"},
    ).copy()
    clauses = data["any_of"]
    if type(clauses) is not list or not 1 <= len(clauses) <= MAX_CLAUSES:
        raise ValueError("Expected one to eight population clauses")
    data["any_of"] = tuple(_parse_clause(clause) for clause in clauses)
    if "query_categories_all" in data:
        values = data["query_categories_all"]
        if type(values) is not list or len(values) > MAX_TERMS:
            raise ValueError("Expected bounded query category array")
        data["query_categories_all"] = tuple(values)
    return AnalyticalPlan(**data)


@dataclass(frozen=True)
class CompiledPlan:
    """Only validated intent; trusted server scope is supplied at execution."""

    plan: AnalyticalPlan

    def __post_init__(self) -> None:
        if type(self.plan) is not AnalyticalPlan:
            raise ValueError("Expected a validated analytical plan")

    def select(
        self,
        universe: PagePopulation,
        *,
        category_members: Mapping[str, frozenset[str]] | None = None,
    ) -> PagePopulation:
        required = {
            category
            for clause in self.plan.any_of
            for category in clause.categories_all
        }
        if required and (
            category_members is None or not required <= category_members.keys()
        ):
            raise ValueError("Page classification evidence required")
        selected = universe.restrict(frozenset())
        for clause in self.plan.any_of:
            subset = universe
            if clause.exact_keys is not None:
                subset = subset.restrict(frozenset(clause.exact_keys))
            subset = subset.select(
                exclude_keys=frozenset(clause.exclude_keys),
                min_clicks=clause.min_clicks,
                max_clicks=clause.max_clicks,
                min_impressions=clause.min_impressions,
                max_impressions=clause.max_impressions,
            )
            for term in clause.url_all:
                subset = subset.select(url_contains=term)
            for term in clause.url_none:
                subset = subset.difference(subset.select(url_contains=term))
            for category in clause.categories_all:
                assert category_members is not None
                subset = subset.restrict(category_members[category])
            selected = selected.union(subset)
        return selected

    def execute(
        self,
        dataset: Dataset,
        start: date,
        end: date,
        *,
        identity_mode: IdentityMode = "logical",
    ) -> dict:
        """Run only the operation represented by the plan, never a fallback."""
        if self.plan.query_categories_all or any(
            clause.categories_all for clause in self.plan.any_of
        ):
            raise ValueError("Classification context required; use execute_classified")
        return self._execute_selected(dataset, start, end, identity_mode, self.select)

    def _execute_selected(
        self,
        dataset: Dataset,
        start: date,
        end: date,
        identity_mode: IdentityMode,
        selector: Callable[[PagePopulation], PagePopulation],
        *,
        query_selector: Callable[[frozenset[str]], frozenset[str]] | None = None,
    ) -> dict:
        """Internal trusted selector hook for scoped conversational state."""
        plan = self.plan
        if plan.query_categories_all and query_selector is None:
            raise ValueError("Query classification context required")
        if plan.entity == "page":
            universe = load_page_population(
                dataset, start, end, identity_mode=identity_mode
            )
            population = selector(universe)
            universe._require_same_snapshot(population)
            result = population.metadata()
            result["population_count"] = population.count
            if plan.operation == "count":
                result["value"] = population.count
            elif plan.operation == "total":
                metrics = population.totals()
                result["metrics"] = metrics
                result["value"] = None if metrics is None else metrics[plan.metric]
            else:
                assert (
                    plan.operation == "rank"
                    and plan.metric is not None
                    and plan.limit is not None
                )
                result = population.window(
                    sort=plan.metric,
                    order=plan.rank_order,
                    limit=plan.limit,
                    offset=plan.offset,
                )
                result["population_count"] = population.count
        else:
            assert plan.entity in ("query", "day")
            result = aggregate_cohort(
                dataset,
                start,
                end,
                selector,
                group=plan.entity,
                identity_mode=identity_mode,
                sort=plan.metric or "impressions",
                order=plan.rank_order,
                limit=plan.limit if plan.limit is not None else 1,
                offset=plan.offset,
                query_selector=query_selector,
                query_min_clicks=plan.query_min_clicks,
                query_max_clicks=plan.query_max_clicks,
                query_min_impressions=plan.query_min_impressions,
                query_max_impressions=plan.query_max_impressions,
            )
            if plan.operation == "count":
                # A scalar count is independent of the internal one-row window.
                for field in ("items", "sort", "sort_order", "offset", "has_next"):
                    result.pop(field)
                result["value"] = result["total_count"]
        return {
            **result,
            "plan_version": 1,
            "operation": plan.operation,
            "entity": plan.entity,
            "metric": plan.metric,
        }


def compile_plan(plan: AnalyticalPlan | GraphPlan) -> CompiledPlan | CompiledGraphPlan:
    """Compile the closed operation vocabulary; no data access or inference."""
    if type(plan) is GraphPlan:
        return CompiledGraphPlan(plan)
    return CompiledPlan(plan)
