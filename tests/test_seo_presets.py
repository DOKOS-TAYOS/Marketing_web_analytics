"""Specialist calculations on synthetic local data; no real inference."""

import hashlib
import importlib.util
import unittest
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from marketing_web_analytics.analytics import store_day
from marketing_web_analytics.demo import create_demo
from marketing_web_analytics.gsc import SearchDay, SearchRow

OPTIONAL = all(importlib.util.find_spec(m) is not None for m in ("fastapi", "httpx", "pydantic"))


@unittest.skipUnless(OPTIONAL, "Install server and ai extras")
class SpecialistTests(unittest.TestCase):
    def setUp(self) -> None:
        from marketing_web_analytics.server.settings import Dataset
        from marketing_web_analytics.ai.chat import ChatRequest

        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "demo"
        create_demo(root)
        self.db = root / "analytics.sqlite"
        self.dataset = Dataset("demo", "Demo", root/"graph.json", self.db, "sc-domain:example.com")
        self.request = ChatRequest(provider="llama_cpp", site_id="demo",
                                   start=date(2026,11,2), end=date(2026,11,2),
                                   question="Synthetic specialist test", advanced=True)
        self.prop = "sc-domain:example.com"

    def test_period_comparison_and_coverage(self) -> None:
        from marketing_web_analytics.ai.seo_presets import compare_previous

        result = compare_previous(self.dataset, self.request)
        self.assertTrue(result["comparable_coverage"])
        rows = {r[0]:r[1:] for r in result["rows"]}
        self.assertEqual(rows["clicks"][:3], [14,15,1])
        self.assertAlmostEqual(rows["clicks"][3], 100/14)
        self.assertEqual(rows["impressions"][:3], [260,310,50])
        self.assertAlmostEqual(rows["ctr_pct (delta pp)"][2], 100*(15/310-14/260))
        self.assertIsNone(rows["ctr_pct (delta pp)"][3])
        missing = compare_previous(self.dataset, self.request.model_copy(
            update={"start":date(2026,11,1),"end":date(2026,11,1)}))
        self.assertFalse(missing["comparable_coverage"])
        self.assertTrue(all(r[3:] == [None,None] for r in missing["rows"]))

    def test_long_comparison_and_daily_statistics_use_all_history(self) -> None:
        from datetime import timedelta
        from history_fixture import create_history
        from marketing_web_analytics.server.settings import Dataset
        from marketing_web_analytics.ai.seo_presets import compare_previous, rank_changes, daily_analysis

        db = self.db.with_name("long.sqlite")
        start, end = create_history(db, rows_per_day=3)
        dataset = Dataset("demo", "Demo", self.dataset.graph, db, self.prop)
        whole = self.request.model_copy(update={"start":start,"end":end})
        latter = whole.model_copy(update={"start":start+timedelta(days=251)})
        comparison = compare_previous(dataset,latter)
        self.assertTrue(comparison["comparable_coverage"])
        self.assertEqual(comparison["rows"][0], ["clicks",753,753,0,0.0])
        changes = rank_changes(dataset,latter,"gains",10)
        self.assertTrue(changes["comparable_coverage"])
        self.assertEqual(changes["rows"], [])
        trend = daily_analysis(dataset,whole,"trend","clicks",7)
        self.assertTrue(trend["analysis_available"])
        self.assertEqual(dict(trend["rows"]), {"days":502,"mean":3.0,"slope_per_day":0.0})
        moving = daily_analysis(dataset,whole,"moving_average","clicks",2)
        self.assertTrue(moving["analysis_available"])
        self.assertEqual(len(moving["rows"]),500)
        self.assertTrue(moving["display_sampled"])
        self.assertEqual(moving["rows"][0],[start.isoformat(),3,None])
        self.assertEqual(moving["rows"][-1],[end.isoformat(),3,3.0])

    def test_traffic_changes_observed_groups_only_and_scope(self) -> None:
        from marketing_web_analytics.ai.seo_presets import rank_changes

        store_day(self.db, SearchDay(self.prop,date(2026,11,2),(
            SearchRow("https://example.com/products","example product",2,200,7.0),
            SearchRow("https://example.com/guide","example guide",3,100,3.0),
            SearchRow("https://example.com/new","new",99,100,4.0),
        ),1,"visible_exhausted"))
        store_day(self.db, SearchDay("sc-domain:other.example",date(2026,11,2),(
            SearchRow("https://other.example/","other",999,1000,1.0),
        ),1,"visible_exhausted"))
        before = hashlib.sha256(self.db.read_bytes()).digest()
        self.assertEqual(rank_changes(self.dataset,self.request,"gains",10)["rows"],
                         [["https://example.com/products",1,2,1,100.0]])
        self.assertEqual(rank_changes(self.dataset,self.request,"losses",10)["rows"],
                         [["https://example.com/guide",12,3,-9,-75.0]])
        missing = rank_changes(self.dataset,self.request.model_copy(
            update={"start":date(2026,11,1),"end":date(2026,11,1)}),"gains",10)
        self.assertFalse(missing["comparable_coverage"])
        self.assertEqual(missing["rows"], [])
        self.assertEqual(hashlib.sha256(self.db.read_bytes()).digest(), before)

    def test_opportunities_use_fixed_thresholds_before_limit(self) -> None:
        from marketing_web_analytics.ai.seo_presets import opportunities

        store_day(self.db, SearchDay(self.prop,date(2026,11,2),(
            SearchRow("https://example.com/high","high",100,500,2.0),
            SearchRow("https://example.com/a","a",2,200,6.0),
            SearchRow("https://example.com/b","b",2,100,5.0),
            SearchRow("https://example.com/small","small",0,99,5.0),
        ),1,"visible_exhausted"))
        result = opportunities(self.dataset,self.request,"page",1)
        self.assertEqual(result["rows"], [["https://example.com/a",2,200,1.0,6.0]])
        self.assertTrue(result["has_next"])
        self.assertEqual(opportunities(self.dataset,self.request,"query",10)["rows"],
                         [["a",2,200,1.0,6.0],["b",2,100,2.0,5.0]])

    def test_structure_is_snapshot_only_and_orphans_are_candidates(self) -> None:
        from marketing_web_analytics.ai.seo_presets import structure_issues

        self.assertEqual(structure_issues(self.dataset,"broken_links",10)["rows"],
                         [["https://example.com/","https://example.com/gone",404]])
        self.assertEqual(structure_issues(self.dataset,"errors",10)["rows"][0][:2],
                         ["https://example.com/gone",404])
        orphans = structure_issues(self.dataset,"orphan_candidates",10)
        self.assertEqual({row[0] for row in orphans["rows"]},
                         {"https://example.com/unlinked","https://example.com/pending"})
        self.assertIn("Candidatas", orphans["summary_es"])

    def test_daily_statistics_require_complete_calendar_coverage(self) -> None:
        from marketing_web_analytics.ai.seo_presets import daily_analysis

        request = self.request.model_copy(update={"start":date(2026,11,1)})
        trend = daily_analysis(self.dataset,request,"trend","clicks",7)
        self.assertEqual(dict(trend["rows"]), {"days":2,"mean":14.5,"slope_per_day":1.0})
        moving = daily_analysis(self.dataset,request,"moving_average","clicks",2)
        self.assertEqual(moving["rows"], [["2026-11-01",14,None],["2026-11-02",15,14.5]])
        self.assertFalse(daily_analysis(self.dataset,request,"anomalies","clicks",7)["analysis_available"])
        missing = daily_analysis(self.dataset,request.model_copy(
            update={"start":date(2026,10,31)}),"trend","clicks",7)
        self.assertFalse(missing["analysis_available"])

    def test_anomalies_and_zero_variance(self) -> None:
        from marketing_web_analytics.ai.seo_presets import daily_analysis

        start = date(2026,10,1)
        for i in range(14):
            store_day(self.db,SearchDay(self.prop,start+timedelta(days=i),(
                SearchRow("https://example.com/","example",100 if i == 13 else 1,200,4.0),
            ),1,"visible_exhausted"))
        request = self.request.model_copy(update={"start":start,"end":start+timedelta(days=13)})
        result = daily_analysis(self.dataset,request,"anomalies","clicks",7)
        self.assertTrue(result["analysis_available"])
        self.assertEqual(len(result["rows"]),1)
        self.assertEqual(result["rows"][0][:2],["2026-10-14",100])
        self.assertGreater(result["rows"][0][2],3)
        store_day(self.db,SearchDay(self.prop,start+timedelta(days=13),(
            SearchRow("https://example.com/","example",1,200,4.0),
        ),1,"visible_exhausted"))
        result = daily_analysis(self.dataset,request,"anomalies","clicks",7)
        self.assertTrue(result["analysis_available"])
        self.assertEqual(result["rows"],[])

    def test_capped_days_suppress_changes_and_trends(self) -> None:
        from marketing_web_analytics.ai.seo_presets import rank_changes, daily_analysis

        store_day(self.db, SearchDay(self.prop,date(2026,11,3),(
            SearchRow("https://example.com/products","example product",10,200,7.0),
        ),1,"row_cap"))
        req = self.request.model_copy(update={"start":date(2026,11,3),"end":date(2026,11,3)})
        self.assertFalse(rank_changes(self.dataset,req,"gains",10)["comparable_coverage"])
        req = req.model_copy(update={"start":date(2026,11,2)})
        self.assertFalse(daily_analysis(self.dataset,req,"trend","clicks",7)["analysis_available"])


if __name__ == "__main__":
    unittest.main()
