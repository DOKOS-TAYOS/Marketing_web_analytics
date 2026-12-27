"""Independent regressions for archived analytical follow-up findings."""

import importlib.util
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

OPTIONAL = all(
    importlib.util.find_spec(m) is not None for m in ("fastapi", "httpx", "pydantic")
)

FIRST = date(2026, 1, 1)


@unittest.skipUnless(OPTIONAL, "Install the server and ai extras")
class AnalyticsFollowupFixTests(unittest.TestCase):
    def test_query_metric_filter_is_separate_from_page_population(self) -> None:
        from marketing_web_analytics.ai.chat import ChatRequest
        from marketing_web_analytics.server.analytical_plan import CompiledPlan
        from marketing_web_analytics.server.compositional_chat import (
            CompositionalIntent,
            _compile,
        )

        query = "Show queries with at least 61 impressions ranked by CTR."
        intent = CompositionalIntent.model_validate(
            {
                "intent": {
                    "operation": "rank",
                    "entity": "query",
                    "metric": "ctr",
                    "limit": 10,
                    "offset": 0,
                    "population": [[{"filter": "min_impressions", "value": 61}]],
                    "query_categories_all": [],
                }
            },
            strict=True,
        )
        request = ChatRequest(
            provider="llama_cpp",
            site_id="demo",
            start=FIRST,
            end=FIRST,
            question=query,
            compositional=True,
        )
        compiled, presentation = _compile(intent, request, None)
        self.assertIsInstance(compiled, CompiledPlan)
        self.assertEqual(compiled.plan.any_of[0].min_impressions, None)
        self.assertEqual(compiled.plan.query_min_impressions, 61)
        self.assertEqual(presentation["query_min_impressions"], 61)

        page_scoped = ChatRequest(
            provider="llama_cpp",
            site_id="demo",
            start=FIRST,
            end=FIRST,
            question="Rank queries from pages with at least 61 impressions by CTR.",
            compositional=True,
        )
        page_compiled, _ = _compile(intent, page_scoped, None)
        self.assertIsInstance(page_compiled, CompiledPlan)
        self.assertEqual(page_compiled.plan.any_of[0].min_impressions, 61)
        self.assertIsNone(page_compiled.plan.query_min_impressions)

    def test_evaluator_projects_visible_ctr_and_weighted_position_labels(self) -> None:
        from marketing_web_analytics.ai.evaluate_compositional import project

        table = {
            "columns": ["Query", "CTR (fraction)", "Weighted Position"],
            "rows": [["example term", 0.25, 4.5]],
        }
        self.assertEqual(
            project(table, ("Query", "CTR (fraction)", "Weighted Position")),
            [["example term", 0.25, 4.5]],
        )

    def test_legacy_engine_refuses_contradictory_metric_filters_pre_inference(
        self,
    ) -> None:
        from marketing_web_analytics.ai.chat import ChatRequest, answer
        from marketing_web_analytics.server.settings import Dataset

        with TemporaryDirectory() as directory:
            graph = Path(directory) / "graph.json"
            dataset = Dataset("demo", "Demo", graph, None, None)
            request = ChatRequest(
                provider="llama_cpp",
                site_id="demo",
                start=FIRST,
                end=FIRST,
                question="Count pages with at least 11 impressions and fewer than 4 impressions.",
            )

            class NeverInfer:
                model = "local-test-model"
                revision = "test"
                telemetry = None
                agent_timeout_seconds = 30
                provider = SimpleNamespace(kind="llama_cpp")

                def run(self, *args: object, **kwargs: object) -> object:
                    raise AssertionError("Contradictory request reached inference")

            result = answer(dataset, request, NeverInfer())
        self.assertEqual(result["termination"], "unsupported")
        self.assertEqual(result["decline_reason"], "population_contradictory")
        self.assertIsNone(result["data"])
        self.assertEqual(result["cost_nanos"], 0)

        from marketing_web_analytics.ai.agent import answer_agent

        agent_result = answer_agent(dataset, request, NeverInfer())
        self.assertEqual(agent_result["termination"], "no_evidence")
        self.assertEqual(agent_result["decline_reason"], "population_contradictory")
        self.assertEqual(agent_result["inference_attempts"], 0)


if __name__ == "__main__":
    unittest.main()
