"""Read-only structural analytics over one validated crawl snapshot."""

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from heapq import nsmallest
from typing import Literal

from ..graph import normalize_url
from ..page_identity import build_page_identity, project_graph
from .data import graph_data
from .populations import IdentityMode, MAX_WINDOW
from .settings import Dataset

GraphEntity = Literal["graph_url", "neighbor", "hyperlink", "redirect_source", "redirect_hop"]
GraphOperation = Literal["count", "list"]
Direction = Literal["incoming", "outgoing", "both"]
GRAPH_ENTITIES = frozenset({"graph_url", "neighbor", "hyperlink", "redirect_source", "redirect_hop"})
REDIRECT_CODES = frozenset({301, 302, 303, 307, 308})
MAX_OFFSET = 100_000
MAX_ACQUISITIONS = 100_000
MAX_HOPS_PER_ACQUISITION = 20


def _url(value: object) -> str:
    if type(value) is not str or not 1 <= len(value) <= 8192 or normalize_url(value) != value:
        raise ValueError("Expected an exact normalized graph URL")
    return value


@dataclass(frozen=True)
class GraphPlan:
    """Closed structural intent, separate from traffic populations and dates."""

    operation: GraphOperation
    entity: GraphEntity
    root: str | None = None
    direction: Direction | None = None
    statuses: tuple[int, ...] = ()
    observed: bool | None = None
    limit: int | None = None
    offset: int = 0

    def __post_init__(self) -> None:
        if type(self.operation) is not str or self.operation not in ("count", "list"):
            raise ValueError("Unsupported graph operation")
        if type(self.entity) is not str or self.entity not in GRAPH_ENTITIES:
            raise ValueError("Unsupported graph entity")
        if self.root is not None:
            _url(self.root)
        if self.direction is not None and (
            type(self.direction) is not str or self.direction not in ("incoming", "outgoing", "both")
        ):
            raise ValueError("Invalid graph direction")
        if self.entity == "neighbor" and (self.root is None or self.direction is None):
            raise ValueError("Neighbors require a root and direction")
        if self.entity == "hyperlink" and (self.root is None) != (self.direction is None):
            raise ValueError("Scoped hyperlinks require both root and direction")
        if self.entity not in ("neighbor", "hyperlink") and self.direction is not None:
            raise ValueError("Direction is not supported for this entity")
        if self.entity == "graph_url" and self.root is not None:
            raise ValueError("URL inventory does not accept a root")
        if type(self.statuses) is not tuple or len(self.statuses) > 16 or any(
            type(code) is not int or not 100 <= code <= 599 for code in self.statuses
        ):
            raise ValueError("Invalid HTTP status filter")
        if self.statuses and self.entity not in ("graph_url", "neighbor", "hyperlink"):
            raise ValueError("Status filters are not supported for redirect evidence")
        if self.observed is not None and (type(self.observed) is not bool or self.entity != "graph_url"):
            raise ValueError("Observation filter only applies to URL inventory")
        if type(self.offset) is not int or not 0 <= self.offset <= MAX_OFFSET:
            raise ValueError("Invalid graph offset")
        if self.operation == "list":
            if type(self.limit) is not int or not 1 <= self.limit <= MAX_WINDOW:
                raise ValueError("Graph lists require a bounded limit")
        elif self.limit is not None or self.offset:
            raise ValueError("Graph counts do not accept pagination")


def parse_graph_plan(value: object) -> GraphPlan:
    allowed = {"operation", "entity", "root", "direction", "statuses", "observed", "limit", "offset"}
    if type(value) is not dict or not {"operation", "entity"} <= value.keys() <= allowed:
        raise ValueError("Unexpected or missing graph fields")
    data = value.copy()
    if "statuses" in data:
        if type(data["statuses"]) is not list or len(data["statuses"]) > 16:
            raise ValueError("Expected bounded HTTP status array")
        data["statuses"] = tuple(data["statuses"])
    return GraphPlan(**data)


