"""Exercise the compiled HTML, real SQLite WASM and local file loading in Chromium."""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from marketing_web_analytics.demo import create_demo
from marketing_web_analytics.graph import Page, build_graph, write_snapshot


def main() -> None:
    screenshot_directory = Path(sys.argv[2])
    browser = shutil.which("google-chrome") or shutil.which("chromium")
    if not browser:
        raise RuntimeError("Chromium is required")
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        create_demo(root / "demo")
        replacement = root / "replacement.json"
        write_snapshot(replacement, build_graph("https://example.com/", "second",
            [Page("https://example.com/", 200, title="Replacement"), Page("https://example.com/new", 200)],
            [("https://example.com/", "https://example.com/new")]))
        # A denser, representative structural graph for visual review.
        seed = "https://example.com/"
        pages = [Page(seed, 200, title="Inicio")]
        edges = []
        sections = ["productos", "soluciones", "recursos", "empresa"]
        for index, name in enumerate(sections):
            hub = seed + name
            pages.append(Page(hub, 200, title=name.capitalize()))
            edges.extend([(seed, hub), (hub, seed + sections[(index+1) % 4])])
            for i in range(1, 10):
                url = hub + f"/pagina-{i:02}"
                pages.append(Page(url, 404 if i == 7 else 200,
                                  title=f"{name.capitalize()} · Página {i}"))
                edges.extend([(hub, url), (url, hub)])
                if i > 1:
                    edges.append((url, hub + "/pagina-01"))
        pages.append(Page(seed+"sin-enlaces", 200, title="Página sin enlaces"))
        edges.append((seed, seed+"pendiente"))
        write_snapshot(root/"dense.json", build_graph(seed, "dense-preview", pages, edges))
        screenshot_directory.mkdir(parents=True, exist_ok=True)
        driver = Path(__file__).with_name("verify_portable.mjs")
        subprocess.run(["node", str(driver), browser, str(Path(sys.argv[1]).resolve()),
                        str(root), str(screenshot_directory.resolve())],
                       timeout=160, check=True)


if __name__ == "__main__":
    main()
