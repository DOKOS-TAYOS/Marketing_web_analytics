"""Network-independent URL identity and structural graph export."""

import hashlib
import json
import os
import re
import tempfile
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable
from urllib.parse import urljoin, urlsplit


def normalize_url(url: str) -> str:
    """Normalize absolute ASCII HTTP(S) URLs without changing path or query."""
    if not url.isascii() or any(ord(c) <= 32 or ord(c) == 127 for c in url):
        raise ValueError("URL must be ASCII and contain no whitespace or controls")
    if "\\" in url:
        raise ValueError("Backslashes are not allowed in URLs")
    parts = urlsplit(url)
    host = parts.hostname
    if parts.scheme not in {"http", "https"} or not host:
        raise ValueError("An absolute HTTP(S) URL is required")
    if parts.username is not None or parts.password is not None:
        raise ValueError("URL credentials are not allowed")
    if "[" in parts.netloc or "]" in parts.netloc or parts.netloc.endswith(":"):
        raise ValueError("Invalid or unsupported authority")
    if len(host) > 253 or not re.fullmatch(r"[a-z0-9.-]+", host) or any(
        not label or len(label) > 63 or label.startswith("-") or label.endswith("-")
        for label in host.split(".")
    ):
        raise ValueError("An ASCII hostname is required")
    port = parts.port
    if port not in {None, 80 if parts.scheme == "http" else 443}:
        raise ValueError("Only the default HTTP(S) port is supported")
    query = "?" + parts.query if "?" in url.split("#", 1)[0] else ""
    return f"{parts.scheme}://{host}{parts.path or '/'}{query}"


def resolve_reference(base: str, href: str) -> str | None:
    """Resolve an HTTP(S) link without discarding meaningful query distinctions."""
    try:
        href = href.strip()
        if not href or href.startswith("#"):
            return None
        if not href.isascii() or any(ord(c) < 32 or ord(c) == 127 for c in href):
            return None
        if "\\" in href:
            return None
        # Preserve query delimiters and repeated slashes during relative resolution.
        reference = urlsplit(href)
        if reference.scheme:
            return normalize_url(href)
        if href.startswith("///"):
            return None
        if reference.netloc:
            return normalize_url(urlsplit(base).scheme + ":" + href)
        if reference.path:
            directory = urlsplit(base).path.rsplit("/", 1)[0] + "/"
            path = reference.path if reference.path.startswith("/") else directory + reference.path
            # The leading dot prevents a path starting with // becoming a new authority.
            target = urljoin(base, "/." + path)
        else:
            target = base.split("?", 1)[0]
        if "?" in href.split("#", 1)[0]:
            target += "?" + reference.query
        return normalize_url(target)
    except ValueError:
        return None


def page_id(url: str) -> str:
    """Stable identifier for a normalized URL."""
    return hashlib.sha256(normalize_url(url).encode("ascii")).hexdigest()


@dataclass(frozen=True)
class Page:
    url: str
    status: int | None = None
    title: str | None = None
    error: str | None = None
    description: str | None = None
    h1: tuple[str, ...] = ()
    language: str | None = None
    canonical: str | None = None
    robots: str | None = None


def build_graph(
    site: str,
    crawl_id: str,
    pages: Iterable[Page],
    links: Iterable[tuple[str, str]],
    *,
    discovered: Iterable[str] = (),
    allowed_hosts: Iterable[str] = (),
) -> dict:
    """Build an explicitly scoped graph from observations and actual hyperlink pairs."""
    site = normalize_url(site)
    hosts = {urlsplit(site).hostname, *allowed_hosts}
    if not isinstance(crawl_id, str) or not crawl_id.strip():
        raise ValueError("A crawl ID is required")

    def scoped(url: str) -> str:
        normalized = normalize_url(url)
        if urlsplit(normalized).hostname not in hosts:
            raise ValueError("URL outside the graph host")
        return normalized

    observed: dict[str, Page] = {}
    for page in pages:
        url = scoped(page.url)
        if url in observed:
            raise ValueError("Duplicate page observation")
        if page.status is not None and (
            type(page.status) is not int or not 100 <= page.status <= 599
        ):
            raise ValueError("Invalid HTTP status")
        if any(value is not None and not isinstance(value, str)
               for value in (page.title, page.error, page.description,
                             page.language, page.canonical, page.robots)):
            raise ValueError("Invalid page metadata")
        if not isinstance(page.h1, tuple) or not all(
            isinstance(value, str) for value in page.h1
        ):
            raise ValueError("Invalid H1 metadata")
        if page.canonical is not None:
            normalize_url(page.canonical)
        observed[url] = page

    urls = {site, *observed, *(scoped(url) for url in discovered)}
    edges: Counter[tuple[str, str]] = Counter()
    adjacency: dict[str, set[str]] = defaultdict(set)
    for source, target in links:
        source, target = scoped(source), scoped(target)
        if source not in observed:
            raise ValueError("Hyperlink source must be an observed page")
        urls.add(target)
        edges[source, target] += 1
        adjacency[source].add(target)

    depths = {site: 0}
    queue = deque([site])
    while queue:
        source = queue.popleft()
        for target in adjacency[source]:
            if target not in depths:
                depths[target] = depths[source] + 1
                queue.append(target)

    ids = {url: page_id(url) for url in urls}
    nodes = []
    for url in sorted(urls):
        page = observed.get(url)
        nodes.append({
            "id": ids[url], "url": url, "observed": page is not None,
            "status": page.status if page else None,
            "title": page.title if page else None,
            "error": page.error if page else None,
            "description": page.description if page else None,
            "h1": list(page.h1) if page else None,
            "language": page.language if page else None,
            "canonical": normalize_url(page.canonical) if page and page.canonical else None,
            "robots": page.robots if page else None,
            "depth": depths.get(url),
        })
    return {
        "schema_version": 1,
        "site": site,
        "allowed_hosts": sorted(hosts),
        "crawl_id": crawl_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "coverage": {"observed": len(observed), "discovered": len(urls)},
        "nodes": nodes,
        "edges": [
            {"source": ids[source], "target": ids[target], "type": "hyperlink",
             "count": count}
            for (source, target), count in sorted(edges.items())
        ],
    }


def export_graph(
    destination: Path,
    site: str,
    crawl_id: str,
    pages: Iterable[Page],
    links: Iterable[tuple[str, str]],
) -> None:
    """Build and atomically replace a JSON snapshot after successful validation."""
    write_snapshot(destination, build_graph(site, crawl_id, pages, links))


def write_snapshot(destination: Path, graph: dict, *, indent: int | None = 2) -> None:
    """Atomically serialize a graph built by the internal graph constructors."""
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=destination.parent, delete=False
        ) as stream:
            temporary = Path(stream.name)
            json.dump(graph, stream, ensure_ascii=False, allow_nan=False, indent=indent)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
