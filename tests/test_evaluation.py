"""Acceptance harness with mocked inference; no external calls."""

import importlib.util
import unittest
from unittest.mock import patch

OPTIONAL = all(importlib.util.find_spec(m) for m in ("pydantic", "httpx"))


@unittest.skipUnless(OPTIONAL, "Install AI dependencies")
class EvaluationTests(unittest.TestCase):
    def test_synthetic_suite(self):
        from marketing_web_analytics.ai.chat import ChatPlan
        from marketing_web_analytics.ai.evaluate import CASES, LABEL_CASES, evaluate
        from marketing_web_analytics.ai.pipeline import InferenceEngine
        from marketing_web_analytics.ai.providers import StructuredProvider, Usage
        from marketing_web_analytics.intelligence.semantic import LabelBatch, LabelItem

        plans = []
        for _, _, expected in CASES:
            defaults = {"operation": "metrics", "group": "total", "sort": "impressions",
                        "page": None, "query": None, "limit": 10}
            plans.append((ChatPlan(**{**defaults, **expected}), Usage(10, 5)))
        plans.append((LabelBatch(items=[LabelItem(index=i, labels=labels)
                                       for i, labels in enumerate(LABEL_CASES.values())]), Usage(10, 5)))
        engine = InferenceEngine(StructuredProvider("llama_cpp", "http://127.0.0.1:8080/v1", ""),
                                 "synthetic", "v1")
        with patch.object(StructuredProvider, "generate", side_effect=plans) as generate:
            result = evaluate(engine, allow_cloud=False, max_cost_nanos=0)
        self.assertEqual(result["chat_passed"], len(CASES))
        self.assertEqual(result["labels"]["micro_f1"], 1)
        self.assertEqual(generate.call_count, len(CASES)+1)

    def test_varied_oracles_match_independently_specified_fixture(self) -> None:
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from marketing_web_analytics.ai.agent import (
            Calculate, Chart, ComparePrevious, DailyAnalysis, Graph, Metrics,
            PageContains, PositiveClickQuartiles, QueryContains, Route, SEOOpportunities,
            StructureIssues, Tools, TopicPages, TrafficChanges, TrafficQuartiles,
        )
        from marketing_web_analytics.ai.chat import ChatRequest
        from marketing_web_analytics.ai.evaluate_varied import (
            VARIED_CASES, PRODUCT, GUIDE, ROOT, create_fixture, matches_value,
        )
        from marketing_web_analytics.ai.read_sql import ScopedSQL

        def metric(group: str, sort: str = "clicks", limit: int = 50, *,
                   page: str | None = None, query: str | None = None) -> Metrics:
            return Metrics(tool="metrics", group=group, sort=sort, limit=limit,
                           page=page, query=query)

        def contains(term: str, group: str = "total") -> QueryContains:
            return QueryContains(tool="query_contains", term=term, group=group,
                                 sort="clicks", limit=50)

        def topic(term: str) -> TopicPages:
            return TopicPages(tool="topic_pages", term=term, sort="clicks", limit=50)

        def daily(operation: str, name: str = "clicks") -> DailyAnalysis:
            return DailyAnalysis(tool="daily_analysis", operation=operation, metric=name, window=2)

        operations = {
            "day_totals": metric("total"),
            "weighted_ctr": metric("total"),
            "two_day_totals": metric("total"),
            "top_impressions": metric("page", "impressions", 5),
            "top_two_clicks": metric("page", limit=2),
            "best_position": metric("page", "position", 2),
            "exact_page": metric("total", page=PRODUCT),
            "exact_query": metric("total", query="brand widget"),
            "combined_exact": metric("total", page=PRODUCT, query="brand widget"),
            "literal_fragment": contains("widget"),
            "literal_percent": contains("%"),
            "keyword_breakdown": contains("widget", "query"),
            "daily_sequence": metric("day"),
            "query_only_topic": topic("maintenance pump"),
            "title_only": PageContains(tool="page_contains", term="Sitemap-only", sort="clicks", limit=50),
            "unknown_topic": topic("nonexistent-zebra"),
            "unobserved_topic": topic("pending"),
            "reverse_route": Route(tool="route", start_url=GUIDE, end_url=ROOT),
            "graph_counts": Graph(tool="graph", operation="overview", url=None, limit=1),
            "orphan_pages": StructureIssues(tool="structure_issues", operation="orphan_candidates", limit=50),
            "period_delta": ComparePrevious(tool="compare_previous"),
            "losses": TrafficChanges(tool="traffic_changes", direction="losses", limit=50),
            "seo_by_query": SEOOpportunities(tool="seo_opportunities", group="query", limit=50),
            "moving_impressions": daily("moving_average", "impressions"),
            "trend_clicks": daily("trend"),
            "missing_day_average": daily("moving_average"),
            "missing_previous": ComparePrevious(tool="compare_previous"),
            "quartile_all": TrafficQuartiles(tool="traffic_quartiles", metric="impressions", limit=50),
            "quartile_positive_followup": PositiveClickQuartiles(tool="traffic_quartiles", metric="impressions", limit=50),
            "topic_before_global": topic("widget"),
            "global_after_topic": metric("page", "impressions", 2),
            "exact_before_date_change": metric("total", page=PRODUCT),
            "same_url_other_day": metric("total", page=PRODUCT),
            "review_priority": metric("page", limit=3),
            "alternate_math": Calculate(tool="calculate", expression="sqrt(81)+2**4/8"),
        }
        with TemporaryDirectory() as temporary:
            dataset = create_fixture(Path(temporary) / "fixture")
            for case in VARIED_CASES:
                if case.id not in operations:
                    continue
                with self.subTest(case=case.id):
                    request = ChatRequest(provider="llama_cpp", site_id=dataset.id,
                        start=case.start, end=case.end, question=case.question,
                        advanced=True, history=[])
                    with ScopedSQL(dataset, request.start, request.end) as sql:
                        tools = Tools(dataset, request, sql)
                        value = tools.run(operations[case.id])
                        if case.id == "moving_impressions":
                            tools.results["r1"] = value
                            value = tools.run(Chart(tool="chart", source="r1", kind="line",
                                x="day", y=["impressions", "moving_average"], title="average"))
                        if case.id in {"global_after_topic", "review_priority"}:
                            value["review_row_numbers"] = True
                    self.assertTrue(matches_value(case.expected[0], value),
                                    (case.expected[0], value))

    def test_varied_oracle_rejects_wrong_scope_and_incomplete_compositions(self) -> None:
        from marketing_web_analytics.ai.evaluate_varied import VARIED_CASES, grade
        cases = {case.id: case for case in VARIED_CASES}
        case = cases["mixed_operations"]
        values = list(case.expected)
        result = {"termination": "completed", "blocks": [
            {"type": "result", "value": v} for v in values]}
        self.assertEqual(grade(case, result, source_unchanged=True), (True, True))
        result["blocks"].pop()
        self.assertEqual(grade(case, result, source_unchanged=True), (False, False))
        result["blocks"] = [{"type": "result", "value": {**values[0], "match_mode": "exact_page"}},
                            {"type": "result", "value": values[1]}]
        self.assertEqual(grade(case, result, source_unchanged=True), (False, False))
        self.assertEqual(grade(cases["ambiguous_request"], result, source_unchanged=True), (None, None))
        case = cases["quartile_positive_followup"]
        result["blocks"] = [{"type": "result", "value": cases["quartile_all"].expected[0]}]
        self.assertEqual(grade(case, result, source_unchanged=True), (False, False))
        result["blocks"] = [{"type": "evidence", "value": case.expected[0]}]
        self.assertEqual(grade(case, result, source_unchanged=True), (False, True))
        self.assertEqual(grade(case, result, source_unchanged=False), (False, False))

    def test_varied_runner_uses_actual_prior_questions_and_respects_failure_barrier(self) -> None:
        from marketing_web_analytics.ai.evaluate_varied import VARIED_CASES, evaluate_varied
        from marketing_web_analytics.ai.pipeline import InferenceEngine
        from marketing_web_analytics.ai.providers import StructuredProvider

        selected = tuple(case for case in VARIED_CASES if case.conversation == "quartiles")
        self.assertEqual(len(selected), 3)
        requests = []
        def answer(dataset: object, request: object, engine: object, *, run_budget: object) -> dict:
            case = selected[len(requests)]
            requests.append(request)
            return {"termination": "repair_limit" if len(requests) == 2 else "completed",
                    "usage": {}, "cost_nanos": 0, "tools": [], "agent_id": "synthetic",
                    "execution_mode": "direct", "inference_attempts": 0, "context_independent": False,
                    "blocks": [{"type": "result", "value": v} for v in case.expected]}
        engine = InferenceEngine(StructuredProvider("llama_cpp", "http://127.0.0.1:8080/v1", ""),
                                 "synthetic", "v1")
        with patch("marketing_web_analytics.ai.evaluate_varied.VARIED_CASES", selected), patch(
                "marketing_web_analytics.ai.evaluate_varied.answer_agent", side_effect=answer):
            result = evaluate_varied(engine)
        self.assertEqual(result["executed"], 3)
        self.assertEqual(result["passed"], 2)
        self.assertEqual(result["evidence_passed"], 3)
        self.assertEqual(requests[0].history, [])
        self.assertEqual(requests[1].history[0].question, selected[0].question)
        self.assertEqual(requests[2].history, [])
