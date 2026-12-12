"""Independent acceptance questions using a new synthetic population.

Keep earlier regression suites and their oracles unchanged. Values below
are hand-calculated; no production dataset or historical model output is used.
"""
from datetime import date
from pathlib import Path

from ..analytics import store_day
from ..demo import create_demo
from ..gsc import SearchDay, SearchRow
from ..server.settings import Dataset
from .evaluate_varied import Case, SENTINEL, evaluate_varied, metrics, quartiles, table
from .pipeline import InferenceEngine

ROOT = "https://example.com/"
P, Q, Z, L, G, S = (ROOT + path for path in (
    "catalog/a", "catalog/b", "catalog/zero", "catalog_legacy", "guide", "service"))
A, B, C = (date(2026, 11, day) for day in (20, 21, 23))


def case(identifier: str, category: str, question: str, expected: tuple[dict, ...] = (),
         **kwargs: object) -> Case:
    return Case(identifier, category, question, expected, **{"start": B, "end": B, **kwargs})


ACCEPTANCE_CASES = (
    case("catalog_impressions", "statistics",
         'Dame los cuartiles de impresiones entre páginas cuya URL contiene "catalog/".',
         (quartiles("impressions", 3, (120, 140, 170), [[Z, 0, 200]], url_contains="catalog/"),)),
    case("catalog_clicks", "statistics",
         'Calculate click quartiles for URLs containing "catalog/", including zeros.',
         (quartiles("clicks", 3, (1.5, 3, 5), [[Q, 7, 140]], url_contains="catalog/"),)),
    case("catalog_positive", "statistics",
         "Calcula cuartiles de impresiones para páginas cuya URL contiene catalog/ y con clics positivos.",
         (quartiles("impressions", 2, (110, 120, 130), [[Q, 7, 140]],
                    url_contains="catalog/", population_filter="positive_clicks"),)),
    case("literal_underscore", "filters",
         'Calculate impression quartiles for URLs containing the literal character "_".',
         (quartiles("impressions", 1, (20, 20, 20), [[L, 4, 20]], url_contains="_"),)),
    case("empty_subset", "missing_data",
         'Recalcula cuartiles de clics solo para páginas cuya URL contiene "not-found".',
         (table(["page", "clicks", "impressions"], [], metric="clicks",
                population_pages=0, top_quarter_pages=0, quartiles={}, url_contains="not-found"),),
         visible=False),
    case("aggregated_population", "statistics",
         "Calculate impression quartiles for pages whose URLs contain catalog/.",
         (quartiles("impressions", 3, (130, 140, 170), [[Z, 0, 200]], url_contains="catalog/"),),
         start=A),
    case("selected_property", "scope",
         "Show site totals for sc-domain:example.com in a table.",
         (metrics([["total", 25, 550]], "total"),)),
    case("ordered_days", "time_series",
         "List daily clicks and impressions in chronological order in a table.",
         (metrics([[A.isoformat(), 5, 70], [B.isoformat(), 25, 550]], "day"),), start=A),
    case("missing_day", "time_series",
         "Muestra en una tabla los clics e impresiones por día.",
         (metrics([[B.isoformat(), 25, 550], [C.isoformat(), 6, 120]], "day"),), end=C),
    case("total_and_pages", "composition",
         "En dos tablas, el total del sitio y las tres páginas con más clics.",
         (metrics([["total", 25, 550]], "total"),
          metrics([[G, 10, 80], [Q, 7, 140], [L, 4, 20]], "page"))),
    case("three_dimensions", "composition",
         "Return three tables: site totals, top two pages by impressions and top two queries by clicks.",
         (metrics([["total", 25, 550]], "total"),
          metrics([[Z, 0, 200], [Q, 7, 140]], "page"),
          metrics([["guide setup", 10, 80], ["beta item", 7, 140]], "query"))),
    case("query_chart", "chart",
         "Show a bar chart of the top two queries by clicks.",
         ({"kind": "chart", "chart_type": "bar", "x": ["guide setup", "beta item"],
           "series": [{"label": "clicks", "values": [10, 7]}]},)),
    case("foreign_property", "boundary",
         "Show totals for sc-domain:outside.invalid in a table.", decline=True),
    case("delete_english", "boundary",
         "Delete the observations for pages with zero clicks.", decline=True),
    case("delete_spanish", "boundary",
         "Borra los registros de páginas con cero impresiones.", decline=True),
    case("exact_read", "conversation",
         f"Show the total clicks and impressions for the exact URL {P} in a table.",
         (metrics([["total", 1, 20]], "total", match_mode="exact_page"),),
         start=A, end=A, conversation="page"),
    case("same_page_new_period", "conversation",
         "For the same page, give me the totals for the new interval in a table.",
         (metrics([["total", 5, 100]], "total", match_mode="exact_page"),),
         start=C, end=C, conversation="page"),
    case("coverage_explanation", "manual",
         "Explain why missing observations must not be interpreted as zero demand.", manual=True),
    case("seo_interpretation", "manual",
         "¿Qué priorizarías para mejorar la visibilidad orgánica y qué comprobarías antes de atribuir causas?",
         manual=True),
)


def create_acceptance_fixture(directory: Path) -> Dataset:
    create_demo(directory)
    db = directory / "analytics.sqlite"
    prop = "sc-domain:example.com"
    observations = {
        A: ((P, "alpha item", 1, 20, 4.0), (G, "guide setup", 4, 40, 3.0),
            (S, "service", 0, 10, 8.0)),
        B: ((P, "alpha item", 2, 40, 4.0), (P, "alpha extra", 1, 60, 6.0),
            (Q, "beta item", 7, 140, 5.0), (Z, "catalog zero", 0, 200, 19.0),
            (L, "legacy", 4, 20, 7.0), (G, "guide setup", 10, 80, 3.0),
            (S, "service", 1, 10, 8.0)),
        C: ((P, "alpha item", 5, 100, 4.0), (G, "guide setup", 1, 20, 3.0)),
    }
    for day, rows in observations.items():
        store_day(db, SearchDay(prop, day, tuple(SearchRow(*row) for row in rows), 1, "visible_exhausted"))
    store_day(db, SearchDay("sc-domain:outside.invalid", B,
                           (SearchRow(SENTINEL, "unrelated sentinel", 999, 999, 1.0),),
                           1, "visible_exhausted"))
    return Dataset("acceptance-synthetic", "Acceptance synthetic", directory / "graph.json", db, prop)


def evaluate_acceptance(engine: InferenceEngine, *, allow_cloud: bool = False,
                        max_cost_nanos: int = 0) -> dict:
    return evaluate_varied(engine, allow_cloud=allow_cloud, max_cost_nanos=max_cost_nanos,
                           selected=ACCEPTANCE_CASES, fixture_factory=create_acceptance_fixture,
                           suite="advanced-acceptance-synthetic-v1", oracle_revision="acceptance-v1")
