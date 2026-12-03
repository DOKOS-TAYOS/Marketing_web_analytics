"""Smoke-test the installed package outside the checkout, without network."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def main() -> None:
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    with tempfile.TemporaryDirectory() as root:
        work = Path(root)
        for args in (
            ["demo", "--output", "demo"],
            ["validate-graph", "demo/graph.json"],
            ["render-graph", "demo/graph.json", "--output", "second.html"],
            ["report-bundle", "demo/graph.json", "--output", "report"],
            ["verify-bundle", "report"],
        ):
            subprocess.run([sys.executable, "-m", "marketing_web_analytics", *args],
                           cwd=work, env=env, check=True, timeout=30)
        for path in ("demo/graph.json", "demo/analytics.sqlite", "demo/viewer.html",
                     "second.html", "report/manifest.json", "report/viewer.html"):
            if not (work / path).is_file():
                raise RuntimeError(f"Missing installed-package output: {path}")
        if "__GRAPH_JSON__" in (work / "demo/viewer.html").read_text(encoding="utf-8"):
            raise RuntimeError("Missing embedded viewer data")
    print("Installed package smoke passed")


if __name__ == "__main__":
    main()
