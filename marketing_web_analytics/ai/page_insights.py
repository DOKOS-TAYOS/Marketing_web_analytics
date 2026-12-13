"""Deterministic, scoped topic discovery and full-population page statistics."""

from collections import deque
from datetime import date
from functools import lru_cache
import sqlite3
from urllib.parse import unquote

from ..intelligence.documents import DocumentStore
from ..page_identity import build_page_identity
from ..server.data import (
    _analytics_source, _checked_coverage, _fold_page_text, _metric,
    _range, _read_connection, _register_page_identity, _SORT, dataset_page_identity, graph_data,
)
from ..server.settings import Dataset


def _coverage(rows: list[tuple]) -> list[dict]:
    return [{"day": d, "status": status, "row_count": count}
            for d, status, count in rows]


def topic_pages(dataset: Dataset, start: date, end: date, term: str, sort: str,
                limit: int, documents: DocumentStore | None = None) -> dict:
    """Union literal URL, title, stored-text and observed-query evidence.

    Rank by all visible query rows of each matching page. Structural matches
    without observations remain unknown, rather than receiving invented zeros.
    """
    days = _range(start, end)
    if (sort not in _SORT or not 1 <= limit <= 50
            or not 1 <= len(term.strip()) <= 200 or len(term) > 200
            or any(ord(char) < 32 for char in term)):
        raise ValueError("Invalid topic search")
    term = term.strip()
    folded = _fold_page_text(term)
    if not folded:
        raise ValueError("Invalid topic search")
    graph = graph_data(dataset)
    identity = build_page_identity(graph)
    evidence: dict[str, set[str]] = {}
    urls = {node["url"] for node in graph["nodes"]}
    for node in graph["nodes"]:
        url = node["url"]
        if folded in _fold_page_text(unquote(url)):
            evidence.setdefault(identity.resolve(url), set()).add("url")
        if folded in _fold_page_text(node.get("title") or ""):
            evidence.setdefault(identity.resolve(url), set()).add("title")
    content_status = "not_configured"
    if documents is not None:
        try:
            matches = documents.matching_urls(dataset.id, graph["crawl_id"], term)
            for url in matches & urls:
                evidence.setdefault(identity.resolve(url), set()).add("content")
            content_status = "searched_stored_documents"
        except (sqlite3.Error, OSError, ValueError):
            content_status = "unavailable"

    @lru_cache(maxsize=16384)
    def matches_url(url: str) -> int:
        return int(folded in _fold_page_text(unquote(url)))

    @lru_cache(maxsize=16384)
    def matches_page(url: str) -> int:
        return int(identity.resolve(url) in evidence or matches_url(url))

    rows: list[list] = []
    coverage: list[tuple] = []
    if dataset.database is not None and dataset.property is not None:
        uri, prop = _analytics_source(dataset)
        args = [prop, start.isoformat(), end.isoformat()]
        with _read_connection(uri, deadline_seconds=60) as connection:
            _register_page_identity(connection, identity)
            connection.create_function("matches_page", 1, matches_page, deterministic=True)
            connection.create_function("matches_url", 1, matches_url, deterministic=True)
            connection.execute("BEGIN")
            coverage = _checked_coverage(connection, args)
            found = connection.execute(
                "SELECT logical_page(page) AS logical,SUM(clicks),SUM(impressions),SUM(position*impressions),"
                "MAX(instr(lower(query),lower(?))>0) AS query_match,MAX(matches_url(page)) AS url_match "
                "FROM observation WHERE property=? AND day BETWEEN ? AND ? "
                "GROUP BY logical_page(page) HAVING MAX(matches_page(page))=1 OR query_match=1 "
                f"ORDER BY {_SORT[sort]},logical LIMIT ?",
                (term, *args, limit + 1),
            ).fetchall()
        for url, clicks, impressions, weighted, query_match, url_match in found:
            value = _metric(url, clicks, impressions, weighted)
            sources = set(evidence.get(url, ()))
            if url_match:
                sources.add("url")
            if query_match:
                sources.add("query")
            rows.append([url, clicks, impressions, value["ctr"], value["position"],
                         ", ".join(sorted(sources))])
    if len(rows) <= limit:
        observed = {row[0] for row in rows}
        for url in sorted(evidence.keys() - observed):
            rows.append([url, None, None, None, None, ", ".join(sorted(evidence[url]))])
            if len(rows) > limit:
                break
    more = len(rows) > limit
    content_es = {"not_configured": "Sin almacén de contenido configurado.",
                  "searched_stored_documents": "Se consultó el contenido previamente almacenado.",
                  "unavailable": "No se pudo consultar el contenido almacenado."}[content_status]
    content_en = {"not_configured": "No configured content store.",
                  "searched_stored_documents": "Previously stored content was searched.",
                  "unavailable": "Stored content could not be searched."}[content_status]
    summary_es = (
        "Coincidencias literales en URL, título, contenido almacenado o consultas observadas; "
        "no es una búsqueda semántica exhaustiva. " + content_es +
        " Los clics corresponden a todas las filas visibles de cada página, no solo al término. "
        "Sin observaciones, las métricas son desconocidas. No son visitas web totales."
    )
    summary_en = (
        "Literal matches in URL, title, stored content or observed queries; "
        "not exhaustive semantic search. " + content_en +
        " Clicks include all visible rows for each page, not just the term. "
        "Metrics are unknown without observations. These are not total website visits."
    )
    if rows and sort in {"clicks", "impressions"} and rows[0][1 if sort == "clicks" else 2] is not None:
        metric_es = "clics de búsqueda" if sort == "clicks" else "impresiones"
        metric_en = "search clicks" if sort == "clicks" else "impressions"
        summary_es += (f" Orden descendente por {metric_es} sobre todas las coincidencias observadas: "
                       "la primera fila tiene el mayor valor observado, aunque el listado esté limitado "
                       "(puede haber empates).")
        summary_en += (f" Ranked by {metric_en} descending across all observed matches: "
                       "the first row has the highest observed value even when the displayed list "
                       "is limited (ties are possible).")
    return {"kind": "table", "columns": ["page", "clicks", "impressions", "ctr",
                                         "position", "matched_in"],
            "rows": rows[:limit], "topic_pages": term, "content_status": content_status,
            "ranked_by": sort,
            "coverage": _coverage(coverage), "requested_days": days, "has_next": more,
            "summary_es": summary_es, "summary_en": summary_en}