def _node_row(node: dict) -> dict:
    return {"key": node["url"], "status": node["status"], "observed": node["observed"]}


def _matches_status(node: dict, statuses: tuple[int, ...]) -> bool:
    return not statuses or node["status"] in statuses


def _directed_match(source: str, target: str, root: str | None, direction: Direction | None) -> bool:
    return root is None or (
        (direction in ("incoming", "both") and target == root)
        or (direction in ("outgoing", "both") and source == root)
    )


def _structural_rows(graph: dict, plan: GraphPlan, root: str | None) -> Iterator[tuple[tuple, dict]]:
    nodes = {node["id"]: node for node in graph["nodes"]}
    if plan.entity == "graph_url":
        for node in nodes.values():
            if _matches_status(node, plan.statuses) and (
                plan.observed is None or node["observed"] is plan.observed
            ):
                yield (node["url"],), _node_row(node)
        return
    neighbors: set[str] = set()
    for edge in graph["edges"]:
        source, target = nodes[edge["source"]], nodes[edge["target"]]
        a, b = source["url"], target["url"]
        if not _directed_match(a, b, root, plan.direction):
            continue
        if plan.entity == "hyperlink":
            # Status applies to the destination of the directed hyperlink.
            if _matches_status(target, plan.statuses):
                yield (a, b), {"source": a, "target": b, "occurrences": edge["count"],
                               "target_status": target["status"]}
        else:
            if b == root and a != root and plan.direction in ("incoming", "both"):
                neighbors.add(edge["source"])
            if a == root and b != root and plan.direction in ("outgoing", "both"):
                neighbors.add(edge["target"])
    if plan.entity == "neighbor":
        for identifier in neighbors:
            node = nodes[identifier]
            if _matches_status(node, plan.statuses):
                yield (node["url"],), _node_row(node)


def _redirect_evidence(graph: dict) -> tuple[dict[str, set[tuple[str, int]]], set[str], dict]:
    """Collect distinct direct observations for known raw sources, never infer hops."""
    known = {node["url"] for node in graph["nodes"]}
    hops: dict[str, set[tuple[str, int]]] = {}
    unknown: set[str] = set()
    acquisitions = graph.get("crawl", {}).get("acquisitions")
    available = isinstance(acquisitions, list)
    if available and len(acquisitions) > MAX_ACQUISITIONS:
        raise ValueError("Redirect acquisition limit exceeded")
    invalid = 0
    outside = 0
    for acquisition in acquisitions if available else ():
        redirects = acquisition.get("redirects") if isinstance(acquisition, dict) else None
        if not isinstance(redirects, list):
            invalid += 1
            continue
        if len(redirects) > MAX_HOPS_PER_ACQUISITION:
            raise ValueError("Redirect hop limit exceeded")
        for hop in redirects:
            if not isinstance(hop, dict):
                invalid += 1
                continue
            try:
                source = _url(hop.get("source"))
            except ValueError:
                invalid += 1
                continue
            if source not in known:
                outside += 1
                continue
            status = hop.get("status")
            if type(status) is not int or status not in REDIRECT_CODES:
                invalid += 1
                unknown.add(source)
                continue
            hops.setdefault(source, set())
            try:
                target = _url(hop.get("target"))
            except ValueError:
                invalid += 1
                unknown.add(source)
                continue
            hops[source].add((target, status))
    return hops, unknown, {
        "redirect_diagnostics_available": available,
        "invalid_redirect_records": invalid,
        "out_of_graph_redirect_sources_ignored": outside,
    }


