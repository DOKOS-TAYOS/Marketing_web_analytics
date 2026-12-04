"""Adversarial and synthetic agent tests; no real inference or network."""
import hashlib
import importlib.util
import unittest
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
        from marketing_web_analytics.ai.agent import AgentStep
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
        steps=[
            {"tool":"sql","sql":"SELECT query,SUM(clicks) AS clicks FROM observations GROUP BY query ORDER BY clicks DESC"},
            {"tool":"chart","source":"r1","kind":"bar","x":"query","y":["clicks"],"title":"Clicks"},
            {"tool":"finish","blocks":[{"type":"markdown","content":"# Results"},
                                         {"type":"result","ref":"r2"},{"type":"result","ref":"r1"}]},
        ]
        captured=[]
        def generate(model,request):
            captured.append(request.data["results"].copy())
            return AgentStep.model_validate({"step":steps[len(captured)-1]}),Usage(10,5)
        with patch("marketing_web_analytics.ai.providers.StructuredProvider.generate",side_effect=generate):
            with TestClient(create_app(settings)) as client:
                denied=client.post("/api/v1/chat",json={**body,"provider":"openai","allow_cloud":True},
                                   auth=auth,headers=headers)
                self.assertEqual(denied.status_code,400)
                self.assertFalse(captured)
                response=client.post("/api/v1/chat",json=body,auth=auth,headers=headers)
                self.assertEqual(response.status_code,200,response.text)
                data=response.json()
                self.assertEqual(len(captured),3)
                self.assertEqual(data["blocks"][1]["value"]["series"][0]["values"],[12,2,1])
                self.assertEqual(data["blocks"][2]["value"]["rows"][0],["example guide",12])
                self.assertEqual(data["usage"]["input_tokens"],30)
                self.assertEqual(data["cost_nanos"],0)
                self.assertNotIn("SECRET OTHER PROPERTY",str(captured))
                self.assertEqual(captured[1][0]["result"]["rows"][0],["example guide",12])
