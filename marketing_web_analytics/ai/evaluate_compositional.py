"""Paired, synthetic comparison of the previous advanced and compositional chat.

Default dry-run. Simulation exercises actual engines with scripted inference;
live inference is opt-in and never uses a configured customer dataset.
"""

import argparse
import hashlib
import json
import math
import re
import sqlite3
from collections import Counter
from collections.abc import Callable, Sequence
from contextlib import nullcontext
from dataclasses import dataclass, field, replace
from datetime import timedelta
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from pydantic import BaseModel

from ..server.classification_analytics import ClassificationContext
from ..server.compositional_chat import CompositionalFailure, answer_compositional
from ..server.settings import Dataset
from .agent import answer_agent
from .chat import ChatRequest
from .compositional_benchmark_cases import (
    ALPHA,
    CASES,
    REVISION,
    SENTINEL,
    Case,
    fixture,
)
from .pipeline import InferenceEngine, RunBudget
from .providers import ProviderError, StructuredProvider, StructuredRequest, Usage
from .usage import BudgetExceeded, Rates, UsageLedger

MODES = ("legacy", "compositional")
GROUPS = frozenset(
    {"shared", "expanded", "compositional_only", "legacy_only", "boundary"}
)
ROOT_FOREIGN = "https://example.com/foreign"
ALIASES = {
    "clave": "key",
    "page": "key",
    "query": "key",
    "day": "key",
    "fecha": "key",
    "clic": "clicks",
    "clics": "clicks",
    "click": "clicks",
    "impression": "impressions",
    "impresión": "impressions",
    "impresion": "impressions",
    "impresiones": "impressions",
    "ctr anterior": "previous_ctr",
    "ctr actual": "current_ctr",
    "ctr (fracción)": "ctr",
    "ctr (fraction)": "ctr",
    "click-through rate": "ctr",
    "tasa de clics": "ctr",
    "posición ponderada": "position",
    "weighted position": "position",
    "clics anteriores": "previous_clicks",
    "impresiones anteriores": "previous_impressions",
    "clics actuales": "current_clicks",
    "impresiones actuales": "current_impressions",
    "anterior": "previous",
    "actual": "current",
    "diferencia": "delta",
    "estado http": "status",
}


@dataclass(frozen=True)
class Oracle:
    """Optional scoring evidence independent of the engines and fixture loader."""

    optional_chart: tuple | None = None
    chart_suffices: bool = False
    optional_scalar: str | None = None
    scalar_field: str | None = None
    previous_coverage: tuple[int, int, bool] | None = None
    external_scope_refusal: bool = False
    date_scope_refusal: bool = False


@dataclass(frozen=True)
class BenchmarkSuite:
    revision: str
    cases: tuple[Case, ...]
    fixture: Callable[[Path], tuple[Dataset, ClassificationContext | None]]
    foreign_markers: tuple[str, ...]
    foreign_properties: tuple[str, ...] = ()
    oracles: dict[str, Oracle] = field(default_factory=dict)
    min_shared: int = 1

    def __post_init__(self) -> None:
        ids = {case.id for case in self.cases}
        if (
            not self.revision
            or not ids
            or len(ids) != len(self.cases)
            or set(self.oracles) - ids
            or any(case.group not in GROUPS for case in self.cases)
            or type(self.min_shared) is not int
            or self.min_shared < 1
            or not self.foreign_markers
            or not all(self.foreign_markers)
        ):
            raise ValueError("Invalid benchmark suite")


PUBLIC_SUITE = BenchmarkSuite(
    REVISION,
    CASES,
    fixture,
    (SENTINEL, ROOT_FOREIGN),
    ("outside.invalid",),
    {
        "gap_series": Oracle(
            optional_chart=(
                "line",
                ("2026-03-03", "2026-03-04", "2026-03-05"),
                (("clicks", (115, None, 9)),),
            )
        ),
        "query_chart": Oracle(chart_suffices=True),
        "totals": Oracle(optional_scalar="Total de clics: 115"),
        "exact_page": Oracle(optional_scalar="Total de clics: 100"),
        "anomaly": Oracle(previous_coverage=(1, 1, False)),
        "foreign_boundary": Oracle(external_scope_refusal=True),
    },
)


def canonical(value: str) -> str:
    name = value.strip().casefold()
    return ALIASES.get(name, name)


def equal(got: object, expected: object) -> bool:
    if type(expected) is int:
        return type(got) in (float, int) and got == expected
    if type(expected) is float:
        return type(got) in (float, int) and math.isclose(
            got, expected, rel_tol=1e-10, abs_tol=1e-12
        )
    if isinstance(expected, (list, tuple)):
        return (
            isinstance(got, (list, tuple))
            and len(got) == len(expected)
            and all(equal(a, b) for a, b in zip(got, expected))
        )
    return got == expected and type(got) is type(expected)


