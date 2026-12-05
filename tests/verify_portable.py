"""Exercise the compiled HTML, real SQLite WASM and local file loading in Chromium."""

import subprocess
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from browser_paths import find_chromium
from history_fixture import create_history

from marketing_web_analytics.demo import create_demo
from marketing_web_analytics.graph import Page, build_graph, write_snapshot


def verify_office(directory: Path) -> None:
    """Check actual browser downloads as OPC packages, not renamed CSV/HTML."""
    sns = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    wns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}

    def validate_package(archive: ZipFile) -> None:
        if archive.testzip() is not None or "[Content_Types].xml" not in archive.namelist():
            raise RuntimeError("Invalid Office ZIP")
        for name in archive.namelist():
            if name.endswith((".xml", ".rels")):
                root = ET.fromstring(archive.read(name))
                if any(node.get("TargetMode") == "External" for node in root.iter()):
                    raise RuntimeError("Unexpected external Office relationship")

    for name in ("pages", "terms", "history", "audit", "text-safety"):
        with ZipFile(directory / (name + ".xlsx")) as archive:
            validate_package(archive)
            book = ET.fromstring(archive.read("xl/workbook.xml"))
            if [s.get("name") for s in book.findall(".//s:sheet", sns)] != ["Datos", "Contexto"]:
                raise RuntimeError("Missing workbook sheets")
            sheet = ET.fromstring(archive.read("xl/worksheets/sheet1.xml"))
            if sheet.find("s:autoFilter", sns) is None or sheet.find(".//s:f", sns) is not None:
                raise RuntimeError("Missing filter or unexpected formula")
            if name == "pages" and b"not-in-graph" not in archive.read("xl/worksheets/sheet1.xml"):
                raise RuntimeError("Missing unmatched URL")
            if name == "terms" and b"example product" not in archive.read("xl/worksheets/sheet1.xml"):
                raise RuntimeError("Missing term")
            if name == "text-safety":
                texts = [node.text for node in sheet.findall(".//s:t", sns)]
                numbers = [node.text for node in sheet.findall(".//s:v", sns)]
                if "=1+1" not in texts or "a & <b>" not in texts or numbers != ["3", "0"]:
                    raise RuntimeError("Workbook changed text or numeric data")

    with ZipFile(directory / "seo-report.docx") as archive:
        validate_package(archive)
        document = ET.fromstring(archive.read("word/document.xml"))
        texts = [n.text for n in document.findall(".//w:t", wns)]
        if "Informe de rendimiento web" not in texts or not document.findall(".//w:tbl", wns):
            raise RuntimeError("Missing editable report content")
        pictures = [name for name in archive.namelist() if name.startswith("word/media/")]
        legends = {}
        for paragraph in document.findall(".//w:p", wns):
            color = paragraph.find(".//w:color", wns)
            if color is not None:
                label = "".join(n.text or "" for n in paragraph.findall(".//w:t", wns))
                legends[color.get("{" + wns["w"] + "}val")] = label
        if "URL: https://example.com/products" not in legends.get("087E83", "") or "Consulta: example guide" not in legends.get("3959A7", ""):
            raise RuntimeError("Missing or incorrect Word series color legend")
        if len(pictures) < 5 or len(document.findall(".//w:drawing", wns)) != len(pictures):
            raise RuntimeError("Missing chart images")
        for name in pictures:
            if not archive.read(name).startswith(b"\x89PNG\r\n\x1a\n"):
                raise RuntimeError("Invalid chart PNG")


def main() -> None:
    screenshot_directory = Path(sys.argv[2])
    browser = find_chromium()
    if not browser:
        raise RuntimeError("Chromium is required")
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        create_demo(root / "demo")
        create_history(root / "history.sqlite")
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
        # Representative large-site graph; no real network or corporate data.
        count = 15_000
        urls = [seed] + [seed + f"section-{i % 20}/page-{i}" for i in range(1, count)]
        large_pages = [Page(url, 200, title=f"Page {i}") for i, url in enumerate(urls)]
        large_edges = [(url, urls[(i + step) % count])
                       for i, url in enumerate(urls) for step in range(1, 21)]
        write_snapshot(root / "large.json", build_graph(seed, "large", large_pages, large_edges),
                       indent=None)
        screenshot_directory.mkdir(parents=True, exist_ok=True)
        driver = Path(__file__).with_name("verify_portable.mjs")
        subprocess.run(["node", str(driver), browser, str(Path(sys.argv[1]).resolve()),
                        str(root), str(screenshot_directory.resolve())],
                       timeout=240, check=True)
        verify_office(screenshot_directory)


if __name__ == "__main__":
    main()
