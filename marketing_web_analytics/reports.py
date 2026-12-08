"""Offline snapshot comparison and portable page-level reports."""

import csv
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import BinaryIO
from urllib.parse import urlsplit

from ._atomic import atomic_output
from .analytics import associate_pages
from .opportunities import review_signals
from .redirects import redirect_connectivity
from .snapshot import load_snapshot, validate_snapshot


MAX_REPORT_BYTES = 64 * 1024**2
_METRICS = ("clicks", "impressions", "ctr", "position")
_ACTIVITY = ("last_click_in_interval", "last_impression_in_interval")
_REDIRECT_FIELDS = ("incoming_with_redirects", "outgoing_with_redirects", "redirect_component_urls",
                    "redirect_component_complete", "isolated_with_redirects", "observed_redirect_targets")
_METADATA = ("title", "description", "h1", "language", "canonical", "robots", "error")


def _identity(graph: dict) -> tuple:
    crawl = graph.get("crawl", {})
    source = crawl.get("source")
    if source == "crawlseo":
        return ("crawlseo", crawl.get("upstream_commit"), crawl.get("upstream_site_id"))
    if source is not None and not isinstance(source, str):
        raise ValueError("Invalid declared snapshot source")
    return (source or "unspecified",)


def _hosts(graph: dict) -> list[str]:
    return sorted(graph.get("allowed_hosts", [urlsplit(graph["site"]).hostname]))


def _context(graph: dict) -> dict:
    crawl = graph.get("crawl", {})
    stop = crawl.get("stop_reason")
    result = {"crawl_id": graph["crawl_id"], "created_at": graph["created_at"],
              "coverage": graph["coverage"], "edge_count": len(graph["edges"]),
              "source": _identity(graph)[0],
              "stop_reason": stop if isinstance(stop, str) else None}
    if result["source"] == "crawlseo":
        result["upstream_finished_at"] = crawl.get("upstream_finished_at")
        result["upstream_link_cap_reached"] = crawl.get("upstream_link_cap_reached") is True
    return result


def compare_snapshots(before: dict, after: dict) -> dict:
    """Compare recorded observations, never infer deletions from missing coverage."""
    before, after = validate_snapshot(before), validate_snapshot(after)
    if before["site"] != after["site"] or _hosts(before) != _hosts(after):
        raise ValueError("Snapshot seed and exact host scope must match")
    if _identity(before) != _identity(after):
        raise ValueError("Snapshot source identity must match")
    if before["crawl_id"] == after["crawl_id"]:
        raise ValueError("Expected distinct crawl IDs")
    old_crawl, new_crawl = before.get("crawl", {}), after.get("crawl", {})
    scope = old_crawl.get("scope")
    if scope != new_crawl.get("scope"):
        raise ValueError("Recorded route scope differs or is missing on one side")
    old_limits, new_limits = old_crawl.get("limits"), new_crawl.get("limits")
    limits_equal = None if old_limits is None or new_limits is None else old_limits == new_limits

    old_nodes = {node["url"]: node for node in before["nodes"]}
    new_nodes = {node["url"]: node for node in after["nodes"]}
    node_changes = []
    node_counts = Counter({key: 0 for key in ("only_before", "only_after", "changed", "unchanged")})

    def state(node: dict | None) -> dict | None:
        if node is None:
            return None
        return {key: node.get(key) for key in ("observed", "status", "depth")}

    for url in sorted(old_nodes.keys() | new_nodes.keys()):
        old, new = old_nodes.get(url), new_nodes.get(url)
        previous, current = state(old), state(new)
        metadata = {}
        if old is None:
            kind = "only_after"
        elif new is None:
            kind = "only_before"
        else:
            if old["observed"] and new["observed"]:
                metadata = {key: {"before": old.get(key), "after": new.get(key)}
                            for key in _METADATA if old.get(key) != new.get(key)}
            kind = "changed" if previous != current or metadata else "unchanged"
        node_counts[kind] += 1
        if kind != "unchanged":
            node_changes.append({"url": url, "change": kind, "before": previous,
                                 "after": current, "metadata_changes": metadata})

    def links(graph: dict) -> dict[tuple[str, str], int]:
        urls = {node["id"]: node["url"] for node in graph["nodes"]}
        return {(urls[edge["source"]], urls[edge["target"]]): edge["count"]
                for edge in graph["edges"]}

    old_links, new_links = links(before), links(after)
    edge_counts = Counter({key: 0 for key in ("only_before", "only_after", "count_changed", "unchanged")})
    edge_changes = []
    for source, target in sorted(old_links.keys() | new_links.keys()):
        key = source, target
        old, new = old_links.get(key), new_links.get(key)
        kind = ("only_after" if old is None else "only_before" if new is None
                else "unchanged" if old == new else "count_changed")
        edge_counts[kind] += 1
        if kind != "unchanged":
            edge_changes.append({"source": source, "target": target, "change": kind,
                                 "before_count": old, "after_count": new})
    return {"report_version": 1, "kind": "snapshot_comparison", "site": before["site"],
            "allowed_hosts": _hosts(before), "before": _context(before), "after": _context(after),
            "recorded_route_scope_available": scope is not None, "recorded_limits_equal": limits_equal,
            "coverage_note": "Presence in snapshots only; missing observations are not site deletions.",
            "node_counts": dict(node_counts), "edge_counts": dict(edge_counts),
            "node_changes": node_changes, "edge_changes": edge_changes}