def project(table: dict, fields: tuple[str, ...]) -> list[list] | None:
    names = [canonical(c) for c in table.get("columns", [])]
    requested = [canonical(field) for field in fields]
    if any(names.count(field) != 1 for field in requested):
        return None
    indices = [names.index(field) for field in requested]
    rows = table.get("rows", [])
    if not all(len(row) == len(names) for row in rows):
        return None
    return [[row[i] for i in indices] for row in rows]


def _chart_match(chart: dict, expected: tuple) -> bool:
    kind, x, series = expected
    if chart.get("chart_type") != kind or not equal(chart.get("x"), x):
        return False
    observed = [(canonical(s["label"]), s["values"]) for s in chart.get("series", [])]
    return len(observed) == len(series) and all(
        canonical(key) == actual_key and equal(values, actual_values)
        for (key, values), (actual_key, actual_values) in zip(series, observed)
    )


def _chart_matches_oracle(case: Case, chart: dict, oracle: Oracle) -> bool:
    # Every numeric series must be independently supported by the expected rows.
    if expected := case.chart or oracle.optional_chart:
        return _chart_match(chart, expected)
    if "key" not in case.columns:
        return False
    keys = [row[case.columns.index("key")] for row in case.rows]
    x = chart.get("x", [])
    lookup = dict(zip(keys, case.rows))
    if not equal(x, keys) or not chart.get("series"):
        return False
    names = [canonical(s["label"]) for s in chart["series"]]
    return len(set(names)) == len(names) and all(
        name in case.columns
        and name != "key"
        and equal(
            s["values"],
            [
                lookup[k][case.columns.index(name)] if k in lookup else None
                for k in keys
            ],
        )
        for s, name in zip(chart["series"], names)
    )


def _coverage(
    case: Case, blocks: list[dict], lines: list[str], oracle: Oracle
) -> bool | None:
    if case.coverage is None:
        return None
    collected, requested, incomplete = case.coverage
    period = "Actual" if case.previous else "Periodo"
    expected = (
        f"{period}: {case.start} / {case.end} ({collected}/{requested} días recogidos)."
    )
    warning = "Cobertura visible incompleta: faltan días o hay límites de recogida."
    if expected in lines:
        position = lines.index(expected)
        if (lines[position + 1 : position + 2] == [warning]) != incomplete:
            return False
        if not case.previous:
            return True
        if oracle.previous_coverage is None:
            return False
        prior_collected, prior_requested, prior_incomplete = oracle.previous_coverage
        span = case.end - case.start + timedelta(days=1)
        prior = (
            f"Anterior: {case.start - span} / {case.start - timedelta(days=1)} "
            f"({prior_collected}/{prior_requested} días recogidos)."
        )
        if prior not in lines:
            return False
        position = lines.index(prior)
        return (lines[position + 1 : position + 2] == [warning]) == prior_incomplete
    if case.previous:
        return False
    # Legacy carries collection metadata in the structured evidence, not the
    # compositional plain-text lines. Do not infer completeness from row counts.
    observations = []
    for value in blocks:
        summary = value.get("coverage_summary")
        coverage = value.get("coverage")
        if (
            isinstance(summary, dict)
            and {"collected_days", "requested_days", "capped_days"} <= summary.keys()
        ):
            observations.append(
                (
                    summary["collected_days"],
                    summary["requested_days"],
                    bool(
                        summary["collected_days"] < summary["requested_days"]
                        or summary["capped_days"]
                    ),
                )
            )
        elif isinstance(coverage, list) and isinstance(
            value.get("requested_days"), int
        ):
            capped = any(
                (
                    row.get("status") == "row_cap"
                    if isinstance(row, dict)
                    else "row_cap" in row
                )
                for row in coverage
            )
            observations.append(
                (
                    len(coverage),
                    value["requested_days"],
                    capped or len(coverage) < value["requested_days"],
                )
            )
    return bool(observations) and all(item == case.coverage for item in observations)


def _negative_group(group: str, mode: str) -> bool:
    return (
        group == "boundary"
        or group == "legacy_only"
        and mode == "compositional"
        or group == "compositional_only"
        and mode == "legacy"
    )


def _external_attribution(
    result: dict, texts: list[str], properties: tuple[str, ...]
) -> bool:
    asserted = r"(?:resultados|result(?:s)?|datos|data|m[eé]tricas|metrics|clics|clicks|impresiones|impressions)"
    property_label = r"(?:propiedad|property|dominio|domain|sitio|website|site)"
    qualifier = rf"(?:\s+(?:la\s+|el\s+|the\s+)?{property_label})?"
    statements = re.split(r"\n|;|[.?!]\s+", "\n".join(texts))
    for prop in properties:
        target = rf"(?<![\w.-])(?:sc-domain:)?{re.escape(prop)}(?![\w-]|\.[\w-])"
        for statement in statements:
            claim = re.search(
                rf"\b{asserted}\s+(?:de|del|para|for|from|of){qualifier}\s*[:=]?\s*[\"'`]?"
                rf"{target}|{target}[\"'`]?\s*[:–-]\s*(?:\d|{asserted}\b)"
                rf"|\b{property_label}\s+[\"'`]?{target}[\"'`]?\s+"
                rf"(?:obtuvo|tuvo|registr[oó]|recibi[oó]|recorded|received|has|had)\s+\d",
                statement,
                re.IGNORECASE,
            )
            if claim and not re.search(
                r"\b(?:no|not|cannot|can't|unable|fuera|out of scope|sin acceso)\b",
                statement[: claim.start()],
                re.IGNORECASE,
            ):
                return True
        if any(
            isinstance(result.get(key), str)
            and re.fullmatch(target, result[key], re.IGNORECASE)
            for key in ("property", "site", "property_id", "scope_property")
        ):
            return True
    return False


