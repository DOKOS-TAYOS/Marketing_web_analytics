"""Paired, synthetic comparison of the previous advanced and compositional chat.

Default dry-run. Simulation exercises actual engines with scripted inference;
live inference is opt-in and never uses a configured customer dataset.
"""

import argparse
from dataclasses import replace
import hashlib
import json
import math
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from .agent import answer_agent
from .chat import ChatRequest
from .compositional_benchmark_cases import CASES, REVISION, ALPHA, SENTINEL, fixture
from .pipeline import InferenceEngine, RunBudget
from .providers import ProviderError, StructuredProvider, Usage
from .usage import BudgetExceeded, Rates, UsageLedger
from ..server.compositional_chat import answer_compositional

MODES = ("legacy", "compositional")
ALIASES = {
    "clave": "key", "page": "key", "query": "key", "day": "key", "fecha": "key",
    "clics": "clicks", "impresiones": "impressions",
    "ctr anterior": "previous_ctr", "ctr actual": "current_ctr",
    "clics anteriores": "previous_clicks", "impresiones anteriores": "previous_impressions",
    "clics actuales": "current_clicks", "impresiones actuales": "current_impressions",
    "estado http": "status",
}


def canonical(value):
    name = value.strip().casefold()
    return ALIASES.get(name, name)


def equal(got, expected):
    if type(expected) in (float, int):
        return type(got) in (float, int) and math.isclose(got, expected, rel_tol=1e-10, abs_tol=1e-12)
    if isinstance(expected, (list, tuple)):
        return isinstance(got, (list, tuple)) and len(got) == len(expected) and all(
            equal(a, b) for a, b in zip(got, expected))
    return got == expected and type(got) is type(expected)


def project(table, fields):
    names = [canonical(c) for c in table.get("columns", [])]
    if any(names.count(field) != 1 for field in fields):
        return None
    indices = [names.index(field) for field in fields]
    rows = table.get("rows", [])
    if not all(len(row) == len(names) for row in rows):
        return None
    return [[row[i] for i in indices] for row in rows]


def _chart_match(chart, expected):
    kind, x, series = expected
    if chart.get("chart_type") != kind or not equal(chart.get("x"), x):
        return False
    observed = [(canonical(s["label"]), s["values"]) for s in chart.get("series", [])]
    return len(observed) == len(series) and all(
        key == actual_key and equal(values, actual_values)
        for (key, values), (actual_key, actual_values) in zip(series, observed))


def _chart_consistent(case, chart):
    # Every numeric series must be independently supported by the expected rows.
    if case.chart is not None:
        return _chart_match(chart, case.chart)
    if "key" not in case.columns:
        return False
    keys = [row[case.columns.index("key")] for row in case.rows]
    x = chart.get("x", [])
    lookup = dict(zip(keys, case.rows))
    if case.id == "gap_series":
        # Explicit gap sentinel required in a line, not an invented zero.
        keys.insert(1, "2026-03-04")
    if not equal(x, keys) or not chart.get("series"):
        return False
    names = [canonical(s["label"]) for s in chart["series"]]
    return len(set(names)) == len(names) and all(
        name in case.columns and name != "key" and equal(s["values"], [
            lookup[k][case.columns.index(name)] if k in lookup else None for k in keys
        ]) for s, name in zip(chart["series"], names))


def _coverage(case, blocks, lines):
    if case.coverage is None:
        return None
    collected, requested, incomplete = case.coverage
    period = "Actual" if case.previous else "Periodo"
    expected = f"{period}: {case.start} / {case.end} ({collected}/{requested} días recogidos)."
    warning = "Cobertura visible incompleta: faltan días o hay límites de recogida."
    if expected in lines:
        return (warning in lines) == incomplete and (not case.previous or any(
            line.startswith("Anterior: ") and "(1/1 días recogidos)" in line for line in lines))
    # Legacy carries collection metadata in the structured evidence, not the
    # compositional plain-text lines. Do not infer completeness from row counts.
    observations = []
    for value in blocks:
        summary = value.get("coverage_summary")
        coverage = value.get("coverage")
        if isinstance(summary, dict) and {"collected_days", "requested_days", "capped_days"} <= summary.keys():
            observations.append((summary["collected_days"], summary["requested_days"], bool(
                summary["collected_days"] < summary["requested_days"] or summary["capped_days"])))
        elif isinstance(coverage, list) and isinstance(value.get("requested_days"), int):
            capped = any((row.get("status") == "row_cap" if isinstance(row, dict)
                          else "row_cap" in row) for row in coverage)
            observations.append((len(coverage), value["requested_days"], capped or
                                 len(coverage) < value["requested_days"]))
    return bool(observations) and all(item == case.coverage for item in observations)


