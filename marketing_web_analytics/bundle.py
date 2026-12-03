"""Assemble coherent local report artifacts from one graph and analytics read."""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from .reports import compare_snapshots, page_report, write_report
from .snapshot import load_snapshot
from .viewer import export_viewer


_REQUIRED = frozenset({"graph.json", "viewer.html", "pages.csv", "pages.json"})
_OPTIONAL = frozenset({"comparison.json"})
_MAX_ARTIFACT_BYTES = 128 * 1024**2
_MAX_MANIFEST_BYTES = 1024**2


def _digest(path: Path) -> dict:
    if path.is_symlink() or not path.is_file():
        raise ValueError("Bundle artifact must be a regular file")
    size = path.stat().st_size
    if not 0 < size <= _MAX_ARTIFACT_BYTES:
        raise ValueError("Invalid bundle artifact size")
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"bytes": size, "sha256": digest}


def create_bundle(source: Path, destination: Path, *, summary: dict | None = None,
                  baseline: Path | None = None) -> dict:
    """Create a fresh bundle, publishing its completion manifest last.

    The output directory is exclusively created; previous bundles are never replaced.
    An interrupted process can leave an incomplete directory without a manifest.
    The caller must not modify the input/output concurrently.
    """
    graph = load_snapshot(source)
    comparison = compare_snapshots(load_snapshot(baseline), graph) if baseline is not None else None
    report = page_report(graph, summary)
    destination.mkdir(mode=0o700, exist_ok=False)
    names = sorted(_REQUIRED | (_OPTIONAL if comparison is not None else frozenset()))
    try:
        # Compact serialization keeps the validated graph under the input byte cap.
        write_report(destination / "graph.json", graph)
        export_viewer(destination / "graph.json", destination / "viewer.html", summary=summary)
        write_report(destination / "pages.csv", report, format="csv")
        write_report(destination / "pages.json", report)
        if comparison is not None:
            write_report(destination / "comparison.json", comparison)
        manifest = {
            "bundle_version": 1,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "site": graph["site"],
            "snapshot": report["snapshot"],
            "analytics": report["analytics"],
            "contains_query_details": summary is not None and "records" in summary,
            "comparison": comparison is not None,
            "artifacts": {name: _digest(destination / name) for name in names},
        }
        if len(json.dumps(manifest, ensure_ascii=False).encode("utf-8")) > _MAX_MANIFEST_BYTES:
            raise ValueError("Bundle manifest exceeds size limit")
        write_report(destination / "manifest.json", manifest)
        return manifest
    except BaseException:
        # Only remove files belonging to this fresh operation, not arbitrary
        # directory contents. Preserve the original exception on cleanup failure.
        for name in (*names, "manifest.json"):
            try:
                (destination / name).unlink(missing_ok=True)
            except OSError:
                pass
        try:
            destination.rmdir()
        except OSError:
            pass
        raise


def verify_bundle(directory: Path) -> dict:
    """Verify local artifact integrity, not authenticity or acquisition completeness."""
    path = directory / "manifest.json"
    if path.is_symlink() or not path.is_file():
        raise ValueError("Bundle completion manifest missing")
    with path.open("rb") as stream:
        raw = stream.read(_MAX_MANIFEST_BYTES + 1)
    if len(raw) > _MAX_MANIFEST_BYTES:
        raise ValueError("Bundle manifest exceeds size limit")
    try:
        manifest = json.loads(raw.decode("utf-8"))
    except (UnicodeError, RecursionError) as exc:
        raise ValueError("Invalid bundle manifest") from exc
    if (not isinstance(manifest, dict) or type(manifest.get("bundle_version")) is not int
            or manifest["bundle_version"] != 1 or type(manifest.get("comparison")) is not bool
            or not isinstance(manifest.get("artifacts"), dict)):
        raise ValueError("Unsupported bundle manifest")
    expected = _REQUIRED | (_OPTIONAL if manifest["comparison"] else frozenset())
    if set(manifest["artifacts"]) != expected:
        raise ValueError("Unexpected bundle artifact names")
    for name in sorted(expected):
        if _digest(directory / name) != manifest["artifacts"][name]:
            raise ValueError("Bundle artifact integrity check failed")
    return manifest