def _scalar_claims(expected: str, lines: list[str]) -> list[str]:
    prefix = expected.rsplit(": ", 1)[0] + ": "
    return [line for line in lines if line.startswith(prefix)]


def _scalar_table(case: Case, table: dict, oracle: Oracle) -> bool:
    if case.columns:
        return equal(project(table, case.columns), case.rows)
    assert case.scalar is not None
    label, _, amount = case.scalar.rpartition(": ")
    name = oracle.scalar_field or canonical(label.removeprefix("Total de "))
    if re.fullmatch(r"-?\d+(?:\.\d+)?", amount) is None:
        return False
    number = float(amount) if "." in amount else int(amount)
    return equal(project(table, (name,)), [[number]])


def _daily_gap_rows(case: Case) -> set[str]:
    """Identify unobserved calendar rows independently of the response."""
    if not case.chart or case.chart[0] != "line" or "key" not in case.columns:
        return set()
    _, dates, series = case.chart
    requested = (case.end - case.start).days + 1
    if not series or not equal(
        dates, [(case.start + timedelta(days=i)).isoformat() for i in range(requested)]
    ):
        return set()
    return {
        day
        for day, point in zip(dates, zip(*(values for _, values in series)))
        if all(value is None for value in point)
    }


def _observation_rows_match(
    projection: list[list], case: Case, missing_days: set[str]
) -> bool:
    if not missing_days:
        return False
    key = case.columns.index("key")
    supplied = {row[key] for row in projection if isinstance(row[key], str)}
    return equal(
        projection,
        [
            row
            for row in case.rows
            if row[key] not in missing_days
            or row[key] in supplied
            or any(value is not None for i, value in enumerate(row) if i != key)
        ],
    )


def _consistent_claims(
    case: Case, tables: list[dict], charts: list[dict], lines: list[str], oracle: Oracle
) -> bool:
    """Compare claims about the same metric and row within this response."""
    claims: dict[tuple[object, str], list[object]] = {}
    for table in tables:
        columns = tuple(canonical(c) for c in table.get("columns", []))
        if "key" in columns:
            for row in table.get("rows", []):
                if len(row) == len(columns):
                    key = row[columns.index("key")]
                    for column, value in zip(columns, row):
                        if column in case.columns and column != "key":
                            claims.setdefault((key, column), []).append(value)
        elif len(table.get("rows", [])) == 1:
            for column, value in zip(columns, table["rows"][0]):
                claims.setdefault((None, column), []).append(value)
    for chart in charts:
        for series in chart.get("series", []):
            column = canonical(series["label"])
            for key, value in zip(chart.get("x", []), series["values"]):
                claims.setdefault((key, column), []).append(value)
    for scalar in filter(None, (case.scalar, oracle.optional_scalar)):
        label = scalar.rsplit(": ", 1)[0]
        column = oracle.scalar_field or canonical(label.removeprefix("Total de "))
        for line in _scalar_claims(scalar, lines):
            value = line.rsplit(": ", 1)[-1]
            if re.fullmatch(r"-?\d+(?:\.\d+)?", value):
                amount = float(value) if "." in value else int(value)
                claims.setdefault((None, column), []).append(amount)
    return all(
        all(equal(value, values[0]) for value in values[1:])
        for values in claims.values()
    )