def page_report(graph: dict, summary: dict | None = None) -> dict:
    """Join all returned page summaries exactly; never include individual queries."""
    graph = validate_snapshot(graph)
    associated = associate_pages(graph, summary) if summary is not None else None
    connectivity, redirect_summary = redirect_connectivity(graph)
    signals: dict[str, list[str]] = defaultdict(list)
    for signal in review_signals(graph, associated):
        signals[signal["node_id"]].append(signal["kind"])
    for node in graph["nodes"]:
        if connectivity[node["url"]]["isolated_with_redirects"]:
            signals[node["id"]].append("isolated")
    metrics_by_url = {row["page"]: row for row in summary["pages"]} if summary is not None else {}
    graph_urls = {node["url"] for node in graph["nodes"]}
    inbound = Counter(edge["target"] for edge in graph["edges"])
    outbound = Counter(edge["source"] for edge in graph["edges"])

    def metrics(url: str) -> dict:
        row = metrics_by_url.get(url)
        status = ("not_requested" if summary is None else "no_returned_rows"
                  if row is None else "returned_rows")
        return {"analytics_status": status,
                **{key: row.get(key) if row is not None else None for key in (*_METRICS, *_ACTIVITY)}}

    rows = []
    for node in graph["nodes"]:
        identifier = node["id"]
        rows.append({"kind": "graph", "url": node["url"], "node_id": identifier,
                     **{key: node.get(key) for key in ("observed", "status", "depth", "title",
                                                       "description", "canonical", "robots")},
                     "incoming": inbound[identifier], "outgoing": outbound[identifier],
                     "signals": signals[identifier], **connectivity[node["url"]],
                     **metrics(node["url"])})
    for url in sorted(metrics_by_url.keys() - graph_urls):
        rows.append({"kind": "analytics_only", "url": url, "node_id": None,
                     **{key: None for key in ("observed", "status", "depth", "title", "description",
                                             "canonical", "robots", "incoming", "outgoing")},
                     "signals": [], **dict.fromkeys(_REDIRECT_FIELDS), **metrics(url)})
    provenance = None
    if associated is not None:
        provenance = {key: associated[key] for key in ("property", "start", "end", "search_type",
                     "aggregation", "dimensions", "data_state", "coverage", "requested_days",
                     "unmatched_count")}
    return {"report_version": 1, "kind": "page_report", "site": graph["site"],
            "snapshot": _context(graph), "analytics": provenance, "pages": rows,
            "redirect_audit": redirect_summary,
            "activity_scope": "applied_interval_visible_rows",
            "without_observed_clicks": (sum(not r["last_click_in_interval"] for r in rows
                                           if r["kind"] == "graph") if summary is not None else None),
            "without_observed_impressions": (sum(not r["last_impression_in_interval"] for r in rows
                                                if r["kind"] == "graph") if summary is not None else None)}


