"""Read-only, deterministic specialist operations for local chat.

No inference, new data acquisition, or arbitrary SQL. Scope is supplied by
the authenticated request. Empty/partial coverage is not treated as zero.
"""

import statistics
from typing import Literal

from ..server.data import aggregate, logical_graph_data, seo_opportunities, traffic_changes
from ..server.settings import Dataset
from .chat import ChatPlan, ChatRequest, _compare


def _result(columns: list[str], rows: list, es: str, en: str, **meta: object) -> dict:
    return {"kind": "table", "columns": columns, "rows": rows,
            "summary_es": es, "summary_en": en, **meta}


def _comparison_available(request: ChatRequest) -> bool:
    days = (request.end - request.start).days + 1
    return days >= 1 and request.start.toordinal() > days


def _comparison_unavailable(columns: list[str]) -> dict:
    return _result(columns, [],
                   "La comparación requiere un intervalo anterior válido en el calendario.",
                   "Comparison requires a valid preceding calendar interval.",
                   comparable_coverage=False)


def compare_previous(dataset: Dataset, request: ChatRequest) -> dict:
    columns = ["metric", "previous", "current", "delta", "change_pct"]
    if not _comparison_available(request):
        return _comparison_unavailable(columns)
    comparison = _compare(dataset, request, ChatPlan(
        operation="compare_previous", group="total", sort="clicks",
        page=None, query=None, limit=1))
    p, c = comparison["previous"], comparison["current"]
    periods = f"{p['start']} / {p['end']} → {c['start']} / {c['end']}"
    complete = comparison["comparable_coverage"]
    rows = []
    for key in ("clicks", "impressions", "ctr", "position"):
        a, b = p[key], c[key]
        delta = comparison["delta"].get(key)
        relative = 100.0 * delta / a if key in {"clicks", "impressions"} and delta is not None and a else None
        if key == "ctr":
            key = "ctr_pct (delta pp)"
            a, b, delta = [100 * value if value is not None else None for value in (a, b, delta)]
        rows.append([key, a, b, delta, relative])
    es = f"Comparación de filas visibles: {periods}. CTR en porcentaje; su diferencia en puntos porcentuales."
    en = f"Visible-row comparison: {periods}. CTR in percent; its difference is in percentage points."
    if not complete:
        es += " Cobertura incompleta o limitada; no se calculan diferencias."
        en += " Incomplete or capped coverage; no differences are computed."
    es += " Un denominador cero o ausente no produce una variación porcentual."
    en += " A zero or missing baseline has no percentage change."
    return _result(columns, rows, es, en,
                   previous=p, current=c, comparable_coverage=complete)


def rank_changes(dataset: Dataset, request: ChatRequest, direction: Literal["gains", "losses"],
                 limit: int) -> dict:
    columns = ["page", "previous_clicks", "current_clicks", "delta_clicks", "change_pct"]
    if not _comparison_available(request):
        return _comparison_unavailable(columns)
    raw = traffic_changes(dataset, request.start, request.end, direction=direction, limit=limit)
    periods = f"{raw['previous_start']} / {raw['previous_end']} → {request.start} / {request.end}"
    es = f"Cambios de clics de búsqueda ({periods}), solo páginas con filas visibles en ambos periodos."
    en = f"Search-click changes ({periods}), only pages with visible rows in both periods."
    if not raw["comparable"]:
        es += " Cobertura incompleta o limitada; no se calculan cambios."
        en += " Incomplete or capped coverage; changes are not computed."
    elif not raw["rows"]:
        es += " Ninguna página observada en ambos periodos cumple el criterio."
        en += " No page observed in both periods matches the criterion."
    es += " Variación relativa indefinida si el valor anterior es cero."
    en += " Relative change is undefined when the previous value is zero."
    return _result(columns, raw["rows"], es, en, coverage=raw["coverage"],
                   requested_days=raw["requested_days"], has_next=raw["has_next"],
                   comparable_coverage=raw["comparable"])


def opportunities(dataset: Dataset, request: ChatRequest, group: Literal["page", "query"],
                  limit: int) -> dict:
    raw = seo_opportunities(dataset, request.start, request.end, group=group, limit=limit)
    rows = [[r["key"], r["clicks"], r["impressions"], 100*r["ctr"], r["position"]]
            for r in raw["items"]]
    return _result([group, "clicks", "impressions", "ctr_pct", "position"], rows,
                   "Candidatos SEO: al menos 100 impresiones y CTR de hasta el 2 %, "
                   "ordenados por impresiones visibles. Es un criterio heurístico, no una predicción de tráfico.",
                   "SEO candidates: at least 100 impressions and CTR at most 2%, "
                   "ranked by visible impressions. A heuristic, not a traffic prediction.",
                   coverage=raw["coverage"], requested_days=raw["requested_days"],
                   has_next=raw["has_next"])


