"""Transparent review ordering, not a calibrated probability or revenue forecast."""

from math import log1p


def prioritize(terms: list[dict], taxonomy, *, complete: bool) -> list[dict]:
    categories = {c.id: c for c in taxonomy.categories}
    result = []
    for term in terms:
        metrics = term["current"]
        if metrics is None:
            continue
        labels = [categories[label] for label in term["labels"]]
        signals = term["signals"]
        # Intent is merely a taxonomy attribute, not a verified purchase.
        commercial = any(c.dimension == "intent" and c.id == "intent_commercial" for c in labels)
        if complete and commercial and metrics["impressions"] >= 100:
            signals.append("review_commercial_intent")
        if not signals:
            continue
        # A bounded, interpretable additive score. Growth is intentionally
        # capped; it is a visibility change, not estimated market demand.
        volume = min(40.0, 10.0 * log1p(metrics["impressions"]) / log1p(100))
        growth = min(20.0, 20.0 * max(0.0, term["impression_growth"] or 0.0))
        action = min(30, 10 * len(set(signals) - {"review_commercial_intent"}))
        intent = 10 if commercial else 0
        term["priority"] = round(volume + growth + action + intent, 2)
        term["priority_components"] = {"visibility": round(volume, 2), "growth": round(growth, 2),
                                       "signals": action, "intent": intent}
        result.append(term)
    return sorted(result, key=lambda t: (-t["priority"], -t["current"]["impressions"], t["query"]))


def combinations(terms: list[dict], taxonomy, *, limit: int = 50) -> list[dict]:
    """Cross-dimensional technology/sector pairs; overlapping totals are explicit."""
    categories = {c.id: c for c in taxonomy.categories}
    pairs = {}
    for term in terms:
        if term["current"] is None:
            continue
        technology = [label for label in term["labels"] if categories[label].dimension == "technology"]
        sectors = [label for label in term["labels"] if categories[label].dimension == "sector"]
        for tech in technology:
            for sector in sectors:
                key = (tech, sector)
                group = pairs.setdefault(key, {"technology": tech, "sector": sector,
                                               "technology_label": categories[tech].label,
                                               "sector_label": categories[sector].label,
                                               "term_count": 0, "impressions": 0, "clicks": 0})
                group["term_count"] += 1
                group["impressions"] += term["current"]["impressions"]
                group["clicks"] += term["current"]["clicks"]
    return sorted(pairs.values(), key=lambda p: (-p["impressions"], p["technology"], p["sector"]))[:limit]
