"""Small, explainable review signals; never infer causality or indexability."""

from collections import Counter


def review_signals(graph: dict, analytics: dict | None = None) -> list[dict]:
    """Accept validated structural data and the associated analytics summary.

    Analytics signals refer to the full exported period, not subsequent UI filters.
    Thresholds are deliberately illustrative defaults, not industry benchmarks.
    """
    incoming = Counter(edge["target"] for edge in graph["edges"]
                       if edge["source"] != edge["target"])
    complete_visible = (
        analytics is not None
        and len(analytics["coverage"]) == analytics["requested_days"]
        and all(day["status"] == "visible_exhausted" for day in analytics["coverage"])
    )
    signals = []
    for node in graph["nodes"]:
        identifier = node["id"]
        status = node.get("status")
        depth = node.get("depth")
        sources = incoming[identifier]
        if status is not None and status >= 400 and sources:
            signals.append({"node_id": identifier, "kind": "linked_error",
                            "evidence": {"http": status, "incoming": sources}})
        if node["observed"] and status == 200 and not node.get("error"):
            if depth is None:
                signals.append({"node_id": identifier, "kind": "not_reached",
                                "evidence": {"incoming": sources}})
            elif depth >= 4:
                signals.append({"node_id": identifier, "kind": "deep_page",
                                "evidence": {"depth": depth, "incoming": sources}})
            if complete_visible:
                metrics = analytics["matched"].get(identifier)
                if (metrics and metrics["impressions"] >= 100
                        and metrics["ctr"] is not None and metrics["ctr"] <= 0.02
                        and metrics["position"] is not None
                        and 4 <= metrics["position"] <= 20):
                    signals.append({"node_id": identifier, "kind": "review_ctr",
                                    "evidence": dict(metrics)})
    order = {"linked_error": 0, "not_reached": 1, "deep_page": 2, "review_ctr": 3}
    return sorted(signals, key=lambda signal: (order[signal["kind"]], signal["node_id"]))
