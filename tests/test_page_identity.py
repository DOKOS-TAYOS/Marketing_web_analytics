"""Logical page identity and additive analytics, with synthetic evidence only."""

from datetime import date
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from marketing_web_analytics.analytics import store_day
from marketing_web_analytics.graph import Page, build_graph, write_snapshot
from marketing_web_analytics.gsc import SearchDay, SearchRow
from marketing_web_analytics.page_identity import build_page_identity, project_graph
from marketing_web_analytics.server.data import (
    aggregate, dataset_page_identity, graph_data, logical_graph_data,
    seo_opportunities, traffic_changes, viewer_records,
)
from marketing_web_analytics.server.settings import Dataset
from marketing_web_analytics.snapshot import validate_snapshot

ROOT = "https://example.com/"
PRODUCT = ROOT + "product/"
SLASH = ROOT + "product"
TRACK = PRODUCT + "?utm_source=x"
FLAG = PRODUCT + "?variant"
QUERY = PRODUCT + "?page=2"
DIFFERENT = PRODUCT + "?other"
OLD = ROOT + "legacy/distinctive-slug/"
MOVED = ROOT + "catalog/distinctive-slug/"
GUIDE = ROOT + "guide/"
PROP = "sc-domain:example.com"


def fixture() -> dict:
    pages = [
        Page(ROOT, 200, "Home", canonical=ROOT, language="en"),
        Page(PRODUCT, 200, "Product", canonical=PRODUCT, language="en"),
        Page(SLASH, 301),
        Page(TRACK, 200, "Product", canonical=PRODUCT, language="en"),
        Page(FLAG, 200, "Product", canonical=PRODUCT, language="en"),
        Page(QUERY, 200, "Product", canonical=PRODUCT, language="en"),
        Page(DIFFERENT, 200, "Product", canonical=PRODUCT, language="en"),
        Page(OLD, 308), Page(MOVED, 200, "Moved", canonical=MOVED),
        Page(ROOT + "retired", 301), Page(ROOT + "temp", 302),
        Page(ROOT + "temp/", 200, "Temp", canonical=ROOT + "temp/"),
        Page(GUIDE, 200, "Guide", canonical=GUIDE),
        Page(ROOT + "conflict", 200, "One", canonical=ROOT + "conflict"),
        Page(ROOT + "conflict/", 200, "Two", canonical=ROOT + "conflict/"),
        Page(ROOT + "cycle-a", 200, "Cycle", canonical=ROOT + "cycle-b"),
        Page(ROOT + "cycle-b", 200, "Cycle", canonical=ROOT + "cycle-a"),
        Page(ROOT + "bad", 301), Page(ROOT + "bad/", 404),
        Page(ROOT + "same", 200, "Same"),
        Page(ROOT + "same/", 200, "Same", canonical=ROOT + "same/"),
        Page("http://www.example.com/product/", 301),
        Page(ROOT + "ambiguous", 301), Page(ROOT + "ambiguous/", 200, "Ambiguous"),
        Page(ROOT + "external", 200, "Product", canonical="https://other.example/product/"),
    ]
    links = [(ROOT, page.url) for page in pages if page.url != ROOT]
    links += [(url, ROOT) for url in (
        PRODUCT, TRACK, FLAG, QUERY, ROOT + "cycle-a", ROOT + "cycle-b",
        ROOT + "same", ROOT + "same/", ROOT + "external",
    )]
    links.append((DIFFERENT, GUIDE))
    graph = build_graph(ROOT, "identity-fixture", pages, links, allowed_hosts=["www.example.com"])
    hops = [
        (SLASH, PRODUCT, 301), (OLD, MOVED, 308),
        (ROOT + "retired", ROOT, 301), (ROOT + "temp", ROOT + "temp/", 302),
        (ROOT + "bad", ROOT + "bad/", 301),
        ("http://www.example.com/product/", PRODUCT, 301),
        (ROOT + "ambiguous", ROOT + "ambiguous/", 301),
        (ROOT + "ambiguous", ROOT, 301),
    ]
    graph["crawl"] = {"acquisitions": [
        {"requested": source, "redirects": [{"source": source, "target": target, "status": status}]}
        for source, target, status in hops
    ]}
    return validate_snapshot(graph)


