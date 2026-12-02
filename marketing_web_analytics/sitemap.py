"""Parse bounded, uncompressed XML sitemap and sitemap-index documents."""

from collections.abc import Callable
from dataclasses import dataclass
from xml.etree import ElementTree

from .network import NetworkPolicy


_NAMESPACE = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
_MAX_BYTES = 2_000_000
_MAX_ENTRIES = 50_000


class SitemapError(ValueError):
    """Unsupported or malformed sitemap document."""


@dataclass(frozen=True)
class Sitemap:
    pages: tuple[str, ...] = ()
    indexes: tuple[str, ...] = ()
    rejected: int = 0
    duplicates: int = 0


def parse_sitemap(body: bytes, policy: NetworkPolicy, *,
                  checkpoint: Callable[[], None] | None = None) -> Sitemap:
    """Extract direct loc elements only; never fetch URLs or infer graph edges."""
    if len(body) > _MAX_BYTES:
        raise SitemapError("Sitemap exceeds parser byte limit")
    try:
        text = body.decode("utf-8-sig")
    except UnicodeError as exc:
        raise SitemapError("Sitemap is not UTF-8 XML") from exc
    # Reject DTDs/entities before handing untrusted XML to the standard parser.
    if "\x00" in text or "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        raise SitemapError("DTD, entity declarations and NUL are not supported")
    if checkpoint is not None:
        checkpoint()
    try:
        root = ElementTree.fromstring(text)
    except (ElementTree.ParseError, ValueError) as exc:
        raise SitemapError("Malformed sitemap XML") from exc
    if root.tag == _NAMESPACE + "urlset":
        item = _NAMESPACE + "url"
        is_index = False
    elif root.tag == _NAMESPACE + "sitemapindex":
        item = _NAMESPACE + "sitemap"
        is_index = True
    else:
        raise SitemapError("Unsupported sitemap root or namespace")
    urls: list[str] = []
    seen: set[str] = set()
    rejected = duplicates = 0
    count = 0
    for child in root:
        if checkpoint is not None:
            checkpoint()
        if child.tag != item:
            raise SitemapError("Unexpected sitemap entry")
        count += 1
        if count > _MAX_ENTRIES:
            raise SitemapError("Sitemap exceeds entry limit")
        locs = child.findall(_NAMESPACE + "loc")
        if len(locs) != 1 or len(locs[0]) or not locs[0].text:
            rejected += 1
            continue
        try:
            url = policy.validate_url(locs[0].text.strip())
        except ValueError:
            rejected += 1
            continue
        if url in seen:
            duplicates += 1
            continue
        seen.add(url)
        urls.append(url)
    return Sitemap(
        pages=() if is_index else tuple(urls),
        indexes=tuple(urls) if is_index else (),
        rejected=rejected, duplicates=duplicates,
    )
