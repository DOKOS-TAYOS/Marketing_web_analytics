import unittest

from marketing_web_analytics.graph import build_graph
from marketing_web_analytics.html import parse_html


class HtmlTests(unittest.TestCase):
    def test_metadata_and_links(self) -> None:
        url = "https://example.com/"
        html = """<html lang="es"><head><title>A &amp; B</title>
        <base href="/section/"><meta name="DESCRIPTION" content="Example">
        <meta name="robots" content="noindex"><meta name="robots" content="follow">
        <link rel="canonical" href="https://other.example/canonical">
        </head><body><h1>One <em>two</em></h1><h1>Three</h1>
        <a href="item?x=1#top">item</a><a href="item?x=1">item again</a>
        <a href="/Other/">Other</a><a href="#fragment">fragment</a>
        <a href="javascript:alert(1)">bad</a><a href="https://user@example.com/">bad</a>
        <a href="https://other.example/">external</a>
        <template><a href="/hidden">hidden</a><h1>hidden</h1></template>
        <script>const text = '<a href="/script">bad</a>';</script></body></html>"""
        page, targets = parse_html(url, html)
        self.assertEqual(page.title, "A & B")
        self.assertEqual(page.description, "Example")
        self.assertEqual(page.h1, ("One two", "Three"))
        self.assertEqual(page.language, "es")
        self.assertEqual(page.robots, "noindex, follow")
        self.assertEqual(page.canonical, "https://other.example/canonical")
        self.assertEqual(targets, (url + "section/item?x=1", url + "section/item?x=1",
                                   url + "Other/"))
        graph = build_graph(url, "fixture", [page], [(url, target) for target in targets])
        node = next(node for node in graph["nodes"] if node["url"] == url)
        self.assertEqual(node["h1"], ["One two", "Three"])
        self.assertEqual(node["canonical"], page.canonical)
        self.assertEqual(sorted(edge["count"] for edge in graph["edges"]), [1, 2])

    def test_external_base(self) -> None:
        page, targets = parse_html("https://example.com/", """
            <a href="relative">external</a><base href="https://external.example/">
            <a href="https://example.com/absolute">internal</a>""")
        self.assertIsNone(page.title)
        self.assertEqual(targets, ("https://example.com/absolute",))

    def test_relative_identity(self) -> None:
        _, targets = parse_html("https://example.com/dir/page?old=1", """
            <a href="a//b?">one</a><a href="?">two</a>
            <a href="../other//path?x=1#fragment">three</a>""")
        self.assertEqual(targets, ("https://example.com/dir/a//b?",
                                   "https://example.com/dir/page?",
                                   "https://example.com/other//path?x=1"))
