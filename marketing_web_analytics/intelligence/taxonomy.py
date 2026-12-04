"""Versioned, editable multidimensional lexical taxonomy (no inference)."""

import hashlib
import json
import re
import tomllib
import unicodedata
from dataclasses import dataclass
from functools import cached_property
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

    @cached_property
    def _phrase_index(self) -> tuple[dict[tuple[str, ...], set[int]], tuple[int, ...], tuple[tuple[int, str], ...]]:
        """Build once per taxonomy; preserve the order of the original categories."""
        index: dict[tuple[str, ...], set[int]] = {}
        literal: list[tuple[int, str]] = []
        for position, category in enumerate(self.categories):
            for alias in category.aliases:
                words = tuple(alias.split())
                if not words or " ".join(words) != alias:
                    # Preserve literal semantics for unusual programmatic aliases.
                    literal.append((position, alias))
                else:
                    index.setdefault(words, set()).add(position)
        return index, tuple(sorted({len(words) for words in index})), tuple(literal)

    def classify(self, term: str) -> tuple[str, ...]:
        """Whole-token phrase matches, not substring matching or inferred intent."""
        normalized = normalize(term)
        words = normalized.split()
        # Exceptionally long inputs can make enumerating token windows more
        # expensive than scanning aliases. Preserve the bounded literal path.
        if len(words) > 64:
            padded = " " + normalized + " "
            return tuple(category.id for category in self.categories
                         if any(" " + alias + " " in padded for alias in category.aliases))
        index, lengths, literal = self._phrase_index
        matched: set[int] = set()
        for start in range(len(words)):
            for length in lengths:
                if start + length <= len(words):
                    matched.update(index.get(tuple(words[start:start + length]), ()))
        if literal:
            padded = " " + normalized + " "
            matched.update(position for position, alias in literal
                           if " " + alias + " " in padded)
        return tuple(self.categories[position].id for position in sorted(matched))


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