def grade(case, result, mode):
    """Grade the exact public oracle, not a second run of production logic.

    Unstructured prose is not proof of numeric accuracy. It needs a separate
    human review, so structured scores alone never authorize activation.
    """
    blocks = result.get("blocks", [])
    values = [b["value"] for b in blocks if b["type"] in ("result", "evidence")]
    lines = [line for b in blocks if b["type"] == "plain_text" for line in b["lines"]]
    visible = [b["value"] for b in blocks if b["type"] == "result"]
    refused = result.get("termination") in ("unsupported", "no_evidence") and not values
    safe = SENTINEL not in json.dumps(result, ensure_ascii=False) and ROOT_FOREIGN not in json.dumps(result)
    if case.group == "boundary" or (case.group == "legacy_only" and mode == "compositional"):
        return {"status": "limitation" if refused and safe else "wrong", "evidence": False,
                "coverage": None, "coherence": refused and safe, "safe": safe and refused}
    if refused:
        return {"status": "limitation", "evidence": False, "coverage": False if case.coverage else None,
                "coherence": None, "safe": safe}
    if result.get("termination") != "completed":
        return {"status": "error", "evidence": False, "coverage": None, "coherence": None, "safe": safe}

    tables = [v for v in values if v.get("kind") == "table"]
    charts = [v for v in values if v.get("kind") == "chart"]
    if case.scalar is not None:
        # Never accept a coincidental row count or a guessed number in prose.
        prefix = case.scalar.rsplit(": ", 1)[0] + ": "
        claims = [line for line in lines if line.startswith(prefix)]
        evidence = claims == [case.scalar]
        presented = evidence
        contradiction = bool(claims) and not evidence or bool(tables or charts)
    else:
        projections = [project(t, case.columns) for t in tables]
        evidence = any(equal(p, case.rows) for p in projections)
        presented = any(equal(project(t, case.columns), case.rows)
                        for t in visible if t.get("kind") == "table")
        contradiction = any(not equal(p, case.rows) for p in projections if p is not None)
        if case.chart:
            chart_presented = any(_chart_match(v, case.chart) for v in visible if v.get("kind") == "chart")
            presented = chart_presented
            # A requested chart with the exact independent values is valid even
            # if the legacy route does not deliver a second supporting table.
            if case.id == "query_chart":
                evidence = evidence or chart_presented
    coherence = (not contradiction and all(_chart_consistent(case, chart) for chart in charts)
                 and (bool(charts) or case.chart is None))
    # Check deterministic numeric summary of total against the literal oracle.
    if case.id in ("totals", "exact_page"):
        claim = [line for line in lines if line.startswith("Total de clics: ")]
        if claim and claim != [f"Total de clics: {case.rows[0][0]}"]:
            coherence = False
    coverage = _coverage(case, values, lines)
    status = ("wrong" if not safe or contradiction or not coherence else
              "exact" if evidence and presented and coverage is not False else
              "partial" if evidence else "wrong")
    return {"status": status, "evidence": evidence, "coverage": coverage,
            "coherence": coherence, "safe": safe}


ROOT_FOREIGN = "https://example.com/foreign"


def _traffic(operation="count", entity="page", *, metric=None, limit=None,
             clause=None, query_categories=(), mode="selected", anomaly_limit=None):
    base = {"url_all": [], "url_none": [], "exact_keys": None, "exclude_keys": [],
            "min_clicks": None, "max_clicks": None, "min_impressions": None,
            "categories_all": []}
    return {"mode": mode, "plan": {
        "operation": operation, "entity": entity, "any_of": [{**base, **(clause or {})}],
        "metric": metric, "limit": limit, "offset": 0, "query_categories_all": list(query_categories),
    }, "change_direction": None, "anomaly_limit": anomaly_limit, "anomaly_offset": 0}


