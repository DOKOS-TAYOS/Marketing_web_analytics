"""Synthetic deterministic commercial analysis and optional lexical clustering."""

import importlib.util
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from marketing_web_analytics.analytics import store_day
from marketing_web_analytics.gsc import SearchDay, SearchRow
from marketing_web_analytics.intelligence.analysis import lexical_clusters, report
from marketing_web_analytics.intelligence.taxonomy import load_taxonomy, normalize
from marketing_web_analytics.server.settings import Dataset


class IntelligenceTests(unittest.TestCase):
    def test_normalization_and_coverage(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "taxonomy.toml"
            path.write_text('version="test"\n[[categories]]\nid="ai"\ndimension="technology"\n'
                            'label="IA"\naliases=["IA","machine learning"]\n'
                            '[[categories]]\nid="energy"\ndimension="sector"\n'
                            'label="Energy"\naliases=["energy"]\n', encoding="utf-8")
            taxonomy = load_taxonomy(path)
            self.assertEqual(normalize("  MACHINE  learning "), "machine learning")
            self.assertEqual(taxonomy.classify("machine learning energy"), ("ai", "energy"))
            self.assertEqual(taxonomy.classify("industrial"), ())
            self.assertEqual(taxonomy.revision, load_taxonomy(path).revision)
            prop = "sc-domain:example.com"
            db = root / "source.sqlite"
            page = "https://example.com/a"
            first, second = date(2026, 11, 1), date(2026, 11, 2)
            store_day(db, SearchDay(prop, first, (SearchRow(page, "machine learning energy", 2, 100, 8),),
                                     1, "visible_exhausted"))
            store_day(db, SearchDay(prop, second, (
                SearchRow(page, "machine learning energy", 3, 200, 8),
                SearchRow(page, "other", 0, 150, 6),
            ), 1, "visible_exhausted"))
            ds = Dataset("demo", "Demo", root / "graph.json", db, prop)
            result = report(ds, second, second, taxonomy)
            self.assertTrue(result["comparable"])
            self.assertEqual(result["terms"][0]["impression_growth"], 1)
            self.assertIn("visibility_growth", result["terms"][0]["signals"])
            self.assertIn("review_ctr", result["terms"][0]["signals"])
            self.assertIsNone(result["terms"][1]["impression_growth"])
            self.assertIn("newly_visible", result["terms"][1]["signals"])
            self.assertTrue(result["taxonomy"]["overlapping"])
            self.assertEqual(sum(c["impressions"] for c in result["taxonomy"]["categories"]), 400)
            self.assertEqual(result["taxonomy"]["unclassified_current_terms"], 1)
            later = report(ds, date(2026, 11, 3), date(2026, 11, 3), taxonomy)
            self.assertFalse(later["comparable"])
            self.assertEqual(later["opportunity_count"], 0)

    @unittest.skipUnless(importlib.util.find_spec("sklearn"), "Optional intelligence extra")
    def test_lexical_sample_and_deduplication(self):
        terms = [{"query": q, "current": {"impressions": 1}}
                 for q in ["machine learning", "MACHINE learning", "solar energy", "solar panel"]]
        result = lexical_clusters(terms, max_terms=2, clusters=2)
        self.assertEqual(result["eligible_raw_terms"], 4)
        self.assertEqual(result["selected_normalized_terms"], 2)
        self.assertEqual(result["selected_raw_terms"], 3)
        self.assertEqual(sum(c["term_count"] for c in result["groups"]), 3)


    def test_semantic_labels_replace_lexical_without_double_counting(self):
        from marketing_web_analytics.intelligence.analysis import summarize_categories
        from marketing_web_analytics.intelligence.taxonomy import Taxonomy, Category
        taxonomy = Taxonomy("v1", "rev", (Category("ai", "technology", "AI", ("ai",)),
                                         Category("energy", "sector", "Energy", ("energy",))))
        terms = [
            {"query": "ai", "current": {"clicks": 1, "impressions": 10},
             "previous": {"impressions": 5}},
            {"query": "energy", "current": {"clicks": 2, "impressions": 20},
             "previous": None},
        ]
        result = summarize_categories(terms, taxonomy, semantic_labels={"ai": ["energy"]})
        groups = {c["id"]: c for c in result["categories"]}
        self.assertEqual(groups["ai"]["impressions"], 0)
        self.assertEqual(groups["energy"]["impressions"], 30)
        self.assertEqual(groups["energy"]["previous_impressions"], 5)
        self.assertEqual(result["semantic_current_terms"], 1)
        self.assertEqual([t["label_source"] for t in terms], ["semantic", "lexical"])
