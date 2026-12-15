"""Evidence-bearing taxonomy cohorts, without new inference or network access."""

import json
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date
from time import monotonic
from typing import Protocol
from urllib.parse import unquote, urlsplit

from ..intelligence.documents import DocumentStore
from ..intelligence.review import ReviewStore
from ..intelligence.taxonomy import Taxonomy, normalize
from ..page_identity import build_page_identity
from .analytical_plan import CompiledPlan
from .analytical_state import _revision
from .data import graph_data
from .populations import IdentityMode, PagePopulation
from .settings import Dataset

MAX_EVIDENCE_BYTES = 32 * 1024**2
MAX_DOCUMENT_LOOKUPS = 10_000
MAX_EVIDENCE_LINKS = 250_000
MAX_CLASSIFICATION_SECONDS = 60


class CachedQueryLabels(Protocol):
    def get(self, scope: str, terms: list[str]) -> dict[str, list[str]]: ...


def _fold(value: str) -> str:
    return normalize("".join(
        char for char in unicodedata.normalize("NFKD", value) if not unicodedata.combining(char)
    ))


def _folded_taxonomy(taxonomy: Taxonomy) -> Taxonomy:
    return replace(taxonomy, categories=tuple(
        replace(category, aliases=tuple(sorted({_fold(alias) for alias in category.aliases if _fold(alias)})))
        for category in taxonomy.categories
    ))


def page_review_scope(dataset_id: str, crawl_id: str) -> str:
    """Separate page reviews from query reviews, and bind to the crawl."""
    return json.dumps(["page", dataset_id, crawl_id], ensure_ascii=True, separators=(",", ":"))


@dataclass(frozen=True)
class ClassificationContext:
    """Trusted local configuration, never parsed from a provider's plan.

    If cached query labels are supplied, the caller must supply the exact
    scope obtained from the existing label_scope for this dataset, taxonomy
    and approved provider profile. No label store is created here.
    """

    taxonomy: Taxonomy
    documents: DocumentStore | None = None
    page_reviews: ReviewStore | None = None
    query_reviews: ReviewStore | None = None
    cached_query_labels: CachedQueryLabels | None = None
    cached_query_scope: str | None = None

    def __post_init__(self) -> None:
        if (self.cached_query_labels is None) != (self.cached_query_scope is None):
            raise ValueError("Cached labels require their trusted scope")
        if self.cached_query_scope is not None and (
            type(self.cached_query_scope) is not str or not self.cached_query_scope
        ):
            raise ValueError("Invalid cached query scope")


def _checked_labels(
    labels: Mapping[str, list[str]], keys: frozenset[str], known: set[str]
) -> dict[str, frozenset[str]]:
    if not labels.keys() <= keys:
        raise ValueError("Classification returned foreign keys")
    result = {}
    for key, values in labels.items():
        if type(values) is not list or any(type(value) is not str or value not in known for value in values):
            raise ValueError("Invalid stored category evidence")
        if len(values) != len(set(values)):
            raise ValueError("Duplicate stored category")
        result[key] = frozenset(values)
    return result


