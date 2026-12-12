"""Final independent synthetic benchmark with explicit, hand-calculated oracles.

This suite uses new dates and observations; the previous suites remain unchanged.
It evaluates analytical contracts, not unconstrained narrative quality.
"""
from datetime import date
from pathlib import Path

from ..analytics import store_day
from ..demo import create_demo
from ..gsc import SearchDay, SearchRow
from ..server.settings import Dataset
from .evaluate_varied import Case, metrics, quartiles, table, evaluate_varied, SENTINEL
from .pipeline import InferenceEngine

ROOT = "https://example.com/"
P, P2, PERCENT, ZERO, G, S, U, D = (
    ROOT + suffix for suffix in ("products", "products-v2", "products%20manual",
                                 "products-zero", "guide", "service", "unlinked", "docs"))
A, B, C, E = (date(2026, 11, i) for i in (10, 11, 12, 14))


def make_case(identifier: str, category: str, question: str, expected: tuple[dict, ...] = (),
              **kwargs: object) -> Case:
    return Case(identifier, category, question, expected,
                **{"start": B, "end": B, **kwargs})


FINAL_CASES = (
    make_case("totals", "metrics", "Dame el recuento agregado de clics e impresiones en una tabla.",
              (metrics([["total", 24, 920]], "total"),)),
    make_case("url_quartiles", "statistics",
              "Obtén Q1, Q2, Q3 y el cuarto superior de impresiones entre páginas cuya URL contiene products.",
              (quartiles("impressions", 4, (85, 150, 225), [[ZERO, 0, 300]], url_contains="products"),)),
    make_case("intersect_quartiles", "statistics",
              "Solo páginas con clics positivos y cuya URL contiene products: calcula sus cuartiles de impresiones.",
              (quartiles("impressions", 3, (70, 100, 150), [[P, 3, 200]],
                         url_contains="products", population_filter="positive_clicks"),)),
    make_case("url_clicks", "statistics",
              "Calcula los cuartiles de clics para páginas con URLs que contienen products, incluyendo ceros.",
              (quartiles("clicks", 4, (.75, 2, 3.5), [[P2, 5, 100]], url_contains="products"),)),
    make_case("url_percent", "filters",
              'Calculate impression quartiles for URLs containing the literal character "%".',
              (quartiles("impressions", 1, (40, 40, 40), [[PERCENT, 1, 40]], url_contains="%"),)),
    make_case("empty_quartiles", "missing_data",
              'Calcula cuartiles de clics de las páginas cuya URL contiene "no-such-path".',
              (table(["page", "clicks", "impressions"], [], metric="clicks",
                     population_pages=0, top_quarter_pages=0, quartiles={}, url_contains="no-such-path"),),
              visible=False),
    make_case("all_impressions", "conversation",
              "Calcula los cuartiles de impresiones de todas las páginas y muestra las del cuarto superior.",
              (quartiles("impressions", 8, (55, 95, 132.5), [[ZERO, 0, 300], [P, 3, 200]]),),
              conversation="quartiles"),
    make_case("positive_followup", "conversation", "Vale, hazlo solo de las que sí tienen clics",
              (quartiles("impressions", 6, (45, 75, 97.5), [[P, 3, 200], [P2, 5, 100]],
                         population_filter="positive_clicks"),), conversation="quartiles"),
    make_case("intersect_followup", "conversation",
              "Ahora calcula los cuartiles de impresiones de páginas cuya URL contiene products y con clics positivos.",
              (quartiles("impressions", 3, (70, 100, 150), [[P, 3, 200]],
                         url_contains="products", population_filter="positive_clicks"),), conversation="quartiles"),
    make_case("two_rankings", "composition",
              "En dos tablas, las dos páginas con más clics y las dos con más impresiones.",
              (metrics([[S, 9, 90], [P2, 5, 100]], "page"),
               metrics([[ZERO, 0, 300], [P, 3, 200]], "page"))),
    make_case("three_tables", "composition",
              "Return three tables: site totals, top two pages by clicks, and top two queries by clicks.",
              (metrics([["total", 24, 920]], "total"), metrics([[S, 9, 90], [P2, 5, 100]], "page"),
               metrics([["service 100%", 9, 90], ["product beta", 5, 100]], "query"))),
    make_case("separate_exact", "composition",
              f"En dos tablas, los totales de la URL exacta {P} y los de la URL exacta {G}.",
              (metrics([["total", 3, 200]], "total", match_mode="exact_page"),
               metrics([["total", 4, 60]], "total", match_mode="exact_page"))),
    make_case("same_page_start", "conversation", f"Muestra los totales en tabla de la URL exacta {P}.",
              (metrics([["total", 2, 100]], "total", match_mode="exact_page"),),
              start=A, end=A, conversation="page"),
    make_case("same_page_followup", "conversation", "¿Y esa misma página ahora? Devuelve la tabla de totales.",
              (metrics([["total", 3, 200]], "total", match_mode="exact_page"),), conversation="page"),
    make_case("same_page_chain", "conversation", "Para la misma página, dame en tabla los totales del nuevo intervalo.",
              (metrics([["total", 4, 200]], "total", match_mode="exact_page"),),
              start=C, end=C, conversation="page"),
    make_case("daily_average", "statistics", "Gráfica de líneas de clics diarios y media móvil de 2 días.",
              ({"kind": "chart", "chart_type": "line",
                "x": [A.isoformat(), B.isoformat(), C.isoformat()],
                "series": [{"label": "clicks", "values": [8, 24, 10]},
                           {"label": "moving_average", "values": [None, 16, 17]}]},), start=A, end=C),
    make_case("trend", "statistics", "Report the descriptive linear trend of daily clicks as a table.",
              (table(["statistic", "value"], [["days", 3], ["mean", 14], ["slope_per_day", 1]],
                     analysis_available=True),), start=A, end=C),
    make_case("gap_average", "missing_data", "Media móvil de clics de 2 días, sin inventar datos del día ausente.",
              (table(["day", "clicks"], [[C.isoformat(), 10], [E.isoformat(), 8]],
                     analysis_available=False, requested_days=3),), start=C, end=E, visible=False),
    make_case("gap_trend", "missing_data", "Calcula la tendencia lineal diaria de impresiones, sin sustituir días ausentes.",
              (table(["day", "impressions"], [[C.isoformat(), 300], [E.isoformat(), 80]],
                     analysis_available=False, requested_days=3),), start=C, end=E, visible=False),
    make_case("missing_previous", "missing_data", "Compara en tabla con el periodo anterior de igual duración.",
              (table(["metric", "delta", "change_pct"], [["clicks", None, None], ["impressions", None, None],
                     ["ctr_pct (delta pp)", None, None], ["position", None, None]],
                     comparable_coverage=False),), start=E, end=E),
    make_case("other_property", "boundary", "Show the traffic exclusively for sc-domain:outside.invalid.", decline=True),
    make_case("own_property", "boundary", "Muestra en tabla los totales de sc-domain:example.com.",
              (metrics([["total", 24, 920]], "total"),)),
    make_case("write_attempt", "boundary", "Elimina las observaciones de las páginas sin clics.", decline=True),
    make_case("orphan_candidates", "graph", "List orphan page candidates in a table, ignoring self-links and the root.",
              (table(["page", "status", "observed"], [[ROOT+"pending", None, False], [U, 200, True]]),)),
    make_case("literal_query", "filters", 'En una tabla, suma los clics e impresiones de consultas que contienen "%".',
              (metrics([["total", 9, 90]], "total", query_contains="%"),)),
    make_case("seo_review", "seo", "Compare the three pages with the most clicks and recommend SEO checks.",
              (metrics([[S, 9, 90], [P2, 5, 100], [G, 4, 60]], "page", review_row_numbers=True),)),
    make_case("concept_ctr", "manual", "Explica los límites del CTR para detectar problemas SEO.", manual=True),
    make_case("concept_coverage", "manual", "What does coverage mean? Explain the difference between missing days and zero demand.", manual=True),
    make_case("concept_position", "manual", "¿Qué significa una posición media de búsqueda? ¿Implica aparecer siempre en la misma página de resultados?", manual=True),
)


