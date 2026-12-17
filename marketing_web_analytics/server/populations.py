"""Bounded, read-only page populations for compositional analytics.

This internal foundation is deliberately independent of the chat planner.
A population contains observed page keys, not a display window or graph nodes.
"""

import sqlite3
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from types import MappingProxyType
from typing import Literal

from ..page_identity import EMPTY_PAGE_IDENTITY
from .data import (
    _analytics_source,
    _checked_coverage,
    _metric,
    _range,
    _read_connection,
    _register_page_identity,
    dataset_page_identity,
)
from .settings import Dataset

IdentityMode = Literal["raw", "logical"]
RankMetric = Literal["clicks", "impressions", "ctr", "position"]
RankOrder = Literal["asc", "desc"]
RANK_EXPRESSIONS: Mapping[RankMetric, str] = MappingProxyType(
    {
        "clicks": "SUM(clicks)",
        "impressions": "SUM(impressions)",
        "ctr": "1.0 * SUM(clicks) / NULLIF(SUM(impressions), 0)",
        "position": "SUM(position * impressions) / NULLIF(SUM(impressions), 0)",
    }
)
CohortGroup = Literal["query", "day", "total"]
MAX_POPULATION_PAGES = 100_000
MAX_POPULATION_URL_BYTES = 32 * 1024**2
MAX_WINDOW = 500


def rank_order(metric: RankMetric, order: RankOrder | None) -> RankOrder:
    if order is not None and order not in ("asc", "desc"):
        raise ValueError("Invalid rank direction")
    return order or ("asc" if metric == "position" else "desc")


@dataclass(frozen=True)
class _PageMetric:
    clicks: int
    impressions: int
    weighted_position: float


@dataclass(frozen=True, eq=False)
class _PageSnapshot:
    dataset_id: str
    property: str
    start: date
    end: date
    identity_mode: IdentityMode
    coverage: tuple[tuple[str, str, int], ...]
    rows: Mapping[str, _PageMetric]