def traffic_quartiles(dataset: Dataset, start: date, end: date, metric: str,
                      limit: int, *, positive_clicks: bool = False,
                      url_contains: str | None = None) -> dict:
    """Inclusive linear quartiles over the full eligible population.

    Equal scores are ordered by URL for a deterministic top ceil(n/4) cohort.
    The display limit never changes the population or percentile calculation.
    A positive-click cohort is filtered AFTER aggregating all page rows.
    """
    days = _range(start, end)
    if metric not in {"clicks", "impressions"} or not 1 <= limit <= 50:
        raise ValueError("Invalid quartile request")
    if url_contains is not None and (not 1 <= len(url_contains.strip()) <= 200
                                     or len(url_contains) > 200
                                     or any(ord(char) < 32 for char in url_contains)):
        raise ValueError("Invalid literal URL filter")
    uri, prop = _analytics_source(dataset)
    args = [prop, start.isoformat(), end.isoformat()]
    filters = []
    if positive_clicks:
        filters.append("clicks > 0")
    if url_contains is not None:
        filters.append("url_match=1")
    identity = dataset_page_identity(dataset)

    @lru_cache(maxsize=16_384)
    def matches_literal(url: str) -> int:
        if url_contains is None:
            return 1
        needle = url_contains.lower()
        return int(needle in url.lower() or any(
            needle in member.lower() for member in identity.members(url)))
    where = "WHERE " + " AND ".join(filters) + " " if filters else ""
    top: deque[list] = deque(maxlen=limit)
    n = 0
    positions: list[tuple[int, int]] = []
    needed: set[int] = set()
    values: dict[int, int] = {}
    ties_split = False
    cutoff_previous: int | None = None
    with _read_connection(uri, deadline_seconds=60) as connection:
        _register_page_identity(connection, identity)
        connection.create_function("matches_literal", 1, matches_literal, deterministic=True)
        connection.execute("BEGIN")
        coverage = _checked_coverage(connection, args)
        cursor = connection.execute(
            "WITH totals AS (SELECT logical_page(page) AS page,SUM(clicks) AS clicks,"
            "SUM(impressions) AS impressions,MAX(matches_literal(page)) AS url_match "
            "FROM observation WHERE property=? AND day BETWEEN ? AND ? GROUP BY logical_page(page)) "
            "SELECT page,clicks,impressions,COUNT(*) OVER () FROM totals "
            + where + f"ORDER BY {metric},page DESC",
            args,
        )
        for index, (url, clicks, impressions, count) in enumerate(cursor):
            if (type(clicks) is not int or type(impressions) is not int
                    or not 0 <= clicks <= impressions <= 2**53 - 1):
                raise ValueError("Invalid stored metric")
            value = clicks if metric == "clicks" else impressions
            if index == 0:
                n = count
                positions = [divmod((n - 1) * k, 4) for k in (1, 2, 3)]
                needed = {i + delta for i, rem in positions for delta in range(1 + bool(rem))}
            if index in needed:
                values[index] = value
            boundary = n - (n + 3) // 4
            if index == boundary - 1:
                cutoff_previous = value
            if index == boundary and cutoff_previous is not None:
                ties_split = value == cutoff_previous
            if index >= boundary:
                top.append([url, clicks, impressions])
    quartiles = [
        values[i] if rem == 0 else (values[i] * (4 - rem) + values[i + 1] * rem) / 4
        for i, rem in positions
    ]
    top_count = (n + 3) // 4
    rows = list(reversed(top))
    label_es = "clics de búsqueda" if metric == "clicks" else "impresiones"
    label_en = "search clicks" if metric == "clicks" else "impressions"
    population_es = "páginas con clics de búsqueda positivos" if positive_clicks else "páginas con filas visibles"
    population_en = "pages with positive search clicks" if positive_clicks else "pages with visible rows"
    if url_contains is not None:
        population_es += f" cuya URL contiene literalmente {url_contains!r}"
        population_en += f" whose URL literally contains {url_contains!r}"
    if n:
        q = ", ".join(f"Q{k}={v}" for k, v in enumerate(quartiles, 1))
        summary_es = (f"Cuartiles de {label_es} sobre las {n} {population_es}: {q}. "
                      f"Cuarto superior: {top_count} páginas; se muestran {len(rows)}.")
        summary_en = (f"Quartiles of {label_en} across all {n} {population_en}: {q}. "
                      f"Top quarter: {top_count} pages; {len(rows)} shown.")
        if ties_split:
            summary_es += " Hay empates en el corte, resueltos por URL para formar el grupo."
            summary_en += " Ties at the cutoff are resolved by URL to form the cohort."
    else:
        summary_es = "No hay páginas con observaciones visibles; los cuartiles no están definidos."
        summary_en = "No pages have visible observations; quartiles are undefined."
        if positive_clicks:
            summary_es = "No hay páginas con clics de búsqueda positivos observados; los cuartiles no están definidos."
            summary_en = "No pages have observed positive search clicks; quartiles are undefined."
    if not n and url_contains is not None:
        summary_es += f" Filtro literal de URL: {url_contains!r}."
        summary_en += f" Literal URL filter: {url_contains!r}."
    summary_es += " Cuantiles inclusivos con interpolación lineal. Clics no equivalen a visitas totales."
    summary_en += " Inclusive quantiles with linear interpolation. Clicks are not total visits."
    return {"kind": "table", "columns": ["page", "clicks", "impressions"], "rows": rows,
            "quartiles": dict(zip(("q1", "q2", "q3"), quartiles)), "population_pages": n,
            "top_quarter_pages": top_count, "metric": metric, "ties_split": ties_split,
            **({"population_filter": "positive_clicks"} if positive_clicks else {}),
            **({"url_contains": url_contains} if url_contains is not None else {}),
            "has_next": top_count > limit, "coverage": _coverage(coverage),
            "requested_days": days, "summary_es": summary_es, "summary_en": summary_en}
