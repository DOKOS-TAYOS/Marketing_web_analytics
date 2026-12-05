"""Synthetic export contract and import regressions for pinned CrawlSEO 0.3.6."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from marketing_web_analytics.cli import main
from marketing_web_analytics.crawlseo import UPSTREAM_COMMIT, import_bundle, import_file
from marketing_web_analytics.snapshot import load_snapshot


ROOT = "https://example.com/"


def page(url: str, **fields: object) -> dict:
    return {"crawlId": "c1", "url": url, "statusCode": 200, "redirectUrl": None,
            "title": "Fixture", "description": None, "canonical": None,
            "robotsMeta": None, "h1s": ["Heading"], **fields}


def link(source: str, target: str, internal: bool = True) -> dict:
    return {"crawlId": "c1", "sourceUrl": source, "targetUrl": target,
            "isInternal": internal}


def bundle() -> dict:
    return {"contract_version": 1, "upstream_version": "0.3.6",
            "upstream_commit": UPSTREAM_COMMIT, "site_id": "s1", "domain": "example.com",
            "crawl": {"id": "c1", "status": "COMPLETED",
                      "finished_at": "2026-11-02T00:00:00Z",
                      "pages_found": 2, "max_pages": 20},
            "pages": [page(ROOT), page(ROOT+"child", canonical="/child",
                                      redirectUrl=ROOT+"redirect")],
            "links": [link(ROOT, ROOT+"child"), link(ROOT, ROOT+"child"),
                      link(ROOT, ROOT+"unknown"),
                      link(ROOT, "https://external.example/", False),
                      link(ROOT, "https://www.example.com/"),
                      link(ROOT+"missing", ROOT+"child")]}


class CrawlSEOTests(unittest.TestCase):
    def test_graph_mapping_and_explicit_omissions(self) -> None:
        graph = import_bundle(bundle())
        nodes = {node["url"]: node for node in graph["nodes"]}
        self.assertEqual(graph["coverage"], {"observed": 2, "discovered": 3})
        self.assertEqual(nodes[ROOT+"child"]["depth"], 1)
        self.assertFalse(nodes[ROOT+"unknown"]["observed"])
        self.assertNotIn(ROOT+"redirect", nodes)
        self.assertIsNone(nodes[ROOT+"child"]["canonical"])
        self.assertEqual(sorted(edge["count"] for edge in graph["edges"]), [1, 2])
        crawl = graph["crawl"]
        self.assertEqual(crawl["omitted_external_links"], 1)
        self.assertEqual(crawl["omitted_scope_links"], 1)
        self.assertEqual(crawl["omitted_unobserved_sources"], 1)
        self.assertEqual(crawl["omitted_canonical_fields"], 1)
        self.assertEqual(crawl["reported_redirects"],
                         [{"url": ROOT+"child", "reported_target": ROOT+"redirect"}])

    def test_www_alias_requires_explicit_scope(self) -> None:
        data = bundle()
        data["pages"].append(page("https://www.example.com/"))
        data["crawl"]["pages_found"] = 3
        with self.assertRaises(ValueError):
            import_bundle(data)
        graph = import_bundle(data, allow_www_alias=True)
        self.assertEqual(graph["allowed_hosts"], ["example.com", "www.example.com"])
        self.assertEqual(graph["crawl"]["omitted_scope_links"], 0)

    def test_refuse_version_mixed_crawl_partial_count_and_duplicates(self) -> None:
        for alter in (
            lambda d: d.update(upstream_version="0.4.0"),
            lambda d: d["crawl"].update(status="RUNNING"),
            lambda d: d["crawl"].update(pages_found=1),
            lambda d: d["pages"][0].update(crawlId="other"),
            lambda d: d["links"][0].update(crawlId="other"),
            lambda d: d["pages"][1].update(url=ROOT),
        ):
            data = bundle()
            alter(data)
            with self.assertRaises(ValueError):
                import_bundle(data)

    def test_upstream_link_cap_is_not_complete_coverage(self) -> None:
        data = bundle()
        data["links"] = [link(ROOT, ROOT+"child")] * 10000
        graph = import_bundle(data)
        self.assertTrue(graph["crawl"]["upstream_link_cap_reached"])
        self.assertEqual(graph["edges"][0]["count"], 10000)

    def test_strict_json_input_preserves_destination(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, output = root / "export.json", root / "graph.json"
            output.write_bytes(b"previous")
            cases = (
                (b'{"x":1,"x":2}', "Duplicate JSON member"),
                (b'{"x":NaN}', "Non-finite JSON number"),
                (b"\xff", "Invalid CrawlSEO export encoding or nesting"),
            )
            for content, message in cases:
                source.write_bytes(content)
                with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                    import_file(source, output)
                self.assertEqual(output.read_bytes(), b"previous")
            source.write_bytes(b"{}")
            with patch("marketing_web_analytics.crawlseo.MAX_BUNDLE_BYTES", 1):
                with self.assertRaisesRegex(ValueError, "CrawlSEO export exceeds byte limit"):
                    import_file(source, output)
            self.assertEqual(output.read_bytes(), b"previous")

    def test_cli_atomic_import_and_render(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, output, report = root/"export.json", root/"graph.json", root/"report.html"
            source.write_text(json.dumps(bundle()), encoding="utf-8")
            self.assertEqual(main(["import-crawlseo", str(source), "--output", str(output)]), 0)
            self.assertEqual(load_snapshot(output)["crawl"]["source"], "crawlseo")
            self.assertEqual(main(["render-graph", str(output), "--output", str(report)]), 0)
            self.assertIn("crawlseo_import", report.read_text(encoding="utf-8"))
            before = output.read_bytes()
            source.write_text('{"error":"export_limit_or_page_count_mismatch"}', encoding="utf-8")
            self.assertEqual(main(["import-crawlseo", str(source), "--output", str(output)]), 2)
            self.assertEqual(output.read_bytes(), before)
