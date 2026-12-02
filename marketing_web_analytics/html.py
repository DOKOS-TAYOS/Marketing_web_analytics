"""Extract structural and SEO metadata from HTML without fetching resources."""

from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from .graph import Page, normalize_url


def _text(parts: list[str]) -> str:
    return " ".join("".join(parts).split())


def _resolve(base: str, href: str) -> str | None:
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


class _Parser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.language: str | None = None
        self.description: str | None = None
        self.robots: list[str] = []
        self.base: str | None = None
        self.canonical: str | None = None
        self.hrefs: list[str] = []
        self.title: str | None = None
        self.h1: list[str] = []
        self._capture: str | None = None
        self._parts: list[str] = []
        self._ignored: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style", "template"}:
            self._ignored.append(tag)
            return
        if self._ignored:
            return
        attributes = dict(attrs)
        if tag == "html" and self.language is None:
            self.language = attributes.get("lang")
        elif tag == "base" and self.base is None:
            self.base = attributes.get("href")
        elif tag == "meta":
            name = (attributes.get("name") or "").lower()
            content = attributes.get("content")
            if content is not None:
                if name == "description" and self.description is None:
                    self.description = content
                elif name == "robots":
                    self.robots.append(content)
        elif tag == "link" and self.canonical is None:
            if "canonical" in (attributes.get("rel") or "").lower().split():
                self.canonical = attributes.get("href")
        elif tag == "a" and attributes.get("href") is not None:
            self.hrefs.append(attributes["href"] or "")
        elif tag in {"title", "h1"}:
            self._finish_capture()
            self._capture = tag
        elif tag == "br" and self._capture:
            self._parts.append(" ")

    def _finish_capture(self) -> None:
        if self._capture == "title" and self.title is None:
            self.title = _text(self._parts)
        elif self._capture == "h1":
            self.h1.append(_text(self._parts))
        self._capture = None
        self._parts = []

    def handle_endtag(self, tag: str) -> None:
        if self._ignored:
            if tag == self._ignored[-1]:
                self._ignored.pop()
            return
        if tag == self._capture:
            self._finish_capture()

    def handle_data(self, data: str) -> None:
        if self._capture and not self._ignored:
            self._parts.append(data)

    def close(self) -> None:
        super().close()
        self._finish_capture()


def parse_html(url: str, html: str, status: int = 200) -> tuple[Page, tuple[str, ...]]:
    """Return page metadata and same-host hyperlink targets, including duplicates."""
    url = normalize_url(url)
    parser = _Parser()
    parser.feed(html)
    parser.close()
    base = _resolve(url, parser.base) if parser.base is not None else None
    base = base or url
    host = urlsplit(url).hostname
    targets = []
    for href in parser.hrefs:
        target = _resolve(base, href)
        if target is not None and urlsplit(target).hostname == host:
            targets.append(target)
    canonical = _resolve(base, parser.canonical) if parser.canonical is not None else None
    return Page(
        url=url, status=status, title=parser.title, description=parser.description,
        h1=tuple(parser.h1), language=parser.language, canonical=canonical,
        robots=", ".join(parser.robots) if parser.robots else None,
    ), tuple(targets)
