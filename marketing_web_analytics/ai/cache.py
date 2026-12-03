"""Bounded opt-in cache for validated structured inference, not raw questions."""

import sqlite3
from contextlib import closing
from pathlib import Path
from time import time

MAX_ENTRIES = 10_000
MAX_VALUE_BYTES = 64 * 1024
TTL_SECONDS = 7 * 86400


class InferenceCache:
    def __init__(self, path: Path) -> None:
        self.path = path
        with closing(self._connect()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS inference_cache ("
                       "key TEXT PRIMARY KEY, created INTEGER NOT NULL, value TEXT NOT NULL)")
            db.execute("CREATE INDEX IF NOT EXISTS inference_cache_created "
                       "ON inference_cache(created)")

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=5.0)
        db.execute("PRAGMA trusted_schema=OFF")
        return db

    def get(self, key: str) -> str | None:
        with closing(self._connect()) as db:
            row = db.execute("SELECT value FROM inference_cache WHERE key=? AND created>=?",
                             (key, int(time()) - TTL_SECONDS)).fetchone()
        return row[0] if row is not None else None

    def put(self, key: str, value: str) -> None:
        if len(value.encode("utf-8")) > MAX_VALUE_BYTES:
            return
        now = int(time())
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM inference_cache WHERE created<?", (now - TTL_SECONDS,))
            db.execute("INSERT OR REPLACE INTO inference_cache VALUES(?,?,?)",
                       (key, now, value))
            db.execute("DELETE FROM inference_cache WHERE key IN ("
                       "SELECT key FROM inference_cache ORDER BY created DESC,key LIMIT -1 OFFSET ?)",
                       (MAX_ENTRIES,))
