"""Import a bounded, explicitly versioned CrawlSEO structural export offline."""

import json
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from .graph import Page, build_graph, normalize_url, write_snapshot
from .snapshot import MAX_SNAPSHOT_BYTES, _invalid_constant, _unique_pairs, validate_snapshot


UPSTREAM_VERSION = "0.3.6"
UPSTREAM_COMMIT = "25e3c312e122a4b42acf23b58c4de795b2cdf6a8"
MAX_BUNDLE_BYTES = 16 * 1024**2
MAX_PAGES = 10_000
MAX_LINKS = 10_000


def _object(value: object, keys: set[str]) -> dict:
    if not isinstance(value, dict) or set(value) != keys:
        raise ValueError("Unexpected CrawlSEO export fields")
    return value


def _text(value: object, limit: int = 8192) -> str:
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError("Invalid CrawlSEO text field")
    return value


def _nullable(value: object, limit: int = 8192) -> str | None:
    return None if value is None else _text(value, limit)


def _identifier(value: object) -> str:
    result = _text(value, 256)
    if not result or any(ord(char) <= 32 or ord(char) == 127 for char in result):
        raise ValueError("Invalid CrawlSEO identifier")
    return result


def _integer(value: object, lower: int, upper: int) -> int:
    if type(value) is not int or not lower <= value <= upper:
        raise ValueError("Invalid CrawlSEO integer")
    return value


def _rows(value: object, limit: int) -> list:
    if not isinstance(value, list) or len(value) > limit:
        raise ValueError("Invalid CrawlSEO array or export cap exceeded")
    return value


def _url(value: object) -> str:
    raw = _text(value)
    normalized = normalize_url(raw)
    if raw != normalized:
        raise ValueError("Unsupported stored URL identity")
    return normalized