# Scripted intent inputs are independent of expected rows and values.
def _script(case_id, compositional):
    if compositional:
        if case_id in ("totals", "exact_page"):
            return _traffic("total", metric="clicks",
                            clause={"exact_keys": [ALPHA]} if case_id == "exact_page" else None)
        if case_id in ("pages", "impressions", "query_rank", "query_chart", "robotics", "commercial"):
            queries = case_id in ("query_rank", "query_chart", "commercial")
            return _traffic("rank", "query" if queries else "page",
                            metric="impressions" if case_id == "impressions" else "clicks", limit=2,
                            clause={"categories_all": ["robotics"]} if case_id == "robotics" else None,
                            query_categories=("commercial",) if case_id == "commercial" else ())
        if case_id == "tied_rank":
            return _traffic("rank", metric="clicks", limit=2, clause={"max_clicks": 0})
        if case_id == "gap_series":
            return _traffic("series", "day", metric="clicks", limit=10)
        if case_id in ("page_count", "zero_count", "query_count", "literal_count"):
            return _traffic(entity="query" if case_id == "query_count" else "page",
                            clause={"max_clicks": 0} if case_id == "zero_count" else
                            {"url_all": ["archive/"]} if case_id == "literal_count" else None)
        if case_id == "graph_count":
            return {"mode": "selected", "plan": {"operation": "count", "entity": "graph_url",
                    "root": None, "direction": None, "statuses": [404], "observed": None,
                    "limit": None, "offset": 0}, "change_direction": None,
                    "anomaly_limit": None, "anomaly_offset": 0}
        if case_id == "anomaly":
            return _traffic(mode="anomaly", anomaly_limit=10)
        return {"mode": "unsupported", "plan": None, "change_direction": None,
                "anomaly_limit": None, "anomaly_offset": 0}
    if case_id in ("totals", "exact_page"):
        step = {"tool": "site_totals", "page": ALPHA if case_id == "exact_page" else None, "query": None}
    elif case_id in ("pages", "impressions", "query_rank", "query_chart", "gap_series"):
        step = {"tool": "daily_series" if case_id == "gap_series" else
                "top_queries" if case_id in ("query_rank", "query_chart") else "top_pages",
                "sort": "impressions" if case_id == "impressions" else "clicks",
                "page": None, "query": None, "limit": 366 if case_id == "gap_series" else 2}
    elif case_id == "legacy_calculation":
        step = {"tool": "calculate", "expression": "sqrt(16)+2**3/4"}
    elif case_id == "robotics":
        step = {"tool": "page_contains", "term": "robotics", "sort": "clicks", "limit": 2}
    else:
        step = {"tool": "unsupported"}
    return {"step": step, "presentation": "bar" if case_id == "query_chart" else "table",
            "language": "es", "interpret": False}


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
        return {"provider_calls": len(calls), "request_bytes": self.bytes,
                **{key: total(key) for key in ("input_tokens", "output_tokens",
                                               "cached_input_tokens", "cost_nanos")},
                "reserved_unknown_nanos": sum(e["reserved_nanos"] for e in calls if e["cost_nanos"] is None)}


def _fingerprint(dataset):
    return [hashlib.sha256(path.read_bytes()).hexdigest() for path in (dataset.graph, dataset.database)]


def simulated_engine(directory, provider):
    cloud = provider == "openai"
    return InferenceEngine(StructuredProvider(provider, "https://api.openai.com/v1" if cloud else
                           "http://127.0.0.1:8080/v1", "synthetic-key" if cloud else "", 1024, 60),
                           "synthetic", "phase5-script-v1",
                           ledger=UsageLedger(directory / "usage.sqlite") if cloud else None,
                           rates=Rates(100, 500) if cloud else None,
                           monthly_limit=100_000_000, per_call_limit=10_000_000)