def _redirect_rows(
    graph: dict, plan: GraphPlan, root: str | None,
    hops: dict[str, set[tuple[str, int]]], unknown: set[str],
) -> Iterator[tuple[tuple, dict]]:
    nodes = {node["url"]: node for node in graph["nodes"]}
    if plan.entity == "redirect_hop":
        for source, observations in hops.items():
            if root is not None and source != root:
                continue
            for target, status in observations:
                yield (source, target, status), {
                    "source": source, "target": target, "status": status,
                    "target_in_graph": target in nodes,
                }
        return
    for source, node in nodes.items():
        if root is not None and source != root:
            continue
        if node["status"] not in REDIRECT_CODES and source not in hops:
            continue
        targets = {target for target, _ in hops.get(source, ())}
        state = (
            "conflicting" if len(targets) > 1 else
            "missing" if not targets else
            "partial" if source in unknown else "observed"
        )
        yield (source,), {
            "key": source, "status": node["status"], "target_count": len(targets),
            "destination_state": state,
            "direct_target": next(iter(targets)) if state == "observed" else None,
        }


@dataclass(frozen=True)
class CompiledGraphPlan:
    plan: GraphPlan

    def __post_init__(self) -> None:
        if type(self.plan) is not GraphPlan:
            raise ValueError("Expected a validated graph plan")

    def execute(
        self, dataset: Dataset, start: date, end: date, *, identity_mode: IdentityMode = "logical"
    ) -> dict:
        """Use crawl time, not the unrelated Search Console interval."""
        plan = self.plan
        if identity_mode not in ("raw", "logical"):
            raise ValueError("Invalid graph identity mode")
        redirects = plan.entity in ("redirect_source", "redirect_hop")
        if identity_mode != "raw" and (redirects or plan.statuses):
            raise ValueError("HTTP status filters and redirect evidence require raw URL identity")
        raw = graph_data(dataset)
        root = plan.root
        if identity_mode == "logical":
            identity = build_page_identity(raw)
            graph = project_graph(raw, identity)
            if root is not None:
                root = identity.resolve(root)
        else:
            graph = raw
        if root is not None and not any(node["url"] == root for node in graph["nodes"]):
            raise ValueError("Root is not in the authorized crawl snapshot")
        crawl = raw.get("crawl", {})
        complete = crawl.get("complete")
        metadata = {
            "plan_version": 1, "scope_kind": "crawl_snapshot",
            "dataset_id": dataset.id, "crawl_id": raw["crawl_id"],
            "created_at": raw["created_at"], "identity_mode": identity_mode,
            "operation": plan.operation, "entity": plan.entity,
            "root": root, "direction": plan.direction, "statuses": list(plan.statuses),
            "observed_filter": plan.observed,
            "coverage": dict(graph["coverage"]),
            "raw_coverage": dict(raw["coverage"]),
            "crawl_reported_complete": complete if type(complete) is bool else None,
        }
        if redirects:
            hops, unknown, diagnostics = _redirect_evidence(raw)
            metadata.update(diagnostics)
            if plan.entity == "redirect_hop" and not diagnostics["redirect_diagnostics_available"]:
                result = {"total_count": None}
                result.update({"value": None} if plan.operation == "count" else
                              {"items": [], "offset": plan.offset, "has_next": False})
                return {**metadata, **result}
            rows = _redirect_rows(raw, plan, root, hops, unknown)
        else:
            rows = _structural_rows(graph, plan, root)

        count = 0

        def counted_rows() -> Iterator[tuple[tuple, dict]]:
            nonlocal count
            for row in rows:
                count += 1
                yield row

        if plan.operation == "count":
            for _ in counted_rows():
                pass
            return {**metadata, "total_count": count, "value": count}
        assert plan.limit is not None
        # The full iterator is consumed for cardinality; only the requested
        # bounded prefix is retained for deterministic pagination.
        prefix = nsmallest(plan.offset + plan.limit, counted_rows(), key=lambda row: row[0])
        return {
            **metadata, "total_count": count, "offset": plan.offset,
            "has_next": plan.offset + plan.limit < count,
            "items": [row for _, row in prefix[plan.offset:]],
        }
