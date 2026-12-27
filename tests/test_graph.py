import json
import tempfile
import unittest
from pathlib import Path

from marketing_web_analytics.graph import Page, build_graph, export_graph, normalize_url, page_id


class GraphTests(unittest.TestCase):
    def test_identity(self) -> None:
        self.assertEqual(normalize_url("HTTPS://Example.com:443/A/?x=1#top"),
                         "https://example.com/A/?x=1")
        self.assertEqual(page_id("https://EXAMPLE.com#x"), page_id("https://example.com/"))
        for suffix in ["/A", "/a/", "/a?", "/a?x=1"]:
            self.assertNotEqual(page_id("https://example.com/a"),
                                page_id("https://example.com" + suffix))

    def test_invalid_urls(self) -> None:
        for url in ["ftp://example.com", "//example.com", "https://fixture@example.com",
                    "https://example.com:8080", "https://[v1.foo]/", "https://x.com:", "https://x.com/a\nb", "https://x.com\\a"]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                normalize_url(url)

    def test_graph(self) -> None:
        home = "https://example.com/"
        child = home + "a/b/c"
        orphan = home + "orphan"
        missing = home + "missing"
        graph = build_graph(home, "fixture", [Page(home, 200), Page(child, 200),
                            Page(orphan, 404)], [(home, child), (home, child),
                            (child, home), (child, missing)])
        nodes = {node["url"]: node for node in graph["nodes"]}
        self.assertEqual(nodes[child]["depth"], 1)
        self.assertIsNone(nodes[orphan]["depth"])
        self.assertEqual(nodes[missing]["depth"], 2)
        self.assertFalse(nodes[missing]["observed"])
        self.assertEqual(sorted(edge["count"] for edge in graph["edges"]), [1, 1, 2])
        self.assertEqual(graph["coverage"], {"observed": 3, "discovered": 4})

    def test_invalid_input_preserves_export(self) -> None:
        home = "https://example.com/"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "site_graph.json"
            export_graph(path, home, "first", [Page(home, 200)], [])
            previous = path.read_bytes()
            self.assertEqual(json.loads(previous)["crawl_id"], "first")
            for pages, links in [([Page(home), Page(home)], []),
                                 ([Page(home)], [(home, "https://other.example/")]),
                                 ([Page(home)], [(home + "unknown", home)]),
                                 ([Page(home, 999)], [])]:
                with self.assertRaises(ValueError):
                    export_graph(path, home, "bad", pages, links)
                self.assertEqual(path.read_bytes(), previous)