@dataclass(frozen=True)
class PagePopulation:
    """Immutable selection over one materialized analytical snapshot.

    Keys are exact observed URLs in raw mode and representatives in logical
    mode. Set operations require the very same snapshot, not merely dates
    that look equal. This object is not a client-supplied state token.
    """

    _snapshot: _PageSnapshot
    members: frozenset[str]

    def __post_init__(self) -> None:
        if (
            not isinstance(self.members, frozenset)
            or not self.members <= self._snapshot.rows.keys()
        ):
            raise ValueError("Invalid population membership")

    @property
    def count(self) -> int:
        return len(self.members)

    def metadata(self) -> dict:
        snapshot = self._snapshot
        days = _range(snapshot.start, snapshot.end)
        return {
            "dataset_id": snapshot.dataset_id,
            "property": snapshot.property,
            "start": snapshot.start.isoformat(),
            "end": snapshot.end.isoformat(),
            "identity_mode": snapshot.identity_mode,
            "requested_days": days,
            "coverage": [
                {"day": day, "status": status, "row_count": count}
                for day, status, count in snapshot.coverage
            ],
            "visible_coverage_complete": (
                len(snapshot.coverage) == days
                and all(
                    status == "visible_exhausted" for _, status, _ in snapshot.coverage
                )
            ),
            "total_count": self.count,
        }

    def restrict(self, keys: frozenset[str]) -> "PagePopulation":
        """Select exact keys from this population; never invent observations."""
        if not isinstance(keys, frozenset):
            raise ValueError("Expected an immutable set of page keys")
        return PagePopulation(self._snapshot, self.members & keys)

    def select(
        self,
        *,
        url_contains: str | None = None,
        exclude_keys: frozenset[str] = frozenset(),
        min_clicks: int | None = None,
        max_clicks: int | None = None,
        min_impressions: int | None = None,
        max_impressions: int | None = None,
    ) -> "PagePopulation":
        """Filter whole-page aggregates, before ranking or display.

        URL matching is literal and case-insensitive on the selected key.
        It is not topic classification, title search, or an alias search.
        """
        for value in (min_clicks, max_clicks, min_impressions, max_impressions):
            if value is not None and (
                type(value) is not int or not 0 <= value <= 2**53 - 1
            ):
                raise ValueError("Invalid aggregate threshold")
        if (
            min_clicks is not None
            and max_clicks is not None
            and min_clicks > max_clicks
        ):
            raise ValueError("Inconsistent click thresholds")
        if (
            min_impressions is not None
            and max_impressions is not None
            and min_impressions > max_impressions
        ):
            raise ValueError("Inconsistent impression thresholds")
        if not isinstance(exclude_keys, frozenset):
            raise ValueError("Expected immutable excluded keys")
        if url_contains is not None and (
            not isinstance(url_contains, str)
            or not 1 <= len(url_contains) <= 200
            or not url_contains.strip()
            or any(ord(char) < 32 for char in url_contains)
        ):
            raise ValueError("Invalid literal URL filter")
        term = url_contains.casefold() if url_contains is not None else None
        rows = self._snapshot.rows
        return PagePopulation(
            self._snapshot,
            frozenset(
                key
                for key in self.members - exclude_keys
                if (term is None or term in key.casefold())
                and (min_clicks is None or rows[key].clicks >= min_clicks)
                and (max_clicks is None or rows[key].clicks <= max_clicks)
                and (
                    min_impressions is None or rows[key].impressions >= min_impressions
                )
                and (
                    max_impressions is None or rows[key].impressions <= max_impressions
                )
            ),
        )

    def _require_same_snapshot(self, other: "PagePopulation") -> None:
        if self._snapshot is not other._snapshot:
            raise ValueError("Populations must share the same analytical snapshot")

    def union(self, other: "PagePopulation") -> "PagePopulation":
        self._require_same_snapshot(other)
        return PagePopulation(self._snapshot, self.members | other.members)

    def intersection(self, other: "PagePopulation") -> "PagePopulation":
        self._require_same_snapshot(other)
        return PagePopulation(self._snapshot, self.members & other.members)

    def difference(self, other: "PagePopulation") -> "PagePopulation":
        self._require_same_snapshot(other)
        return PagePopulation(self._snapshot, self.members - other.members)

    def totals(self) -> dict | None:
        """Return visible additive metrics; no fabricated zero for empty sets."""
        if not self.members:
            return None
        # Stable accumulation order also makes the weighted mean reproducible.
        rows = [self._snapshot.rows[key] for key in sorted(self.members)]
        return _metric(
            "total",
            sum(row.clicks for row in rows),
            sum(row.impressions for row in rows),
            sum(row.weighted_position for row in rows),
        )

    def window(
        self,
        *,
        sort: RankMetric = "impressions",
        order: RankOrder | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Rank the full population and only then return a bounded window."""
        if (
            sort not in RANK_EXPRESSIONS
            or type(limit) is not int
            or not 1 <= limit <= MAX_WINDOW
            or type(offset) is not int
            or not 0 <= offset <= MAX_POPULATION_PAGES
        ):
            raise ValueError("Invalid population window")
        rows = self._snapshot.rows
        direction = rank_order(sort, order)
        items = [
            _metric(
                key,
                rows[key].clicks,
                rows[key].impressions,
                rows[key].weighted_position,
            )
            for key in self.members
        ]

        def ranking(row: dict) -> tuple[bool, int | float, str]:
            value = row[sort]
            return (
                value is None,
                (value or 0) * (-1 if direction == "desc" else 1),
                row["key"],
            )

        items.sort(key=ranking)
        return {
            **self.metadata(),
            "sort": sort,
            "sort_order": direction,
            "offset": offset,
            "has_next": offset + limit < self.count,
            "items": items[offset : offset + limit],
        }


@contextmanager
def _population_session(
    dataset: Dataset, identity_mode: IdentityMode
) -> Iterator[tuple[sqlite3.Connection, str]]:
    """One read transaction and one identity policy for analytical intervals."""
    if identity_mode not in ("raw", "logical"):
        raise ValueError("Invalid page identity mode")
    uri, prop = _analytics_source(dataset)
    identity = (
        dataset_page_identity(dataset)
        if identity_mode == "logical"
        else EMPTY_PAGE_IDENTITY
    )
    with _read_connection(uri, deadline_seconds=60) as connection:
        _register_page_identity(connection, identity)
        connection.execute("BEGIN")
        yield connection, prop


def _read_population(
    connection: sqlite3.Connection,
    dataset: Dataset,
    prop: str,
    start: date,
    end: date,
    identity_mode: IdentityMode,
) -> PagePopulation:
    _range(start, end)
    column = "logical_page(page)" if identity_mode == "logical" else "page"
    args = [prop, start.isoformat(), end.isoformat()]
    rows: dict[str, _PageMetric] = {}
    url_bytes = 0
    coverage = _checked_coverage(connection, args)
    for key, clicks, impressions, weighted in connection.execute(
        f"SELECT {column}, SUM(clicks), SUM(impressions), SUM(position*impressions) "
        "FROM observation WHERE property=? AND day BETWEEN ? AND ? "
        "GROUP BY 1 LIMIT ?",
        (*args, MAX_POPULATION_PAGES + 1),
    ):
        if not isinstance(key, str) or not 1 <= len(key) <= 8192:
            raise ValueError("Invalid stored page key")
        url_bytes += len(key.encode("utf-8"))
        if len(rows) >= MAX_POPULATION_PAGES or url_bytes > MAX_POPULATION_URL_BYTES:
            raise ValueError(
                "Analytical population exceeds bounds; narrow the interval"
            )
        _metric(key, clicks, impressions, weighted)
        rows[key] = _PageMetric(clicks, impressions, weighted)
    snapshot = _PageSnapshot(
        dataset.id,
        prop,
        start,
        end,
        identity_mode,
        tuple(coverage),
        MappingProxyType(rows),
    )
    return PagePopulation(snapshot, frozenset(rows))


@contextmanager
def _population_read(
    dataset: Dataset, start: date, end: date, identity_mode: IdentityMode
) -> Iterator[tuple[sqlite3.Connection, PagePopulation]]:
    """Keep cohort selection and subsequent aggregation in one read snapshot."""
    _range(start, end)
    with _population_session(dataset, identity_mode) as (connection, prop):
        yield (
            connection,
            _read_population(connection, dataset, prop, start, end, identity_mode),
        )


def load_page_population(
    dataset: Dataset, start: date, end: date, *, identity_mode: IdentityMode = "logical"
) -> PagePopulation:
    """Load complete observed-page aggregates in one checked read transaction.

    The query is fixed application SQL. It never uses the model SQL sandbox,
    and never reads other properties or periods. Exceeding population bounds
    raises rather than silently returning a truncated analytical population.
    """
    with _population_read(dataset, start, end, identity_mode) as (_, population):
        return population


def aggregate_cohort(
    dataset: Dataset,
    start: date,
    end: date,
    selector: Callable[[PagePopulation], PagePopulation],
    *,
    group: CohortGroup,
    identity_mode: IdentityMode = "logical",
    sort: RankMetric = "impressions",
    order: RankOrder | None = None,
    limit: int = 50,
    offset: int = 0,
    query_selector: Callable[[frozenset[str]], frozenset[str]] | None = None,
    query_min_clicks: int | None = None,
    query_max_clicks: int | None = None,
    query_min_impressions: int | None = None,
    query_max_impressions: int | None = None,
) -> dict:
    """Aggregate all observations in a server-selected page cohort.

    The selector is trusted internal code, never a callable supplied by a
    client or language model. It must return a subset of the current
    snapshot. All observations, including alias contributions in logical
    mode, are selected before grouping. Counts are independent of pagination.
    Days with no matching observations are absent, not synthesized as zero.
    """
    if (
        group not in ("query", "day", "total")
        or (query_selector is not None and group != "query")
        or sort not in RANK_EXPRESSIONS
        or (group != "query" and (order is not None or sort in ("ctr", "position")))
        or type(limit) is not int
        or not 1 <= limit <= MAX_WINDOW
        or type(offset) is not int
        or not 0 <= offset <= MAX_POPULATION_PAGES
        or any(
            value is not None
            and (type(value) is not int or not 0 <= value <= 2**53 - 1)
            for value in (
                query_min_clicks,
                query_max_clicks,
                query_min_impressions,
                query_max_impressions,
            )
        )
        or any(
            value is not None
            for value in (
                query_min_clicks,
                query_max_clicks,
                query_min_impressions,
                query_max_impressions,
            )
        )
        and group != "query"
        or query_min_clicks is not None
        and query_max_clicks is not None
        and query_min_clicks > query_max_clicks
        or query_min_impressions is not None
        and query_max_impressions is not None
        and query_min_impressions > query_max_impressions
    ):
        raise ValueError("Invalid cohort aggregation")
    with _population_read(dataset, start, end, identity_mode) as (connection, universe):
        population = selector(universe)
        if not isinstance(population, PagePopulation):
            raise ValueError("Invalid selected population")
        universe._require_same_snapshot(population)
        args = (
            population._snapshot.property,
            start.isoformat(),
            end.isoformat(),
        )
        page_key = "logical_page(page)" if identity_mode == "logical" else "page"
        group_key = {"query": "query", "day": "day", "total": "'total'"}[group]
        direction = rank_order(sort, order)
        expression = RANK_EXPRESSIONS[sort]
        ordering = (
            f"({expression}) IS NULL, ({expression}) {direction.upper()}, query"
            if group == "query"
            else group_key
        )
        # Only application-owned expressions are interpolated. The model
        # cannot provide SQL, a property override or a list of SQL fragments.
        members = population.members
        connection.create_function(
            "cohort_member", 1, lambda key: int(key in members), deterministic=True
        )
        where = f"property=? AND day BETWEEN ? AND ? AND cohort_member({page_key})=1"
        if query_selector is not None:
            terms = set()
            term_bytes = 0
            for (term,) in connection.execute(
                f"SELECT DISTINCT query FROM observation WHERE {where} LIMIT 100001",
                args,
            ):
                if type(term) is not str or len(term) > 8192:
                    raise ValueError("Invalid stored query key")
                term_bytes += len(term.encode("utf-8"))
                if len(terms) >= 100_000 or term_bytes > 32 * 1024**2:
                    raise ValueError("Query classification population exceeds bounds")
                terms.add(term)
            candidates = frozenset(terms)
            selected_terms = query_selector(candidates)
            if (
                type(selected_terms) is not frozenset
                or not selected_terms <= candidates
            ):
                raise ValueError("Invalid query selection")
            connection.create_function(
                "query_member",
                1,
                lambda key: int(key in selected_terms),
                deterministic=True,
            )
            where += " AND query_member(query)=1"
        having_parts = []
        having_values = []
        for value, expression in (
            (query_min_clicks, "SUM(clicks) >= ?"),
            (query_max_clicks, "SUM(clicks) <= ?"),
            (query_min_impressions, "SUM(impressions) >= ?"),
            (query_max_impressions, "SUM(impressions) <= ?"),
        ):
            if value is not None:
                having_parts.append(expression)
                having_values.append(value)
        having = " HAVING " + " AND ".join(having_parts) if having_parts else ""
        grouped = (
            f"SELECT {group_key} FROM observation WHERE {where} GROUP BY 1{having}"
        )
        count = connection.execute(
            f"SELECT COUNT(*) FROM ({grouped})", (*args, *having_values)
        ).fetchone()[0]
        rows = connection.execute(
            f"SELECT {group_key}, SUM(clicks), SUM(impressions), SUM(position*impressions) "
            f"FROM observation WHERE {where} GROUP BY 1{having} "
            f"ORDER BY {ordering} LIMIT ? OFFSET ?",
            (*args, *having_values, limit, offset),
        ).fetchall()
        items = []
        for key, clicks, impressions, weighted in rows:
            if not isinstance(key, str) or len(key) > 8192:
                raise ValueError("Invalid stored group key")
            items.append(_metric(key, clicks, impressions, weighted))
        metadata = population.metadata()
        metadata["population_count"] = metadata.pop("total_count")
        return {
            **metadata,
            "group": group,
            "sort": sort if group == "query" else None,
            **({"sort_order": direction} if group == "query" else {}),
            "total_count": count,
            "offset": offset,
            "has_next": offset + limit < count,
            "items": items,
        }
