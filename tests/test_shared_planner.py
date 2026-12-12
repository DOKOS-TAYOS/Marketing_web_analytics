"""Synthetic tests of the common analytical planner; no provider network calls."""

import importlib.util
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

OPTIONAL = all(importlib.util.find_spec(m) is not None
               for m in ("fastapi", "httpx", "pydantic"))


@unittest.skipUnless(OPTIONAL, "Install server and ai extras")
class SharedPlannerTests(unittest.TestCase):
    def setUp(self) -> None:
        from marketing_web_analytics.ai.pipeline import InferenceEngine
        from marketing_web_analytics.ai.providers import StructuredProvider
        from marketing_web_analytics.ai.usage import Rates, UsageLedger

        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.engine = InferenceEngine(
            StructuredProvider("openai", "https://api.openai.com/v1", "synthetic-key"),
            "synthetic", "v1", ledger=UsageLedger(Path(self.temp.name) / "usage.sqlite"),
            rates=Rates(100, 500), monthly_limit=100_000_000, per_call_limit=10_000_000,
        )

    def test_strict_cloud_schema_requires_every_field(self) -> None:
        from marketing_web_analytics.ai.agent import CloudPlanStep

        schema = CloudPlanStep.model_json_schema()
        for value in [schema, *schema["$defs"].values()]:
            if value.get("type") == "object":
                self.assertEqual(set(value["required"]), set(value["properties"]))
                self.assertIs(value["additionalProperties"], False)
        self.assertIn("ComparePrevious", schema["$defs"])
        self.assertNotIn("SQL", schema["$defs"])

    def test_all_twenty_common_and_specialized_cases_use_one_cloud_call_each(self) -> None:
        from marketing_web_analytics.ai.agent import CloudPlanStep
        from marketing_web_analytics.ai.evaluate_agent import evaluate
        from marketing_web_analytics.ai.providers import StructuredProvider, Usage

        rank = {"tool": "top_queries", "sort": "clicks", "page": None, "query": None, "limit": 10}
        steps = [
            ({"tool": "site_totals", "page": None, "query": None}, "table", "es"),
            (rank, "table", "en"),
            ({**rank, "tool": "top_pages", "limit": 1}, "text", "es"),
            (rank, "bar", "es"),
            ({"tool": "route", "start_url": "https://example.com/",
              "end_url": "https://example.com/guide"}, "auto", "es"),
            ({"tool": "calculate", "expression": "sqrt(16)+2**3/4"}, "table", "es"),
            ({"tool": "unsupported"}, "auto", "es"),
            ({"tool": "unsupported"}, "auto", "es"),
            ({"tool": "query_contains", "term": "product", "group": "total",
              "sort": "clicks", "limit": 1}, "table", "es"),
            ({**rank, "tool": "daily_series", "limit": 366}, "table", "es"),
            ({"tool": "page_contains", "term": "Products", "sort": "clicks", "limit": 10}, "table", "es"),
            ({"tool": "graph", "operation": "degrees", "url": None, "limit": 1}, "table", "es"),
            ({"tool": "graph", "operation": "overview", "url": None, "limit": 1}, "table", "es"),
            ({"tool": "compare_previous"}, "table", "es"),
            ({"tool": "traffic_changes", "direction": "gains", "limit": 10}, "table", "es"),
            ({"tool": "seo_opportunities", "group": "page", "limit": 10}, "table", "es"),
            ({"tool": "structure_issues", "operation": "broken_links", "limit": 10}, "table", "es"),
            ({"tool": "structure_issues", "operation": "orphan_candidates", "limit": 10}, "table", "es"),
            ({"tool": "daily_analysis", "operation": "trend", "metric": "clicks", "window": 7}, "table", "es"),
            ({"tool": "daily_analysis", "operation": "moving_average",
              "metric": "clicks", "window": 2}, "line", "es"),
        ]
        responses = [(CloudPlanStep.model_validate({
            "step": step, "presentation": presentation, "language": language, "interpret": False,
        }), Usage(10, 5, 0)) for step, presentation, language in steps]
        with patch.object(StructuredProvider, "generate", side_effect=responses) as generate:
            result = evaluate(self.engine, specialized=True, allow_cloud=True, max_cost_nanos=100_000_000)
        self.assertEqual(result["passed"], 20, result)
        self.assertEqual(result["inference_attempts"], 20)
        self.assertEqual(generate.call_count, 20)
        self.assertTrue(all(c["source_unchanged"] for c in result["cases"]))
        self.assertTrue(all(c["execution_mode"] == "direct" for c in result["cases"]))
        self.assertEqual(result["evaluation_committed_nanos"], 20 * 3500)
        self.assertEqual(self.engine.ledger.summary()["settled_nanos"], 20 * 3500)

    def test_cloud_review_has_two_calls_and_no_stale_topic(self) -> None:
        from marketing_web_analytics.ai.agent import CloudPlanStep
        from marketing_web_analytics.ai.evaluate_agent import RELIABILITY_CASES, evaluate
        from marketing_web_analytics.ai.providers import StructuredProvider, Usage
        from marketing_web_analytics.ai.seo_review import PageReviewStep

        selected = tuple(case for case in RELIABILITY_CASES if case[0] == "global_after_topic")
        captured = []

        def generate(model, prompt):
            captured.append(prompt)
            if prompt.schema is CloudPlanStep:
                return CloudPlanStep.model_validate({
                    "step": {"tool": "page_analysis", "subject": "topic", "term": "Products",
                             "metric": "clicks", "limit": 1, "goal": "report"},
                    "presentation": "table", "language": "es", "interpret": False,
                }), Usage(10, 5, 0)
            self.assertIs(prompt.schema, PageReviewStep)
            return PageReviewStep.model_validate({"step": {
                "priority_row": 1, "actions": [{"row": 1, "check": "query_intent"}],
            }}), Usage(10, 5, 0)

        with patch("marketing_web_analytics.ai.evaluate_agent.RELIABILITY_CASES", selected), patch.object(
                StructuredProvider, "generate", side_effect=generate):
            result = evaluate(self.engine, reliability=True, allow_cloud=True, max_cost_nanos=10_000_000)
        self.assertEqual(result["passed"], 1, result)
        self.assertEqual(result["inference_attempts"], 2)
        self.assertEqual(captured[0].data["history"], [])
        self.assertNotIn("history", captured[1].data)
        self.assertEqual(captured[1].data["operation"]["sort"], "impressions")
        self.assertEqual(captured[1].data["review_rows"], [1, 2, 3])
        self.assertEqual(result["evaluation_committed_nanos"], 7000)

    def test_paid_evaluation_requires_explicit_consent_and_respects_budget(self) -> None:
        from marketing_web_analytics.ai.evaluate_agent import evaluate
        from marketing_web_analytics.ai.providers import StructuredProvider

        with patch.object(StructuredProvider, "generate") as generate:
            with self.assertRaises(ValueError):
                evaluate(self.engine, max_cost_nanos=100_000_000)
            with self.assertRaises(ValueError):
                evaluate(self.engine, allow_cloud=True)
            result = evaluate(self.engine, allow_cloud=True, max_cost_nanos=1)
        generate.assert_not_called()
        self.assertEqual(result["passed"], 0)
        self.assertEqual(result["cases"][0]["error"], "budget_limit")
        self.assertEqual(result["evaluation_committed_nanos"], 0)

    def test_parent_budget_keeps_unknown_reservations_and_limits_next_answer(self) -> None:
        from marketing_web_analytics.ai.pipeline import RunBudget
        from marketing_web_analytics.ai.usage import BudgetExceeded

        parent = RunBudget(10)
        first = RunBudget(8, parent=parent)
        first.check(6)
        first.hold(6)
        first.settle(6, None)
        self.assertEqual(parent.committed, 6)
        second = RunBudget(8, parent=parent)
        with self.assertRaises(BudgetExceeded):
            second.check(5)
        second.check(4)
        second.hold(4)
        second.settle(4, 2)
        self.assertEqual(parent.committed, 8)
        self.assertEqual(second.committed, 2)

    def test_positive_click_followup_uses_current_dates_and_no_model(self) -> None:
        from marketing_web_analytics.ai.agent import answer_agent, _positive_quartile_plan
        from marketing_web_analytics.ai.chat import ChatHistoryTurn, ChatRequest
        from marketing_web_analytics.ai.pipeline import InferenceEngine
        from marketing_web_analytics.ai.providers import StructuredProvider
        from marketing_web_analytics.analytics import store_day
        from marketing_web_analytics.demo import create_demo
        from marketing_web_analytics.gsc import SearchDay, SearchRow
        from marketing_web_analytics.server.settings import Dataset

        root = Path(self.temp.name) / "demo"
        create_demo(root)
        dataset = Dataset("demo", "Demo", root / "graph.json",
                          root / "analytics.sqlite", "sc-domain:example.com")
        day = date(2026, 11, 3)
        store_day(dataset.database, SearchDay(dataset.property, day, (
            SearchRow("https://example.com/a", "first", 1, 10, 2.0),
            SearchRow("https://example.com/b", "first", 4, 20, 2.0),
            SearchRow("https://example.com/c", "first", 8, 40, 2.0),
            SearchRow("https://example.com/d", "first", 0, 100, 2.0),
        ), 1, "visible_exhausted"))
        prior = ChatHistoryTurn(question="Hazme un cuartil de las páginas más visitadas de Demo",
                                start=date(2026, 11, 2), end=date(2026, 11, 2))
        local = InferenceEngine(StructuredProvider("llama_cpp", "http://127.0.0.1:8080/v1", ""),
                                "synthetic", "v1")
        for engine in (local, self.engine):
            cloud = engine.provider.kind == "openai"
            request = ChatRequest(provider=engine.provider.kind, site_id=dataset.id,
                                  start=day, end=day, question="Vale, hazlo solo de las que sí tienen clics",
                                  advanced=True, allow_cloud=cloud, allow_cloud_results=cloud,
                                  history=[ChatHistoryTurn(question="Páginas relacionadas con Products"), prior])
            with self.subTest(provider=engine.provider.kind), patch.object(
                    StructuredProvider, "generate") as generate:
                result = answer_agent(dataset, request, engine)
                generate.assert_not_called()
            self.assertEqual(result["termination"], "completed")
            self.assertEqual(result["inference_attempts"], 0)
            self.assertFalse(result["context_independent"])
            value = result["blocks"][1]["value"]
            self.assertEqual(value["population_filter"], "positive_clicks")
            self.assertEqual(value["population_pages"], 3)
            self.assertEqual(value["quartiles"], {"q1": 2.5, "q2": 4, "q3": 6.0})
            self.assertEqual(value["rows"], [["https://example.com/c", 8, 40]])
            for history in ([], [prior, ChatHistoryTurn(question="Páginas relacionadas con Products")],
                            [ChatHistoryTurn(question="Hazme un cuartil de las páginas más visitadas de Products")]):
                self.assertIsNone(_positive_quartile_plan(dataset, request.model_copy(update={"history": history})))
            explicit = request.model_copy(update={
                "question": "Calcula los cuartiles de clics de las páginas con clics positivos", "history": []})
            with patch.object(StructuredProvider, "generate") as generate:
                self.assertEqual(answer_agent(dataset, explicit, engine)["blocks"][1]["value"], value)
                generate.assert_not_called()
        self.assertEqual(self.engine.ledger.summary()["requests"], 0)

    def test_cloud_specialist_cannot_invent_previous_period(self) -> None:
        from marketing_web_analytics.ai.agent import CloudPlanStep, _direct_step
        from marketing_web_analytics.ai.chat import ChatRequest

        plan = CloudPlanStep.model_validate({
            "step": {"tool": "compare_previous"}, "presentation": "table",
            "language": "es", "interpret": False,
        })
        request = ChatRequest(provider="openai", site_id="synthetic", start=date(2026, 11, 2),
                              end=date(2026, 11, 2), question="Muestra los clics del día seleccionado.",
                              advanced=True, allow_cloud=True, allow_cloud_results=True)
        self.assertIsNone(_direct_step(plan, request))
        self.assertIsNotNone(_direct_step(plan, request.model_copy(update={
            "question": "Compara los clics con el periodo anterior de igual duración.",
        })))


if __name__ == "__main__":
    unittest.main()
