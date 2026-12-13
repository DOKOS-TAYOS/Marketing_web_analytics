"""Build the reusable HTML once from a locally installed, pinned sql.js package."""

import argparse
import base64
import hashlib
import json
from pathlib import Path


VERSION = "1.17.0"
ROOT = Path(__file__).resolve().parents[1]


def digest(value: str) -> str:
    return base64.b64encode(hashlib.sha256(value.encode("utf-8")).digest()).decode("ascii")


def build(package: Path, output: Path) -> None:
    metadata = json.loads((package / "package.json").read_text(encoding="utf-8"))
    if metadata.get("name") != "sql.js" or metadata.get("version") != VERSION:
        raise ValueError(f"Expected sql.js {VERSION}")
    source = ROOT / "web"
    template = (source / "portable.html").read_text(encoding="utf-8")
    engine = (package / "dist/sql-wasm.js").read_text(encoding="utf-8")
    app = "\n".join((source / name).read_text(encoding="utf-8")
                    for name in ("page-identity.js", "portable.js", "analyst.js", "office.js", "hierarchy.js", "chat.js", "links.js",
                                 "redirect-audit.js", "hierarchical-graph.js"))
    css = (source / "portable.css").read_text(encoding="utf-8")
    license_text = (package / "LICENSE").read_text(encoding="utf-8")
    # Raw-text elements cannot contain a closing HTML tag.
    if any("</script" in part.lower() for part in (engine, app, license_text)):
        raise ValueError("Unexpected script termination sequence")
    if "</style" in css.lower():
        raise ValueError("Unexpected style termination sequence")
    wasm = base64.b64encode((package / "dist/sql-wasm.wasm").read_bytes()).decode("ascii")
    replacements = {"ENGINE_HASH": digest(engine), "APP_HASH": digest(app),
                    "CSS_HASH": digest(css), "CSS": css, "WASM": wasm,
                    "LICENSE": license_text, "ENGINE": engine, "APP": app,
                    "CHAT": (source / "server-chat.html").read_text(encoding="utf-8")}
    import re
    result = re.sub(r"__([A-Z_]+)__", lambda m: replacements[m.group(1)], template)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(result, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sql-js", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    build(args.sql_js, args.output)
