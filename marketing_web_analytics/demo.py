"""Reproducible, entirely synthetic offline product walkthrough."""

from datetime import date
from pathlib import Path

from .analytics import store_day, summarize_pages
from .graph import Page, build_graph, write_snapshot
from .gsc import SearchDay, SearchRow
from .html import parse_html
from .viewer import export_viewer


def create_demo(directory: Path) -> Path:
    """Generate a fresh directory; never replace an existing demo or user data."""
    directory.mkdir(parents=True, exist_ok=False)
    root = "https://example.com/"
    documents = {
        root: '<title>Demo home</title><a href="/products">Products</a><a href="/gone">Old link</a>',
        root + "products": '<title>Products</title><a href="/guide">Guide</a>',
        root + "guide": '<title>Guide</title><a href="/products">Products</a>',
        root + "unlinked": '<title>Sitemap-only page</title>',
    }
    pages = []
    links = []
    for url, document in documents.items():
        page, targets = parse_html(url, document)
        pages.append(page)
        links.extend((url, target) for target in targets)
    pages.append(Page(root + "gone", 404))
    graph = build_graph(root, "synthetic-demo", pages, links, discovered=[root + "pending"])
    for node in graph["nodes"]:
        if node["url"] == root + "unlinked":
            node["discovery_sources"] = ["sitemap"]
    graph_path = directory / "graph.json"
    db = directory / "analytics.sqlite"
    viewer = directory / "viewer.html"
    write_snapshot(graph_path, graph)
    prop = "sc-domain:example.com"
    start, end = date(2026, 11, 1), date(2026, 11, 2)
    for day, clicks, impressions in ((start, 1, 150), (end, 2, 200)):
        store_day(db, SearchDay(prop, day, (
            SearchRow(root + "products", "example product", clicks, impressions, 7.0),
            SearchRow(root + "guide", "example guide", 12, 100, 3.0),
            SearchRow(root + "not-in-graph", "example unmatched", 1, 10, 9.0),
        ), 1, "visible_exhausted"))
    summary = summarize_pages(db, prop, start, end, include_details=True)
    export_viewer(graph_path, viewer, summary=summary)
    return viewer