def structure_issues(dataset: Dataset, operation: Literal["errors", "broken_links", "orphan_candidates"],
                     limit: int) -> dict:
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("Invalid structural issue limit")
    graph, _ = logical_graph_data(dataset)
    nodes = {n["id"]: n for n in graph["nodes"]}
    if operation == "errors":
        rows = [[n["url"], n["status"], n["error"]] for n in nodes.values()
                if n["observed"] and (n["error"] or (n["status"] or 0) >= 400)]
        columns = ["page", "status", "error"]
        es, en = "Errores observados durante el último rastreo.", "Errors observed in the latest crawl."
    elif operation == "broken_links":
        rows = [[nodes[e["source"]]["url"], nodes[e["target"]]["url"], nodes[e["target"]]["status"]]
                for e in graph["edges"] if (nodes[e["target"]]["status"] or 0) >= 400]
        columns = ["source", "target", "status"]
        es = "Enlaces internos hacia destinos con HTTP 4xx/5xx en el último rastreo."
        en = "Internal links to destinations with HTTP 4xx/5xx in the latest crawl."
    elif operation == "orphan_candidates":
        incoming = {e["target"] for e in graph["edges"] if e["source"] != e["target"]}
        rows = [[n["url"], n["status"], n["observed"]] for n in nodes.values()
                if n["url"] != graph["site"] and n["id"] not in incoming]
        columns = ["page", "status", "observed"]
        es = "Candidatas a páginas huérfanas: sin enlaces entrantes de otras páginas en el grafo; excluye la raíz."
        en = "Orphan candidates: no incoming links from other pages in the graph; excludes the root."
    else:
        raise ValueError("Unknown structural operation")
    es += " El grafo puede ser incompleto; no se verifica la web en directo."
    en += " The graph may be incomplete; no live website verification."
    rows.sort(key=lambda row: tuple(str(v) for v in row))
    return _result(columns, rows[:limit], es, en, has_next=len(rows) > limit,
                   graph_coverage=graph["coverage"])


def daily_analysis(dataset: Dataset, request: ChatRequest,
                   operation: Literal["trend", "moving_average", "anomalies"],
                   metric: Literal["clicks", "impressions"], window: int) -> dict:
    if (metric not in {"clicks", "impressions"} or type(window) is not int
            or not 2 <= window <= 100):
        raise ValueError("Invalid daily analysis")
    raw = aggregate(dataset, request.start, request.end, "day", limit=None)
    items = raw["items"]
    days = raw["requested_days"]
    coverage = raw["coverage"]
    meta = {"coverage": coverage, "requested_days": days, "has_next": False, "daily": True}

    def sampled(rows: list) -> list:
        # Statistics always use the complete series; only presentation is
        # reduced, with both ends retained. Never silently keep the first year.
        if len(rows) <= 500:
            return rows
        meta["has_next"] = True
        meta["daily"] = False
        meta["display_sampled"] = True
        return [rows[i * (len(rows)-1) // 499] for i in range(500)]
    complete = len(items) == len(coverage) == days and all(
        d["status"] == "visible_exhausted" for d in coverage)
    values = [r[metric] for r in items]
    needed = 14 if operation == "anomalies" else window if operation == "moving_average" else 2
    if not complete or len(values) < needed:
        rows = sampled([[r["key"], r[metric]] for r in items])
        return _result(["day", metric], rows,
                       f"Análisis no calculado: se requieren al menos {needed} días consecutivos "
                       "con filas visibles y cobertura sin límites.",
                       f"Analysis not computed: at least {needed} consecutive days "
                       "with visible rows and uncapped coverage are required.", analysis_available=False, **meta)
    if operation == "trend":
        slope, _ = statistics.linear_regression(range(days), values)
        return _result(["statistic", "value"], [["days", days], ["mean", statistics.fmean(values)],
                       ["slope_per_day", slope]], f"Tendencia lineal descriptiva de {metric}; pendiente por día, no predicción.",
                       f"Descriptive linear trend of {metric}; slope per day, not a forecast.",
                       analysis_available=True, **meta)
    if operation == "moving_average":
        rows = [[r["key"], r[metric], statistics.fmean(values[i+1-window:i+1]) if i+1>=window else None]
                for i,r in enumerate(items)]
        rows = sampled(rows)
        es = f"Media móvil retrospectiva de {window} días; sin valores antes de completar la ventana."
        en = f"Trailing {window}-day moving average; no values before a full window."
        if meta.get("display_sampled"):
            es += " Cálculo diario completo; presentación muestreada a 500 puntos."
            en += " Full daily calculation; presentation sampled to 500 points."
        return _result(["day", metric, "moving_average"], rows, es, en,
                       analysis_available=True, **meta)
    if operation != "anomalies":
        raise ValueError("Unknown daily analysis")
    mean, sd = statistics.fmean(values), statistics.stdev(values)
    rows = [[r["key"], r[metric], (r[metric]-mean)/sd] for r in items
            if sd and abs((r[metric]-mean)/sd) >= 3]
    rows = sampled(rows)
    return _result(["day", metric, "z_score"], rows,
                   "Candidatos a anomalías: |z| ≥ 3 con media y desviación muestral del intervalo; "
                   "no corrige estacionalidad ni prueba significación. Si no hay filas, no hay candidatos según este criterio.",
                   "Anomaly candidates: |z| ≥ 3 using interval mean and sample deviation; "
                   "no seasonality correction or significance test. No rows means no candidates under this rule.",
                   analysis_available=True, **meta)