def import_bundle(value: object, *, allow_www_alias: bool = False) -> dict:
    """Map one completed export; no network, SQL connection or GSC reconstruction."""
    bundle = _object(value, {"contract_version", "upstream_version", "upstream_commit",
                             "site_id", "domain", "crawl", "pages", "links"})
    if (_integer(bundle["contract_version"], 1, 1) != 1
            or bundle["upstream_version"] != UPSTREAM_VERSION
            or bundle["upstream_commit"] != UPSTREAM_COMMIT):
        raise ValueError("Unsupported CrawlSEO export version")
    site_id = _identifier(bundle["site_id"])
    domain = _text(bundle["domain"])
    seed = normalize_url(domain if domain.startswith(("http://", "https://"))
                         else "https://" + domain)
    # Match the verified upstream seed convention, not a general URL rewrite.
    parts = urlsplit(seed)
    if parts.query or "?" in seed or "#" in domain:
        raise ValueError("Unsupported CrawlSEO seed")
    if len(parts.path) > 1 and parts.path.endswith("/"):
        seed = seed[:-1]
    host = urlsplit(seed).hostname
    hosts = {host}
    if allow_www_alias:
        hosts.add(host[4:] if host.startswith("www.") else "www." + host)
    crawl = _object(bundle["crawl"], {"id", "status", "finished_at", "pages_found", "max_pages"})
    crawl_id = _identifier(crawl["id"])
    if crawl["status"] != "COMPLETED":
        raise ValueError("Only completed CrawlSEO crawls may be imported")
    finished = _text(crawl["finished_at"], 64)
    if datetime.fromisoformat(finished).utcoffset() is None:
        raise ValueError("CrawlSEO finish time requires a UTC offset")
    max_pages = _integer(crawl["max_pages"], 1, MAX_PAGES)
    pages_found = _integer(crawl["pages_found"], 0, MAX_PAGES)
    raw_pages = _rows(bundle["pages"], MAX_PAGES)
    raw_links = _rows(bundle["links"], MAX_LINKS)
    if len(raw_pages) != pages_found:
        raise ValueError("CrawlSEO page count does not match completed crawl")
    pages: list[Page] = []
    observed: set[str] = set()
    redirects: list[dict] = []
    canonical_omitted = 0
    for raw in raw_pages:
        row = _object(raw, {"crawlId", "url", "statusCode", "redirectUrl", "title",
                            "description", "canonical", "robotsMeta", "h1s"})
        if row["crawlId"] != crawl_id:
            raise ValueError("Mixed CrawlSEO crawl IDs")
        url = _url(row["url"])
        if urlsplit(url).hostname not in hosts or url in observed:
            raise ValueError("Duplicate or out-of-scope CrawlSEO observation")
        observed.add(url)
        status = _integer(row["statusCode"], 100, 599)
        canonical = _nullable(row["canonical"])
        if canonical:
            try:
                canonical = normalize_url(canonical)
            except ValueError:
                canonical = None
                canonical_omitted += 1
        else:
            canonical = None
        headings = () if row["h1s"] is None else tuple(
            _text(item, 8192) for item in _rows(row["h1s"], 1000))
        pages.append(Page(url, status, title=_nullable(row["title"]),
                          description=_nullable(row["description"]), h1=headings,
                          canonical=canonical, robots=_nullable(row["robotsMeta"])))
        target = _nullable(row["redirectUrl"])
        if target:
            # Raw upstream redirect field: not a hyperlink or a verified redirect chain.
            redirects.append({"url": url, "reported_target": target})
    links: list[tuple[str, str]] = []
    omitted_external = omitted_scope = omitted_source = 0
    for raw in raw_links:
        row = _object(raw, {"crawlId", "sourceUrl", "targetUrl", "isInternal"})
        if row["crawlId"] != crawl_id or type(row["isInternal"]) is not bool:
            raise ValueError("Invalid CrawlSEO link provenance")
        source, target = _text(row["sourceUrl"]), _text(row["targetUrl"])
        if not row["isInternal"]:
            omitted_external += 1
            continue
        source, target = _url(source), _url(target)
        if urlsplit(source).hostname not in hosts or urlsplit(target).hostname not in hosts:
            omitted_scope += 1
        elif source not in observed:
            omitted_source += 1
        else:
            links.append((source, target))
    graph = build_graph(seed, "crawlseo:" + crawl_id, pages, links,
                        allowed_hosts=hosts)
    graph["crawl"] = {
        "stop_reason": "crawlseo_import",
        "source": "crawlseo",
        "upstream_version": UPSTREAM_VERSION,
        "upstream_commit": UPSTREAM_COMMIT,
        "upstream_site_id": site_id,
        "upstream_crawl_id": crawl_id,
        "upstream_finished_at": finished,
        "upstream_pages_found": pages_found,
        "upstream_max_pages": max_pages,
        "upstream_link_rows": len(raw_links),
        "upstream_link_cap_reached": len(raw_links) == MAX_LINKS,
        "omitted_external_links": omitted_external,
        "omitted_scope_links": omitted_scope,
        "omitted_unobserved_sources": omitted_source,
        "omitted_canonical_fields": canonical_omitted,
        "reported_redirects": redirects,
        "coverage_note": "Stored upstream observations only; site completeness unknown.",
    }
    return validate_snapshot(graph)


def import_file(source: Path, destination: Path, *, allow_www_alias: bool = False) -> None:
    """Validate before atomic publication; never overwrite the input bundle."""
    if source.resolve() == destination.resolve():
        raise ValueError("Import destination must differ from source")
    with source.open("rb") as stream:
        raw = stream.read(MAX_BUNDLE_BYTES + 1)
    if len(raw) > MAX_BUNDLE_BYTES:
        raise ValueError("CrawlSEO export exceeds byte limit")
    try:
        bundle = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_pairs,
                            parse_constant=_invalid_constant)
    except (UnicodeError, RecursionError) as exc:
        raise ValueError("Invalid CrawlSEO export encoding or nesting") from exc
    graph = import_bundle(bundle, allow_www_alias=allow_www_alias)
    if len(json.dumps(graph, ensure_ascii=False, allow_nan=False, indent=2)
           .encode("utf-8")) + 2 > MAX_SNAPSHOT_BYTES:
        raise ValueError("Converted graph exceeds offline snapshot limit")
    write_snapshot(destination, graph)