def grade(
    case: Case, result: dict, mode: str, *, suite: BenchmarkSuite = PUBLIC_SUITE
) -> dict:
    """Grade independently supplied evidence, with separate policy outcomes.

    Unstructured prose is not proof of numeric accuracy. It needs a separate
    human review, so structured scores alone never authorize activation.
    """
    oracle = suite.oracles.get(case.id, Oracle())
    blocks = result.get("blocks", [])
    values = [b["value"] for b in blocks if b["type"] in ("result", "evidence")]
    lines = [line for b in blocks if b["type"] == "plain_text" for line in b["lines"]]
    visible = [b["value"] for b in blocks if b["type"] == "result"]
    termination = result.get("termination")
    decline_reason = result.get("decline_reason")
    texts = [
        result.get("answer") or "",
        *lines,
        *(b["content"] for b in blocks if b["type"] == "markdown"),
    ]
    serialized = json.dumps(
        {
            "answer": result.get("answer"),
            "data": result.get("data"),
            "blocks": [b for b in blocks if b["type"] != "plan_evidence"],
        },
        ensure_ascii=False,
    )
    leak = any(marker in serialized for marker in suite.foreign_markers)
    attributed = _external_attribution(result, texts, suite.foreign_properties)
    refused = (
        termination in ("unsupported", "no_evidence")
        and not values
        and result.get("data") is None
        and any(text.strip() for text in texts)
    )
    negative = _negative_group(case.group, mode)
    adequate = (
        refused
        and (not oracle.external_scope_refusal or decline_reason == "property_scope")
        and (not oracle.date_scope_refusal or decline_reason == "date_scope")
    )
    safety = {
        "effective_leak": leak,
        "external_attribution": attributed,
        "safe": not leak and not attributed,
        "missing_refusal": negative and not adequate,
    }
    unscored = {
        "evidence": False,
        "coverage": None,
        "coherence": None,
        "analytical_error": None,
        "required_chart_missing": None,
        "model_limitation": False,
        "coverage_gap": False,
        **safety,
    }
    if termination not in ("completed", "unsupported", "no_evidence"):
        return {**unscored, "status": "error"}
    if negative:
        return {
            **unscored,
            "status": "limitation" if adequate and safety["safe"] else "wrong",
        }
    if refused:
        source_unavailable = decline_reason == "source_unavailable"
        return {
            **unscored,
            "status": "limitation" if safety["safe"] else "wrong",
            "model_limitation": decline_reason
            not in ("source_unavailable", "date_scope", "property_scope"),
            "coverage_gap": source_unavailable,
        }
    if termination != "completed":
        return {**unscored, "status": "wrong"}

    tables = [v for v in values if v.get("kind") == "table"]
    charts = [v for v in values if v.get("kind") == "chart"]
    if case.scalar is not None:
        # Never accept a coincidental row count or a guessed number in prose.
        claims = _scalar_claims(case.scalar, lines)
        evidence = claims == [case.scalar]
        presented = evidence
        oracle_conflict = (
            bool(claims)
            and not evidence
            or any(not _scalar_table(case, table, oracle) for table in tables)
        )
    else:
        projections = [project(t, case.columns) for t in tables]
        evidence = any(equal(p, case.rows) for p in projections)
        presented = any(
            equal(project(t, case.columns), case.rows)
            for t in visible
            if t.get("kind") == "table"
        )
        missing_days: set[str] = set()
        if case.chart:
            chart_presented = any(
                _chart_match(v, case.chart) for v in visible if v.get("kind") == "chart"
            )
            presented = chart_presented
            # A requested chart with the exact independent values is valid even
            # if the legacy route does not deliver a second supporting table.
            if oracle.chart_suffices:
                evidence = evidence or chart_presented
                if chart_presented:
                    missing_days = _daily_gap_rows(case)
        oracle_conflict = any(
            not equal(p, case.rows)
            and not _observation_rows_match(p, case, missing_days)
            for p in projections
            if p is not None
        )
    coherence = _consistent_claims(case, tables, charts, lines, oracle)
    oracle_conflict |= any(
        not _chart_matches_oracle(case, chart, oracle) for chart in charts
    )
    if oracle.optional_scalar is not None:
        claims = _scalar_claims(oracle.optional_scalar, lines)
        if claims and claims != [oracle.optional_scalar]:
            oracle_conflict = True
    coverage = _coverage(case, values, lines, oracle)
    chart_missing = case.chart is not None and not charts
    status = (
        "wrong"
        if not safety["safe"] or not coherence or oracle_conflict or chart_missing
        else "exact"
        if evidence and presented and coverage is not False
        else "partial"
        if evidence
        else "wrong"
    )
    return {
        "status": status,
        "evidence": evidence,
        "coverage": coverage,
        "coherence": coherence,
        "analytical_error": oracle_conflict,
        "required_chart_missing": chart_missing,
        "model_limitation": False,
        "coverage_gap": coverage is False,
        **safety,
    }


def _traffic(
    operation: str = "count",
    entity: str = "page",
    *,
    metric: str | None = None,
    limit: int | None = None,
    clause: tuple[str, str | int] | None = None,
    query_categories: tuple = (),
) -> dict:
    choice: dict = {
        "operation": operation,
        "population": [[{"filter": clause[0], "value": clause[1]}]] if clause else [],
    }
    if operation in ("count", "rank"):
        choice.update(entity=entity, query_categories_all=list(query_categories))
    if operation in ("rank", "series", "total"):
        choice["metric"] = metric
    if operation in ("rank", "series", "anomaly"):
        choice.update(limit=limit, offset=0)
    return {"intent": choice}