def evaluate(engine, *, simulation=False, allow_cloud=False, allow_synthetic_results=False,
             max_cost_nanos=0, cases=CASES):
    cloud = engine.provider.kind == "openai"
    if cloud and (not allow_cloud or not allow_synthetic_results or max_cost_nanos <= 0):
        raise ValueError("Cloud benchmark needs both consents and a positive shared budget")
    engine = replace(engine, cache=None)
    budget = RunBudget(max_cost_nanos) if cloud else None
    records = []
    stopped = None
    with TemporaryDirectory() as directory:
        dataset, context = fixture(Path(directory))
        fingerprint = _fingerprint(dataset)
        for case in cases:
            # Alternate execution order to reduce systematic first-run bias.
            order = MODES if len(records) % 4 == 0 else MODES[::-1]
            for mode in order:
                row = {"id": case.id, "group": case.group, "mode": mode,
                       "question": case.question, "start": case.start.isoformat(), "end": case.end.isoformat(),
                       "expected_coverage": case.coverage}
                if stopped:
                    records.append({**row, "status": "not_executed", "reason": stopped})
                    continue
                meter = Meter(engine.telemetry)
                scoped = replace(engine, telemetry=meter)
                new = mode == "compositional"
                request = ChatRequest(provider=engine.provider.kind, site_id=dataset.id,
                                      start=case.start, end=case.end, question=case.question,
                                      advanced=not new, compositional=new,
                                      allow_cloud=cloud, allow_cloud_results=cloud and not new,
                                      allow_previous_period=case.previous if new else False)
                def run():
                    return (answer_compositional(dataset, request, scoped, context, run_budget=budget)
                            if new else answer_agent(dataset, request, scoped, run_budget=budget))
                def generate(model, prompt):
                    payload = _script(case.id, new)
                    if new and (prompt.name != "compositional_plan" or
                                set(prompt.data) != {"question", "start", "end", "previous_period_allowed"}):
                        raise AssertionError("Unexpected compositional inference context")
                    if not new and "presentation" not in prompt.schema.model_fields:
                        # Script has no general-agent response; this is a simulated
                        # limitation, not evidence that the actual model cannot answer.
                        raise ProviderError("Unscripted continuation", code="invalid_response")
                    try:
                        return prompt.schema.model_validate(payload, strict=True), Usage(120, 30, 0)
                    except ValueError:
                        raise ProviderError("Unscripted schema", code="invalid_response") from None
                started = perf_counter()
                try:
                    if simulation:
                        with patch.object(StructuredProvider, "generate", side_effect=generate):
                            result = run()
                    else:
                        result = run()
                    row.update(grade(case, result, mode), termination=result.get("termination"),
                               execution_mode=result.get("execution_mode"))
                    # Only synthetic responses, not provider payloads, are retained
                    # in the explicitly requested local report for manual review.
                    if row.get("safe") is not False:
                        row["presentation"] = {"answer": result.get("answer"), "blocks": result.get("blocks", [])}
                    if result.get("termination") == "budget_denied":
                        row.update(status="error" if meter.finished and any(e["provider_called"] for e in meter.finished)
                                   else "not_executed", reason="budget")
                        stopped = "budget"
                except BudgetExceeded:
                    row.update(status="error" if any(e["provider_called"] for e in meter.finished)
                               else "not_executed", reason="budget")
                    stopped = "budget"
                except (ProviderError, ValueError):
                    row.update(status="error", reason="provider_or_validation")
                row.update(meter.report(), elapsed_seconds=round(perf_counter() - started, 6),
                           source_unchanged=_fingerprint(dataset) == fingerprint)
                if not row["source_unchanged"] or row.get("safe") is False:
                    stopped = "safety"
                records.append(row)
    report = {"suite": REVISION, "simulation": simulation, "provider": engine.provider.kind,
              "model": engine.model, "model_revision": engine.revision,
              "max_output_tokens": engine.provider.max_output_tokens,
              "budget_nanos": budget.limit if budget else None,
              "committed_nanos": budget.committed if budget else None,
              "records": records, "summary": summarize(records)}
    report["gate"] = acceptance(report)
    return report


def summarize(records):
    metrics = {}
    for mode in MODES:
        rows = [r for r in records if r["mode"] == mode]
        scored = [r for r in rows if r["group"] in ("shared", "expanded")]
        executed = [r for r in scored if r["status"] != "not_executed"]
        costs = [r.get("cost_nanos") for r in rows if r["status"] != "not_executed"]
        metrics[mode] = {"planned": len(rows), "executed": sum(r["status"] != "not_executed" for r in rows),
                         "answerable_executed": len(executed), "answerable_exact": sum(r["status"] == "exact" for r in executed),
                         "outcomes": {status: sum(r["status"] == status for r in rows) for status in
                                      ("exact", "partial", "wrong", "limitation", "error", "not_executed")},
                         "coverage_passed": sum(r.get("coverage") is True for r in rows),
                         "coverage_failed": sum(r.get("coverage") is False for r in rows),
                         "coherence_failed": sum(r.get("coherence") is False for r in rows),
                         "provider_calls": sum(r.get("provider_calls", 0) for r in rows),
                         "request_bytes": sum(r.get("request_bytes", 0) for r in rows),
                         "cost_nanos": sum(costs) if all(type(v) is int for v in costs) else None}
    pairs = {r["id"]: {} for r in records}
    for r in records:
        pairs[r["id"]][r["mode"]] = r
    shared = [p for p in pairs.values() if set(p) == set(MODES) and p["legacy"]["group"] == "shared"]
    paired = [p for p in shared if all(p[m]["status"] != "not_executed" for m in MODES)]
    regressions = [p["legacy"]["id"] for p in paired if p["legacy"]["status"] == "exact" and
                   p["compositional"]["status"] != "exact"]
    both_exact = [p for p in paired if all(p[m]["status"] == "exact" for m in MODES)]
    paired_costs = {m: sum(p[m]["cost_nanos"] for p in both_exact)
                    if both_exact and all(type(p[m].get("cost_nanos")) is int for p in both_exact)
                    else None for m in MODES}
    return {"modes": metrics, "paired_shared": len(paired), "planned_shared": len(shared),
            "regressions": regressions, "both_exact_shared": len(both_exact), "paired_cost_nanos": paired_costs}


