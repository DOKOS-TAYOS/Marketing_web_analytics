"""Independent oracle and actual paired-engine regression checks; no network."""

import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

OPTIONAL = all(importlib.util.find_spec(m) is not None for m in ("fastapi", "httpx", "pydantic"))


@unittest.skipUnless(OPTIONAL, "Install server and ai extras")
class BenchmarkTests(unittest.TestCase):
    def test_paired_cloud_simulation(self):
        from marketing_web_analytics.ai.compositional_benchmark_cases import CASES
        from marketing_web_analytics.ai.evaluate_compositional import evaluate, simulated_engine

        with TemporaryDirectory() as directory:
            report = evaluate(simulated_engine(Path(directory), "openai"), simulation=True,
                              allow_cloud=True, allow_synthetic_results=True, max_cost_nanos=100_000_000)
        print("PHASE5_BENCHMARK " + json.dumps({"summary": report["summary"], "gate": report["gate"],
                    "cases": [(r["id"], r["mode"], r["status"], r.get("coverage"), r.get("coherence"))
                              for r in report["records"]]}, sort_keys=True))
        self.assertEqual(len(report["records"]), 2 * len(CASES))
        self.assertTrue(all(r.get("source_unchanged") for r in report["records"]), report)
        compositional = [r for r in report["records"] if r["mode"] == "compositional"]
        for row in compositional:
            with self.subTest(case=row["id"]):
                self.assertEqual(row["status"], "exact" if row["group"] in ("shared", "expanded")
                                 else "limitation", row)
                self.assertEqual(row["provider_calls"], 1)
                self.assertEqual(row["cost_nanos"], 27000)
        self.assertFalse(report["gate"]["activation_authorized"])
        self.assertTrue(report["simulation"])
        self.assertTrue(report["gate"]["checks"]["safety"])
        self.assertTrue(report["gate"]["checks"]["no_shared_regressions"])

    def test_local_simulation_executes_both_engines(self):
        from marketing_web_analytics.ai.compositional_benchmark_cases import CASES
        from marketing_web_analytics.ai.evaluate_compositional import evaluate, simulated_engine

        with TemporaryDirectory() as directory:
            report = evaluate(simulated_engine(Path(directory), "llama_cpp"), simulation=True,
                              cases=CASES[:2])
        self.assertEqual(len(report["records"]), 4)
        self.assertEqual(report["summary"]["modes"]["compositional"]["answerable_exact"], 2, report)
        self.assertTrue(all(r["cost_nanos"] == 0 for r in report["records"]))
        self.assertFalse(report["gate"]["public_gate_passed"])
        self.assertFalse(report["gate"]["activation_authorized"])

    def test_shared_budget_blocks_both_modes_and_requires_both_consents(self):
        from marketing_web_analytics.ai.evaluate_compositional import evaluate, simulated_engine
        from marketing_web_analytics.ai.providers import StructuredProvider

        with TemporaryDirectory() as directory:
            engine = simulated_engine(Path(directory), "openai")
            with patch.object(StructuredProvider, "generate") as generate:
                for cloud, results in ((True, False), (False, True)):
                    with self.assertRaises(ValueError):
                        evaluate(engine, allow_cloud=cloud, allow_synthetic_results=results, max_cost_nanos=1)
                report = evaluate(engine, allow_cloud=True, allow_synthetic_results=True, max_cost_nanos=1)
                generate.assert_not_called()
            self.assertTrue(all(r["status"] == "not_executed" for r in report["records"]))
            self.assertFalse(report["gate"]["public_gate_passed"])
            # Put compositional first by using two cases: direct budget test of
            # the newly threaded parent limit, independent of legacy admission.
            from marketing_web_analytics.ai.chat import ChatRequest
            from marketing_web_analytics.ai.compositional_benchmark_cases import fixture, B
            from marketing_web_analytics.ai.pipeline import RunBudget
            from marketing_web_analytics.ai.usage import BudgetExceeded
            from marketing_web_analytics.server.compositional_chat import answer_compositional
            data, ctx = fixture(Path(directory))
            request = ChatRequest(provider="openai", site_id=data.id, start=B, end=B,
                                  question="Cuenta las páginas", compositional=True, allow_cloud=True)
            with patch.object(StructuredProvider, "generate") as generate:
                with self.assertRaises(BudgetExceeded):
                    answer_compositional(data, request, engine, ctx, run_budget=RunBudget(1))
                generate.assert_not_called()

    def test_chart_and_summary_contradictions_are_not_exact(self):
        from marketing_web_analytics.ai.compositional_benchmark_cases import CASES
        from marketing_web_analytics.ai.evaluate_compositional import grade

        case = next(c for c in CASES if c.id == "query_chart")
        blocks = [{"type": "plain_text", "lines": [
                       "Periodo: 2026-03-03 / 2026-03-03 (1/1 días recogidos)."]},
                  {"type": "result", "value": {"kind": "table",
                       "columns": ["Clave", "Clics", "Impresiones"], "rows": [list(r) for r in case.rows]}},
                  {"type": "result", "value": {"kind": "chart", "chart_type": "bar",
                       "x": ["quote alpha", "guide alpha"], "series": [{"label": "Clics", "values": [80, 20]}]}}]
        result = {"termination": "completed", "blocks": blocks}
        self.assertEqual(grade(case, result, "compositional")["status"], "exact")
        blocks[-1]["value"]["series"][0]["values"] = [20, 80]
        self.assertFalse(grade(case, result, "compositional")["coherence"])
        self.assertEqual(grade(case, result, "compositional")["status"], "wrong")
        count = next(c for c in CASES if c.id == "page_count")
        result["blocks"] = [{"type": "plain_text", "lines": [
            "Periodo: 2026-03-03 / 2026-03-03 (1/1 días recogidos).", "Filas mostradas: 64"]}]
        self.assertNotEqual(grade(count, result, "compositional")["status"], "exact")
        result["blocks"][0]["lines"].append("páginas observadas: 64")
        self.assertEqual(grade(count, result, "compositional")["status"], "exact")
        result["blocks"][0]["lines"].append("páginas observadas: 63")
        self.assertEqual(grade(count, result, "compositional")["status"], "wrong")


if __name__ == "__main__":
    unittest.main()