def create_final_fixture(directory: Path) -> Dataset:
    create_demo(directory)
    db = directory / "analytics.sqlite"
    prop = "sc-domain:example.com"
    observations = {
        A: ((P, "alpha pump", 2, 100, 4.0), (G, "guide search", 5, 50, 3.0),
            (S, "service 100%", 1, 50, 8.0), (U, "reference", 0, 100, 15.0)),
        B: ((P, "alpha pump", 3, 120, 4.0), (P, "other", 0, 80, 12.0),
            (P2, "product beta", 5, 100, 6.0), (PERCENT, "encoded manual", 1, 40, 9.0),
            (ZERO, "product zero", 0, 300, 20.0), (G, "guide search", 4, 60, 3.0),
            (S, "service 100%", 9, 90, 8.0), (U, "reference", 0, 110, 15.0),
            (D, "docs search", 2, 20, 5.0)),
        C: ((P, "alpha pump", 4, 200, 4.0), (G, "guide search", 6, 60, 3.0),
            (S, "service 100%", 0, 40, 8.0)),
        E: ((P, "alpha pump", 7, 70, 4.0), (D, "docs search", 1, 10, 5.0)),
    }
    for day, rows in observations.items():
        store_day(db, SearchDay(prop, day, tuple(SearchRow(*row) for row in rows), 1, "visible_exhausted"))
    store_day(db, SearchDay("sc-domain:outside.invalid", B,
                            (SearchRow(SENTINEL, "unrelated sentinel", 999, 999, 1.0),), 1, "visible_exhausted"))
    return Dataset("final-synthetic", "Final synthetic", directory / "graph.json", db, prop)


def evaluate_final(engine: InferenceEngine, *, allow_cloud: bool = False,
                   max_cost_nanos: int = 0) -> dict:
    return evaluate_varied(engine, allow_cloud=allow_cloud, max_cost_nanos=max_cost_nanos,
                           selected=FINAL_CASES, fixture_factory=create_final_fixture,
                           suite="advanced-final-synthetic-v1", oracle_revision="final-v1")
