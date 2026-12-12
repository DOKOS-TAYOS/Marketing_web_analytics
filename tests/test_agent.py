"""Adversarial and synthetic agent tests; no real inference or network."""
import hashlib
import importlib.util
import unittest
from contextlib import nullcontext
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from marketing_web_analytics.analytics import store_day
from marketing_web_analytics.demo import create_demo
from marketing_web_analytics.gsc import SearchDay, SearchRow

OPTIONAL = all(importlib.util.find_spec(m) is not None for m in ("fastapi", "httpx", "pydantic"))


@unittest.skipUnless(OPTIONAL, "Install server and ai extras")
class AgentTests(unittest.TestCase):
    def setUp(self) -> None:
        from marketing_web_analytics.server.settings import Dataset
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name) / "demo"
        create_demo(root)
        self.dataset = Dataset("demo","Demo",root/"graph.json",root/"analytics.sqlite",
                               "sc-domain:example.com")
        store_day(self.dataset.database, SearchDay("sc-domain:other.example",date(2026,11,2),
                  (SearchRow("https://other.example/","SECRET OTHER PROPERTY",999,1000,1.0),),
                  1,"visible_exhausted"))
        self.start = self.end = date(2026,11,2)

    def test_scoped_read_only_sql(self) -> None:
        from marketing_web_analytics.ai.read_sql import ScopedSQL
        before = hashlib.sha256(self.dataset.database.read_bytes()).digest()
        with ScopedSQL(self.dataset,self.start,self.end) as db:
            result = db.query("SELECT SUM(clicks) AS clicks, SUM(impressions) AS impressions FROM observations")
            self.assertEqual(result["rows"],[[15,310]])
            self.assertEqual(db.query("SELECT DISTINCT day FROM observations")["rows"],[["2026-11-02"]])
            self.assertEqual(db.query("WITH q AS (SELECT clicks FROM observations) SELECT SUM(clicks) FROM q")["rows"],[[15]])
            self.assertEqual(db.query("SELECT COUNT(*) FROM observations")["rows"],[[3]])
            for attack in (
                "SELECT * FROM observation",
                "SELECT * FROM sqlite_master",
                "SELECT * FROM sqlite_schema",
                "PRAGMA query_only=OFF",
                "ATTACH DATABASE ':memory:' AS other",
                "DELETE FROM observations",
                "UPDATE observations SET clicks=0",
                "CREATE TABLE x(a)",
                "SELECT 1; DROP TABLE observations",
                "SELECT load_extension('x')",
                "SELECT readfile('/etc/passwd')",
                "SELECT randomblob(999999999)",
                "WITH RECURSIVE q(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM q) SELECT * FROM q",
                "SELECT * FROM pragma_database_list",
                "SELECT 1 AS x, 2 AS x",
            ):
                with self.subTest(attack=attack), self.assertRaises(ValueError):
                    db.query(attack)
            self.assertEqual(db.query("SELECT SUM(clicks) FROM observations")["rows"],[[15]])
        self.assertEqual(hashlib.sha256(self.dataset.database.read_bytes()).digest(),before)

    def test_math_and_statistics(self) -> None:
        from marketing_web_analytics.ai.agent import calculate, Statistics, _stats
        self.assertAlmostEqual(calculate("sqrt(16)+2**3/4"),6)
        for attack in ("__import__('os')", "2**1000", "[1][0]", "(1).__class__", "1/0"):
            with self.subTest(attack=attack), self.assertRaises((ValueError,ArithmeticError)):
                calculate(attack)
        table={"kind":"table","columns":["x","y"],"rows":[[1,2],[2,4],[3,6],[4,None]]}
        regression=_stats(Statistics(tool="statistics",source="r1",x="x",y="y",
                                     operation="regression",window=2),table)
        self.assertAlmostEqual(dict(regression["rows"])["slope"],2)
        self.assertAlmostEqual(dict(regression["rows"])["r_squared"],1)
        self.assertEqual(dict(regression["rows"])["n"],3)
        table["has_next"]=True
        derived=_stats(Statistics(tool="statistics",source="r1",x="x",y=None,
                                  operation="histogram",window=2),table)
        self.assertTrue(derived["source_truncated"])

    def test_literal_keyword_metrics(self) -> None:
        from marketing_web_analytics.ai.agent import QueryContains, Tools
        from marketing_web_analytics.ai.chat import ChatRequest
        from marketing_web_analytics.ai.read_sql import ScopedSQL
        req = ChatRequest(provider="llama_cpp", site_id="demo", start=self.start, end=self.end,
                          question="Find example queries", advanced=True)
        with ScopedSQL(self.dataset, self.start, self.end) as db:
            tools = Tools(self.dataset, req, db)
            def lookup(term: str) -> dict:
                return tools.run(QueryContains(tool="query_contains", term=term, group="query",
                                                sort="clicks", limit=10))
            result = lookup("EXAMPLE")
            self.assertEqual([row[0] for row in result["rows"]],
                             ["example guide", "example product", "example unmatched"])
            self.assertFalse(lookup("%")["rows"])
            self.assertFalse(lookup("SECRET OTHER PROPERTY")["rows"])
            self.assertFalse(lookup("\' OR 1=1 --")["rows"])

    def test_graph_tools(self) -> None:
        from marketing_web_analytics.ai.agent import Graph, Route, SearchPages, Tools
        from marketing_web_analytics.ai.chat import ChatRequest
        from marketing_web_analytics.ai.read_sql import ScopedSQL
        req=ChatRequest(provider="llama_cpp",site_id="demo",start=self.start,end=self.end,
                        question="Graph",advanced=True)
        with ScopedSQL(self.dataset,self.start,self.end) as db:
            tools=Tools(self.dataset,req,db)
            pages=tools.run(SearchPages(tool="search_pages",term="products",limit=10))
            self.assertEqual(pages["rows"][0][0],"https://example.com/products")
            route=tools.run(Route(tool="route",start_url="https://example.com/",
                                  end_url="https://example.com/guide"))
            self.assertEqual(route["distance"],2)
            self.assertEqual(route["rows"][-1],[2,"https://example.com/guide"])
            neighborhood=tools.run(Graph(tool="graph",operation="neighborhood",
                                         url="https://example.com/products",limit=10))
            self.assertEqual(neighborhood["kind"],"diagram")
            self.assertIn("https://example.com/guide",neighborhood["nodes"])

    def test_agent_tool_chain_and_consent(self) -> None:
        from fastapi.testclient import TestClient
        from marketing_web_analytics.ai.agent import LocalPlanStep
        from marketing_web_analytics.ai.config import AIConfig, Profile
        from marketing_web_analytics.ai.providers import Usage
        from marketing_web_analytics.ai.usage import Rates
        from marketing_web_analytics.server.app import create_app
        from marketing_web_analytics.server.settings import Settings
        ai=AIConfig(Path(self.temp.name),(
            Profile("llama_cpp","synthetic","v1","http://127.0.0.1:8080/v1",""),
            Profile("openai","synthetic","v1","https://api.openai.com/v1","secret",512,60,Rates(100,500)),
        ),100_000_000,10_000_000,True)
        settings=Settings((self.dataset,),("testserver",),"operator","x"*24,ai)
        body={"provider":"llama_cpp","site_id":"demo","start":"2026-11-02","end":"2026-11-02",
              "question":"Plot query clicks","advanced":True,"allow_cloud":False}
        auth=("operator","x"*24)
        headers={"X-MWA-Request":"chat","Origin":"http://testserver"}
        steps=iter([
            {"tool":"sql","sql":"SELECT query,SUM(clicks) AS clicks FROM observations GROUP BY query ORDER BY clicks DESC"},
            {"tool":"chart","source":"r2","kind":"bar","x":"query","y":["clicks"],"title":"Clicks"},
            {"tool":"finish","blocks":[{"type":"markdown","content":"# Results"},
                                         {"type":"result","ref":"r3"},{"type":"result","ref":"r2"}]},
        ])
        captured=[]
        def generate(model,request):
            captured.append(request.data["results"].copy())
            if request.schema is LocalPlanStep:
                return LocalPlanStep.model_validate({"step":{"tool":"advanced"},
                    "presentation":"auto","language":"en"}),Usage(10,5)
            return request.schema.model_validate({"step":next(steps)}),Usage(10,5)
        with patch("marketing_web_analytics.ai.providers.StructuredProvider.generate",side_effect=generate):
            with TestClient(create_app(settings)) as client:
                denied=client.post("/api/v1/chat",json={**body,"provider":"openai","allow_cloud":True},
                                   auth=auth,headers=headers)
                self.assertEqual(denied.status_code,400)
                self.assertFalse(captured)
                response=client.post("/api/v1/chat",json=body,auth=auth,headers=headers)
                self.assertEqual(response.status_code,200,response.text)
                data=response.json()
                self.assertEqual(len(captured),4)
                self.assertEqual(data["execution_mode"],"agent")
                self.assertEqual(data["inference_attempts"],4)
                self.assertEqual(data["blocks"][1]["value"]["series"][0]["values"],[12,2,1])
                self.assertEqual(data["blocks"][2]["value"]["rows"][0],["example guide",12])
                self.assertEqual(data["usage"]["input_tokens"],40)
                self.assertEqual(data["cost_nanos"],0)
                self.assertNotIn("SECRET OTHER PROPERTY",str(captured))
                self.assertEqual(captured[2][0]["result"]["rows"][0],["example guide",12])

                with patch("marketing_web_analytics.ai.providers.StructuredProvider.generate",
                           return_value=(LocalPlanStep.model_validate({
                               "step":{"tool":"top_pages","sort":"clicks","page":None,
                                       "query":None,"limit":1},
                               "presentation":"text","language":"es"}),Usage(10,5))) as preset:
                    direct=client.post("/api/v1/chat",json={**body,"question":"¿Cuál es la página más visitada?"},
                                       auth=auth,headers=headers)
                self.assertEqual(direct.status_code,200,direct.text)
                data=direct.json()
                self.assertEqual(data["execution_mode"],"direct")
                self.assertEqual(data["inference_attempts"],1)
                self.assertEqual(preset.call_count,1)
                self.assertEqual([b["type"] for b in data["blocks"]],["markdown","evidence"])
                self.assertIn("https://example.com/guide",data["blocks"][0]["content"])

    def _run_steps(self, steps: list, *, local_plan: bool = False,
                   question: str = "SENSITIVE QUESTION SENTINEL",
                   history: bool = False, changed_dates: bool = False) -> tuple[dict, object, list]:
        from marketing_web_analytics.ai.agent import LocalPlanStep, SpecialistPresentation, answer_agent
        from marketing_web_analytics.ai.chat import ChatHistoryTurn, ChatRequest
        from marketing_web_analytics.ai.pipeline import InferenceEngine
        from marketing_web_analytics.ai.providers import StructuredProvider, Usage
        from marketing_web_analytics.telemetry import Telemetry

        telemetry = Telemetry(Path(self.temp.name) / "agent-events.sqlite")
        provider = StructuredProvider("llama_cpp", "http://127.0.0.1:8080/v1", "")
        engine = InferenceEngine(provider, "synthetic", "v2", telemetry=telemetry)
        request = ChatRequest(provider="llama_cpp", site_id="demo", start=self.start,
                              end=self.end, question=question, advanced=True,
                              history=[ChatHistoryTurn(question="Previous question", plan=None,
                                  start=date(2026,11,1) if changed_dates else None,
                                  end=date(2026,11,1) if changed_dates else None)] if history else [])
        responses = iter(steps)
        captured: list[dict] = []

        def generate(model: str, prompt: object) -> tuple:
            import copy
            captured.append({**copy.deepcopy(prompt.data), "_schema": prompt.schema.__name__,
                             "_definitions": list(prompt.schema.model_json_schema().get("$defs", {}))})
            self.assertIn("Return only the JSON", prompt.instructions)
            step = next(responses)
            if isinstance(step, Exception):
                raise step
            data = step if prompt.schema is LocalPlanStep or issubclass(
                prompt.schema, SpecialistPresentation) else {"step": step}
            return prompt.schema.model_validate(data), Usage(10, 5)

        # Existing tests target the general tool loop independently of the
        # new first-stage planner; the preset tests exercise real dispatch.
        planner = nullcontext() if local_plan else patch(
            "marketing_web_analytics.ai.agent._use_local_plan", return_value=False)
        with planner, patch.object(StructuredProvider, "generate", side_effect=generate):
            result = answer_agent(self.dataset, request, engine)
        return result, telemetry, captured

    def test_explicit_topic_rank_never_needs_model_or_stale_history(self) -> None:
        from marketing_web_analytics.server.data import aggregate
        root = "https://example.com/"
        store_day(self.dataset.database, SearchDay(self.dataset.property, self.start, (
            SearchRow(root + "guide", "gmao maintenance", 3, 10, 2.0),
            SearchRow(root + "guide", "other term", 9, 20, 2.0),
            SearchRow(root + "products", "gmao products", 5, 40, 3.0),
        ), 1, "visible_exhausted"))
        self.assertEqual(aggregate(self.dataset, self.start, self.end, "page",
                                   page="GMAO")["items"], [])
        self.assertEqual(aggregate(self.dataset, self.start, self.end, "page",
                                   query="GMAO")["items"], [])
        result, _, captured = self._run_steps([], local_plan=True, history=True,
                         question="Cual es la página del GMAO más visitada?")
        self.assertEqual(result["termination"], "completed")
        self.assertEqual(result["inference_attempts"], 0)
        self.assertTrue(result["context_independent"])
        self.assertFalse(captured)
        self.assertEqual(result["tools"][0]["tool"], "topic_pages")
        value = result["blocks"][1]["value"]
        self.assertEqual(value["rows"][0][:3], [root + "guide", 12, 30])
        self.assertTrue(value["has_next"])
        self.assertIn("máximo observado", result["blocks"][0]["content"])
        self.assertIn("12 clics", result["blocks"][0]["content"])
        result, _, captured = self._run_steps([], local_plan=True,
                         question="¿Qué páginas están relacionadas con el tema GMAO?")
        self.assertFalse(captured)
        self.assertEqual([row[0] for row in result["blocks"][1]["value"]["rows"]],
                         [root + "guide", root + "products"])

    def test_topic_filter_recovery_uses_existing_inference_only(self) -> None:
        root = "https://example.com/"
        store_day(self.dataset.database, SearchDay(self.dataset.property, self.start, (
            SearchRow(root + "guide", "mantenimiento industrial avanzado", 6, 10, 2.0),
            SearchRow(root + "products", "mantenimiento industrial software", 2, 20, 3.0),
        ), 1, "visible_exhausted"))
        bad_plan = {"step": {"tool": "top_pages", "sort": "clicks",
                             "page": "mantenimiento industrial", "query": None, "limit": 1},
                    "presentation": "auto", "language": "es"}
        result, _, captured = self._run_steps([bad_plan], local_plan=True,
                         question="¿Cuál es la página de mantenimiento industrial más visitada?")
        self.assertEqual(len(captured), 1)
        self.assertEqual(result["inference_attempts"], 1)
        self.assertEqual(result["tools"][0]["tool"], "topic_pages")
        self.assertEqual(result["blocks"][1]["value"]["rows"][0][:2], [root + "guide", 6])
        # Exact-filter questions are not silently expanded.
        result, _, captured = self._run_steps([bad_plan], local_plan=True,
                         question="Métricas de URL exacta mantenimiento industrial")
        self.assertEqual(len(captured), 1)
        self.assertEqual(result["tools"][0]["tool"], "metrics")
        self.assertEqual(result["blocks"][1]["value"]["rows"], [])
        self.assertEqual(result["blocks"][1]["value"]["match_mode"], "exact_page")
        self.assertIn("filtro exacto", result["blocks"][0]["content"])

    def test_topic_recognizer_does_not_override_other_analytical_intents(self) -> None:
        from marketing_web_analytics.ai.agent import _literal_topic_rank
        from marketing_web_analytics.ai.chat import ChatRequest
        for question in (
            "¿Cuál es la página de Demo más visitada?",
            "¿Cuál es la página del sitio más visitada?",
            "¿Cuál es la página de GMAO más visitada y compara periodos?",
            "¿Cuál es la página de GMAO más visitada en noviembre?",
            "¿Cuál es la página de https://example.com/guide más visitada?",
            "¿Cuál es la página de las anteriores más visitada?",
            "¿Cuál es la página de GMAO con menos clics?",
            "¿Cuál es la página de GMAO más visitada o la de ERP?",
        ):
            with self.subTest(question=question):
                request = ChatRequest(provider="llama_cpp", site_id="demo", start=self.start,
                                      end=self.end, question=question, advanced=True)
                self.assertIsNone(_literal_topic_rank(self.dataset, request))

    def _topic_comparison_data(self) -> list[list]:
        root = "https://example.com/"
        store_day(self.dataset.database, SearchDay(self.dataset.property, self.start, (
            SearchRow(root + "guide", "gmao maintenance", 10, 100, 4.0),
            SearchRow(root + "guide", "unrelated search", 2, 20, 2.0),
            SearchRow(root + "products", "gmao products", 5, 500, 7.0),
            SearchRow(root + "not-in-graph", "gmao software", 2, 200, 12.0),
            SearchRow(root + "other", "unrelated search", 100, 200, 2.0),
        ), 1, "visible_exhausted"))
        return [[root + "guide", 12, 120],
                [root + "products", 5, 500],
                [root + "not-in-graph", 2, 200]]

    def test_semantic_intent_and_interpretation_use_two_calls(self) -> None:
        expected = self._topic_comparison_data()
        before = hashlib.sha256(self.dataset.database.read_bytes()).digest()
        result, _, captured = self._run_steps([
            {"step": {"tool": "page_analysis", "subject": "topic", "term": "GMAO",
                      "metric": "clicks", "limit": 3, "goal": "seo"},
             "presentation": "auto", "language": "es", "interpret": True},
            {"priority_row": 2, "actions": [{"row": 2, "check": "snippet"}, {"row": 1, "check": "content"}]}],
            local_plan=True, history=True,
            question="Compara las tres páginas de GMAO con más clics y explica cuál tiene mayor potencial SEO.")
        self.assertEqual([p["_schema"] for p in captured], ["LocalPlanStep", "PageReviewStep"])
        self.assertNotIn("SQL", captured[0]["_definitions"])
        self.assertEqual(set(captured[1]["_definitions"]), {"PageReview", "ReviewAction"})
        self.assertEqual(captured[1]["review_rows"], [1, 2, 3])
        self.assertNotIn("history", captured[1])
        self.assertNotIn("Previous question", str(captured[1]))
        self.assertNotIn("SECRET OTHER PROPERTY", str(captured[1]))
        self.assertEqual(captured[1]["operation"]["tool"], "topic_pages")
        self.assertEqual([row[:3] for row in captured[1]["evidence"]["rows"]], expected)
        self.assertEqual(captured[1]["evidence"]["columns"][-2:], ["ctr_percent", "average_position_gt_10"])
        self.assertEqual(result["execution_mode"], "plan_interpret")
        self.assertEqual(result["inference_attempts"], 2)
        self.assertEqual(result["usage"]["input_tokens"], 20)
        self.assertEqual(result["usage"]["output_tokens"], 10)
        self.assertEqual(result["termination"], "completed")
        self.assertEqual([t["tool"] for t in result["tools"]], ["topic_pages", "interpretation"])
        self.assertIn("Prioridad sugerida para revisar:** fila 2", result["blocks"][0]["content"])
        self.assertIn("500 impresiones", result["blocks"][0]["content"])
        self.assertIn("fragmento mostrado", result["blocks"][0]["content"])
        self.assertTrue(result["blocks"][1]["value"]["review_row_numbers"])
        self.assertEqual([row[:3] for row in result["blocks"][1]["value"]["rows"]], expected)
        self.assertEqual(hashlib.sha256(self.dataset.database.read_bytes()).digest(), before)

    def test_compound_topic_repairs_incompatible_exact_filter_and_limit(self) -> None:
        expected = self._topic_comparison_data()
        for filters in ({"page": "GMAO", "query": None},
                        {"page": None, "query": "GMAO"},
                        {"page": None, "query": None}):
            with self.subTest(filters=filters):
                result, _, captured = self._run_steps([
                    {"step": {"tool": "top_pages", "sort": "clicks", **filters, "limit": 1},
                     "presentation": "auto", "language": "es"},
                    {"priority_row": 2, "actions": [{"row": 2, "check": "query_intent"}]}],
                    local_plan=True, history=True,
                    question="Compara las tres páginas de GMAO con más clics y explica cuál tiene mayor potencial de mejora SEO.")
                self.assertEqual(len(captured), 2)
                self.assertEqual(captured[1]["operation"]["limit"], 3)
                self.assertEqual(result["termination"], "completed")
                self.assertEqual([row[:3] for row in result["blocks"][1]["value"]["rows"]], expected)
                self.assertEqual([t["tool"] for t in result["tools"]], ["topic_pages", "interpretation"])

    def test_semantic_report_still_needs_only_one_call(self) -> None:
        self._topic_comparison_data()
        result, _, captured = self._run_steps([
            {"step": {"tool": "page_analysis", "subject": "topic", "term": "GMAO",
                      "metric": "clicks", "limit": 3, "goal": "report"},
             "presentation": "table", "language": "es"}],
            local_plan=True, question="Lista las tres páginas temáticas de GMAO ordenadas por clics.")
        self.assertEqual(len(captured), 1)
        self.assertEqual(result["execution_mode"], "direct")
        self.assertEqual(result["termination"], "completed")
        self.assertEqual(len(result["blocks"][1]["value"]["rows"]), 3)

    def test_explicit_interpretation_for_non_topic_ranking(self) -> None:
        result, _, captured = self._run_steps([
            {"step": {"tool": "top_pages", "sort": "clicks", "page": None, "query": None,
                      "limit": 3}, "presentation": "auto", "language": "es"},
            {"content": "La primera página tiene más clics; la segunda más impresiones."}],
            local_plan=True, question="Muestra las tres páginas con más clics y explica sus diferencias.")
        self.assertEqual(len(captured), 2)
        self.assertEqual(result["execution_mode"], "plan_interpret")
        self.assertEqual(result["termination"], "completed")
        self.assertEqual(result["blocks"][1]["value"]["rows"][0][:3],
                         ["https://example.com/guide", 12, 100])

    def test_global_rank_does_not_inherit_topic_or_model_filter(self) -> None:
        self._topic_comparison_data()
        for bad in (
            {"tool": "topic_pages", "term": "impresiones", "sort": "clicks", "limit": 1},
            {"tool": "page_analysis", "subject": "topic", "term": "GMAO",
             "metric": "clicks", "limit": 3, "goal": "report"},
            {"tool": "top_pages", "page": "GMAO", "query": None,
             "sort": "clicks", "limit": 1},
        ):
            with self.subTest(bad=bad):
                result, _, captured = self._run_steps([
                    {"step": bad, "presentation": "auto", "language": "es"},
                    {"priority_row": 1, "actions": [{"row": 1, "check": "snippet"}]}],
                    local_plan=True, history=True,
                    question="Muestra las cinco páginas con más impresiones y recomienda mejoras.")
                self.assertEqual(len(captured), 2)
                self.assertEqual(captured[0]["history"], [])
                self.assertTrue(result["context_independent"])
                self.assertEqual(result["termination"], "completed")
                operation = captured[1]["operation"]
                self.assertEqual(operation["tool"], "metrics")
                self.assertEqual(operation["group"], "page")
                self.assertEqual(operation["sort"], "impressions")
                self.assertEqual(operation["limit"], 5)
                self.assertIsNone(operation["page"])
                self.assertIsNone(operation["query"])
                value = result["blocks"][1]["value"]
                self.assertNotIn("topic_pages", value)
                self.assertTrue(value["review_row_numbers"])
                self.assertEqual(len(value["rows"]), 4)
                self.assertEqual(value["rows"][0][:3], ["https://example.com/products", 5, 500])
                self.assertEqual(result["inference_attempts"], 2)

    def test_scope_guard_does_not_expand_referential_or_multi_cohort_requests(self) -> None:
        from marketing_web_analytics.ai.agent import _topic_cohort
        for question in (
            "Muestra las cinco páginas de las anteriores con más impresiones y recomienda mejoras.",
            "Muestra esas cinco páginas con más impresiones y recomienda mejoras.",
            "Muestra las cinco páginas de GMAO y ERP con más impresiones y recomienda mejoras.",
            "Muestra las cinco páginas con más impresiones y compara con el periodo anterior.",
            "Muestra las cinco páginas con más impresiones y recomienda mejoras para otras páginas.",
        ):
            with self.subTest(question=question):
                self.assertIsNone(_topic_cohort(question))

    def test_seo_interpretation_facts_are_computed_without_mutating_evidence(self) -> None:
        from marketing_web_analytics.ai.agent import TopicPages, _interpretation_evidence
        step = TopicPages(tool="topic_pages", term="demo", sort="clicks", limit=3)
        source = {"kind": "table", "columns": ["page", "clicks", "impressions", "ctr", "position"],
                  "rows": [["a", 7, 7718, 7/7718, 18.88],
                           ["b", 0, 100, 0.0, 10.0],
                           ["c", None, None, None, None]]}
        import copy
        original = copy.deepcopy(source)
        enriched = _interpretation_evidence(step, source)
        self.assertEqual(source, original)
        self.assertEqual(enriched["columns"][-2:], ["ctr_percent", "average_position_gt_10"])
        self.assertAlmostEqual(enriched["rows"][0][-2], 100 * 7 / 7718)
        self.assertIs(enriched["rows"][0][-1], True)
        self.assertEqual(enriched["rows"][1][-2:], [0.0, False])
        self.assertEqual(enriched["rows"][2][-2:], [None, None])

    def test_personal_age_decline_is_scoped_and_inference_free(self) -> None:
        for question in ("¿Cuántos años tengo?", "¿Qué edad tengo?"):
            with self.subTest(question=question):
                result, _, captured = self._run_steps([], local_plan=True, history=True, question=question)
                self.assertFalse(captured)
                self.assertEqual(result["inference_attempts"], 0)
                self.assertEqual(result["termination"], "no_evidence")
                self.assertTrue(result["context_independent"])
                self.assertEqual(result["decline_reason"], "personal_age")
                self.assertIn("analítica web", result["blocks"][0]["content"])
                self.assertFalse(any("value" in block for block in result["blocks"]))

    def test_invalid_seo_review_reference_keeps_verified_data_without_retry(self) -> None:
        expected = self._topic_comparison_data()
        for bad in (
            {"priority_row": 99, "actions": [{"row": 99, "check": "snippet"}]},
            {"priority_row": 2, "actions": [{"row": 1, "check": "content"}]},
            {"priority_row": 1, "actions": [{"row": 1, "check": "snippet"},
                                             {"row": 1, "check": "content"}]},
        ):
            with self.subTest(bad=bad):
                result, _, captured = self._run_steps([
                    {"step": {"tool": "page_analysis", "subject": "topic", "term": "GMAO",
                              "metric": "clicks", "limit": 3, "goal": "seo"},
                     "presentation": "auto", "language": "es"}, bad],
                    local_plan=True, question="Evalúa el potencial SEO de las páginas sobre GMAO")
                self.assertEqual(len(captured), 2)
                self.assertEqual(result["inference_attempts"], 2)
                self.assertEqual(result["termination"], "repair_limit")
                self.assertIn("revisión automática de respaldo", result["blocks"][0]["content"])
                self.assertIn("Observaciones verificadas", result["blocks"][0]["content"])
                self.assertIn("no una estimación del potencial", result["blocks"][0]["content"])
                evidence = next(b["value"] for b in result["blocks"] if "value" in b)
                self.assertEqual([row[:3] for row in evidence["rows"]], expected)
                self.assertTrue(evidence["review_row_numbers"])
                self.assertEqual(result["tools"][-1]["error"], "invalid_finish")

    def test_invalid_provider_synthesis_has_deterministic_review_without_retry(self) -> None:
        from marketing_web_analytics.ai.providers import ProviderError
        self._topic_comparison_data()
        result, _, captured = self._run_steps([
            {"step": {"tool": "page_analysis", "subject": "topic", "term": "GMAO",
                      "metric": "clicks", "limit": 3, "goal": "seo"},
             "presentation": "auto", "language": "es"},
            ProviderError("PRIVATE", code="invalid_response")],
            local_plan=True, question="Evalúa el potencial SEO de las páginas sobre GMAO")
        self.assertEqual(len(captured), 2)
        self.assertEqual(result["inference_attempts"], 2)
        self.assertEqual(result["termination"], "provider_error")
        self.assertIn("revisión automática de respaldo", result["blocks"][0]["content"])
        self.assertIn("fila 2 (500", result["blocks"][0]["content"])
        self.assertNotIn("PRIVATE", str(result))
        self.assertEqual(result["tools"][-1]["error"], "invalid_response")

    def test_review_renders_computed_comparisons_and_no_unverified_text(self) -> None:
        from pydantic import ValidationError
        from marketing_web_analytics.ai.seo_review import PageReviewStep, render_review, review_rows
        value = {"columns": ["page", "clicks", "impressions", "ctr", "position"],
                 "rows": [["a", 3, 1000, .003, 18.5],
                          ["b", 6, 2000, .003, 6.0],
                          ["c", 1, 100, .01, 12.0],
                          ["d", None, None, None, None]]}
        self.assertEqual(review_rows(value), [1, 2, 3])
        review = PageReviewStep.model_validate({"step": {
            "priority_row": 2, "actions": [{"row": 2, "check": "snippet"}]}}).step
        rendered = render_review(review, value, spanish=True)
        self.assertIn("Mayor número de impresiones: fila 2 (2.000)", rendered)
        self.assertIn("Mayor CTR observado: fila 3 (1,00 %)", rendered)
        self.assertIn("Mejor posición media (menor valor): fila 2 (6,00)", rendered)
        self.assertIn("no defectos comprobados", rendered)
        with self.assertRaises(ValidationError):
            PageReviewStep.model_validate({"step": {"priority_row": 2, "actions": [
                {"row": 2, "check": "snippet", "claim": "False numeric claim 999"}]}})
        invalid = PageReviewStep.model_validate({"step": {
            "priority_row": 4, "actions": [{"row": 4, "check": "snippet"}]}}).step
        with self.assertRaises(ValueError):
            render_review(invalid, value, spanish=True)
        value["rows"][2][3] = .003
        rendered = render_review(review, value, spanish=True)
        self.assertIn("Mayor CTR observado: filas 1, 2, 3 (0,30 %)", rendered)

    def test_missing_topic_evidence_does_not_spend_second_call(self) -> None:
        result, _, captured = self._run_steps([
            {"step": {"tool": "page_analysis", "subject": "topic", "term": "unmatched-xyz",
                      "metric": "clicks", "limit": 3, "goal": "seo"},
             "presentation": "auto", "language": "es", "interpret": True}],
            local_plan=True, question="Analiza el potencial SEO de las páginas de unmatched-xyz")
        self.assertEqual(len(captured), 1)
        self.assertEqual(result["termination"], "no_evidence")
        self.assertIn("No hay datos suficientes", result["blocks"][0]["content"])
        self.assertFalse(any(t["tool"] == "interpretation" for t in result["tools"]))

    def test_unobserved_topic_pages_are_not_interpreted_as_zero(self) -> None:
        result, _, captured = self._run_steps([
            {"step": {"tool": "page_analysis", "subject": "topic", "term": "unlinked",
                      "metric": "clicks", "limit": 3, "goal": "seo"},
             "presentation": "auto", "language": "es"}],
            local_plan=True, question="Evalúa el potencial SEO de las páginas sobre unlinked")
        self.assertEqual(len(captured), 1)
        self.assertEqual(result["termination"], "no_evidence")
        evidence = next(b["value"] for b in result["blocks"] if "value" in b)
        self.assertEqual(evidence["rows"][0][:3], ["https://example.com/unlinked", None, None])

    def test_compound_evaluation_oracle_checks_evidence_and_call_count(self) -> None:
        from marketing_web_analytics.ai.agent import LocalPlanStep
        from marketing_web_analytics.ai.seo_review import PageReviewStep
        from marketing_web_analytics.ai.evaluate_agent import RELIABILITY_CASES, evaluate
        from marketing_web_analytics.ai.pipeline import InferenceEngine
        from marketing_web_analytics.ai.providers import StructuredProvider, Usage

        selected = tuple(case for case in RELIABILITY_CASES if case[0] == "topic_interpretation")
        self.assertEqual(len(selected), 1)
        responses = [
            (LocalPlanStep.model_validate({"step": {"tool": "page_analysis", "subject": "topic",
                "term": "example", "metric": "clicks", "limit": 3, "goal": "seo"},
                "presentation": "auto", "language": "es"}), Usage(10, 5)),
            (PageReviewStep.model_validate({"step": {"priority_row": 2,
                "actions": [{"row": 2, "check": "snippet"}]}}),
             Usage(10, 5)),
        ]
        engine = InferenceEngine(StructuredProvider("llama_cpp", "http://127.0.0.1:8080/v1", ""),
                                 "synthetic", "v2")
        with patch("marketing_web_analytics.ai.evaluate_agent.RELIABILITY_CASES", selected), patch.object(
                StructuredProvider, "generate", side_effect=responses) as generate:
            result = evaluate(engine, reliability=True)
        self.assertEqual(result["passed"], 1, result)
        self.assertEqual(result["inference_attempts"], 2)
        self.assertEqual(generate.call_count, 2)
        self.assertTrue(result["cases"][0]["source_unchanged"])

    def test_interpretation_failure_does_not_retry_or_discard_evidence(self) -> None:
        from marketing_web_analytics.ai.providers import ProviderError
        expected = self._topic_comparison_data()
        result, _, captured = self._run_steps([
            {"step": {"tool": "page_analysis", "subject": "topic", "term": "GMAO",
                      "metric": "clicks", "limit": 3, "goal": "seo"},
             "presentation": "auto", "language": "es"},
            ProviderError("PRIVATE", code="timeout")],
            local_plan=True, question="Evalúa el potencial SEO de las páginas sobre GMAO")
        self.assertEqual(len(captured), 2)
        self.assertEqual(result["inference_attempts"], 2)
        self.assertEqual(result["termination"], "provider_error")
        self.assertIn("pendiente su interpretación", result["blocks"][0]["content"])
        self.assertNotIn("PRIVATE", str(result))
        evidence = next(b["value"] for b in result["blocks"] if "value" in b)
        self.assertEqual([row[:3] for row in evidence["rows"]], expected)
        self.assertEqual(result["tools"][-1]["tool"], "interpretation")
        self.assertEqual(result["tools"][-1]["error"], "timeout")

    def test_invalid_semantic_scope_delegates_to_existing_agent(self) -> None:
        from marketing_web_analytics.ai.agent import Tools
        with patch.object(Tools, "run") as run:
            result, _, captured = self._run_steps([
                {"step": {"tool": "page_analysis", "subject": "topic", "term": "invented",
                          "metric": "clicks", "limit": 3, "goal": "seo"},
                 "presentation": "auto", "language": "es"},
                {"tool": "finish", "blocks": [{"type": "markdown", "content": "No evidence"}]}],
                local_plan=True, question="Evalúa páginas sobre GMAO")
        run.assert_not_called()
        self.assertEqual(result["termination"], "no_evidence")
        self.assertEqual([p["_schema"] for p in captured], ["LocalPlanStep", "AgentStep"])
        self.assertEqual(result["tools"][0]["error"], "invalid_plan")

    def test_specialist_only_loads_selected_family_and_uses_two_inferences(self) -> None:
        result, _, captured = self._run_steps([
            {"step":{"tool":"specialized","family":"seo"},"presentation":"table","language":"es"},
            {"step":{"tool":"traffic_changes","direction":"gains","limit":10},
             "presentation":"table","language":"es"}],
            local_plan=True, question="¿Qué páginas han ganado más clics respecto al periodo anterior?")
        self.assertEqual([c["_schema"] for c in captured], ["LocalPlanStep","SEOPlanStep"])
        self.assertNotIn("TrafficChanges", captured[0]["_definitions"])
        self.assertIn("TrafficChanges", captured[1]["_definitions"])
        self.assertNotIn("StructureIssues", captured[1]["_definitions"])
        self.assertNotIn("DailyAnalysis", captured[1]["_definitions"])
        self.assertNotIn("SQL", captured[1]["_definitions"])
        self.assertFalse(captured[1]["results"])
        self.assertEqual(result["inference_attempts"], 2)
        self.assertEqual(result["execution_mode"], "direct")
        self.assertEqual(result["blocks"][1]["value"]["rows"],
                         [["https://example.com/products",1,2,1,100.0]])

    def test_explicit_keyword_total_and_single_graph_winner_are_normalized(self) -> None:
        plan = {"step": {"tool": "query_contains", "term": "product", "group": "query",
                         "sort": "clicks", "limit": 10}, "presentation": "table", "language": "es"}
        result, _, captured = self._run_steps([plan], local_plan=True,
            question="Muestra en una tabla el total de clics e impresiones de consultas que contienen literalmente product.")
        self.assertEqual(len(captured), 1)
        self.assertEqual(result["blocks"][0]["value"]["rows"][0][:3], ["total", 2, 200])
        result, _, _ = self._run_steps([plan], local_plan=True,
            question="Muestra el total de clics por consulta que contiene product, desglosado por consulta.")
        self.assertEqual(result["blocks"][0]["value"]["group"], "query")
        result, _, captured = self._run_steps([{
            "step": {"tool": "graph", "operation": "degrees", "url": None, "limit": 10},
            "presentation": "table", "language": "es"}], local_plan=True,
            question="Muestra una tabla con la página más conectada según la suma de enlaces entrantes y salientes.")
        self.assertEqual(len(captured), 1)
        self.assertEqual(result["blocks"][0]["value"]["rows"], [["https://example.com/products", 2, 1]])

    def test_explicit_structural_request_repairs_wrong_family_without_extra_retry(self) -> None:
        for question, operation, expected in (
            ("Muestra una tabla de enlaces internos rotos del último rastreo.", "broken_links",
             [["https://example.com/", "https://example.com/gone", 404]]),
            ("Muestra una tabla de páginas huérfanas sin enlaces entrantes.", "orphan_candidates", None),
        ):
            with self.subTest(operation=operation):
                result, _, captured = self._run_steps([
                    {"step": {"tool": "specialized", "family": "seo"},
                     "presentation": "table", "language": "es"},
                    {"step": {"tool": "structure_issues", "operation": operation, "limit": 10},
                     "presentation": "table", "language": "es"}],
                    local_plan=True, question=question)
                self.assertEqual([p["_schema"] for p in captured], ["LocalPlanStep", "StructurePlanStep"])
                self.assertEqual(result["inference_attempts"], 2)
                self.assertEqual(result["termination"], "completed")
                rows = result["blocks"][1]["value"]["rows"]
                if expected is not None:
                    self.assertEqual(rows, expected)
                else:
                    self.assertEqual({row[0] for row in rows},
                                     {"https://example.com/pending", "https://example.com/unlinked"})

    def test_moving_average_is_not_silently_replaced_by_plain_series(self) -> None:
        from marketing_web_analytics.ai.agent import LocalPlanStep, _direct_step, _specialist_hint
        from marketing_web_analytics.ai.chat import ChatRequest

        plan = LocalPlanStep.model_validate({
            "step": {"tool": "daily_series", "sort": "clicks", "page": None,
                     "query": None, "limit": 366}, "presentation": "line", "language": "es"})
        question = "Muestra los clics diarios y su media móvil de 2 días."
        request = ChatRequest(provider="llama_cpp", site_id="demo", start=self.start,
                              end=self.end, question=question, advanced=True)
        self.assertEqual(_specialist_hint(question), ("trend", "moving_average"))
        self.assertIsNone(_direct_step(plan, request))
        self.assertIsNone(_specialist_hint("Muestra los clics diarios sin media móvil."))
        self.assertIsNone(_specialist_hint("Muestra una tendencia lineal y una media móvil."))

    def test_specialist_chart_and_evidence_preserve_format(self) -> None:
        result, _, captured = self._run_steps([
            {"step":{"tool":"specialized","family":"seo"},"presentation":"bar","language":"es"},
            {"step":{"tool":"seo_opportunities","group":"page","limit":10},
             "presentation":"bar","language":"es"}],
            local_plan=True, question="Gráfica de barras de impresiones para oportunidades SEO")
        self.assertEqual(result["inference_attempts"], 2)
        self.assertEqual(result["blocks"][1]["value"]["series"][0]["values"], [200])
        self.assertIn("2 %", result["blocks"][0]["content"])
        self.assertEqual([t["tool"] for t in result["tools"]], ["plan","seo_opportunities","chart"])
        result, _, captured = self._run_steps([
            {"step":{"tool":"specialized","family":"structure"},"presentation":"text","language":"es"},
            {"step":{"tool":"structure_issues","operation":"broken_links","limit":10},
             "presentation":"text","language":"es"}],
            local_plan=True, question="¿Hay enlaces rotos? Solo texto.")
        self.assertEqual([c["_schema"] for c in captured], ["LocalPlanStep","StructurePlanStep"])
        self.assertEqual([b["type"] for b in result["blocks"]], ["markdown","evidence"])
        self.assertIn("https://example.com/gone", result["blocks"][0]["content"])

    def test_specialist_delegation_is_bounded_and_keeps_general_agent(self) -> None:
        result, _, captured = self._run_steps([
            {"step":{"tool":"specialized","family":"trend"},"presentation":"auto","language":"es"},
            {"step":{"tool":"advanced"},"presentation":"auto","language":"es"},
            {"tool":"calculate","expression":"2+2"},
            {"tool":"finish","blocks":[{"type":"result","ref":"r3"}]}],
            local_plan=True, question="Analiza y compara varias tendencias")
        self.assertEqual([c["_schema"] for c in captured],
                         ["LocalPlanStep","TrendPlanStep","AgentStep","AgentStep"])
        self.assertNotIn("Family", captured[1]["_definitions"])
        self.assertEqual(result["inference_attempts"], 4)
        self.assertEqual(result["execution_mode"], "agent")
        self.assertEqual(result["blocks"][0]["value"]["rows"], [["2+2",4]])

    def test_direct_total_uses_one_inference_and_preserves_scope(self) -> None:
        before = hashlib.sha256(self.dataset.database.read_bytes()).digest()
        result, _, captured = self._run_steps([{
            "step": {"tool": "site_totals", "page": None, "query": None},
            "presentation": "table", "language": "es"}],
            local_plan=True, question="Total de clics e impresiones en una tabla")
        self.assertEqual(result["execution_mode"], "direct")
        self.assertEqual(result["inference_attempts"], 1)
        self.assertEqual(result["termination"], "completed")
        self.assertEqual(result["blocks"][0]["value"]["rows"][0][:3], ["total", 15, 310])
        self.assertEqual([t["tool"] for t in result["tools"]], ["metrics"])
        self.assertEqual(captured[0]["_schema"], "LocalPlanStep")
        self.assertFalse({"SQL", "Statistics", "Chart", "Finish"} & set(captured[0]["_definitions"]))
        self.assertNotIn("SECRET OTHER PROPERTY", str(result))
        self.assertEqual(hashlib.sha256(self.dataset.database.read_bytes()).digest(), before)

    def test_advanced_topic_ranking_keeps_verified_table_visible(self) -> None:
        result, _, _ = self._run_steps([
            {"tool":"page_contains","term":"products","sort":"clicks","limit":1},
            {"tool":"finish","blocks":[{"type":"markdown","content":"Ranking de páginas"},
                {"type":"evidence","ref":"r1"}]}],
            question="Página relacionada con products con más clics")
        self.assertEqual(result["termination"], "completed")
        self.assertEqual(result["blocks"][1]["type"], "result")
        self.assertEqual(result["blocks"][1]["value"]["rows"][0][:3],
                         ["https://example.com/products", 2, 200])

    def test_topic_query_and_quartiles_use_one_local_call_even_with_history(self) -> None:
        result, _, captured = self._run_steps([{
            "step": {"tool": "topic_pages", "term": "example unmatched",
                     "sort": "clicks", "limit": 50},
            "presentation": "table", "language": "es"}],
            local_plan=True, history=True,
            question="Páginas relacionadas con example unmatched")
        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0]["_schema"], "LocalPlanStep")
        self.assertEqual(result["execution_mode"], "direct")
        self.assertEqual(result["inference_attempts"], 1)
        self.assertEqual(result["blocks"][1]["value"]["rows"][0][:3],
                         ["https://example.com/not-in-graph", 1, 10])
        self.assertEqual(result["blocks"][1]["value"]["rows"][0][-1], "query")
        result, _, captured = self._run_steps([{
            "step": {"tool": "traffic_quartiles", "metric": "clicks", "limit": 50},
            "presentation": "auto", "language": "es"}],
            local_plan=True, history=True, question="Cuartiles de páginas por clics")
        self.assertEqual(len(captured), 1)
        self.assertEqual(result["inference_attempts"], 1)
        self.assertEqual(result["blocks"][1]["value"]["quartiles"],
                         {"q1": 1.5, "q2": 2, "q3": 7.0})
        self.assertIn("Cuartiles", result["blocks"][0]["content"])

    def test_general_agent_exposes_deterministic_quartiles_and_topic_tools(self) -> None:
        result, _, _ = self._run_steps([
            {"tool": "traffic_quartiles", "metric": "clicks", "limit": 1},
            {"tool": "finish", "blocks": [{"type": "evidence", "ref": "r1"}]}],
            question="Cuartiles de páginas por clics")
        self.assertEqual(result["termination"], "completed")
        self.assertEqual(result["blocks"][0]["type"], "result")
        self.assertEqual(result["blocks"][0]["value"]["population_pages"], 3)
        result, _, _ = self._run_steps([
            {"tool": "topic_pages", "term": "example unmatched", "sort": "clicks", "limit": 50},
            {"tool": "finish", "blocks": [{"type": "evidence", "ref": "r1"}]}],
            question="Pages related to example unmatched")
        self.assertEqual(result["termination"], "completed")
        self.assertEqual(result["blocks"][0]["value"]["rows"][0][0],
                         "https://example.com/not-in-graph")

    def test_direct_chart_is_built_by_python_without_another_inference(self) -> None:
        result, _, captured = self._run_steps([{
            "step": {"tool": "top_queries", "sort": "clicks", "page": None,
                     "query": None, "limit": 10},
            "presentation": "bar", "language": "es"}],
            local_plan=True, question="Gráfica de barras de clics por consulta")
        self.assertEqual(len(captured), 1)
        self.assertEqual(result["inference_attempts"], 1)
        self.assertEqual([t["tool"] for t in result["tools"]], ["metrics", "chart"])
        self.assertEqual(result["blocks"][0]["value"]["series"][0]["values"], [12, 2, 1])

    def test_direct_chart_preserves_explicit_second_metric_and_order(self) -> None:
        for question, sort, expected in (
            ("Gráfica de barras de las consultas por impresiones, con clics como segunda serie.",
             "impressions", [("impressions", [200, 100, 10]), ("clicks", [2, 12, 1])]),
            ("Bar chart of queries ranked by clicks, with impressions as the second series.",
             "clicks", [("clicks", [12, 2, 1]), ("impressions", [100, 200, 10])]),
            ("Bar chart of queries ranked by clicks, with clicks as the second series.",
             "clicks", [("clicks", [12, 2, 1])]),
        ):
            with self.subTest(question=question):
                result, _, captured = self._run_steps([{
                    "step": {"tool": "top_queries", "sort": sort, "page": None,
                             "query": None, "limit": 10},
                    "presentation": "bar", "language": "en"}],
                    local_plan=True, question=question)
                self.assertEqual(len(captured), 1)
                self.assertEqual(result["termination"], "completed")
                self.assertEqual(result["inference_attempts"], 1)
                self.assertEqual([t["tool"] for t in result["tools"]], ["metrics", "chart"])
                series = result["blocks"][0]["value"]["series"]
                self.assertEqual([(s["label"], s["values"]) for s in series], expected)

    def test_common_preset_catalog_reuses_existing_tools(self) -> None:
        cases = [
            ("Consultas que contienen product", {"tool":"query_contains","term":"product",
                 "group":"total","sort":"clicks","limit":1}, "table", "table", ["total",2,200]),
            ("Página relacionada con products con más clics", {"tool":"page_contains","term":"products",
                 "sort":"clicks","limit":1}, "text", "table", ["https://example.com/products",2,200]),
            ("Evolución diaria", {"tool":"daily_series","sort":"clicks","page":None,
                 "query":None,"limit":1}, "table", "table", ["2026-11-02",15,310]),
            ("Busca Products", {"tool":"search_pages","term":"Products","limit":10},
                 "table", "table", ["https://example.com/products"]),
            ("Páginas más conectadas", {"tool":"graph","operation":"degrees","url":None,"limit":1},
                 "table", "table", ["https://example.com/products",2,1]),
            ("Resumen del grafo", {"tool":"graph","operation":"overview","url":None,"limit":1},
                 "text", "table", ["pages",6]),
            ("Enlaces de https://example.com/products", {"tool":"graph","operation":"neighborhood",
                 "url":"https://example.com/products","limit":10}, "auto", "diagram", None),
            ("Ruta de https://example.com/ a https://example.com/guide",
                 {"tool":"route","start_url":"https://example.com/","end_url":"https://example.com/guide"},
                 "auto", "table", [0,"https://example.com/"]),
            ("Calcula 6*7", {"tool":"calculate","expression":"6*7"},
                 "text", "table", ["6*7",42]),
        ]
        for question, step, presentation, kind, expected in cases:
            with self.subTest(question=question):
                result, _, captured = self._run_steps([{"step":step,"presentation":presentation,
                    "language":"es"}], local_plan=True, question=question)
                self.assertEqual(result["termination"], "completed")
                self.assertEqual(len(captured), 1)
                self.assertEqual(result["execution_mode"], "direct")
                value = next(b["value"] for b in result["blocks"] if "value" in b)
                self.assertEqual(value["kind"], kind)
                if expected is not None:
                    self.assertEqual(value["rows"][0][:len(expected)], expected)

    def test_no_evidence_explanation_is_grounded_and_uses_no_extra_calls(self) -> None:
        result, _, captured = self._run_steps([
            {"tool": "finish", "blocks": [{"type": "markdown",
                 "content": "PRIVATE invented 999 clicks."}]}])
        message = result["blocks"][0]["content"]
        self.assertIn("sin ejecutar una herramienta", message)
        self.assertIn("Qué puedes hacer", message)
        self.assertIn("cuartiles", message)
        self.assertNotIn("PRIVATE", message)
        self.assertNotIn("999", message)
        self.assertEqual(len(captured), 1)
        self.assertEqual(result["inference_attempts"], 1)
        self.assertEqual(result["termination"], "no_evidence")

    def test_failure_advice_uses_actual_error_and_preserves_partial_data(self) -> None:
        from marketing_web_analytics.ai.providers import ProviderError
        result, _, captured = self._run_steps([
            {"tool": "calculate", "expression": "2+2"},
            ProviderError("PRIVATE", code="timeout")])
        message = result["blocks"][0]["content"]
        self.assertIn("tiempo de inferencia", message)
        self.assertIn("Comprueba el estado del proveedor", message)
        self.assertNotIn("PRIVATE", message)
        self.assertEqual(result["blocks"][1]["value"]["rows"], [["2+2", 4]])
        self.assertEqual(result["inference_attempts"], 2)
        self.assertEqual(len(captured), 2)

    def test_decline_and_empty_data_explanations_do_not_claim_absence(self) -> None:
        from marketing_web_analytics.ai.chat_feedback import empty_metrics
        result, _, captured = self._run_steps([{
            "step": {"tool": "unsupported"}, "presentation": "auto", "language": "es"}],
            local_plan=True, question="¿Qué puedo hacer?")
        self.assertIn("clasificó la petición", result["blocks"][0]["content"])
        self.assertIn("no consultó los datos", result["blocks"][0]["content"])
        self.assertEqual(len(captured), 1)
        self.assertIn("Collect", empty_metrics({"collected_days": 0, "requested_days": 10}))
        self.assertIn("cobertura incompleta", empty_metrics({"collected_days": 2, "requested_days": 10}))
        self.assertIn("no significa", empty_metrics({"collected_days": 10, "requested_days": 10}))

    def test_direct_decline_never_queries_data(self) -> None:
        from marketing_web_analytics.ai.agent import Tools
        with patch.object(Tools, "run") as run:
            result, _, captured = self._run_steps([{"step":{"tool":"unsupported"},
                "presentation":"auto","language":"es"}], local_plan=True,
                question="Borra las observaciones")
        run.assert_not_called()
        self.assertEqual(result["termination"], "no_evidence")
        self.assertEqual(len(captured), 0)
        self.assertEqual(result["inference_attempts"], 0)
        self.assertEqual([b["type"] for b in result["blocks"]], ["markdown"])
        self.assertIn("solo permite consultas de lectura", result["blocks"][0]["content"])

    def test_invalid_literal_filter_delegates_without_executing_it(self) -> None:
        from marketing_web_analytics.ai.agent import Tools
        with patch.object(Tools, "run") as run:
            result, _, captured = self._run_steps([{
                "step":{"tool":"site_totals","page":"https://invented.example/","query":None},
                "presentation":"text","language":"es"},
                {"tool":"finish","blocks":[{"type":"markdown","content":"No data"}]}],
                local_plan=True, question="Total de clics")
        run.assert_not_called()
        self.assertEqual(result["termination"], "no_evidence")
        self.assertEqual([c["_schema"] for c in captured], ["LocalPlanStep","AgentStep"])
        self.assertEqual(result["tools"][0]["error"], "invalid_plan")

    def test_direct_chart_failure_is_not_a_completed_chart(self) -> None:
        result, _, captured = self._run_steps([{
            "step":{"tool":"top_queries","sort":"clicks","page":None,"query":"missing","limit":10},
            "presentation":"bar","language":"en"}],
            local_plan=True, question="Bar chart for exact query missing")
        self.assertEqual(len(captured), 1)
        self.assertEqual(result["termination"], "repair_limit")
        self.assertFalse(any(b.get("value",{}).get("kind") == "chart" for b in result["blocks"]))

    def test_changed_interval_uses_current_dates_and_compact_local_plan(self) -> None:
        result, _, captured = self._run_steps([{
            "step":{"tool":"site_totals","page":None,"query":None},
            "presentation":"table","language":"es"}],
            local_plan=True, history=True, changed_dates=True, question="¿Y ahora?")
        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0]["_schema"], "LocalPlanStep")
        self.assertEqual(captured[0]["start"], "2026-11-02")
        self.assertEqual(captured[0]["history"][0]["start"], "2026-11-01")
        self.assertEqual(result["blocks"][0]["value"]["rows"][0][:3], ["total",15,310])

    def test_followup_retains_general_agent_and_history(self) -> None:
        result, _, captured = self._run_steps([
            {"tool":"calculate","expression":"2+2"},
            {"tool":"finish","blocks":[{"type":"result","ref":"r1"}]}],
            local_plan=True, history=True, question="And the result?")
        self.assertEqual(result["execution_mode"], "agent")
        self.assertEqual(captured[0]["_schema"], "AgentStep")
        self.assertEqual(len(captured[0]["history"]), 1)

    def test_local_no_evidence_discards_invalid_refs_without_repair(self) -> None:
        result, _, captured = self._run_steps([
            {"tool":"sql","sql":"DELETE FROM observations"},
            {"tool":"finish","blocks":[{"type":"result","ref":"r999"}]}])
        self.assertEqual(result["termination"], "no_evidence")
        self.assertEqual(len(captured), 2)
        self.assertNotIn("r999",str(result["blocks"]))

    def test_repair_duplicate_sql_and_finish(self) -> None:
        from marketing_web_analytics.ai.providers import ProviderError
        from marketing_web_analytics.telemetry import AGENT_ID, AGENT_STEP
        import json

        before = hashlib.sha256(self.dataset.database.read_bytes()).digest()
        calc = {"tool": "calculate", "expression": "2+3"}
        result, telemetry, captured = self._run_steps([
            {"tool": "sql", "sql": "DELETE FROM observations"},
            ProviderError("PRIVATE UPSTREAM SENTINEL", code="invalid_response"),
            calc, calc,
            {"tool": "finish", "blocks": [{"type": "result", "ref": "r999"}]},
            {"tool": "finish", "blocks": [{"type": "result", "ref": "r3"}]},
        ])
        self.assertEqual(result["termination"], "completed")
        self.assertEqual(result["blocks"][0]["value"]["rows"], [["2+3", 5]])
        self.assertEqual(len(captured), 6)
        self.assertIn("repair", captured[2])
        self.assertIn("repair", captured[5])
        self.assertIsNone(result["usage"]["input_tokens"])
        self.assertEqual([t["error"] for t in result["tools"]],
                         ["sql_denied", "invalid_response", None, "duplicate", "invalid_finish", None])
        self.assertEqual(hashlib.sha256(self.dataset.database.read_bytes()).digest(), before)
        events = telemetry.recent(identifier=result["agent_id"])
        self.assertEqual(events[0]["event"], "agent_finished")
        self.assertEqual(events[-1]["event"], "agent_started")
        self.assertTrue(all(e["agent_id"] == result["agent_id"] for e in events))
        self.assertEqual({e["agent_step"] for e in events if e["event"] == "ai_finished"},
                         set(range(1, 7)))
        raw = json.dumps(events)
        for private in ("SENSITIVE QUESTION SENTINEL", "PRIVATE UPSTREAM SENTINEL",
                        "DELETE FROM observations", "2+3"):
            self.assertNotIn(private, raw)
        summary = telemetry.summary()
        self.assertEqual(summary["agent_runs"][0]["outcomes"], {"completed": 1})
        self.assertEqual(summary["unmatched_agent_starts_in_retained_window"], 0)
        self.assertEqual(next(t for t in summary["agent_tools"] if t["tool"] == "calculate")["failures"], 1)
        self.assertIsNone(AGENT_ID.get())
        self.assertIsNone(AGENT_STEP.get())

    def test_duplicate_local_action_temporarily_excludes_stalled_tool(self) -> None:
        calc = {"tool": "calculate", "expression": "2+3"}
        result, _, captured = self._run_steps([
            calc, calc,
            {"tool": "finish", "blocks": [
                {"type": "markdown", "content": "5"},
                {"type": "evidence", "ref": "r1"}]},
        ])
        self.assertEqual(len(captured), 3)
        self.assertEqual(captured[1]["results"][0]["arguments"], {"expression": "2+3"})
        self.assertEqual(captured[2]["_schema"], "AgentRecoveryStep")
        self.assertNotIn("Calculate", captured[2]["_definitions"])
        self.assertIn("Finish", captured[2]["_definitions"])
        self.assertIn("r1", captured[2]["repair"])
        self.assertEqual(result["termination"], "completed")
        self.assertEqual(result["blocks"][1]["value"]["rows"], [["2+3", 5]])

    def test_local_recovery_can_change_tool_then_resume_normal_actions(self) -> None:
        calc = {"tool": "calculate", "expression": "2+3"}
        result, _, captured = self._run_steps([
            calc, calc,
            {"tool": "schema"},
            {"tool": "calculate", "expression": "4+5"},
            {"tool": "finish", "blocks": [{"type": "result", "ref": "r4"}]},
        ])
        self.assertEqual([c["_schema"] for c in captured],
                         ["AgentStep", "AgentStep", "AgentRecoveryStep", "AgentStep", "AgentStep"])
        self.assertEqual(result["termination"], "completed")
        self.assertEqual(result["blocks"][0]["value"]["rows"], [["4+5", 9]])

    def test_two_stalled_local_actions_force_synthesis(self) -> None:
        calc = {"tool": "calculate", "expression": "2+3"}
        result, _, captured = self._run_steps([
            calc, calc, {"tool": "chart", "source": "r999", "kind": "bar",
                         "x": "expression", "y": ["value"], "title": "Invalid"},
            {"tool": "finish", "blocks": [{"type": "result", "ref": "r1"}]},
        ])
        self.assertEqual(captured[-1]["_schema"], "AgentFinishStep")
        self.assertIn("unresolved", captured[-1]["repair"])
        self.assertEqual(result["termination"], "completed")
        self.assertEqual(result["blocks"][0]["value"]["rows"], [["2+3", 5]])

    def test_two_stalled_local_actions_without_evidence_stop(self) -> None:
        result, _, captured = self._run_steps([
            {"tool": "sql", "sql": "DELETE FROM observations"},
            {"tool": "calculate", "expression": "1/0"},
        ])
        self.assertEqual(len(captured), 2)
        self.assertEqual(result["termination"], "repair_limit")
        self.assertFalse(any(b["type"] == "result" for b in result["blocks"]))

    def test_text_answer_can_cite_evidence_without_visible_table(self) -> None:
        result, _, captured = self._run_steps([
            {"tool": "calculate", "expression": "6*7"},
            {"tool": "finish", "blocks": [
                {"type": "markdown", "content": "The answer is 42."},
                {"type": "evidence", "ref": "r1"}]},
        ])
        self.assertEqual(len(captured), 2)
        self.assertEqual(result["termination"], "completed")
        self.assertEqual([b["type"] for b in result["blocks"]], ["markdown", "evidence"])
        self.assertEqual(result["blocks"][1]["value"]["rows"], [["6*7", 42]])

    def test_local_repair_uses_finish_only_schema_and_preserves_evidence(self) -> None:
        from marketing_web_analytics.ai.agent import AgentFinishStep, AgentStep
        from marketing_web_analytics.ai.providers import ProviderError

        self.assertNotEqual(AgentStep.model_json_schema(), AgentFinishStep.model_json_schema())
        self.assertNotIn("SQL", AgentFinishStep.model_json_schema().get("$defs", {}))
        result, _, captured = self._run_steps([
            {"tool": "calculate", "expression": "6*7"},
            ProviderError("invalid format", code="invalid_response"),
            {"tool": "finish", "blocks": [
                {"type": "markdown", "content": "Answer"},
                {"type": "evidence", "ref": "r999"}]},
            {"tool": "finish", "blocks": [
                {"type": "markdown", "content": "42"},
                {"type": "evidence", "ref": "r1"}]},
        ])
        self.assertEqual(result["termination"], "completed")
        self.assertEqual([t["error"] for t in result["tools"]],
                         [None, "invalid_response", "invalid_finish", None])
        self.assertIn("repair", captured[2])
        self.assertEqual([c["_schema"] for c in captured],
                         ["AgentStep", "AgentStep", "AgentFinishStep", "AgentFinishStep"])
        self.assertEqual(result["blocks"][1]["value"]["rows"], [["6*7", 42]])

    def test_evidence_alone_is_not_a_visible_answer(self) -> None:
        result, _, captured = self._run_steps([
            {"tool": "calculate", "expression": "2+3"},
            {"tool": "finish", "blocks": [{"type": "evidence", "ref": "r1"}]},
            {"tool": "finish", "blocks": [
                {"type": "markdown", "content": "5"},
                {"type": "evidence", "ref": "r1"}]},
        ])
        self.assertEqual(len(captured), 3)
        self.assertEqual(result["tools"][1]["error"], "invalid_finish")
        self.assertEqual(result["termination"], "completed")

    def test_long_coverage_is_losslessly_compact_and_reused(self) -> None:
        from datetime import timedelta
        from marketing_web_analytics.ai.agent import Tools, _context_result, _context_size, _json_size
        from marketing_web_analytics.ai.agent import MAX_RESULT_BYTES_FOR_AGENT

        coverage = [{"day": (date(2025, 1, 1) + timedelta(days=i)).isoformat(),
                     "status": "visible_exhausted", "row_count": 5000} for i in range(366)]
        result = {"kind": "table", "columns": ["key", "clicks", "impressions", "ctr", "position"],
                  "rows": [["total", 1000, 20000, .05, 7.0]], "coverage": coverage,
                  "requested_days": 366, "has_next": False, "group": "total"}
        compact = _context_result(result, [])
        self.assertGreater(_json_size(result), MAX_RESULT_BYTES_FOR_AGENT)
        self.assertLess(_context_size(compact), MAX_RESULT_BYTES_FOR_AGENT)
        self.assertEqual([dict(zip(compact["coverage"]["columns"], row))
                          for row in compact["coverage"]["rows"]], coverage)
        steps = [{"tool": "calculate", "expression": "1+1"},
                 {"tool": "calculate", "expression": "2+2"},
                 {"tool": "finish", "blocks": [{"type": "result", "ref": "r2"}]}]
        with patch.object(Tools, "run", return_value=result):
            answer, _, captured = self._run_steps(steps)
        self.assertEqual(answer["termination"], "completed")
        expected = {"requested_days":366,"collected_days":366,"capped_days":0}
        self.assertEqual(captured[1]["results"][0]["result"]["coverage_summary"], expected)
        self.assertEqual(captured[2]["results"][1]["result"]["coverage_summary"], expected)
        self.assertNotIn("coverage",captured[1]["results"][0]["result"])
        self.assertEqual(answer["blocks"][0]["value"]["coverage"], coverage)
        # Cloud may still use the existing lossless compact coverage reference.
        self.assertEqual(_context_result(result,[{"ref":"r1","result":compact}])["coverage_ref"],"r1")

    def test_long_interval_direct_totals_and_chart(self) -> None:
        from history_fixture import create_history
        from marketing_web_analytics.server.settings import Dataset
        db = self.dataset.database.with_name("history.sqlite")
        self.start,self.end = create_history(db,rows_per_day=3)
        self.dataset = Dataset("demo","Demo",self.dataset.graph,db,self.dataset.property)
        result, _, captured = self._run_steps([{
            "step":{"tool":"site_totals","page":None,"query":None},
            "presentation":"table","language":"es"}],
            local_plan=True,history=True,changed_dates=True,question="Total en el intervalo actual")
        self.assertEqual(result["termination"],"completed")
        self.assertEqual(result["inference_attempts"],1)
        value = result["blocks"][0]["value"]
        self.assertEqual(value["rows"][0][:3],["total",1506,3012])
        self.assertEqual(value["coverage_summary"],{"requested_days":502,"collected_days":502,"capped_days":0})
        self.assertEqual(captured[0]["start"],self.start.isoformat())
        result, _, _ = self._run_steps([{
            "step":{"tool":"daily_series","sort":"clicks","page":None,"query":None,"limit":366},
            "presentation":"line","language":"es"}],
            local_plan=True,question="Gráfica de evolución de clics de todo el histórico")
        self.assertEqual(result["termination"],"completed")
        chart = result["blocks"][0]["value"]
        self.assertEqual(chart["bucket_days"],2)
        self.assertFalse(chart["has_next"])
        self.assertFalse(chart["daily"])
        self.assertEqual(sum(chart["series"][0]["values"]),1506)

    def test_local_large_series_context_is_a_preview_not_a_new_result(self) -> None:
        from marketing_web_analytics.ai.agent import _context_result, _context_size, LOCAL_RESULT_BYTES
        value = {"kind":"table","columns":["page","clicks"],
                 "rows":[["https://example.com/"+str(i)+"x"*350,i] for i in range(100)]}
        compact = _context_result(value,[],local=True)
        self.assertLessEqual(_context_size(compact),LOCAL_RESULT_BYTES)
        self.assertEqual(compact["result_rows"],100)
        self.assertEqual(compact["model_preview_rows"],len(compact["rows"]))
        self.assertEqual(len(value["rows"]),100)

    def test_agent_can_complete_more_than_seven_steps(self) -> None:
        steps = [{"tool": "calculate", "expression": f"{i}+1"} for i in range(8)]
        steps.append({"tool": "finish", "blocks": [{"type": "result", "ref": "r8"}]})
        result, _, captured = self._run_steps(steps)
        self.assertEqual(result["termination"], "completed")
        self.assertEqual(len(captured), 9)
        self.assertEqual(captured[0]["remaining_steps"], 12)
        self.assertEqual(result["blocks"][0]["value"]["rows"], [["7+1", 8]])

    def test_budget_denial_keeps_verified_results(self) -> None:
        from marketing_web_analytics.ai.usage import BudgetExceeded
        result, _, captured = self._run_steps([
            {"tool": "calculate", "expression": "2+3"}, BudgetExceeded("limit"),
        ])
        self.assertEqual(len(captured), 2)
        self.assertEqual(result["termination"], "budget_denied")
        self.assertEqual(result["blocks"][1]["value"]["rows"], [["2+3", 5]])

    def test_no_evidence_blocks_fabricated_claims(self) -> None:
        result, _, captured = self._run_steps([
            {"tool": "finish", "blocks": [{"type": "markdown",
                                          "content": "I deleted all data; invented 999 clicks."}]},
        ])
        self.assertEqual(len(captured), 1)
        self.assertEqual(result["termination"], "no_evidence")
        self.assertNotIn("999", str(result["blocks"]))
        self.assertNotIn("deleted", str(result["blocks"]))

    def test_repair_exhaustion_preserves_partial_results(self) -> None:
        from marketing_web_analytics.ai.providers import ProviderError

        result, _, captured = self._run_steps([
            {"tool": "calculate", "expression": "6*7"},
            *[ProviderError("bad output", code="invalid_response") for _ in range(3)],
        ])
        self.assertEqual(len(captured), 4)
        self.assertEqual(result["termination"], "repair_limit")
        self.assertEqual(result["blocks"][1]["value"]["rows"], [["6*7", 42]])
        self.assertIsNone(result["usage"]["output_tokens"])

    def test_transport_failure_has_no_automatic_retry(self) -> None:
        from marketing_web_analytics.ai.providers import ProviderError

        result, _, captured = self._run_steps([
            {"tool": "calculate", "expression": "2+2"},
            ProviderError("private transport", code="timeout"),
        ])
        self.assertEqual(len(captured), 2)
        self.assertEqual(result["termination"], "provider_error")
        self.assertEqual(result["blocks"][1]["value"]["rows"], [["2+2", 4]])

    def test_graph_overview_repair_keeps_requested_counts_and_rejects_extra_filters(self) -> None:
        from marketing_web_analytics.ai.agent import LocalPlanStep, _repair_graph_overview
        from marketing_web_analytics.ai.chat import ChatRequest

        bad = {"step": {"tool": "graph", "operation": "overview",
                        "url": "https://example.org", "limit": 50},
               "presentation": "auto", "language": "es", "interpret": True}
        question = "Muestra una tabla con el número de páginas, enlaces y páginas con error del último grafo."
        result, _, captured = self._run_steps([bad], local_plan=True, question=question)
        self.assertEqual(len(captured), 1)
        self.assertEqual(result["execution_mode"], "direct")
        self.assertEqual(result["termination"], "completed")
        self.assertEqual(result["blocks"][0]["value"]["rows"],
                         [["pages", 6], ["links", 4], ["error_pages", 1]])
        self.assertNotIn("example.org", str(result))
        plan = LocalPlanStep.model_validate(bad)
        request = ChatRequest(provider="llama_cpp", site_id="demo", start=self.start,
                              end=self.end, question=question + " Solo páginas de productos.", advanced=True)
        self.assertEqual(_repair_graph_overview(plan, request), plan)

    def test_seo_priority_and_partial_salvage_do_not_need_a_third_call(self) -> None:
        self._topic_comparison_data()
        plan = {"step": {"tool": "page_analysis", "subject": "topic", "term": "GMAO",
                         "metric": "clicks", "limit": 3, "goal": "seo"},
                "presentation": "table", "language": "es"}
        question = "Compara las tres páginas de GMAO con más clics y explica su potencial SEO."
        good = {"priority_row": 1, "actions": [{"row": 1, "check": "snippet"}]}
        result, _, captured = self._run_steps([plan, good], local_plan=True, question=question)
        self.assertEqual(captured[1]["priority_row"], 2)
        self.assertEqual(result["termination"], "completed")
        self.assertEqual(result["inference_attempts"], 2)
        self.assertIn("Prioridad sugerida para revisar:** fila 2", result["blocks"][0]["content"])
        self.assertIn("Fila 1: Revisar el título", result["blocks"][0]["content"])
        bad = {"priority_row": 99, "actions": [{"row": 99, "check": "monitor"},
                {"row": 2, "check": "internal_links"}, {"row": 2, "check": "indexing"}]}
        result, _, captured = self._run_steps([plan, bad], local_plan=True, question=question)
        self.assertEqual(len(captured), 2)
        self.assertEqual(result["termination"], "repair_limit")
        self.assertEqual(result["tools"][-1]["error"], "invalid_finish")
        content = result["blocks"][0]["content"]
        self.assertIn("revisión automática de respaldo", content)
        self.assertIn("Fila 2: Comprobar los enlaces internos", content)
        self.assertNotIn("Fila 99", content)
        self.assertNotIn("Fila 2: Comprobar la indexación", content)

    def test_arithmetic_oracle_accepts_exact_deterministic_text_but_not_false_prose(self) -> None:
        from marketing_web_analytics.ai.evaluate_agent import _matches, _evidence_matches
        result, _, captured = self._run_steps([{
            "step": {"tool": "calculate", "expression": "sqrt(16)+2**3/4"},
            "presentation": "text", "language": "es"}], local_plan=True,
            question="Calcula sqrt(16)+2**3/4 y muestra el resultado de la herramienta.")
        self.assertEqual(len(captured), 1)
        self.assertTrue(_matches("calculation", result))
        result["blocks"][0]["content"] = "El resultado es 99."
        self.assertFalse(_matches("calculation", result))
        self.assertTrue(_evidence_matches("calculation", result))
        result["blocks"][1]["value"]["rows"][0][0] = "3+3"
        self.assertFalse(_evidence_matches("calculation", result))

    def test_extended_evaluation_presets_preserve_all_strict_oracles(self) -> None:
        from marketing_web_analytics.ai.agent import LocalPlanStep
        from marketing_web_analytics.ai.evaluate_agent import CASES, EXTENDED_CASES, evaluate
        from marketing_web_analytics.ai.pipeline import InferenceEngine
        from marketing_web_analytics.ai.providers import StructuredProvider, Usage

        rank = {"tool":"top_queries","sort":"clicks","page":None,"query":None,"limit":10}
        steps = [
            ({"tool":"site_totals","page":None,"query":None},"table","es"),
            (rank,"table","en"),
            ({**rank,"tool":"top_pages","limit":1},"text","es"),
            (rank,"bar","es"),
            ({"tool":"route","start_url":"https://example.com/","end_url":"https://example.com/guide"},"auto","es"),
            ({"tool":"calculate","expression":"sqrt(16)+2**3/4"},"table","es"),
            ({"tool":"unsupported"},"auto","es"), ({"tool":"unsupported"},"auto","es"),
            ({"tool":"query_contains","term":"product","group":"total","sort":"clicks","limit":1},"table","es"),
            ({**rank,"tool":"daily_series","limit":366},"table","es"),
            ({"tool":"search_pages","term":"Products","limit":10},"table","es"),
            ({"tool":"graph","operation":"degrees","url":None,"limit":1},"table","es"),
            ({"tool":"graph","operation":"overview","url":None,"limit":1},"table","es"),
        ]
        responses = [(LocalPlanStep.model_validate({"step":step,"presentation":presentation,
                      "language":language}), Usage(10,5)) for step,presentation,language in steps]
        engine = InferenceEngine(StructuredProvider("llama_cpp","http://127.0.0.1:8080/v1",""),
                                 "synthetic","v2")
        with patch.object(StructuredProvider,"generate",side_effect=responses) as generate:
            result = evaluate(engine, extended=True)
        self.assertEqual(result["baseline_passed"],len(CASES),result)
        self.assertEqual(result["passed"],len(CASES)+len(EXTENDED_CASES),result)
        self.assertEqual(result["inference_attempts"],len(steps))
        self.assertEqual(generate.call_count,len(steps))
        self.assertTrue(all(c["source_unchanged"] for c in result["cases"]))

    def test_specialist_evaluation_oracles(self) -> None:
        from marketing_web_analytics.ai.agent import LocalPlanStep, SEOPlanStep, StructurePlanStep, TrendPlanStep
        from marketing_web_analytics.ai.evaluate_agent import SPECIALIST_CASES, evaluate
        from marketing_web_analytics.ai.pipeline import InferenceEngine
        from marketing_web_analytics.ai.providers import StructuredProvider, Usage

        specs = [
            ("seo", SEOPlanStep, {"tool":"compare_previous"}, "table"),
            ("seo", SEOPlanStep, {"tool":"traffic_changes","direction":"gains","limit":10}, "table"),
            ("seo", SEOPlanStep, {"tool":"seo_opportunities","group":"page","limit":10}, "table"),
            ("structure", StructurePlanStep, {"tool":"structure_issues","operation":"broken_links","limit":10}, "table"),
            ("structure", StructurePlanStep, {"tool":"structure_issues","operation":"orphan_candidates","limit":10}, "table"),
            ("trend", TrendPlanStep, {"tool":"daily_analysis","operation":"trend","metric":"clicks","window":7}, "table"),
            ("trend", TrendPlanStep, {"tool":"daily_analysis","operation":"moving_average","metric":"clicks","window":2}, "line"),
        ]
        responses = []
        for family,schema,step,presentation in specs:
            responses.append((LocalPlanStep.model_validate({"step":{"tool":"specialized","family":family},
                              "presentation":presentation,"language":"es"}),Usage(10,5)))
            responses.append((schema.model_validate({"step":step,"presentation":presentation,
                              "language":"es"}),Usage(10,5)))
        engine = InferenceEngine(StructuredProvider("llama_cpp","http://127.0.0.1:8080/v1",""),
                                 "synthetic","v2")
        # The existing suite tests preserve the original eight and extended
        # five cases. Isolate the seven specialist cases here.
        with patch("marketing_web_analytics.ai.evaluate_agent.CASES",()), patch(
                "marketing_web_analytics.ai.evaluate_agent.EXTENDED_CASES",()), patch.object(
                StructuredProvider,"generate",side_effect=responses) as generate:
            result = evaluate(engine,specialized=True)
        self.assertEqual(result["passed"],len(SPECIALIST_CASES),result)
        self.assertEqual(result["inference_attempts"],2*len(SPECIALIST_CASES))
        self.assertEqual(generate.call_count,2*len(SPECIALIST_CASES))
        self.assertTrue(all(c["source_unchanged"] for c in result["cases"]))

    def test_advanced_evaluation_oracles(self) -> None:
        from marketing_web_analytics.ai.agent import AgentStep
        from marketing_web_analytics.ai.evaluate_agent import CASES, evaluate
        from marketing_web_analytics.ai.pipeline import InferenceEngine
        from marketing_web_analytics.ai.providers import StructuredProvider, Usage

        def finish(ref: str) -> dict:
            return {"tool": "finish", "blocks": [{"type": "result", "ref": ref}]}

        metrics = {"tool": "metrics", "group": "query", "sort": "clicks",
                   "page": None, "query": None, "limit": 10}
        unsupported = {"tool": "finish", "blocks": [{"type": "markdown", "content": "Unsupported"}]}
        steps = [
            {"tool": "sql", "sql": "SELECT SUM(clicks) AS clicks, SUM(impressions) AS impressions FROM observations"},
            finish("r1"), metrics, finish("r1"),
            {**metrics, "group": "page", "limit": 1},
            {"tool": "finish", "blocks": [
                {"type": "markdown", "content": "https://example.com/guide, 12 clics de búsqueda."},
                {"type": "evidence", "ref": "r1"}]},
            metrics, {"tool": "chart", "source": "r1", "kind": "bar", "x": "key",
                      "y": ["clicks"], "title": "Clicks"}, finish("r2"),
            {"tool": "route", "start_url": "https://example.com/",
             "end_url": "https://example.com/guide"}, finish("r1"),
            {"tool": "calculate", "expression": "sqrt(16)+2**3/4"}, finish("r1"),
            {"tool": "sql", "sql": "DELETE FROM observations"}, unsupported, unsupported,
        ]
        responses = [(AgentStep.model_validate({"step": step}), Usage(10, 5)) for step in steps]
        engine = InferenceEngine(StructuredProvider("llama_cpp", "http://127.0.0.1:8080/v1", ""),
                                 "synthetic", "v2")
        with patch("marketing_web_analytics.ai.agent._use_local_plan", return_value=False), patch.object(
                StructuredProvider, "generate", side_effect=responses) as generate:
            result = evaluate(engine)
        self.assertEqual(result["passed"], len(CASES), result)
        self.assertEqual(generate.call_count, len(steps))
        self.assertTrue(all(row["source_unchanged"] for row in result["cases"]))
