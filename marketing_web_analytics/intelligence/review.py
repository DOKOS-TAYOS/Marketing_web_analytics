"""Operator-reviewed labels, independent of model and scoped to taxonomy revision."""

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from .taxonomy import Taxonomy


class ReviewStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        with closing(self.connect()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS manual_label ("
                       "site TEXT NOT NULL, revision TEXT NOT NULL, term TEXT NOT NULL,"
                       "labels TEXT NOT NULL, updated TEXT NOT NULL,"
                       "PRIMARY KEY(site,revision,term))")

    def connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=5)
        db.execute("PRAGMA trusted_schema=OFF")
        return db

    def get(self, site: str, taxonomy: Taxonomy, terms: list[str]) -> dict[str, list[str]]:
        result = {}
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            for offset in range(0, len(terms), 500):
                batch = terms[offset:offset+500]
                params = ",".join("?" for _ in batch)
                for term, labels in db.execute(
                    "SELECT term,labels FROM manual_label WHERE site=? AND revision=? "
                    "AND term IN (" + params + ")", (site, taxonomy.revision, *batch)
                ):
                    result[term] = json.loads(labels)
        return result

    def set(self, site: str, taxonomy: Taxonomy, term: str, labels: list[str] | None) -> None:
        if not isinstance(term, str) or not 1 <= len(term) <= 8192:
            raise ValueError("Invalid term")
        if labels is not None and (len(labels) > 200 or len(set(labels)) != len(labels)
                                   or not set(labels) <= {c.id for c in taxonomy.categories}):
            raise ValueError("Invalid category IDs")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if labels is None:
                db.execute("DELETE FROM manual_label WHERE site=? AND revision=? AND term=?",
                           (site, taxonomy.revision, term))
            else:
                db.execute("INSERT OR REPLACE INTO manual_label VALUES(?,?,?,?,?)",
                           (site, taxonomy.revision, term, json.dumps(sorted(labels)),
                            datetime.now(timezone.utc).isoformat()))
