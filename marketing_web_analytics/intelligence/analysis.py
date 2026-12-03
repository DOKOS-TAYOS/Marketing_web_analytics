"""Taxonomy summaries and lexical grouping; all metrics remain deterministic."""

from .taxonomy import Taxonomy, normalize
from .trends import analyze_terms
from .priority import prioritize, combinations
from ..server.settings import Dataset
from datetime import date


def summarize_categories(terms: list[dict], taxonomy: Taxonomy, *,
                         semantic_labels: dict[str, list[str]] | None = None,
                         manual_labels: dict[str, list[str]] | None = None) -> dict:
    """Multi-label totals intentionally overlap; each raw term is counted once per label."""
    groups = {c.id: {"id": c.id, "dimension": c.dimension, "label": c.label,
                     "term_count": 0, "clicks": 0, "impressions": 0,
                     "previous_impressions": 0, "previous_term_count": 0}
              for c in taxonomy.categories}
    unlabeled = 0
    semantic_count = 0
    manual_count = 0
    current_count = 0
    valid_ids = set(groups)
    for term in terms:
        metrics = term["current"]
        manual = manual_labels is not None and term["query"] in manual_labels
        semantic = not manual and semantic_labels is not None and term["query"] in semantic_labels
        if manual:
            labels = manual_labels[term["query"]]
        elif semantic:
            labels = semantic_labels[term["query"]]
        else:
            labels = taxonomy.classify(term["query"])
        if not set(labels) <= valid_ids or len(set(labels)) != len(labels):
            raise ValueError("Invalid classification category")
        term["labels"] = list(labels)
        term["label_source"] = "manual" if manual else "semantic" if semantic else "lexical"
        if metrics is not None:
            current_count += 1
            semantic_count += int(semantic)
            manual_count += int(manual)
            unlabeled += int(not labels)
        for label in labels:
            group = groups[label]
            if metrics is not None:
                group["term_count"] += 1
                group["clicks"] += metrics["clicks"]
                group["impressions"] += metrics["impressions"]
            if term["previous"] is not None:
                group["previous_impressions"] += term["previous"]["impressions"]
                group["previous_term_count"] += 1
    return {"version": taxonomy.version, "revision": taxonomy.revision,
            "method": "semantic-with-lexical-for-unprocessed-v1" if semantic_labels is not None else "exact-token-phrase-v1",
            "overlapping": True, "semantic_current_terms": semantic_count,
            "current_terms": current_count, "manual_current_terms": manual_count,
            "unclassified_current_terms": unlabeled,
            "categories": sorted(groups.values(), key=lambda c: (-c["impressions"], c["id"]))}


def lexical_clusters(terms: list[dict], *, max_terms: int = 2000, clusters: int = 12) -> dict:
    """Optional deterministic TF-IDF / K-means over normalized unique visible terms.

    No semantic inference, and no claim that a cluster is a commercial sector.
    The returned scope explicitly describes selection and exclusions.
    """
    if type(max_terms) is not int or not 1 <= max_terms <= 5000:
        raise ValueError("Invalid lexical sample size")
    if type(clusters) is not int or not 2 <= clusters <= 50:
        raise ValueError("Invalid cluster count")
    import numpy as np
    from sklearn.cluster import KMeans
    from sklearn.feature_extraction.text import TfidfVectorizer

    unique: dict[str, list[str]] = {}
    eligible = 0
    for term in terms:
        if term["current"] is None:
            continue
        key = normalize(term["query"])
        if not key or len(key) > 512:
            continue
        eligible += 1
        if key in unique:
            unique[key].append(term["query"])
        elif len(unique) < max_terms:
            unique[key] = [term["query"]]
    keys = list(unique)
    result = {"method": "tfidf-character-2-5-kmeans-v1",
              "eligible_raw_terms": eligible, "selected_normalized_terms": len(keys),
              "selected_raw_terms": sum(map(len, unique.values())), "groups": []}
    if not keys:
        return result
    matrix = TfidfVectorizer(analyzer="char", ngram_range=(2, 5), max_features=20_000,
                             dtype=np.float64).fit_transform([" " + key + " " for key in keys])
    if len(keys) == 1:
        labels = [0]
    else:
        labels = KMeans(n_clusters=min(clusters, len(keys)), random_state=0,
                        n_init=5, max_iter=100).fit_predict(matrix)
    groups: dict[int, list[str]] = {}
    for key, label in zip(keys, labels):
        groups.setdefault(int(label), []).extend(unique[key])
    result["groups"] = [{"id": number, "term_count": len(members), "examples": members[:8]}
                        for number, members in sorted(groups.items(), key=lambda p: (-len(p[1]), p[0]))]
    return result


def report(dataset: Dataset, start: date, end: date, taxonomy: Taxonomy, *,
           limit: int = 100, include_clusters: bool = False,
           semantic_loader=None, manual_loader=None) -> dict:
    if type(limit) is not int or not 1 <= limit <= 500:
        raise ValueError("Invalid result limit")
    result = analyze_terms(dataset, start, end)
    terms = result.pop("terms")
    semantic = semantic_loader([t["query"] for t in terms]) if semantic_loader else None
    manual = manual_loader([t["query"] for t in terms]) if manual_loader else None
    result["taxonomy"] = summarize_categories(terms, taxonomy, semantic_labels=semantic, manual_labels=manual)
    for category in result["taxonomy"]["categories"]:
        before = category["previous_impressions"]
        category["impression_growth"] = ((category["impressions"] - before) / before
            if result["comparable"] and before > 0 and category["term_count"] > 0 else None)
    opportunities = prioritize(terms, taxonomy, complete=result["current_coverage"]["comparable"])
    result["technology_sector_pairs"] = combinations(terms, taxonomy)
    result["priority_method"] = "bounded-additive-v1"
    result.update({"total_terms": len(terms), "terms": terms[:limit],
                   "opportunity_count": len(opportunities),
                   "opportunities": opportunities[:limit],
                   "warnings": ["Visible Search Console rows, not total market demand.",
                                "Categories overlap; do not sum them as exclusive totals.",
                                "Signals are hypotheses for review, not commercial forecasts.",
                                "Category changes can reflect visibility or classification coverage."]})
    if include_clusters:
        result["lexical"] = lexical_clusters(terms)
    return result
