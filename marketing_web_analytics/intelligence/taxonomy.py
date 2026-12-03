"""Versioned, editable multidimensional lexical taxonomy (no inference)."""

import hashlib
import json
import re
import tomllib
import unicodedata
from dataclasses import dataclass
from pathlib import Path

MAX_CATEGORIES = 200
MAX_ALIASES = 100
_ID = re.compile(r"[a-z][a-z0-9_-]{0,63}")


def normalize(value: str) -> str:
    """Normalize for analysis only; retain original query keys for metrics."""
    return " ".join(re.findall(r"[^\W_]+(?:[+#]+)?", unicodedata.normalize("NFKC", value).casefold()))


@dataclass(frozen=True)
class Category:
    id: str
    dimension: str
    label: str
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class Taxonomy:
    version: str
    revision: str
    categories: tuple[Category, ...]

    def classify(self, term: str) -> tuple[str, ...]:
        """Whole-token phrase matches, not substring matching or inferred intent."""
        normalized = " " + normalize(term) + " "
        return tuple(category.id for category in self.categories
                     if any(" " + alias + " " in normalized for alias in category.aliases))


def load_taxonomy(path: Path) -> Taxonomy:
    with path.open("rb") as stream:
        raw = stream.read(256 * 1024 + 1)
    if len(raw) > 256 * 1024:
        raise ValueError("Taxonomy exceeds size limit")
    obj = tomllib.loads(raw.decode("utf-8"))
    if set(obj) != {"version", "categories"} or not isinstance(obj["version"], str):
        raise ValueError("Invalid taxonomy format")
    version = obj["version"]
    if not 1 <= len(version) <= 64:
        raise ValueError("Invalid taxonomy version")
    entries = obj["categories"]
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_CATEGORIES:
        raise ValueError("Invalid number of categories")
    categories = []
    ids = set()
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"id", "dimension", "label", "aliases"}:
            raise ValueError("Invalid taxonomy category")
        identifier, dimension, label, aliases = (entry[key] for key in
                                                 ("id", "dimension", "label", "aliases"))
        if (not isinstance(identifier, str) or not _ID.fullmatch(identifier)
                or identifier in ids or not isinstance(dimension, str)
                or not _ID.fullmatch(dimension) or not isinstance(label, str)
                or not 1 <= len(label) <= 160 or not isinstance(aliases, list)
                or not 1 <= len(aliases) <= MAX_ALIASES):
            raise ValueError("Invalid taxonomy category fields")
        if any(not isinstance(alias, str) or not 1 <= len(alias) <= 160
               or not normalize(alias) for alias in aliases):
            raise ValueError("Invalid taxonomy alias")
        ids.add(identifier)
        categories.append(Category(identifier, dimension, label,
                                   tuple(sorted({normalize(alias) for alias in aliases}))))
    canonical = json.dumps([version, [(c.id, c.dimension, c.label, c.aliases)
                                      for c in categories]], ensure_ascii=False)
    return Taxonomy(version, hashlib.sha256(canonical.encode()).hexdigest(), tuple(categories))
