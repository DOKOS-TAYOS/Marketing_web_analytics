"""Semantic classification and cached document search, using mock inference."""

import importlib.util
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

OPTIONAL = all(importlib.util.find_spec(m) is not None for m in ("pydantic", "httpx"))


@unittest.skipUnless(OPTIONAL, "Install AI dependencies")
class SemanticTests(unittest.TestCase):
    def test_incremental_labels_and_invalid_cache(self):
        from marketing_web_analytics.ai.cache import InferenceCache
        from marketing_web_analytics.ai.pipeline import InferenceEngine
        from marketing_web_analytics.ai.providers import StructuredProvider, Usage
        from marketing_web_analytics.intelligence.semantic import LabelStore, LabelBatch, LabelItem, classify_terms
        from marketing_web_analytics.intelligence.taxonomy import Taxonomy, Category

        with TemporaryDirectory() as directory:
            root = Path(directory)
            taxonomy = Taxonomy("v1", "hash", (Category("ai", "technology", "AI", ("ai",)),))
            provider = StructuredProvider("llama_cpp", "http://127.0.0.1:8080/v1", "")
            engine = InferenceEngine(provider, "model", "revision", InferenceCache(root / "cache.sqlite"))
            store = LabelStore(root / "labels.sqlite")
            invalid = LabelBatch(items=[LabelItem(index=0, labels=["not-allowed"])])
            valid = LabelBatch(items=[LabelItem(index=0, labels=["ai"])])
            with patch.object(StructuredProvider, "generate", side_effect=[
                    (invalid, Usage(10, 5)), (valid, Usage(10, 5)),
                    (LabelBatch(items=[LabelItem(index=0, labels=[])]), Usage(10, 5))]) as generate:
                with self.assertRaises(ValueError):
                    classify_terms("site", ["AI", "AI"], taxonomy, engine, store)
                first = classify_terms("site", ["AI", "AI"], taxonomy, engine, store)
                self.assertEqual(first["classified"], 1)
                self.assertEqual(first["model_calls"], 1)
                second = classify_terms("site", ["AI", "other"], taxonomy, engine, store)
                self.assertEqual(second["reused"], 1)
                self.assertEqual(second["classified"], 1)
                self.assertEqual(generate.call_count, 3)
                third = classify_terms("site", ["AI", "other"], taxonomy, engine, store)
                self.assertEqual(third["model_calls"], 0)
                self.assertEqual(third["reused"], 2)

    def test_adaptive_batches_and_cumulative_progress(self) -> None:
        from marketing_web_analytics.ai.pipeline import InferenceEngine
        from marketing_web_analytics.ai.providers import ProviderError, StructuredProvider, Usage
        from marketing_web_analytics.intelligence.semantic import LabelStore, LabelBatch, LabelItem, classify_terms
        from marketing_web_analytics.intelligence.taxonomy import Taxonomy, Category

        with TemporaryDirectory() as directory:
            taxonomy = Taxonomy("v1", "hash", (Category("ai", "technology", "AI", ("ai",)),))
            provider = StructuredProvider("llama_cpp", "http://127.0.0.1:8080/v1", "")
            engine = InferenceEngine(provider, "model", "revision")
            store = LabelStore(Path(directory) / "labels.sqlite")
            terms = [f"AI term {i}" for i in range(15)]
            progress = []
            def generate(model: str, request: object) -> tuple:
                batch = request.data["terms"]
                if len(batch) > 6:
                    raise ProviderError("truncated", code="incomplete")
                return LabelBatch(items=[LabelItem(index=item["index"], labels=["ai"])
                                         for item in batch]), Usage(10, 5)
            with patch.object(StructuredProvider, "generate", side_effect=generate):
                first = classify_terms("demo", terms, taxonomy, engine, store, max_new=12,
                                       checkpoint=lambda done, total: progress.append((done, total)))
                self.assertEqual(first["classified"], 12)
                self.assertEqual(first["remaining"], 3)
                self.assertEqual(first["stopped"], "term_limit")
                self.assertEqual(first["failed_batches"], 1)
                self.assertEqual(first["batch_size"], 6)
                self.assertEqual(progress[-1], (12, 15))
                progress.clear()
                second = classify_terms("demo", terms, taxonomy, engine, store,
                                        checkpoint=lambda done, total: progress.append((done, total)))
                self.assertEqual(second["reused"], 12)
                self.assertEqual(second["classified"], 3)
                self.assertEqual(progress[0], (12, 15))
                self.assertEqual(progress[-1], (15, 15))
                self.assertIsNone(second["stopped"])

    def test_larger_configured_batch_and_separate_output_cap(self) -> None:
        from marketing_web_analytics.ai.pipeline import InferenceEngine
        from marketing_web_analytics.ai.providers import StructuredProvider, Usage
        from marketing_web_analytics.intelligence.semantic import LabelStore, LabelBatch, LabelItem, classify_terms
        from marketing_web_analytics.intelligence.taxonomy import Taxonomy, Category

        with TemporaryDirectory() as directory:
            taxonomy = Taxonomy("v1", "hash", (Category("ai", "technology", "AI", ("ai",)),))
            provider = StructuredProvider("llama_cpp", "http://127.0.0.1:8080/v1", "",
                                          max_output_tokens=8192)
            terms = [f"AI term {i}" for i in range(120)]
            def generate(instance: StructuredProvider, model: str, request: object) -> tuple:
                return LabelBatch(items=[LabelItem(index=item["index"], labels=["ai"])
                                         for item in request.data["terms"]]), Usage(10, 5)
            root = Path(directory)
            baseline = InferenceEngine(provider, "model", "revision")
            optimized = InferenceEngine(provider, "model", "revision",
                                        classification_batch_size=24,
                                        classification_max_output_tokens=4096)
            with patch.object(StructuredProvider, "generate", autospec=True, side_effect=generate) as calls:
                first = classify_terms("demo", terms, taxonomy, baseline, LabelStore(root / "before.sqlite"))
                self.assertEqual(calls.call_count, 10)
                calls.reset_mock()
                after_store = LabelStore(root / "after.sqlite")
                second = classify_terms("demo", terms, taxonomy, optimized, after_store)
                self.assertEqual(calls.call_count, 5)
                self.assertTrue(all(call.args[0].max_output_tokens == 4096 for call in calls.call_args_list))
                self.assertEqual(second["classified"], first["classified"])
                self.assertEqual(LabelStore(root / "before.sqlite").get(first["scope"], terms),
                                 after_store.get(second["scope"], terms))
            self.assertEqual(provider.max_output_tokens, 8192)

    def test_document_search_only_registered_and_no_document_transfer(self):
        from datetime import date
        from marketing_web_analytics.ai.chat import ChatPlan, ChatRequest, answer
        from marketing_web_analytics.ai.pipeline import InferenceEngine
        from marketing_web_analytics.ai.providers import StructuredProvider, Usage
        from marketing_web_analytics.graph import Page, build_graph, write_snapshot
        from marketing_web_analytics.intelligence.content import Document
        from marketing_web_analytics.intelligence.documents import DocumentStore
        from marketing_web_analytics.server.settings import Dataset

        with TemporaryDirectory() as directory:
            root = Path(directory)
            url = "https://example.com/"
            graph = root / "graph.json"
            write_snapshot(graph, build_graph(url, "current", [Page(url, 200)], []))
            dataset = Dataset("demo", "Demo", graph, None, None)
            store = DocumentStore(root / "docs.sqlite")
            for site, crawl, target, content in (
                ("demo", "current", url, "solar product registered"),
                ("demo", "current", url+"unknown", "solar not registered"),
                ("other", "current", url, "solar other dataset"),
            ):
                store.put(Document(site, crawl, target, "date", "hash", content, False))
            provider = StructuredProvider("llama_cpp", "http://127.0.0.1:8080/v1", "")
            engine = InferenceEngine(provider, "model", "revision")
            req = ChatRequest(provider="llama_cpp", site_id="demo", start=date(2026, 11, 1),
                              end=date(2026, 11, 1), question="Find solar in documents")
            plan = ChatPlan(operation="search_content", group="total", sort="clicks",
                            page=None, query="solar", limit=20)
            with patch.object(StructuredProvider, "generate", return_value=(plan, Usage(10, 5))) as generate:
                result = answer(dataset, req, engine, store)
                self.assertEqual(len(result["data"]["documents"]), 1)
                self.assertIn("registered", result["data"]["documents"][0]["excerpt"])
                self.assertNotIn("registered", str(generate.call_args.args[1].data))
                self.assertEqual(generate.call_count, 1)


    def test_job_budget_prevents_paid_call_and_preserves_partial_labels(self):
        from marketing_web_analytics.ai.pipeline import InferenceEngine
        from marketing_web_analytics.ai.providers import StructuredProvider, Usage
        from marketing_web_analytics.ai.usage import UsageLedger, Rates
        from marketing_web_analytics.intelligence.semantic import LabelStore, LabelBatch, LabelItem, classify_terms
        from marketing_web_analytics.intelligence.taxonomy import Taxonomy, Category

        with TemporaryDirectory() as directory:
            root = Path(directory)
            taxonomy = Taxonomy("v1", "hash", (Category("ai", "technology", "AI", ("ai",)),))
            provider = StructuredProvider("openai", "https://api.openai.com/v1", "synthetic")
            ledger = UsageLedger(root / "ledger.sqlite")
            engine = InferenceEngine(provider, "model", "revision", ledger=ledger,
                                     rates=Rates(100, 500), monthly_limit=100_000_000,
                                     per_call_limit=10_000_000)
            store = LabelStore(root / "labels.sqlite")
            terms = ["term " + str(i) for i in range(13)]
            value = LabelBatch(items=[LabelItem(index=i, labels=["ai"]) for i in range(12)])
            with patch.object(StructuredProvider, "generate", return_value=(value, Usage(10, 5))) as generate:
                zero = classify_terms("demo", terms, taxonomy, engine, store,
                                      allow_cloud=True, max_cost_nanos=0)
                self.assertEqual(zero["stopped"], "budget_limit")
                self.assertEqual(zero["classified"], 0)
                generate.assert_not_called()
                first = classify_terms("demo", terms[:12], taxonomy, engine, store,
                                       allow_cloud=True, max_cost_nanos=10_000_000)
                self.assertEqual(first["classified"], 12)
                self.assertEqual(first["committed_nanos"], 3500)
                next_run = classify_terms("demo", terms, taxonomy, engine, store,
                                          allow_cloud=True, max_cost_nanos=0)
                self.assertEqual(next_run["reused"], 12)
                self.assertEqual(next_run["remaining"], 1)
                self.assertEqual(generate.call_count, 1)
                self.assertEqual(ledger.summary()["settled_nanos"], 3500)