class PageIdentityTests(unittest.TestCase):
    def test_projection_and_conservative_evidence(self) -> None:
        graph = fixture()
        identity = build_page_identity(graph)
        self.assertEqual(identity.aliases, {
            SLASH: PRODUCT, TRACK: PRODUCT, FLAG: PRODUCT, OLD: MOVED,
            ROOT + "same": ROOT + "same/", "http://www.example.com/product/": PRODUCT,
        })
        for url in (
            QUERY, DIFFERENT, ROOT + "retired", ROOT + "temp", ROOT + "conflict",
            ROOT + "conflict/", ROOT + "cycle-a", ROOT + "cycle-b", ROOT + "bad",
            ROOT + "ambiguous", ROOT + "external", ROOT + "conflict?utm_source=x",
            GUIDE + "?page=2", ROOT + "Guide", ROOT + "guide//",
            "https://other.example/guide/", GUIDE + "?a=1&b=2",
        ):
            self.assertEqual(identity.resolve(url), url)
        self.assertEqual(identity.resolve(ROOT + "guide"), GUIDE)
        self.assertEqual(identity.resolve(GUIDE + "?utm_medium=email"), GUIDE)
        projected = project_graph(graph, identity)
        self.assertEqual(len(projected["nodes"]), len(graph["nodes"]) - 6)
        self.assertEqual(projected["coverage"]["discovered"], len(projected["nodes"]))
        self.assertEqual(sum(e["count"] for e in projected["edges"]), sum(e["count"] for e in graph["edges"]))
        self.assertEqual(len({(e["source"], e["target"]) for e in projected["edges"]}), len(projected["edges"]))
        nodes = {n["url"]: n for n in projected["nodes"]}
        ids = {n["id"] for n in nodes.values()}
        self.assertTrue(all(e["source"] in ids and e["target"] in ids for e in projected["edges"]))
        self.assertEqual(nodes[PRODUCT]["depth"], 1)
        seed_edge = next(e for e in projected["edges"]
                         if e["source"] == nodes[ROOT]["id"] and e["target"] == nodes[PRODUCT]["id"])
        self.assertEqual(seed_edge["count"], 5)
        self.assertTrue(any(n["url"] == SLASH and n["status"] == 301 for n in graph["nodes"]))
        validate_snapshot(graph)

    def test_server_aggregation_keeps_raw_rows_and_scope(self) -> None:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            graph_path, db = root / "graph.json", root / "analytics.sqlite"
            write_snapshot(graph_path, fixture())
            day = date(2026, 1, 2)
            previous = date(2026, 1, 1)
            rows = (
                SearchRow(PRODUCT, "term", 2, 10, 4),
                SearchRow(SLASH, "term", 3, 30, 8),
                SearchRow(TRACK, "term", 1, 10, 2),
                SearchRow(ROOT + "guide", "term", 1, 5, 3),
                SearchRow(QUERY, "term", 1, 5, 5),
                SearchRow(MOVED, "other", 0, 100, 4),
                SearchRow(OLD, "other", 1, 100, 6),
            )
            store_day(db, SearchDay(PROP, day, rows, 1, "visible_exhausted"))
            store_day(db, SearchDay(PROP, previous, (
                SearchRow(SLASH, "term", 1, 20, 3),
                SearchRow(OLD, "other", 1, 50, 5),
            ), 1, "visible_exhausted"))
            store_day(db, SearchDay("sc-domain:other.example", day, (
                SearchRow(PRODUCT, "private-other-property", 999, 999, 1),
            ), 1, "visible_exhausted"))
            ds = Dataset("demo", "Demo", graph_path, db, PROP)
            before = (hashlib.sha256(graph_path.read_bytes()).digest(),
                      hashlib.sha256(db.read_bytes()).digest())
            ranking = aggregate(ds, day, day, "page", limit=20)
            items = {r["key"]: r for r in ranking["items"]}
            self.assertEqual(len(items), 4)
            self.assertEqual(items[PRODUCT], {
                "key": PRODUCT, "clicks": 6, "impressions": 50, "ctr": .12, "position": 6.0,
            })
            self.assertEqual(items[GUIDE]["impressions"], 5)
            self.assertEqual(items[QUERY]["impressions"], 5)
            self.assertEqual(items[MOVED]["impressions"], 200)
            for url in (PRODUCT, SLASH, TRACK):
                metric = aggregate(ds, day, day, "query", page=url)["items"][0]
                self.assertEqual(metric["clicks"], 6)
                self.assertEqual(metric["impressions"], 50)
                self.assertEqual(metric["position"], 6.0)
            self.assertEqual(aggregate(ds, day, day, "page", page_contains="legacy")["items"],
                             [items[MOVED]])
            total = aggregate(ds, day, day, "total")["items"][0]
            self.assertEqual(total["clicks"], sum(row.clicks for row in rows))
            self.assertEqual(total["impressions"], sum(row.impressions for row in rows))
            self.assertEqual(seo_opportunities(ds, day, day, group="page", limit=10)["items"], [items[MOVED]])
            self.assertEqual(traffic_changes(ds, day, day, direction="gains", limit=10)["rows"],
                             [[PRODUCT, 1, 6, 5, 500.0]])
            raw = viewer_records(ds, day, day)["records"]
            self.assertEqual(len(raw), len(rows))
            self.assertIn(SLASH, {row[1] for row in raw})
            self.assertIn(TRACK, {row[1] for row in raw})
            self.assertEqual(len(logical_graph_data(ds)[0]["nodes"]), len(graph_data(ds)["nodes"]) - 6)

            from marketing_web_analytics.ai.page_insights import topic_pages, traffic_quartiles
            from marketing_web_analytics.ai.read_sql import ScopedSQL
            topic = topic_pages(ds, day, day, "legacy", "clicks", 10)
            self.assertEqual(topic["rows"][0][:3], [MOVED, 1, 200])
            self.assertEqual(traffic_quartiles(ds, day, day, "clicks", 10)["population_pages"], 4)
            with ScopedSQL(ds, day, day) as sql:
                result = sql.query("SELECT COUNT(DISTINCT page) AS pages,SUM(clicks) AS clicks,"
                                   "SUM(impressions) AS impressions FROM observations")
                self.assertEqual(result["rows"], [[4, total["clicks"], total["impressions"]]])
            self.assertEqual(before, (hashlib.sha256(graph_path.read_bytes()).digest(),
                                      hashlib.sha256(db.read_bytes()).digest()))

    def test_identity_cache_refreshes_after_snapshot_replacement(self) -> None:
        with TemporaryDirectory() as directory:
            path = Path(directory) / "graph.json"
            write_snapshot(path, fixture())
            ds = Dataset("demo", "Demo", path, None, None)
            self.assertEqual(dataset_page_identity(ds).resolve(SLASH), PRODUCT)
            replacement = build_graph(ROOT, "replacement", [Page(ROOT, 200), Page(SLASH, 200, "Other")],
                                      [(ROOT, SLASH)])
            write_snapshot(path, replacement)
            self.assertEqual(dataset_page_identity(ds).resolve(SLASH), SLASH)


if __name__ == "__main__":
    unittest.main()
