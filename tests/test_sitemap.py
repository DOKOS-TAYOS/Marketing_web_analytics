import unittest

from marketing_web_analytics.network import NetworkPolicy
from marketing_web_analytics.sitemap import SitemapError, parse_sitemap


NS = ' xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'
ROOT = "https://example.com"


def xml(root: str, content: str) -> bytes:
    return f"<{root}{NS}>{content}</{root}>".encode()


class SitemapTests(unittest.TestCase):
    def setUp(self) -> None:
        self.policy = NetworkPolicy(ROOT)

    def test_urlset_scope_and_duplicates(self) -> None:
        body = xml("urlset", """
<url><loc>https://EXAMPLE.com/a?x=1&amp;y=2</loc></url>
<url><loc>https://example.com/a?x=1&amp;y=2</loc></url>
<url><loc>https://other.example/a</loc></url>
<url><loc>http://example.com/a</loc></url>
<url><loc>/relative</loc></url>
<url><loc>https://example.com/a?</loc></url>
<url><loc>https://example.com/a</loc></url>
<url><loc>https://example.com/a</loc><loc>https://example.com/b</loc></url>
""")
        sitemap = parse_sitemap(body, self.policy)
        self.assertEqual(sitemap.pages, (ROOT + "/a?x=1&y=2", ROOT + "/a?", ROOT + "/a"))
        self.assertEqual(sitemap.indexes, ())
        self.assertEqual(sitemap.rejected, 4)
        self.assertEqual(sitemap.duplicates, 1)

    def test_index(self) -> None:
        sitemap = parse_sitemap(xml("sitemapindex",
            "<sitemap><loc>https://example.com/one.xml</loc></sitemap>"), self.policy)
        self.assertEqual(sitemap.pages, ())
        self.assertEqual(sitemap.indexes, (ROOT + "/one.xml",))

    def test_reject_unsafe_and_invalid_xml(self) -> None:
        for body in (
            b"<!DOCTYPE urlset [<!ENTITY x 'test'>]><urlset>&x;</urlset>",
            b"<urlset/>", b"<broken", b"\xff", b"x" * 2_000_001,
            xml("urlset", "<sitemap/>"),
            xml("urlset", "").decode().encode("utf-16"),
        ):
            with self.subTest(body=body[:40]), self.assertRaises(SitemapError):
                parse_sitemap(body, self.policy)

    def test_extensions_do_not_create_discoveries(self) -> None:
        body = xml("urlset", """
<url><loc>https://example.com/page</loc>
<image xmlns="urn:example"><loc>https://example.com/image</loc></image></url>
""")
        self.assertEqual(parse_sitemap(body, self.policy).pages, (ROOT + "/page",))