def query_report(summary: dict) -> dict:
    """Export aggregated queries only when explicitly requested."""
    return {"report_version": 1, "kind": "query_report",
            "analytics": {key: value for key, value in summary.items() if key != "queries"},
            "activity_scope": "applied_interval_visible_rows", "queries": summary["queries"]}


class _BoundedWriter:
    def __init__(self, stream: BinaryIO) -> None:
        self.stream = stream
        self.size = 0

    def write(self, text: str) -> int:
        encoded = text.encode("utf-8")
        if self.size + len(encoded) > MAX_REPORT_BYTES:
            raise ValueError("Report exceeds output byte limit")
        self.stream.write(encoded)
        self.size += len(encoded)
        return len(text)


def _csv_text(value: object) -> object:
    if isinstance(value, str):
        # Quoting alone is not protection against spreadsheet formula evaluation.
        stripped = value.lstrip().lstrip("\ufeff").lstrip()
        if (value.startswith(("\t", "\r", "\n", "\ufeff"))
                or stripped.startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠"))):
            return "'" + value
    return value


def _write_csv(writer: _BoundedWriter, report: dict) -> None:
    analytics = report["analytics"]
    if report["kind"] == "query_report":
        context = {key: analytics[key] for key in ("property", "start", "end", "aggregation",
                   "search_type", "data_state", "requested_days")}
        context.update(collected_days=len(analytics["coverage"]),
                       capped_days=sum(d["status"] == "row_cap" for d in analytics["coverage"]))
        fields = (*context, "query", "query_word_count", "pages_with_impressions",
                  *_METRICS, "last_recorded_in_interval")
        table = csv.DictWriter(writer, fieldnames=fields, quoting=csv.QUOTE_ALL, lineterminator="\n")
        table.writeheader()
        for row in report["queries"]:
            table.writerow({key: _csv_text(value) for key, value in {**context, **row}.items()})
        return
    snapshot = report["snapshot"]
    context = {"site": report["site"], "crawl_id": snapshot["crawl_id"],
               "snapshot_created_at": snapshot["created_at"], "snapshot_source": snapshot["source"],
               "property": analytics["property"] if analytics else None,
               "start": analytics["start"] if analytics else None,
               "end": analytics["end"] if analytics else None,
               "aggregation": analytics["aggregation"] if analytics else None,
               "search_type": analytics["search_type"] if analytics else None,
               "data_state": analytics["data_state"] if analytics else None,
               "requested_days": analytics["requested_days"] if analytics else None,
               "collected_days": len(analytics["coverage"]) if analytics else None,
               "capped_days": sum(d["status"] == "row_cap" for d in analytics["coverage"])
                              if analytics else None}
    fields = (*context, "kind", "url", "node_id", "observed", "status", "depth", "title",
              "description", "canonical", "robots", "incoming", "outgoing", "signals",
              "analytics_status", *_METRICS, *_ACTIVITY, *_REDIRECT_FIELDS)
    table = csv.DictWriter(writer, fieldnames=fields, quoting=csv.QUOTE_ALL, lineterminator="\n")
    table.writeheader()
    for row in report["pages"]:
        values = {**context, **row, "signals": "|".join(row["signals"]),
                  "observed_redirect_targets": " | ".join(row["observed_redirect_targets"] or [])}
        table.writerow({key: _csv_text(value) for key, value in values.items()})


def write_report(destination: Path, report: dict, *, format: str = "json") -> None:
    """Atomically publish a bounded UTF-8 report without touching old output on failure."""
    if format not in ("json", "csv") or (format == "csv" and report["kind"] not in ("page_report", "query_report")):
        raise ValueError("Unsupported report format")
    with atomic_output(destination, mode="wb") as stream:
        writer = _BoundedWriter(stream)
        if format == "json":
            json.dump(report, writer, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            writer.write("\n")
        else:
            _write_csv(writer, report)


def compare_files(before: Path, after: Path, destination: Path) -> None:
    if destination.resolve() in (before.resolve(), after.resolve()):
        raise ValueError("Comparison destination must differ from input graphs")
    write_report(destination, compare_snapshots(load_snapshot(before), load_snapshot(after)))
