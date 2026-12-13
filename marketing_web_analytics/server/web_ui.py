"""Serve the shared viewer sources without changing the autonomous HTML build."""

from pathlib import Path
import re

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse, Response

_PACKAGE_ROOT = Path(__file__).resolve().parents[1]
_CHECKOUT_WEB = _PACKAGE_ROOT.parent / "web"
WEB_ROOT = _CHECKOUT_WEB if (_CHECKOUT_WEB / "portable.html").is_file() else _PACKAGE_ROOT / "_web"
ASSETS = {
    "portable.css": "text/css",
    "viewer.js": "text/javascript",
    "server.css": "text/css",
}
CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
       "base-uri 'none'; form-action 'none'; object-src 'none'; frame-ancestors 'none'")


def _replace_once(source: str, old: str, new: str) -> str:
    if source.count(old) != 1:
        raise ValueError("Shared viewer template changed; review server integration")
    return source.replace(old, new, 1)


def build_page(root: Path = WEB_ROOT) -> str:
    """Use a separate same-origin entry point; no SQL.js or inline executable code."""
    source = (root / "portable.html").read_text(encoding="utf-8")
    source, count = re.subn(r'<meta http-equiv="Content-Security-Policy"[^>]+>', "", source)
    if count != 1:
        raise ValueError("Missing portable CSP marker")
    source = _replace_once(source, "<style>__CSS__</style>",
                           '<link rel="stylesheet" href="/assets/portable.css">'
                           '<link rel="stylesheet" href="/assets/server.css">')
    source = _replace_once(source, '<div class="file-actions">',
                           '<div class="server-site"><label>Web / dataset'
                           '<select id="server-site" disabled></select></label>'
                           '<button id="server-reload" disabled>Recargar</button>'
                           '<button id="acquisition-collect" hidden disabled>Collect</button>'
                           '<button id="acquisition-crawl" hidden disabled>Crawl</button>'
                           '<button id="acquisition-cancel" hidden disabled>Cancelar adquisición</button>'
                           '<span id="acquisition-status" role="status" aria-live="polite" hidden></span>'
                           '<button id="diagnostics-toggle" hidden aria-expanded="false">Diagnóstico</button></div>'
                           '<section id="diagnostics-panel" hidden>'
                           '<h2>Diagnóstico del sistema</h2>'
                           '<div class="analysis-controls"><label>ID de trazabilidad <input id="diagnostics-filter" maxlength="32" placeholder="Opcional"></label>'
                           '<button id="diagnostics-refresh">Actualizar</button>'
                           '<button id="diagnostics-export" disabled>Exportar JSON</button></div>'
                           '<p id="diagnostics-status" role="status"></p>'
                           '<div id="diagnostics-content"></div></section>'
                           '<div class="file-actions" hidden>')
    source = _replace_once(source, '<button id="theme-toggle"',
                           '<button id="ai-provider-toggle" class="mode-toggle" type="button" disabled '
                           'title="IA desactivada" aria-label="IA desactivada">'
                           '<span id="ai-provider-icon"></span><span id="ai-provider-label">IA apagada</span></button>'
                           '<button id="theme-toggle"')
    source = _replace_once(source, '</nav>\n<div id="top-page-scope"',
                           '<button data-view="intelligence" aria-pressed="false">Inteligencia comercial</button>'
                           '</nav>\n<div id="top-page-scope"')
    source = _replace_once(source, "__CHAT__",
                           "\n".join((root / name).read_text(encoding="utf-8")
                                     for name in ("server-chat.html", "server-intelligence.html")))
    source = _replace_once(source, 'Abre el JSON de un rastreo. Puedes añadir después una base SQLite de Search Console.',
                           'Selecciona una web registrada en el servidor.')
    source = _replace_once(source, 'Abre el archivo JSON del rastreo para ver la estructura. Añade el SQLite generado por Marketing Web Analytics si quieres consultar clics, impresiones, consultas y posición.',
                           'Selecciona una web y un intervalo para explorar sus datos.')
    source = _replace_once(source, 'Los archivos permanecen en tu equipo. No se conectará a Internet ni necesitas instalar Python.',
                           'Los datos se consultan mediante la API autenticada. La IA es opcional.')
    for marker in ('<script type="application/octet-stream" id="wasm">__WASM__</script>',
                   '<script type="text/plain" id="license">__LICENSE__</script>',
                   '<script>__ENGINE__</script>'):
        source = _replace_once(source, marker, "")
    # Preserve the original single-script lexical scope and declaration hoisting.
    return _replace_once(source, "<script>__APP__</script>",
                         '<script src="/assets/viewer.js" defer></script>')


def viewer_script(root: Path = WEB_ROOT) -> str:
    parts = ("page-identity.js", "portable.js", "analyst.js", "office.js", "hierarchy.js", "chat.js", "links.js",
             "server-chat.js", "server.js", "server-intelligence.js", "redirect-audit.js", "hierarchical-graph.js")
    return "\n".join((root / part).read_text(encoding="utf-8") for part in parts)


def web_router(authenticate, root: Path = WEB_ROOT) -> APIRouter:
    router = APIRouter(dependencies=[Depends(authenticate)])

    @router.get("/", response_class=HTMLResponse)
    def home() -> HTMLResponse:
        if not (root / "portable.html").is_file():
            raise HTTPException(503, "Web resources missing; reinstall the application package")
        return HTMLResponse(build_page(root), headers={"Content-Security-Policy": CSP})

    @router.get("/assets/{name}")
    def asset(name: str) -> Response:
        media = ASSETS.get(name)
        if media is None:
            raise HTTPException(404)
        if name == "viewer.js":
            return Response(viewer_script(root), media_type=media)
        path = root / name
        if not path.is_file():
            raise HTTPException(404)
        return Response(path.read_bytes(), media_type=media)

    return router
