"""Deterministic equal-window trends and transparent review signals."""

import math
from datetime import date, timedelta

from ..server.data import viewer_records
from ..server.settings import Dataset

MAX_TERMS = 50_000


def _metrics(clicks: int, impressions: int, weighted: float) -> dict:
    if clicks > 2**53 - 1 or impressions > 2**53 - 1 or not math.isfinite(weighted):
        raise ValueError("Metric exceeds safe display limits")
    return {"clicks": clicks, "impressions": impressions,
            "ctr": clicks / impressions if impressions else None,
            "position": weighted / impressions if impressions else None}


def _add(target: dict, key: str, clicks: int, impressions: int, position: float) -> None:
    value = target.setdefault(key, [0, 0, 0.0])
    value[0] += clicks
    value[1] += impressions
    value[2] += impressions * position


def _coverage(coverage: list, start: date, end: date) -> dict:
    rows = [row for row in coverage if start.isoformat() <= row[0] <= end.isoformat()]
    expected = (end - start).days + 1
    capped = sum(row[1] == "row_cap" for row in rows)
    return {"start": start.isoformat(), "end": end.isoformat(), "days": expected,
            "collected": len(rows), "capped": capped,
            "comparable": len(rows) == expected and not capped}


def classification_terms(dataset: Dataset, start: date, end: date) -> list[str]:
    """Only current terms, in descending visible impression order, with stable ties."""
    if not 1 <= (end - start).days + 1 <= 250:
        raise ValueError("Select one to 250 days")
    current: dict[str, list] = {}
    for _, _, query, clicks, impressions, position in viewer_records(dataset, start, end)["records"]:
        _add(current, query, clicks, impressions, position)
        if len(current) > MAX_TERMS:
            raise ValueError("Too many distinct terms; narrow the interval")
    for values in current.values():
        if values[0] > 2**53 - 1 or values[1] > 2**53 - 1 or not math.isfinite(values[2]):
            raise ValueError("Metric exceeds safe display limits")
    return sorted(current, key=lambda query: (-current[query][1], query))


def analyze_terms(dataset: Dataset, start: date, end: date, *,
                  min_impressions: int = 100, growth_threshold: float = .25) -> dict:
    """Analyze the selected window and its immediate predecessor in one DB snapshot.

    Missing visible query rows are not evidence of zero actual demand. Growth
    is computed only for terms observed in both fully collected visible windows.
    """
    days = (end - start).days + 1
    if not 1 <= days <= 250 or start.toordinal() <= days:
        raise ValueError("Select one to 250 days with a valid previous interval")
    if type(min_impressions) is not int or not 1 <= min_impressions <= 10**9:
        raise ValueError("Invalid impression threshold")
    if not math.isfinite(growth_threshold) or not 0 < growth_threshold <= 10:
        raise ValueError("Invalid growth threshold")
    previous_start, previous_end = start - timedelta(days=days), start - timedelta(days=1)
    payload = viewer_records(dataset, previous_start, end)
    current, previous = {}, {}
    current_pages = {}
    current_days = {}
    start_iso = start.isoformat()
    for day, page, query, clicks, impressions, position in payload["records"]:
        target = current if day >= start_iso else previous
        _add(target, query, clicks, impressions, position)
        if target is current and impressions > 0:
            pages = current_pages.setdefault(query, {})
            pages[page] = pages.get(page, 0) + impressions
            current_days.setdefault(query, set()).add(day)
        if len(current) > MAX_TERMS or len(previous) > MAX_TERMS:
            raise ValueError("Too many distinct terms; narrow the interval")
    cov = _coverage(payload["coverage"], start, end)
    prev_cov = _coverage(payload["coverage"], previous_start, previous_end)
    comparable = cov["comparable"] and prev_cov["comparable"]
    terms = []
    for query in sorted(current.keys() | previous.keys()):
        now = _metrics(*current[query]) if query in current else None
        before = _metrics(*previous[query]) if query in previous else None
        growth = None
        signals = []
        if comparable and now is not None and before is not None and before["impressions"] > 0:
            growth = (now["impressions"] - before["impressions"]) / before["impressions"]
            if now["impressions"] >= min_impressions and before["impressions"] >= min_impressions:
                if growth >= growth_threshold:
                    signals.append("visibility_growth")
                elif growth <= -growth_threshold:
                    signals.append("visibility_decline")
        if cov["comparable"] and now is not None and now["impressions"] >= min_impressions:
            if before is None and comparable:
                signals.append("newly_visible")
            if now["ctr"] is not None and now["ctr"] <= .02 and 4 <= now["position"] <= 20:
                signals.append("review_ctr")
        pages = sorted(current_pages.get(query, {}).items(), key=lambda p: (-p[1], p[0]))
        visible_days = len(current_days.get(query, ()))
        if (cov["comparable"] and now is not None and now["impressions"] >= min_impressions
                and len(pages) >= 2 and pages[1][1] / now["impressions"] >= .2):
            signals.append("review_page_overlap")
        if (comparable and before is not None and now is not None
                and min(now["impressions"], before["impressions"]) >= min_impressions
                and now["position"] is not None and before["position"] is not None
                and now["position"] - before["position"] >= 3):
            signals.append("position_decline")
        terms.append({"query": query, "current": now, "previous": before,
                      "visible_days": visible_days, "page_count": len(pages),
                      "top_pages": [{"page": page, "impressions": count} for page, count in pages[:3]],
                      "impression_growth": growth, "signals": signals})
    terms.sort(key=lambda t: (-(t["current"] or {}).get("impressions", 0), t["query"]))
    return {"dataset_id": dataset.id, "property": dataset.property,
            "current_coverage": cov, "previous_coverage": prev_cov,
            "comparable": comparable, "terms": terms,
            "parameters": {"min_impressions": min_impressions,
                           "growth_threshold": growth_threshold},
            "method": "equal-visible-windows-v2"}