class _Evidence:
    """One bounded classification execution; evidence contains no body text."""

    def __init__(self, dataset: Dataset, context: ClassificationContext, identity_mode: IdentityMode) -> None:
        self.dataset = dataset
        self.context = context
        self.mode = identity_mode
        self.taxonomy = _folded_taxonomy(context.taxonomy)
        self.known = {category.id for category in context.taxonomy.categories}
        self.deadline = monotonic() + MAX_CLASSIFICATION_SECONDS
        self.bytes = 0
        self.links = 0
        self.page_labels: dict[str, dict[str, set[str]]] = {}
        self.query_labels: dict[str, dict[str, set[str]]] = {}
        self.page_counts: dict = {}
        self.query_counts: dict = {}
        self.crawl_id: str | None = None

    def check_time(self) -> None:
        if monotonic() >= self.deadline:
            raise ValueError("Classification deadline exceeded")

    def add_link(self, target: dict[str, set[str]], category: str, source: str) -> None:
        sources = target.setdefault(category, set())
        if source not in sources:
            self.links += 1
            if self.links > MAX_EVIDENCE_LINKS:
                raise ValueError("Classification evidence limit exceeded")
            sources.add(source)

    def record(self, target: dict[str, set[str]], source: str, text: str) -> None:
        self.check_time()
        self.bytes += len(text.encode("utf-8"))
        if self.bytes > MAX_EVIDENCE_BYTES:
            raise ValueError("Classification text budget exceeded")
        for category in self.taxonomy.classify(_fold(text)):
            self.add_link(target, category, source)

    def validate_categories(self, required: set[str]) -> None:
        if not required <= self.known:
            raise ValueError("Unknown taxonomy category")

    def pages(self, members: frozenset[str], required: set[str]) -> dict[str, frozenset[str]]:
        self.validate_categories(required)
        graph = graph_data(self.dataset)
        self.crawl_id = graph["crawl_id"]
        identity = build_page_identity(graph) if self.mode == "logical" else None
        reviews = {}
        if self.context.page_reviews is not None:
            reviews = _checked_labels(
                self.context.page_reviews.get(
                    page_review_scope(self.dataset.id, self.crawl_id),
                    self.context.taxonomy, sorted(members),
                ), members, self.known,
            )
        if len(members) > 200_000:
            raise ValueError("Page classification population exceeds bounds")
        evidence: dict[str, dict[str, set[str]]] = {key: {} for key in members}
        lookups = 0
        for node in graph["nodes"]:
            self.check_time()
            url = node["url"]
            key = identity.resolve(url) if identity is not None else url
            # Metadata from failed, unobserved, or redirect nodes is not
            # evidence of the content of a live page.
            if key not in evidence or key in reviews or not node["observed"] or node["status"] != 200 or node.get("error"):
                continue
            labels = evidence[key]
            self.record(labels, "url_path", unquote(urlsplit(url).path))
            for field in ("title", "description"):
                if node.get(field):
                    self.record(labels, field, node[field])
            for heading in node.get("h1") or ():
                self.record(labels, "h1", heading)
            if self.context.documents is not None:
                lookups += 1
                if lookups > MAX_DOCUMENT_LOOKUPS:
                    raise ValueError("Document lookup limit exceeded")
                document = self.context.documents.get(self.dataset.id, self.crawl_id, url)
                if document is not None:
                    self.record(labels, "document_truncated" if document.truncated else "document", document.text)
        for key, labels in reviews.items():
            for label in labels:
                self.add_link(evidence[key], label, "reviewed_page")
        self.page_labels = evidence
        matched = {category: frozenset(key for key, labels in evidence.items() if category in labels)
                   for category in sorted(required)}
        self.page_counts = {
            "candidates": len(evidence), "unclassified": sum(not labels for labels in evidence.values()),
            "reviewed": len(reviews), "category_counts": {key: len(values) for key, values in matched.items()},
        }
        return matched

    def queries(self, candidates: frozenset[str], required: set[str]) -> frozenset[str]:
        self.validate_categories(required)
        terms = sorted(candidates)
        reviewed = {}
        cached = {}
        if self.context.query_reviews is not None:
            reviewed = _checked_labels(
                self.context.query_reviews.get(self.dataset.id, self.context.taxonomy, terms),
                candidates, self.known,
            )
        if self.context.cached_query_labels is not None:
            assert self.context.cached_query_scope is not None
            cached = _checked_labels(self.context.cached_query_labels.get(
                self.context.cached_query_scope, [term for term in terms if term not in reviewed],
            ), candidates - reviewed.keys(), self.known)
        evidence = {}
        for term in terms:
            self.check_time()
            labels: dict[str, set[str]] = {}
            if term in reviewed:
                for label in reviewed[term]:
                    self.add_link(labels, label, "reviewed_query")
            elif term in cached:
                for label in cached[term]:
                    self.add_link(labels, label, "cached_model_label")
            else:
                self.record(labels, "query_phrase", term)
            evidence[term] = labels
        self.query_labels = evidence
        selected = frozenset(term for term, labels in evidence.items() if required <= labels.keys())
        self.query_counts = {
            "candidates": len(candidates), "unclassified": sum(not labels for labels in evidence.values()),
            "reviewed": len(reviewed), "cached": len(cached), "matched": len(selected),
        }
        return selected

    def metadata(self, result: dict, page_required: set[str], query_required: set[str]) -> dict:
        labels = self.query_labels if result["entity"] == "query" else self.page_labels
        rows = []
        for row in result.get("items", ()):
            key = row["key"]
            if key in labels:
                rows.append({"key": key, "labels": [
                    {"category": category, "sources": sorted(sources)}
                    for category, sources in sorted(labels[key].items())
                ]})
        return {
            "method": "taxonomy-evidence-v1", "taxonomy_revision": self.context.taxonomy.revision,
            "crawl_id": self.crawl_id, "page_categories": sorted(page_required),
            "query_categories": sorted(query_required), "page_evidence": self.page_counts,
            "query_evidence": self.query_counts, "displayed_evidence": rows,
        }


def execute_classified(
    compiled: CompiledPlan, dataset: Dataset, start: date, end: date,
    context: ClassificationContext, *, identity_mode: IdentityMode = "logical",
) -> dict:
    """Compose positive category evidence with the existing analytical plan.

    OR is expressed by separate clauses, AND by categories_all. Query filters
    apply only to query groups, after page selection but before query ranking
    and cardinality. Missing evidence is not a negative classification.
    """
    if type(compiled) is not CompiledPlan or type(context) is not ClassificationContext:
        raise ValueError("Invalid classification execution")
    if identity_mode not in ("raw", "logical"):
        raise ValueError("Invalid classification identity")
    page_required = {category for clause in compiled.plan.any_of for category in clause.categories_all}
    query_required = set(compiled.plan.query_categories_all)
    if not page_required and not query_required:
        raise ValueError("Plan has no classification filters")
    evidence = _Evidence(dataset, context, identity_mode)
    evidence.validate_categories(page_required | query_required)
    revision = _revision(dataset)

    def select(universe: PagePopulation) -> PagePopulation:
        members = evidence.pages(universe.members, page_required) if page_required else None
        return compiled.select(universe, category_members=members)

    def queries(candidates: frozenset[str]) -> frozenset[str]:
        return evidence.queries(candidates, query_required)

    result = compiled._execute_selected(
        dataset, start, end, identity_mode, select,
        query_selector=queries if query_required else None,
    )
    if _revision(dataset) != revision:
        raise ValueError("Analytical sources changed during classification")
    result["classification"] = evidence.metadata(result, page_required, query_required)
    return result
