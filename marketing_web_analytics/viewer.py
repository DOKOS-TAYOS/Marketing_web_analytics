"""Generate a standalone, network-free structural graph viewer."""

import base64
import hashlib
import json
import os
import tempfile
from pathlib import Path

from .snapshot import load_snapshot, validate_snapshot
from .analytics import associate_pages
from .opportunities import review_signals


_TEMPLATE = Path(__file__).with_name("viewer.html")


def _hash(text: str) -> str:
    return base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii")


def render_viewer(graph: dict, *, summary: dict | None = None) -> str:
    """Embed validated structural fields only; all page text remains inert data."""
    graph = validate_snapshot(graph)
    fields = ("id", "url", "observed", "status", "title", "error", "description",
              "h1", "language", "canonical", "robots", "depth", "discovery_sources")
    diagnostic = graph.get("crawl", {})
    stop = diagnostic.get("stop_reason")
    analytics = associate_pages(graph, summary) if summary is not None else None
    signals = review_signals(graph, analytics)
    data = {
        "site": graph["site"], "crawl_id": graph["crawl_id"],
        "created_at": graph["created_at"], "coverage": graph["coverage"],
        "stop_reason": stop if isinstance(stop, str) else None,
        "crawlseo_import": diagnostic.get("source") == "crawlseo",
        "crawlseo_link_cap": diagnostic.get("upstream_link_cap_reached") is True,
        "analytics": analytics,
        "signals": signals[:1000], "signal_count": len(signals),
        "nodes": [{key: node.get(key) for key in fields} for node in graph["nodes"]],
        "edges": [{key: edge[key] for key in ("source", "target", "count")}
                  for edge in graph["edges"]],
    }
    # Script raw-text termination must be impossible, even in malicious titles.
    payload = json.dumps(data, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    payload = payload.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    template = _TEMPLATE.read_text(encoding="utf-8")
    style = template.split("<style>", 1)[1].split("</style>", 1)[0]
    script = template.split("<script>", 1)[1].split("</script>", 1)[0]
    template = template.replace("__STYLE_HASH__", _hash(style)).replace("__SCRIPT_HASH__", _hash(script))
    return template.replace("__GRAPH_JSON__", payload, 1)


def export_viewer(source: Path, destination: Path, *, summary: dict | None = None) -> None:
    """Validate before writing, and never replace the source graph."""
    if source.resolve() == destination.resolve():
        raise ValueError("Viewer destination must differ from graph source")
    document = render_viewer(load_snapshot(source), summary=summary)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                         dir=destination.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(document)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