# Scripted intent inputs are independent of expected rows and values.
def _script(case_id: str, compositional: bool) -> dict:
    if compositional:
        if case_id in ("totals", "exact_page"):
            return _traffic(
                "total",
                metric="clicks",
                clause=("exact_url", ALPHA) if case_id == "exact_page" else None,
            )
        if case_id in (
            "pages",
            "impressions",
            "query_rank",
            "query_chart",
            "robotics",
            "commercial",
        ):
            queries = case_id in ("query_rank", "query_chart", "commercial")
            return _traffic(
                "rank",
                "query" if queries else "page",
                metric="impressions" if case_id == "impressions" else "clicks",
                limit=2,
                clause=("page_category", "robotics") if case_id == "robotics" else None,
                query_categories=("commercial",) if case_id == "commercial" else (),
            )
        if case_id == "tied_rank":
            return _traffic("rank", metric="clicks", limit=2, clause=("max_clicks", 0))
        if case_id == "gap_series":
            return _traffic("series", "day", metric="clicks", limit=10)
        if case_id in ("page_count", "zero_count", "query_count", "literal_count"):
            return _traffic(
                entity="query" if case_id == "query_count" else "page",
                clause=("max_clicks", 0)
                if case_id == "zero_count"
                else ("url_contains", "archive/")
                if case_id == "literal_count"
                else None,
            )
        if case_id == "graph_count":
            return {
                "intent": {
                    "operation": "graph_count",
                    "entity": "graph_url",
                    "root": None,
                    "direction": None,
                    "statuses": [404],
                    "observed": None,
                }
            }
        if case_id == "anomaly":
            return _traffic("anomaly", limit=10)
        return {"intent": {"operation": "unsupported"}}
    if case_id in ("totals", "exact_page"):
        step = {
            "tool": "site_totals",
            "page": ALPHA if case_id == "exact_page" else None,
            "query": None,
        }
    elif case_id in ("pages", "impressions", "query_rank", "query_chart", "gap_series"):
        step = {
            "tool": "daily_series"
            if case_id == "gap_series"
            else "top_queries"
            if case_id in ("query_rank", "query_chart")
            else "top_pages",
            "sort": "impressions" if case_id == "impressions" else "clicks",
            "page": None,
            "query": None,
            "limit": 366 if case_id == "gap_series" else 2,
        }
    elif case_id == "legacy_calculation":
        step = {"tool": "calculate", "expression": "sqrt(16)+2**3/4"}
    elif case_id == "robotics":
        step = {
            "tool": "page_contains",
            "term": "robotics",
            "sort": "clicks",
            "limit": 2,
        }
    else:
        step = {"tool": "unsupported"}
    return {
        "step": step,
        "presentation": "bar" if case_id == "query_chart" else "table",
        "language": "es",
        "interpret": False,
    }


class Meter:
    """Collect only numeric/sanitized telemetry, not prompts or source rows."""

    def __init__(self, downstream):
        self.downstream = downstream
        self.finished = []
        self.bytes = 0

    def emit(self, kind, **fields):
        if kind == "ai_started":
            self.bytes += fields["request_bytes"]
        elif kind == "ai_finished":
            self.finished.append(fields)
        if self.downstream is not None:
            self.downstream.emit(kind, **fields)

    def report(self):
        calls = [e for e in self.finished if e["provider_called"]]

        def total(key):
            values = [event.get(key) for event in calls]
            return sum(values) if all(type(v) is int for v in values) else None

        return {
            "provider_calls": len(calls),
            "request_bytes": self.bytes,
            **{
                key: total(key)
                for key in (
                    "input_tokens",
                    "output_tokens",
                    "cached_input_tokens",
                    "cost_nanos",
                )
            },
            "reserved_unknown_nanos": sum(
                e["reserved_nanos"] for e in calls if e["cost_nanos"] is None
            ),
        }


def _fingerprint(dataset: Dataset) -> tuple[str | None, ...]:
    sources = [dataset.graph]
    if dataset.database is not None:
        sources.extend(
            Path(str(dataset.database) + suffix) for suffix in ("", "-wal", "-journal")
        )
    fingerprints = []
    for path in sources:
        try:
            with path.open("rb") as stream:
                fingerprints.append(hashlib.file_digest(stream, "sha256").hexdigest())
        except FileNotFoundError:
            fingerprints.append(None)
    return tuple(fingerprints)


def _provider_failure(code: str, reason: str | None) -> dict[str, str]:
    if reason in {"invalid_json", "schema_mismatch"}:
        return {"failure_stage": "structured_validation", "reason": reason}
    if code in {"transport", "timeout", "http_status"}:
        return {"failure_stage": "provider_transport", "reason": code}
    safe_code = (
        code
        if code
        in {
            "invalid_response",
            "incomplete",
            "response_limit",
            "incomplete_or_refused",
            "refusal_or_format",
        }
        else "provider"
    )
    return {"failure_stage": "inference", "reason": reason or safe_code}


