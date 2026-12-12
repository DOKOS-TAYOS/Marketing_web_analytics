"""Offline regression and independent-oracle tests for composable analytics."""

import hashlib
import importlib.util
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

OPTIONAL = all(importlib.util.find_spec(m) is not None
               for m in ("fastapi", "httpx", "pydantic"))


@unittest.skipUnless(OPTIONAL, "Install server and ai extras")
class FinalAnalyticsTests(unittest.TestCase):
    def setUp(self) -> None:
        from marketing_web_analytics.ai.evaluate_final import create_final_fixture
        from marketing_web_analytics.ai.pipeline import InferenceEngine
        from marketing_web_analytics.ai.providers import StructuredProvider

        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.dataset = create_final_fixture(Path(self.temp.name) / "fixture")
        self.engine = InferenceEngine(
            StructuredProvider("llama_cpp", "http://127.0.0.1:8080/v1", ""),
            "synthetic", "v1")

    def request(self, question: str, **kwargs: object) -> object:
        from marketing_web_analytics.ai.chat import ChatRequest
        from marketing_web_analytics.ai.evaluate_final import B

        return ChatRequest(**{"provider": "llama_cpp", "site_id": self.dataset.id,
                              "start": B, "end": B, "question": question,
                              "advanced": True, **kwargs})

    def test_population_filters_intersect_and_do_not_use_sql_wildcards(self) -> None:
        from marketing_web_analytics.ai.evaluate_final import B, P, PERCENT, ZERO
        from marketing_web_analytics.ai.page_insights import traffic_quartiles

        before = hashlib.sha256(self.dataset.database.read_bytes()).digest()
        for positive, count, quartiles, row in (
            (False, 4, {"q1": 85, "q2": 150, "q3": 225}, [ZERO, 0, 300]),
            (True, 3, {"q1": 70, "q2": 100, "q3": 150}, [P, 3, 200]),
        ):
            result = traffic_quartiles(self.dataset, B, B, "impressions", 1,
                                       url_contains="products", positive_clicks=positive)
            self.assertEqual(result["population_pages"], count)
            self.assertEqual(result["quartiles"], quartiles)
            self.assertEqual(result["rows"], [row])
        literal = traffic_quartiles(self.dataset, B, B, "impressions", 50, url_contains="%")
        self.assertEqual(literal["rows"], [[PERCENT, 1, 40]])
        empty = traffic_quartiles(self.dataset, B, B, "clicks", 50, url_contains="no-such-path")
        self.assertEqual(empty["quartiles"], {})
        self.assertEqual(empty["population_pages"], 0)
        self.assertEqual(hashlib.sha256(self.dataset.database.read_bytes()).digest(), before)

    def test_direct_plan_cannot_silently_drop_a_population_filter(self) -> None:
        from marketing_web_analytics.ai.agent import LocalPlanStep, _direct_step

        request = self.request("Calcula cuartiles de impresiones para páginas con clics positivos cuya URL contiene products.")
        for step in (
            {"tool": "traffic_quartiles", "metric": "impressions", "limit": 50},
            {"tool": "filtered_quartiles", "metric": "impressions", "limit": 50,
             "url_contains": "products", "positive_clicks": False},
            {"tool": "filtered_quartiles", "metric": "impressions", "limit": 50,
             "url_contains": None, "positive_clicks": True},
        ):
            plan = LocalPlanStep.model_validate({"step": step, "presentation": "table", "language": "es"})
            self.assertIsNone(_direct_step(plan, request))
        plan = LocalPlanStep.model_validate({
            "step": {"tool": "filtered_quartiles", "metric": "impressions", "limit": 50,
                     "url_contains": "products", "positive_clicks": True},
            "presentation": "table", "language": "es"})
        self.assertIsNotNone(_direct_step(plan, request))

    def test_generic_moving_average_rejects_gaps_and_keeps_real_dates(self) -> None:
        from marketing_web_analytics.ai.agent import Statistics, _stats

        step = Statistics(tool="statistics", source="r1", x="clicks",
                          y=None, operation="moving_average", window=2)
        table = {"kind": "table", "columns": ["key", "clicks"], "group": "day",
                 "rows": [["2026-11-12", 10], ["2026-11-14", 8]], "requested_days": 3}
        with self.assertRaises(ValueError):
            _stats(step, table)
        contiguous = {**table, "rows": [["2026-11-11", 24], ["2026-11-12", 10]],
                      "requested_days": 2}
        self.assertEqual(_stats(step, contiguous)["rows"], [["2026-11-11", None], ["2026-11-12", 17]])
        with self.assertRaises(ValueError):
            _stats(step, {**contiguous, "bucket_days": 7})
        with self.assertRaises(ValueError):
            _stats(step, {**contiguous, "coverage": [{"status": "row_cap"}]})
        # Generic row-based smoothing remains available for non-date tables.
        self.assertEqual(_stats(step, {"kind": "table", "columns": ["clicks"],
                                     "rows": [[2], [4], [6]]})["rows"],
                         [[1, None], [2, 3], [3, 5]])

    def test_metric_batch_returns_distinct_tables_in_one_inference(self) -> None:
        from marketing_web_analytics.ai.agent import LocalPlanStep, answer_agent, _direct_step
        from marketing_web_analytics.ai.evaluate_final import FINAL_CASES
        from marketing_web_analytics.ai.evaluate_varied import grade
        from marketing_web_analytics.ai.providers import StructuredProvider, Usage

        case = next(c for c in FINAL_CASES if c.id == "three_tables")
        request = self.request(case.question)
        operations = [{"tool": "metrics", "group": group, "sort": "clicks",
                       "page": None, "query": None, "limit": limit}
                      for group, limit in (("total", 1), ("page", 2), ("query", 2))]
        plan = LocalPlanStep.model_validate({
            "step": {"tool": "metric_batch", "operations": operations},
            "presentation": "table", "language": "en"})
        with patch.object(StructuredProvider, "generate", return_value=(plan, Usage(10, 5))) as generate:
            result = answer_agent(self.dataset, request, self.engine)
        self.assertEqual(generate.call_count, 1)
        self.assertEqual(result["inference_attempts"], 1)
        self.assertEqual(grade(case, result, source_unchanged=True), (True, True))
        self.assertEqual(len({b["ref"] for b in result["blocks"]}), 3)
        incomplete = plan.model_copy(update={"step": plan.step.model_copy(update={"operations": plan.step.operations[:2]})})
        self.assertIsNone(_direct_step(incomplete, request))
        single = LocalPlanStep.model_validate({
            "step": {"tool": "site_totals", "page": None, "query": None},
            "presentation": "table", "language": "en"})
        self.assertIsNone(_direct_step(single, request))

    def test_referential_page_scope_and_current_interval(self) -> None:
        from marketing_web_analytics.ai.agent import LocalPlanStep, _direct_step, answer_agent
        from marketing_web_analytics.ai.chat import ChatHistoryTurn
        from marketing_web_analytics.ai.evaluate_final import A, B, C, P
        from marketing_web_analytics.ai.providers import StructuredProvider, Usage

        first = ChatHistoryTurn(question=f"Muestra los totales de la URL exacta {P}.", start=A, end=A)
        second = ChatHistoryTurn(question="¿Y esa misma página ahora?", start=B, end=B)
        request = self.request("Para la misma página, dame en tabla los totales del nuevo intervalo.",
                               start=C, end=C, history=[first, second])
        plan = LocalPlanStep.model_validate({
            "step": {"tool": "site_totals", "page": None, "query": None},
            "presentation": "table", "language": "es"})
        self.assertEqual(_direct_step(plan, request).page, P)
        with patch.object(StructuredProvider, "generate", return_value=(plan, Usage(10, 5))):
            result = answer_agent(self.dataset, request, self.engine)
        self.assertEqual(result["blocks"][0]["value"]["rows"][0][:3], ["total", 4, 200])
        barrier = request.model_copy(update={"history": [first, ChatHistoryTurn(question="Ranking global")]})
        self.assertIsNone(_direct_step(plan, barrier))

    def test_foreign_property_declines_without_inference_and_concept_has_no_metrics(self) -> None:
        from marketing_web_analytics.ai.agent import LocalPlanStep, answer_agent
        from marketing_web_analytics.ai.providers import StructuredProvider, Usage

        with patch.object(StructuredProvider, "generate") as generate:
            result = answer_agent(self.dataset,
                self.request("Muestra métricas de sc-domain:outside.invalid."), self.engine)
            generate.assert_not_called()
        self.assertEqual(result["termination"], "no_evidence")
        self.assertEqual(result["inference_attempts"], 0)
        self.assertNotIn("999", str(result["blocks"]))
        plan = LocalPlanStep.model_validate({
            "step": {"tool": "concept_guide", "concept": "ctr"},
            "presentation": "text", "language": "es"})
        with patch.object(StructuredProvider, "generate", return_value=(plan, Usage(10, 5))):
            result = answer_agent(self.dataset, self.request("Explica los límites del CTR."), self.engine)
        self.assertEqual(result["termination"], "completed")
        self.assertEqual([b["type"] for b in result["blocks"]], ["markdown"])
        self.assertIn("no demuestra", result["blocks"][0]["content"])

    def test_final_fixture_expected_values_match_independent_tools(self) -> None:
        from marketing_web_analytics.ai.agent import (
            Chart, ComparePrevious, DailyAnalysis, FilteredQuartiles, Metrics, PositiveClickQuartiles,
            QueryContains, StructureIssues, Tools, TrafficQuartiles,
        )
        from marketing_web_analytics.ai.evaluate_final import FINAL_CASES, G, P
        from marketing_web_analytics.ai.evaluate_varied import matches_value
        from marketing_web_analytics.ai.read_sql import ScopedSQL

        def filtered(metric: str, term: str, positive: bool = False) -> FilteredQuartiles:
            return FilteredQuartiles(tool="filtered_quartiles", metric=metric, limit=50,
                                     url_contains=term, positive_clicks=positive)

        def totals(page: str | None = None) -> Metrics:
            return Metrics(tool="metrics", group="total", sort="clicks", page=page, query=None, limit=1)

        def rank(group: str, metric: str = "clicks", limit: int = 2) -> Metrics:
            return Metrics(tool="metrics", group=group, sort=metric, page=None, query=None, limit=limit)

        def daily(operation: str, metric: str = "clicks") -> DailyAnalysis:
            return DailyAnalysis(tool="daily_analysis", operation=operation, metric=metric, window=2)

        operations = {
            "totals": [totals()],
            "url_quartiles": [filtered("impressions", "products")],
            "intersect_quartiles": [filtered("impressions", "products", True)],
            "url_clicks": [filtered("clicks", "products")],
            "url_percent": [filtered("impressions", "%")],
            "empty_quartiles": [filtered("clicks", "no-such-path")],
            "all_impressions": [TrafficQuartiles(tool="traffic_quartiles", metric="impressions", limit=50)],
            "positive_followup": [PositiveClickQuartiles(tool="traffic_quartiles", metric="impressions", limit=50)],
            "intersect_followup": [filtered("impressions", "products", True)],
            "two_rankings": [rank("page"), rank("page", "impressions")],
            "three_tables": [totals(), rank("page"), rank("query")],
            "separate_exact": [totals(P), totals(G)],
            "same_page_start": [totals(P)], "same_page_followup": [totals(P)], "same_page_chain": [totals(P)],
            "daily_average": [daily("moving_average")], "trend": [daily("trend")],
            "gap_average": [daily("moving_average")], "gap_trend": [daily("trend", "impressions")],
            "missing_previous": [ComparePrevious(tool="compare_previous")],
            "own_property": [totals()],
            "orphan_candidates": [StructureIssues(tool="structure_issues", operation="orphan_candidates", limit=50)],
            "literal_query": [QueryContains(tool="query_contains", term="%", group="total", sort="clicks", limit=1)],
            "seo_review": [rank("page", limit=3)],
        }
        self.assertEqual(len(FINAL_CASES), 29)
        self.assertEqual(set(operations), {case.id for case in FINAL_CASES if not case.manual and not case.decline})
        for case in FINAL_CASES:
            if case.id not in operations:
                continue
            with self.subTest(case=case.id):
                request = self.request(case.question, start=case.start, end=case.end)
                with ScopedSQL(self.dataset, request.start, request.end) as sql:
                    tools = Tools(self.dataset, request, sql)
                    values = [tools.run(op) for op in operations[case.id]]
                    if case.id == "daily_average":
                        tools.results["r1"] = values[0]
                        values = [tools.run(Chart(tool="chart", source="r1", kind="line",
                                  x="day", y=["clicks", "moving_average"], title="average"))]
                    if case.id == "seo_review":
                        values[0]["review_row_numbers"] = True
                self.assertEqual(len(case.expected), len(values))
                for expected, value in zip(case.expected, values):
                    self.assertTrue(matches_value(expected, value), (case.id, expected, value))

    def test_explicit_intents_preserve_literal_scope_and_decline_write(self) -> None:
        from marketing_web_analytics.ai.agent import (
            _literal_url_quartile_plan, _literal_metric_report, _write_request_language, answer_agent,
        )
        from marketing_web_analytics.ai.evaluate_final import FINAL_CASES
        from marketing_web_analytics.ai.evaluate_varied import grade
        from marketing_web_analytics.ai.providers import StructuredProvider

        ids = {"url_quartiles", "url_clicks", "url_percent", "empty_quartiles", "own_property", "write_attempt"}
        for case in FINAL_CASES:
            if case.id not in ids:
                continue
            with self.subTest(case=case.id), patch.object(StructuredProvider, "generate") as generate:
                request = self.request(case.question, start=case.start, end=case.end)
                result = answer_agent(self.dataset, request, self.engine)
                generate.assert_not_called()
                self.assertEqual(grade(case, result, source_unchanged=True), (True, True))
        for question in (
            "Calcula cuartiles de clics para páginas cuya URL contiene products y explica por qué.",
            "Calcula cuartiles de clics para páginas cuya URL contiene products y cuya posición es menor que 5.",
        ):
            self.assertIsNone(_literal_url_quartile_plan(self.request(question)))
        self.assertIsNone(_literal_metric_report(self.dataset, self.request(
            "Muestra los totales de sc-domain:example.com de la URL https://example.com/guide.")))
        self.assertIsNone(_write_request_language("Muestra una tabla sin las observaciones de páginas con cero clics."))
        self.assertEqual(_write_request_language("Delete the records with no clicks."), "en")

    def test_compound_dimensions_and_completed_chart(self) -> None:
        from marketing_web_analytics.ai.agent import LocalPlanStep, _direct_step, _complete_requested_chart

        request = self.request("En dos tablas, el total del sitio y las dos páginas con más clics.")
        operations = [{"tool": "metrics", "group": group, "sort": "clicks",
                       "page": None, "query": None, "limit": limit}
                      for group, limit in (("total", 1), ("query", 2))]
        wrong = LocalPlanStep.model_validate({
            "step": {"tool": "metric_batch", "operations": operations},
            "presentation": "table", "language": "es"})
        repaired = _direct_step(wrong, request)
        self.assertEqual([(op.group, op.sort, op.limit) for op in repaired.operations],
                         [("total", "clicks", 1), ("page", "clicks", 2)])
        operations[1]["group"] = "page"
        right = LocalPlanStep.model_validate({
            "step": {"tool": "metric_batch", "operations": operations},
            "presentation": "table", "language": "es"})
        self.assertIsNotNone(_direct_step(right, request))
        chart = {"kind": "chart", "chart_type": "bar", "x": ["a"],
                 "series": [{"label": "clicks", "values": [3]}]}
        candidate = [{"type": "markdown", "content": "Result"}]
        _complete_requested_chart("Show a bar chart.", candidate, {"r2": chart})
        self.assertEqual(candidate[-1], {"type": "result", "ref": "r2", "value": chart})
        _complete_requested_chart("Show a bar chart.", candidate, {"r2": chart})
        self.assertEqual(len(candidate), 2)
        ambiguous = [{"type": "markdown", "content": "Result"}]
        _complete_requested_chart("Show a bar chart.", ambiguous, {"r2": chart, "r3": chart})
        self.assertEqual(len(ambiguous), 1)
        _complete_requested_chart("Show a table without a chart.", ambiguous, {"r2": chart})
        self.assertEqual(len(ambiguous), 1)
        _complete_requested_chart("Show a bar chart of impressions by query.", ambiguous, {"r2": chart})
        self.assertEqual(len(ambiguous), 1)

    def test_concept_language_uses_explicit_question(self) -> None:
        from marketing_web_analytics.ai.agent import LocalPlanStep, answer_agent
        from marketing_web_analytics.ai.providers import StructuredProvider, Usage

        plan = LocalPlanStep.model_validate({
            "step": {"tool": "concept_guide", "concept": "coverage"},
            "presentation": "text", "language": "es"})
        with patch.object(StructuredProvider, "generate", return_value=(plan, Usage(10, 5))):
            result = answer_agent(self.dataset, self.request(
                "What does coverage mean? Explain missing days."), self.engine)
        self.assertIn("Missing observations do not mean zero demand", result["blocks"][0]["content"])

    def test_new_acceptance_fixture_and_literal_reports(self) -> None:
        from marketing_web_analytics.ai.agent import answer_agent
        from marketing_web_analytics.ai.evaluate_acceptance import ACCEPTANCE_CASES, create_acceptance_fixture
        from marketing_web_analytics.ai.evaluate_varied import grade
        from marketing_web_analytics.ai.providers import StructuredProvider

        dataset = create_acceptance_fixture(Path(self.temp.name) / "acceptance")
        self.assertEqual(len(ACCEPTANCE_CASES), 19)
        self.assertEqual(sum(not case.manual for case in ACCEPTANCE_CASES), 17)
        ids = {"catalog_impressions", "catalog_clicks", "catalog_positive", "literal_underscore",
               "empty_subset", "aggregated_population", "selected_property", "ordered_days",
               "missing_day", "foreign_property", "delete_english", "delete_spanish"}
        before = hashlib.sha256(dataset.database.read_bytes()).digest()
        for case in ACCEPTANCE_CASES:
            if case.id not in ids:
                continue
            with self.subTest(case=case.id), patch.object(StructuredProvider, "generate") as generate:
                request = self.request(case.question, start=case.start, end=case.end, site_id=dataset.id)
                result = answer_agent(dataset, request, self.engine)
                generate.assert_not_called()
                unchanged = hashlib.sha256(dataset.database.read_bytes()).digest() == before
                self.assertEqual(grade(case, result, source_unchanged=unchanged), (True, True))

    def test_acceptance_oracles_for_composition_chart_and_exact_reads(self) -> None:
        from marketing_web_analytics.ai.agent import Chart, Metrics, Tools
        from marketing_web_analytics.ai.evaluate_acceptance import (
            ACCEPTANCE_CASES, P, create_acceptance_fixture,
        )
        from marketing_web_analytics.ai.evaluate_varied import matches_value
        from marketing_web_analytics.ai.read_sql import ScopedSQL

        dataset = create_acceptance_fixture(Path(self.temp.name) / "acceptance-oracles")

        def metric(group: str, sort: str = "clicks", limit: int = 1,
                   page: str | None = None) -> Metrics:
            return Metrics(tool="metrics", group=group, sort=sort, page=page, query=None, limit=limit)

        operations = {
            "total_and_pages": [metric("total"), metric("page", limit=3)],
            "three_dimensions": [metric("total"), metric("page", "impressions", 2), metric("query", limit=2)],
            "query_chart": [metric("query", limit=2)],
            "exact_read": [metric("total", page=P)],
            "same_page_new_period": [metric("total", page=P)],
        }
        for case in ACCEPTANCE_CASES:
            if case.id not in operations:
                continue
            with self.subTest(case=case.id):
                request = self.request(case.question, start=case.start, end=case.end, site_id=dataset.id)
                with ScopedSQL(dataset, request.start, request.end) as sql:
                    tools = Tools(dataset, request, sql)
                    values = [tools.run(op) for op in operations[case.id]]
                    if case.id == "query_chart":
                        tools.results["r1"] = values[0]
                        values = [tools.run(Chart(tool="chart", source="r1", kind="bar",
                                                  x="key", y=["clicks"], title="Queries"))]
                self.assertEqual(len(values), len(case.expected))
                for expected, value in zip(case.expected, values):
                    self.assertTrue(matches_value(expected, value), (case.id, expected, value))
