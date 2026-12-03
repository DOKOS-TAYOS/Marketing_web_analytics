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