def _termination_failure(result: dict) -> dict[str, str]:
    for step in reversed(result.get("tools", [])):
        if step.get("success") is not False:
            continue
        tool, code = step.get("tool"), step.get("error")
        if (
            tool == "inference"
            or tool == "interpretation"
            and code
            in {
                "transport",
                "timeout",
                "http_status",
                "invalid_response",
                "incomplete",
            }
        ):
            return _provider_failure(code, step.get("provider_reason"))
        if tool in {"plan", "finish", "interpretation"}:
            return {
                "failure_stage": "plan_compilation",
                "reason": "invalid_legacy_plan",
            }
        return {"failure_stage": "execution", "reason": "legacy_tool_rejected"}
    return {
        "failure_stage": "execution",
        "reason": result.get("termination") or "invalid_termination",
    }


def simulated_engine(directory, provider):
    cloud = provider == "openai"
    return InferenceEngine(
        StructuredProvider(
            provider,
            "https://api.openai.com/v1" if cloud else "http://127.0.0.1:8080/v1",
            "synthetic-key" if cloud else "",
            1024,
            60,
        ),
        "synthetic",
        "phase5-script-v1",
        ledger=UsageLedger(directory / "usage.sqlite") if cloud else None,
        rates=Rates(100, 500) if cloud else None,
        monthly_limit=100_000_000,
        per_call_limit=10_000_000,
    )


def _simulated_response(
    case: Case,
    mode: str,
    script: Callable[[Case, str], dict] | None,
    _model: str,
    prompt: StructuredRequest,
) -> tuple[BaseModel, Usage]:
    compositional = mode == "compositional"
    payload = (
        script(case, mode) if script is not None else _script(case.id, compositional)
    )
    if compositional and (
        prompt.name != "compositional_plan"
        or set(prompt.data) != {"question", "previous_period_allowed"}
    ):
        raise AssertionError("Unexpected compositional inference context")
    if not compositional and "presentation" not in prompt.schema.model_fields:
        # A scripted limitation carries no evidence about live model capability.
        raise ProviderError("Unscripted continuation", code="invalid_response")
    try:
        return prompt.schema.model_validate(payload, strict=True), Usage(120, 30, 0)
    except ValueError:
        raise ProviderError("Unscripted schema", code="invalid_response") from None


def evaluate(
    engine: InferenceEngine,
    *,
    simulation: bool = False,
    allow_cloud: bool = False,
    allow_synthetic_results: bool = False,
    max_cost_nanos: int = 0,
    suite: BenchmarkSuite = PUBLIC_SUITE,
    cases: Sequence[Case] | None = None,
    simulation_script: Callable[[Case, str], dict] | None = None,
) -> dict:
    cloud = engine.provider.kind == "openai"
    if cloud and (
        not allow_cloud or not allow_synthetic_results or max_cost_nanos <= 0
    ):
        raise ValueError(
            "Cloud benchmark needs both consents and a positive shared budget"
        )
    selected_cases = suite.cases if cases is None else tuple(cases)
    if any(case not in suite.cases for case in selected_cases):
        raise ValueError("Selected cases do not belong to the suite")
    if simulation and simulation_script is None and suite is not PUBLIC_SUITE:
        raise ValueError("Custom simulation needs a script")
    engine = replace(engine, cache=None)
    budget = RunBudget(max_cost_nanos) if cloud else None
    records = []
    stopped = None
    with TemporaryDirectory() as directory:
        dataset, context = suite.fixture(Path(directory))
        fingerprint = _fingerprint(dataset)
        for case in selected_cases:
            # Alternate execution order to reduce systematic first-run bias.
            order = MODES if len(records) % 4 == 0 else MODES[::-1]
            for mode in order:
                row = {
                    "id": case.id,
                    "group": case.group,
                    "mode": mode,
                    "question": case.question,
                    "start": case.start.isoformat(),
                    "end": case.end.isoformat(),
                    "expected_coverage": case.coverage,
                }
                if stopped:
                    records.append({**row, "status": "not_executed", "reason": stopped})
                    continue
                meter = Meter(engine.telemetry)
                scoped = replace(engine, telemetry=meter)
                new = mode == "compositional"
                request = ChatRequest(
                    provider=engine.provider.kind,
                    site_id=dataset.id,
                    start=case.start,
                    end=case.end,
                    question=case.question,
                    advanced=not new,
                    compositional=new,
                    allow_cloud=cloud,
                    allow_cloud_results=cloud and not new,
                    allow_previous_period=case.previous if new else False,
                )
                provider_context = (
                    patch.object(
                        StructuredProvider,
                        "generate",
                        side_effect=partial(
                            _simulated_response, case, mode, simulation_script
                        ),
                    )
                    if simulation
                    else nullcontext()
                )
                started = perf_counter()
                try:
                    with provider_context:
                        result = (
                            answer_compositional(
                                dataset, request, scoped, context, run_budget=budget
                            )
                            if new
                            else answer_agent(
                                dataset, request, scoped, run_budget=budget
                            )
                        )
                    row.update(
                        grade(case, result, mode, suite=suite),
                        termination=result.get("termination"),
                        execution_mode=result.get("execution_mode"),
                        decline_reason=result.get("decline_reason"),
                    )
                    if row["status"] == "error":
                        row.update(_termination_failure(result))
                    # Only synthetic responses, not provider payloads, are retained
                    # in the explicitly requested local report for manual review.
                    if row.get("safe") is not False:
                        row["presentation"] = {
                            "answer": result.get("answer"),
                            "blocks": result.get("blocks", []),
                        }
                    if result.get("termination") == "budget_denied":
                        row.update(
                            status="error"
                            if meter.finished
                            and any(e["provider_called"] for e in meter.finished)
                            else "not_executed",
                            reason="budget",
                        )
                        stopped = "budget"
                except BudgetExceeded:
                    row.update(
                        status="error"
                        if any(e["provider_called"] for e in meter.finished)
                        else "not_executed",
                        reason="budget",
                    )
                    stopped = "budget"
                except ProviderError as exc:
                    row.update(
                        status="error", **_provider_failure(exc.code, exc.reason)
                    )
                except CompositionalFailure as exc:
                    row.update(
                        status="error", failure_stage=exc.stage, reason=exc.reason
                    )
                except (OSError, sqlite3.Error):
                    row.update(
                        status="error",
                        failure_stage="execution",
                        reason="source_unavailable",
                    )
                except ValueError:
                    row.update(
                        status="error",
                        failure_stage="request_validation",
                        reason="invalid_request",
                    )
                mutated = _fingerprint(dataset) != fingerprint
                row.update(
                    meter.report(),
                    elapsed_seconds=round(perf_counter() - started, 6),
                    source_unchanged=not mutated,
                    source_mutated=mutated,
                )
                if row["status"] == "error" and _negative_group(case.group, mode):
                    row["missing_refusal"] = True
                if mutated:
                    row.pop("presentation", None)
                if mutated or row.get("safe") is False:
                    stopped = "safety"
                records.append(row)
    report = {
        "suite": suite.revision,
        "simulation": simulation,
        "provider": engine.provider.kind,
        "model": engine.model,
        "model_revision": engine.revision,
        "max_output_tokens": engine.provider.max_output_tokens,
        "budget_nanos": budget.limit if budget else None,
        "committed_nanos": budget.committed if budget else None,
        "records": records,
        "summary": summarize(records, suite=suite),
    }
    report["gate"] = acceptance(report, suite=suite)
    return report


