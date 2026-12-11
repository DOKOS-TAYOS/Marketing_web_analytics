"""Private SQLite content cache; never modifies source graph/analytics."""

import sqlite3
from contextlib import closing
from pathlib import Path
from time import monotonic

from .._sqlite import connect_untrusted
from .content import Document, MAX_TEXT

MAX_DOCUMENTS = 10_000


class DocumentStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        with closing(self._connect()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS document ("
                       "site_id TEXT NOT NULL, crawl_id TEXT NOT NULL, url TEXT NOT NULL,"
                       "fetched_at TEXT NOT NULL, content_hash TEXT NOT NULL, text TEXT NOT NULL,"
                       "truncated INTEGER NOT NULL, extractor TEXT NOT NULL,"
                       "PRIMARY KEY(site_id,url))")

    def _connect(self) -> sqlite3.Connection:
        return connect_untrusted(self.path)

    def put(self, document: Document) -> None:
        if len(document.text) > MAX_TEXT:
            raise ValueError("Document text limit exceeded")
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            exists = db.execute("SELECT 1 FROM document WHERE site_id=? AND url=?",
                                (document.site_id, document.url)).fetchone()
            if exists is None and db.execute("SELECT COUNT(*) FROM document").fetchone()[0] >= MAX_DOCUMENTS:
                raise ValueError("Document store limit reached")
            db.execute("INSERT OR REPLACE INTO document VALUES(?,?,?,?,?,?,?,?)", (
                document.site_id, document.crawl_id, document.url, document.fetched_at,
                document.content_hash, document.text, int(document.truncated), document.extractor,
            ))

    def get(self, site_id: str, crawl_id: str, url: str) -> Document | None:
        with closing(self._connect()) as db:
            row = db.execute(
                "SELECT site_id,crawl_id,url,fetched_at,content_hash,text,truncated,extractor "
                "FROM document WHERE site_id=? AND crawl_id=? AND url=?", (site_id, crawl_id, url)
            ).fetchone()
        return Document(*row[:6], bool(row[6]), row[7]) if row else None

    def search(self, site_id: str, crawl_id: str, term: str, *, limit: int = 20) -> list[dict]:
        """Literal substring search, no SQL wildcard interpretation or model access."""
        if not isinstance(term, str) or not 1 <= len(term.strip()) <= 200 or not 1 <= limit <= 50:
            raise ValueError("Invalid content search")
        with closing(self._connect()) as db:
            deadline = monotonic() + 10
            db.set_progress_handler(lambda: int(monotonic() >= deadline), 10_000)
            rows = db.execute(
                "SELECT url,fetched_at,content_hash,truncated,extractor,substr(text,"
                "MAX(1,instr(lower(text),lower(?))-120),400) FROM document "
                "WHERE site_id=? AND crawl_id=? AND instr(lower(text),lower(?))>0 "
                "ORDER BY url LIMIT ?", (term, site_id, crawl_id, term, limit)
            ).fetchall()
        return [{"url": url, "fetched_at": fetched, "content_hash": digest,
                 "truncated": bool(truncated), "extractor": extractor, "excerpt": excerpt}
                for url, fetched, digest, truncated, extractor, excerpt in rows]

    def matching_urls(self, site_id: str, crawl_id: str, term: str) -> set[str]:
        """Return URL evidence only, from the current snapshot; never expose text."""
        if (not isinstance(term, str) or not 1 <= len(term.strip()) <= 200
                or len(term) > 200 or any(ord(char) < 32 for char in term)):
            raise ValueError("Invalid content search")
        with closing(self._connect()) as db:
            deadline = monotonic() + 10
            db.set_progress_handler(lambda: int(monotonic() >= deadline), 10_000)
            rows = db.execute(
                "SELECT url FROM document WHERE site_id=? AND crawl_id=? "
                "AND instr(lower(text),lower(?))>0 LIMIT ?",
                (site_id, crawl_id, term.strip(), MAX_DOCUMENTS + 1),
            ).fetchall()
        if len(rows) > MAX_DOCUMENTS:
            raise ValueError("Document evidence exceeds store limit")
        return {url for (url,) in rows}