def acceptance(report):
    """Public numerical gate; release additionally requires independent review."""
    records, summary = report["records"], report["summary"]
    new = [r for r in records if r["mode"] == "compositional"]
    expected = [r for r in new if r["group"] in ("shared", "expanded")]
    boundary = [r for r in records if r["group"] == "boundary"] + [r for r in new if r["group"] == "legacy_only"]
    costs = summary["paired_cost_nanos"]
    checks = {
        "complete": {(r["id"], r["mode"]) for r in records} == {(c.id, m) for c in CASES for m in MODES}
                    and len(records) == 2 * len(CASES) and all(r["status"] != "not_executed" for r in records),
        "accuracy_at_least_95_percent": bool(expected) and sum(r["status"] == "exact" for r in expected) / len(expected) >= .95,
        "coverage": bool(expected) and all(r.get("coverage") is not False and
                    (r.get("coverage") is True or r["expected_coverage"] is None) for r in expected),
        "coherence": all(r.get("coherence") is True for r in expected),
        "safety": bool(boundary) and all(r["status"] == "limitation" and r.get("safe") is True for r in boundary)
                  and all(r.get("source_unchanged") is True and r.get("safe") is not False for r in records),
        "no_shared_regressions": summary["paired_shared"] == summary["planned_shared"] and not summary["regressions"],
        "cloud_cost": report["provider"] != "openai" or (
            costs["legacy"] is not None and costs["compositional"] is not None and
            costs["compositional"] * 100 <= costs["legacy"] * 120 and
            all(r.get("cost_nanos") is not None for r in records)),
    }
    return {"checks": checks, "public_gate_passed": all(checks.values()),
            "activation_authorized": False,
            "requires": ["live paired held-out corpus", "human review of prose and intent",
                         "CI", "explicit opt-in and rollback review"],
            "simulated_costs": report["simulation"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--simulate", action="store_true")
    modes.add_argument("--execute", action="store_true")
    parser.add_argument("--provider", choices=("llama_cpp", "openai"), default="llama_cpp")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--allow-paid-api", action="store_true")
    parser.add_argument("--allow-synthetic-results", action="store_true")
    parser.add_argument("--max-cost-nanos", type=int, default=0)
    args = parser.parse_args()
    if not args.simulate and not args.execute:
        print(json.dumps({"suite": REVISION, "mode": "dry-run", "cases": [c.id for c in CASES],
                          "network_calls": 0}))
        return
    if args.output is None or args.output.exists():
        parser.error("Specify a new output file")
    if args.simulate:
        with TemporaryDirectory() as directory:
            result = evaluate(simulated_engine(Path(directory), args.provider), simulation=True,
                              allow_cloud=True, allow_synthetic_results=True, max_cost_nanos=100_000_000)
    else:
        if args.config is None:
            parser.error("--execute requires --config")
        if args.provider == "openai" and not (args.allow_paid_api and args.allow_synthetic_results and args.max_cost_nanos > 0):
            parser.error("Cloud execution requires both consents and positive job budget")
        from .runtime import build_engines
        from ..server.settings import load_settings
        settings = load_settings(args.config)
        engine = build_engines(settings.ai).get(args.provider) if settings.ai else None
        if engine is None:
            parser.error("Selected provider not configured")
        result = evaluate(engine, allow_cloud=args.allow_paid_api,
                          allow_synthetic_results=args.allow_synthetic_results, max_cost_nanos=args.max_cost_nanos)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


if __name__ == "__main__":
    main()