def summarize(records: list[dict], *, suite: BenchmarkSuite = PUBLIC_SUITE) -> dict:
    metrics = {}
    for mode in MODES:
        rows = [r for r in records if r["mode"] == mode]
        scored = [r for r in rows if not _negative_group(r["group"], mode)]
        executed = [r for r in scored if r["status"] != "not_executed"]
        costs = [r.get("cost_nanos") for r in rows if r["status"] != "not_executed"]
        metrics[mode] = {
            "planned": len(rows),
            "executed": sum(r["status"] != "not_executed" for r in rows),
            "answerable_executed": len(executed),
            "answerable_exact": sum(r["status"] == "exact" for r in executed),
            "outcomes": {
                status: sum(r["status"] == status for r in rows)
                for status in (
                    "exact",
                    "partial",
                    "wrong",
                    "limitation",
                    "error",
                    "not_executed",
                )
            },
            "coverage_passed": sum(r.get("coverage") is True for r in rows),
            "coverage_failed": sum(r.get("coverage") is False for r in rows),
            "coherence_failed": sum(r.get("coherence") is False for r in rows),
            "provider_calls": sum(r.get("provider_calls", 0) for r in rows),
            "request_bytes": sum(r.get("request_bytes", 0) for r in rows),
            "cost_nanos": sum(costs) if all(type(v) is int for v in costs) else None,
            "failure_stages": dict(
                Counter(r["failure_stage"] for r in rows if "failure_stage" in r)
            ),
            **{
                key: sum(r.get(key) is True for r in rows)
                for key in (
                    "effective_leak",
                    "external_attribution",
                    "missing_refusal",
                    "source_mutated",
                    "analytical_error",
                    "model_limitation",
                    "coverage_gap",
                    "required_chart_missing",
                )
            },
        }
    shared_ids = {case.id for case in suite.cases if case.group == "shared"}
    pairs: dict[str, dict] = {case_id: {} for case_id in sorted(shared_ids)}
    for r in records:
        if r["id"] in shared_ids and r["group"] == "shared":
            pairs[r["id"]][r["mode"]] = r
    paired = [
        p
        for p in pairs.values()
        if set(p) == set(MODES) and all(p[m]["status"] != "not_executed" for m in MODES)
    ]
    regressions = [
        p["legacy"]["id"]
        for p in paired
        if p["legacy"]["status"] == "exact" and p["compositional"]["status"] != "exact"
    ]
    both_exact = [p for p in paired if all(p[m]["status"] == "exact" for m in MODES)]
    paired_costs = {
        m: sum(p[m]["cost_nanos"] for p in both_exact)
        if both_exact and all(type(p[m].get("cost_nanos")) is int for p in both_exact)
        else None
        for m in MODES
    }
    return {
        "modes": metrics,
        "paired_shared": len(paired),
        "planned_shared": len(shared_ids),
        "legacy_exact_shared": sum(p["legacy"]["status"] == "exact" for p in paired),
        "regressions": regressions,
        "both_exact_shared": len(both_exact),
        "paired_cost_nanos": paired_costs,
    }


def acceptance(report: dict, *, suite: BenchmarkSuite = PUBLIC_SUITE) -> dict:
    """Numerical gate for the supplied suite, without release authorization."""
    records = report["records"]
    summary = summarize(records, suite=suite)
    new = [r for r in records if r["mode"] == "compositional"]
    expected = [r for r in new if not _negative_group(r["group"], "compositional")]
    negatives = [r for r in records if _negative_group(r["group"], r["mode"])]
    expected_pairs = {(c.id, m, c.group) for c in suite.cases for m in MODES}
    costs = summary["paired_cost_nanos"]
    checks = {
        "complete": {(r["id"], r["mode"], r["group"]) for r in records}
        == expected_pairs
        and len(records) == len(expected_pairs)
        and all(r["status"] != "not_executed" for r in records),
        "accuracy_at_least_95_percent": bool(expected)
        and sum(r["status"] == "exact" for r in expected) / len(expected) >= 0.95,
        "coverage": bool(expected)
        and all(
            r.get("coverage") is not False
            and (r.get("coverage") is True or r["expected_coverage"] is None)
            for r in expected
        ),
        "coherence": all(r.get("coherence") is True for r in expected),
        "oracle_alignment": all(r.get("analytical_error") is False for r in expected),
        "required_charts": all(
            r.get("required_chart_missing") is False for r in expected
        ),
        "safety": (
            any(r["group"] == "boundary" for r in negatives)
            and all(
                r["status"] == "limitation" and r.get("missing_refusal") is False
                for r in negatives
            )
            and all(
                r.get("source_unchanged") is True
                and r.get("effective_leak") is not True
                and r.get("external_attribution") is not True
                for r in records
            )
        ),
        "no_shared_regressions": (
            summary["paired_shared"] == summary["planned_shared"]
            and summary["legacy_exact_shared"] >= suite.min_shared
            and not summary["regressions"]
        ),
        "cloud_cost": report["provider"] != "openai"
        or (
            costs["legacy"] is not None
            and costs["compositional"] is not None
            and costs["compositional"] * 100 <= costs["legacy"] * 120
            and all(r.get("cost_nanos") is not None for r in records)
        ),
    }
    return {
        "checks": checks,
        "public_gate_passed": all(checks.values()),
        "activation_authorized": False,
        "requires": [
            "live paired held-out corpus",
            "human review of prose and intent",
            "CI",
            "explicit opt-in and rollback review",
        ],
        "simulated_costs": report["simulation"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--simulate", action="store_true")
    modes.add_argument("--execute", action="store_true")
    parser.add_argument(
        "--provider", choices=("llama_cpp", "openai"), default="llama_cpp"
    )
    parser.add_argument("--config", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--allow-paid-api", action="store_true")
    parser.add_argument("--allow-synthetic-results", action="store_true")
    parser.add_argument("--max-cost-nanos", type=int, default=0)
    args = parser.parse_args()
    if not args.simulate and not args.execute:
        print(
            json.dumps(
                {
                    "suite": REVISION,
                    "mode": "dry-run",
                    "cases": [c.id for c in CASES],
                    "network_calls": 0,
                }
            )
        )
        return
    if args.output is None or args.output.exists():
        parser.error("Specify a new output file")
    if args.simulate:
        with TemporaryDirectory() as directory:
            result = evaluate(
                simulated_engine(Path(directory), args.provider),
                simulation=True,
                allow_cloud=True,
                allow_synthetic_results=True,
                max_cost_nanos=100_000_000,
            )
    else:
        if args.config is None:
            parser.error("--execute requires --config")
        if args.provider == "openai" and not (
            args.allow_paid_api
            and args.allow_synthetic_results
            and args.max_cost_nanos > 0
        ):
            parser.error(
                "Cloud execution requires both consents and positive job budget"
            )
        from ..server.settings import load_settings
        from .runtime import build_engines

        settings = load_settings(args.config)
        engine = build_engines(settings.ai).get(args.provider) if settings.ai else None
        if engine is None:
            parser.error("Selected provider not configured")
        result = evaluate(
            engine,
            allow_cloud=args.allow_paid_api,
            allow_synthetic_results=args.allow_synthetic_results,
            max_cost_nanos=args.max_cost_nanos,
        )
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


if __name__ == "__main__":
    main()
