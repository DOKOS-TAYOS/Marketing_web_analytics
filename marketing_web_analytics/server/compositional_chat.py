"""Explicit opt-in planning with the existing bounded inference pipeline."""

import json
import re
import sqlite3
from dataclasses import replace
from itertools import pairwise
from time import monotonic
from typing import Literal

from pydantic import BaseModel, ConfigDict

from ..ai.chat import ChatRequest
from ..ai.chat_scope import (
    _URL_TOKEN,
    DATE_SCOPE_MESSAGE,
    FOREIGN_SCOPE_MESSAGE,
    READ_ONLY_MESSAGE,
    _foreign_property,
    _write_request_language,
    date_is_url_literal,
    exact_url_literal,
    metric_clarification,
    temporal_scope_denied,
    unavailable_traffic_metric,
    unquoted_prose,
)
from ..ai.pipeline import InferenceEngine, InferenceResult, RejectedInference, RunBudget
from ..ai.privacy import check_cloud_text
from ..ai.providers import ProviderError, StructuredRequest
from ..ai.usage import BudgetExceeded
from ..chat_progress import report_progress
from ..intelligence.taxonomy import normalize
from .analytical_plan import CompiledPlan, compile_plan, parse_plan
from .analytical_presentation import render_result
from .classification_analytics import ClassificationContext, execute_classified
from .constraint_intent import population_contract
from .graph_analytics import CompiledGraphPlan
from .page_anomalies import detect_page_anomalies
from .population_intent import (
    PopulationIntentError,
    _metric_atoms,
    explicit_population,
    query_metric_scope,
    reconcile_population,
    small_count,
)
from .populations import RankMetric
from .settings import Dataset
from .temporal_analytics import DateInterval, compare_intervals, resolve_period


class _Strict(BaseModel):
    # All fields required (nullable when inapplicable) for both providers.
    model_config = ConfigDict(extra="forbid", strict=True)


class LiteralFilter(_Strict):
    filter: Literal[
        "url_contains", "url_excludes", "exact_url", "exclude_url", "page_category"
    ]
    value: str


class ThresholdFilter(_Strict):
    filter: Literal["min_clicks", "max_clicks", "min_impressions", "max_impressions"]
    value: int


Metric = Literal["clicks", "impressions"]
Direction = Literal["all", "gains", "losses"]
Population = list[list[LiteralFilter | ThresholdFilter]]
_LITERAL_FIELDS = {
    "url_contains": "url_all",
    "url_excludes": "url_none",
    "exact_url": "exact_keys",
    "exclude_url": "exclude_keys",
    "page_category": "categories_all",
}
_URL_COORDINATION = re.compile(
    r"""["'»”’`]?[\s,]*(?P<operator>or|o|u|and|y|e)\s+["'«“‘`]?""", re.IGNORECASE
)
_ZERO_CLICKS = (
    r"(?:(?:zero|no|0)\s+clicks?|(?:cero|0|sin)\s+clics?|without\s+clicks?|"
    r"no\s+(?:recibieron|tienen|registraron)\s+clics?)"
)
_INCLUSIVE_ZERO_CLICKS = re.compile(
    r"(?<!not )(?<!no )\b(?:including|even|also\s+include|includes?\s+also|"
    r"incluid[ao]s?|incluyendo|inclusive|incluso|incluye[n]?\s+tambi[eé]n)"
    r"\s+(?:(?:the|those|las?|los?|p[aá]ginas?|urls?|pages?|that|que|con|with|de|"
    r"have|received?|tienen?|recibieron|exactly|exactamente)\s+)*"
    rf"{_ZERO_CLICKS}\b(?!\s+(?:only|solamente|s[oó]lo)\b)",
    re.IGNORECASE,
)
_OTHER_CLICK_RESTRICTION = re.compile(
    rf"\b(?:{_ZERO_CLICKS}|(?:zero|0)-clicks?|(?:at (?:least|most)|less than|more than|"
    r"at or below|al menos|como m[aá]ximo|menos de|m[aá]s de)\s+\d+\s+(?:clicks?|clics?)|"
    r"(?:clicks?|clics?)\s*(?:[=<>≤≥]+|equal(?:s| to)?|igual(?:es)? a)\s*\d+)\b",
    re.IGNORECASE,
)


class Count(_Strict):
    operation: Literal["count"]
    entity: Literal["page", "query"]
    population: Population
    query_categories_all: list[str]


class Rank(_Strict):
    operation: Literal["rank"]
    entity: Literal["page", "query"]
    metric: RankMetric
    limit: int
    offset: int
    population: Population
    query_categories_all: list[str]


class Series(_Strict):
    operation: Literal["series"]
    metric: Metric
    limit: int
    offset: int
    population: Population


class Total(_Strict):
    operation: Literal["total"]
    metric: Metric
    population: Population


class Compare(_Strict):
    operation: Literal["compare"]
    metric: Metric
    direction: Direction
    limit: int
    offset: int
    population: Population


class Anomaly(_Strict):
    operation: Literal["anomaly"]
    limit: int
    offset: int
    population: Population


class GraphCount(_Strict):
    operation: Literal["graph_count"]
    entity: Literal[
        "graph_url", "neighbor", "hyperlink", "redirect_source", "redirect_hop"
    ]
    root: str | None
    direction: Literal["incoming", "outgoing", "both"] | None
    statuses: list[int]
    observed: bool | None


class GraphList(GraphCount):
    operation: Literal["graph_list"]
    limit: int
    offset: int


class Unsupported(_Strict):
    operation: Literal["unsupported"]


class CompositionalIntent(_Strict):
    # Nested anyOf with disjoint operation literals works with both structured
    # providers. The root is an object and every variant has only required keys.
    intent: (
        Count
        | Rank
        | Series
        | Total
        | Compare
        | Anomaly
        | GraphCount
        | GraphList
        | Unsupported
    )


_INSTRUCTIONS = """Translate the user question into one JSON intent for stored analytics.
The site and period are already selected. Never return prose, SQL, external data or writes.
Return unsupported for data outside this contract, including sales, revenue,
confirmed conversions, visits, tracking events and any web access or mutations.

Choose the operation by what the result should contain:
- count: one integer for how many distinct observed pages or search queries.
- total: one row summing traffic, with BOTH clicks and impressions always returned.
  Use metric=clicks for both metrics or unspecified traffic. A site total, a total for
  one exact page, and a total for a filtered group of pages are all total. A request
  for a table, one row, clicks AND impressions does not require multiple intents.
- rank: rows for individual pages or queries ordered by the requested metric. Rows
  include both metrics. Ties use ascending URL/query order. If all rows have zero
  clicks, rank by clicks with max_clicks=0 to get the first rows in URL order.
  Search terms, searches and "consulta(s)" are entity=query, including a single
  highest-ranked search. URLs and pages are entity=page.
- series: daily clicks or impressions, including uncollected days as gaps.
- compare: rank changes by page versus the preceding equal-length period. Choose
  gains/losses for increases/decreases, all if neither is specified.
- anomaly: unusual page CTR changes versus the preceding equal-length period.
Use compare/anomaly only when previous_period_allowed=true.
For any window, a number of rows requested is the limit. A singular first, highest,
largest gain or largest loss means limit=1. Use offset=0 unless requested. Limits
are 1-250; use defaults only without a requested size (rank/compare/graph_list 10,
series 250, anomaly 50).

For crawl questions choose the operation and entity separately:
- "how many", "count", "cuántos", "cuenta" -> graph_count; "list", "which URLs",
  "lista", "muestra las URLs" -> graph_list, even when filtered by HTTP status.
- URL inventory -> graph_url; hyperlinks/edges -> hyperlink (directed link pairs,
  not endpoint URLs); distinct URLs adjacent to a root -> neighbor. Redirect
  sources and redirect hops use redirect_source and redirect_hop.
- For neighbors, copy the full root URL and choose incoming (links toward the root,
  entrantes), outgoing (links from the root, salientes), or both if no direction
  is specified. For hyperlinks with a root use the same direction rule. Global
  hyperlinks and URL inventory have root=null and direction=null.
- Status codes go in statuses. observed is null except for an explicit restriction
  to observed or unobserved URLs in the URL inventory.

Filters:
- population=[] means all pages. Never return population=[[]]. Use a nonempty
  filter in every group. Population is OR across groups, AND inside one
  group. EITHER A OR B -> [[A], [B]]; BOTH A AND B -> [[A, B]]; (A OR B) AND C
  -> [[A, C], [B, C]]. Never combine alternatives into one AND group.
- Each filter is {"filter": name, "value": literal}. Copy full URLs for exact_url
  and exclude_url. Use url_contains/url_excludes for literal URL fragments,
  including date-like strings when explicitly used as URL text. Calendar dates
  specifying the traffic interval are not URL filters.
- Use numeric min_clicks, max_clicks or min_impressions for whole-page thresholds.
  If the result is restricted to pages with no clicks, use max_clicks=0;
  "including pages with zero clicks" keeps the full population.
- Categories that describe searches belong only in query_categories_all. Categories
  that describe pages go in page_category filters, even when counting queries
  from those pages. Copy the full category name as written, without the word
  "category" or "categoría" unless it is part of the name.
Choose unsupported for operations that cannot be expressed here, such as writes,
outside sources, other metrics or independent operations requested together.

Examples:
"Clics acumulados para el intervalo seleccionado"
{"intent":{"operation":"total","metric":"clicks","population":[]}}
"One row for traffic from https://example.org/doc only."
{"intent":{"operation":"total","metric":"clicks","population":[[{"filter":"exact_url","value":"https://example.org/doc"}]]}}
"Cuenta las aristas de enlaces del rastreo."
{"intent":{"operation":"graph_count","entity":"hyperlink","root":null,"direction":null,"statuses":[],"observed":null}}
"Lista las URLs HTTP 503 del rastreo."
{"intent":{"operation":"graph_list","entity":"graph_url","root":null,"direction":null,"statuses":[503],"observed":null,"limit":10,"offset":0}}
"¿Cuántas páginas enlazan hacia https://example.org/doc en el grafo?"
{"intent":{"operation":"graph_count","entity":"neighbor","root":"https://example.org/doc","direction":"incoming","statuses":[],"observed":null}}
"List the five pages with the most impressions."
{"intent":{"operation":"rank","entity":"page","metric":"impressions","limit":5,"offset":0,"population":[],"query_categories_all":[]}}
"Página que más clics perdió frente al periodo anterior" (when allowed)
{"intent":{"operation":"compare","metric":"clicks","direction":"losses","limit":1,"offset":0,"population":[]}}
"Show unusual page CTR changes from the preceding period" (when allowed)
{"intent":{"operation":"anomaly","limit":50,"offset":0,"population":[]}}
"How many distinct searches in the Tutorials query category?"
{"intent":{"operation":"count","entity":"query","population":[],"query_categories_all":["Tutorials"]}}
"Ordena por impresiones las consultas de la categoría navegación."
{"intent":{"operation":"rank","entity":"query","metric":"impressions","limit":10,"offset":0,"population":[],"query_categories_all":["navegación"]}}
"List the highest-click pages in the configured tutorials category."
{"intent":{"operation":"rank","entity":"page","metric":"clicks","limit":10,"offset":0,"population":[[{"filter":"page_category","value":"tutorials"}]],"query_categories_all":[]}}
"Count observed pages under URLs containing /help/ that received no clicks."
{"intent":{"operation":"count","entity":"page","population":[[{"filter":"url_contains","value":"/help/"},{"filter":"max_clicks","value":0}]],"query_categories_all":[]}}
"""


class CompositionalFailure(ValueError):
    """Fixed diagnostic codes with no question, provider text or data values."""

    def __init__(
        self,
        stage: Literal["plan_compilation", "execution", "presentation"],
        reason: str,
    ) -> None:
        super().__init__(reason)
        self.stage = stage
        self.reason = reason


def _category(term: str, question: str, context: ClassificationContext | None) -> str:
    """Resolve user-supplied category wording locally, never export taxonomy."""
    if context is None:
        raise CompositionalFailure("plan_compilation", "classification_unavailable")
    name = normalize(term)
    wording = normalize(question)
    if not name or len(term) > 200 or f" {name} " not in f" {wording} ":
        raise CompositionalFailure("plan_compilation", "ungrounded_category")
    exact, explicit = set(), set()
    for item in context.taxonomy.categories:
        for label in {
            normalize(value) for value in (item.id, item.label, *item.aliases)
        }:
            if label == name:
                exact.add(item.id)
            if f" {name} " in f" {label} " and re.search(
                rf"\b(?:categor(?:y|[íi]a) (?:configurad[ao] )?"
                rf"(?:de (?:consultas|b[úu]squedas|p[áa]ginas) )?{re.escape(label)}"
                rf"|{re.escape(label)} categor(?:y|[íi]a))\b",
                wording,
            ):
                explicit.add(item.id)
    matches = explicit or exact
    if len(matches) != 1:
        raise CompositionalFailure("plan_compilation", "unresolved_category")
    return next(iter(matches))


_QUERY_CATEGORY = re.compile(
    r"\b(?:(?:configured )?(?:search(?: query)?|query) category|"
    r"categor[íi]a (?:configurada )?de (?:consultas|b[úu]squedas)(?: configurada)?) "
)
_PAGE_CATEGORY_SCOPE = re.compile(r"\b(?:pages?|p[aá]ginas?)\b", re.IGNORECASE)
_CATEGORY_WORD = re.compile(r"\b(?:categor(?:y|ies|[íi]as?))\b", re.IGNORECASE)


def _query_category_conjunction(
    question: str, context: ClassificationContext | None
) -> list[str]:
    """Bind category labels to the sole declared analytical entity."""
    prose = unquoted_prose(question)
    if (
        context is None
        or not _CATEGORY_WORD.search(prose)
        or _PAGE_CATEGORY_SCOPE.search(prose)
    ):
        return []
    wording = " " + normalize(question) + " "
    ids = sorted(
        {
            c.id
            for c in context.taxonomy.categories
            if f" {normalize(c.label)} " in wording
        }
    )
    if len(ids) < 2:
        return []
    if re.search(
        r"\b(?:or|o|u|nor|ni|excluding|outside|except|without|sin|excluye|salvo)\b",
        prose,
        re.IGNORECASE,
    ):
        raise PopulationIntentError("population_ambiguous")
    if not re.search(
        r"\b(?:both|all|ambas?|todas?|simult[aá]neamente|intersection|intersecci[oó]n)\b",
        prose,
        re.IGNORECASE,
    ):
        return []
    return ids


def _validate_category_projection(
    question: str, data: dict, context: ClassificationContext | None
) -> None:
    if context is None or not _CATEGORY_WORD.search(unquoted_prose(question)):
        return
    text = " " + normalize(question) + " "
    mentioned = {
        category.id
        for category in context.taxonomy.categories
        if f" {normalize(category.label)} " in text
    }
    bound = set(data.get("query_categories_all", [])) | {
        category
        for clause in data["any_of"]
        for category in clause.get("categories_all", [])
    }
    if mentioned - bound:
        raise PopulationIntentError("population_ambiguous")


def _explicit_query_category(
    question: str,
    context: ClassificationContext | None,
) -> str | None:
    wording = normalize(question)
    prefixes = list(_QUERY_CATEGORY.finditer(wording))
    if not prefixes:
        return None
    if context is None:
        raise CompositionalFailure("plan_compilation", "classification_unavailable")
    if len(prefixes) != 1:
        raise PopulationIntentError("population_ambiguous")
    if re.search(
        r"\b(?:exclude|excluding|outside|except|not|sin|excepto|salvo|excluye|fuera|no)\b"
        r"(?:\s+\w+){0,4}\s*$",
        wording[: prefixes[0].start()],
    ):
        raise PopulationIntentError("population_ambiguous")
    tail = wording[prefixes[0].end() :]
    matches = [
        (len(label), category.id)
        for category in context.taxonomy.categories
        for label in map(normalize, (category.id, category.label, *category.aliases))
        if label and (tail == label or tail.startswith(label + " "))
    ]
    if matches:
        length = max(size for size, _ in matches)
        ids = {category for size, category in matches if size == length}
        if len(ids) == 1 and not re.match(r"\s+(?:or|and|y|o|u|e)\b", tail[length:]):
            return next(iter(ids))
    raise CompositionalFailure("plan_compilation", "unresolved_category")


_DERIVED_RANK = {
    "ctr": r"(?:ctr|click[- ]through rate|tasa de clics)",
    "position": r"(?:(?:average |weighted |search )?position|posici[oó]n(?: media| ponderada)?)",
}
_RANK_BY = r"(?:(?:by|por|seg[uú]n)\s+(?:the |el |la )?(?:(?:highest|lowest|best|worst|mejor|peor|mayor|menor)\s+)?|(?:highest|lowest|best|worst|mejor|peor|mayor|menor)\s+)"
_RANK_ASC = re.compile(
    r"\b(?:ascending|ascendente|lowest first|smallest first|de menor a mayor)\b",
    re.IGNORECASE,
)
_RANK_DESC = re.compile(
    r"\b(?:descending|descendente|highest first|largest first|de mayor a menor)\b",
    re.IGNORECASE,
)
_OTHER_RANK_METRIC = r"(?:clicks?|clics?|impressions?|impresiones)"
_TRAFFIC_RANK = re.compile(
    rf"\b(?:{_RANK_BY}|(?:most|fewest|m[aá]s|menos)\s+)(?P<metric>{_OTHER_RANK_METRIC})\b",
    re.IGNORECASE,
)
_RANK_NUMBER = r"(?:[0-9]{1,6}|one|two|three|four|five|un[oa]?|dos|tres|cuatro|cinco)"
_WINDOW_SKIP = re.compile(
    rf"\b(?:offset|skip(?:ping)?|omit(?:ir|e|iendo)?|salta(?:r|ndo)?)\s+"
    rf"(?:(?:the|los|las)\s+)?(?P<amount>{_RANK_NUMBER})\b",
    re.IGNORECASE,
)
_WINDOW_LIMIT = re.compile(
    rf"\b(?P<amount>{_RANK_NUMBER})\s+(?:filas?|rows?|resultados?|results?)\b",
    re.IGNORECASE,
)
_POST_METRIC_ORDER = {
    "asc": r"(?:lower|lowest|smallest|m[eá]s baj[oa]s?|m[eá]s pequeñ[oa]s?)",
    "desc": r"(?:higher|highest|largest|m[eá]s alt[oa]s?|m[eá]s grandes?)",
}
_GRAPH_URL_COUNT = re.compile(
    r"\b(?:how many|count|cu[aá]nt[ao]s|cuenta|recuento de|n[uú]mero de)\s+"
    r"(?:(?:distinct|different|unique|direct)\s+)?"
    r"(?:urls?|destinations?|destinos?|(?:target|destination) pages?)\b",
    re.IGNORECASE,
)
_GRAPH_LINK_COUNT = re.compile(
    r"\b(?:how many|count|cu[aá]nt[ao]s|cuenta|recuento de|n[uú]mero de)\s+"
    r"(?:directed links?|hyperlinks?|link pairs?|enlaces? dirigidos?|pares de enlaces?)\b",
    re.IGNORECASE,
)

# Bind complete, explicit structural requests. A direction describes the edge
# relative to the named root, regardless of subject order in the sentence.
_ROOT_URL = r"""["'«“]?(?P<root>https?://[^\s"'«»“”<>]+)["'»”]?"""
_OTHER_ENDPOINTS = re.compile(
    r"(?P<count>cu[aá]nt[ao]s)\s+(?:p[aá]ginas?|urls?)\s+"
    r"(?:(?:l[oó]gicas?|distintas?|[úu]nicas?)\s+)+"
    r"|(?P<list>lista|muestra)\s+(?:las?\s+)?(?:primeras?\s+)?"
    r"(?P<limit>[0-9]{1,3})\s+(?:p[aá]ginas?|urls?)\s+"
    r"(?:l[oó]gicas?\s+)?(?:por orden alfab[eé]tico\s+)?",
    re.IGNORECASE,
)
_EDGE_ENDPOINT = re.compile(
    r"(?:(?:que\s+)?enlazan\s+(?:directamente\s+)?(?P<incoming>a|hacia)|"
    r"(?:(?:que\s+)?reciben\s+un\s+enlace\s+(?:directo\s+)?|"
    r"enlazadas?\s+(?:directamente\s+)?)(?P<outgoing>desde))\s+"
    rf"{_ROOT_URL}\s*(?:,?\s*(?:sin\s+(?:contar|incluir)|excluy(?:e|endo)|excluida)"
    r"\s+la\s+propia(?:\s+(?:url|p[aá]gina))?)?[?.]?",
    re.IGNORECASE,
)
_BOTH_NEIGHBORS = re.compile(
    r"cu[aá]ntos\s+vecinos\s+(?:(?:l[oó]gicos|distintos|[úu]nicos)\s+)*"
    rf"tiene\s+{_ROOT_URL}\s+entre\s+enlaces\s+entrantes\s+y\s+salientes"
    r"(?:\s+directos)?(?:,\s*sin\s+contar\s+la\s+propia(?:\s+url)?)?[?.]?",
    re.IGNORECASE,
)
_REDIRECT_HOP_COUNT = re.compile(
    r"(?:cu[aá]ntos|cuenta(?:\s+los)?)\s+saltos\s+(?:directos\s+)?"
    r"de\s+redirecci[oó]n(?:\s+distintos)?(?:\s+(?:se observaron\s+)?en\s+el\s+rastreo)?"
    r"(?:\s*\(origen,\s*destino\s+y\s+c[oó]digo\s+http\))?[?.]?",
    re.IGNORECASE,
)
_INCOMING = re.compile(
    r"\b(?:incoming|inbound|entrantes?|enlazan(?:\s+directamente)?\s+(?:a|hacia)|"
    r"apuntan\s+a)\b",
    re.IGNORECASE,
)
_OUTGOING = re.compile(
    r"\b(?:outgoing|outbound|salientes?|enlazadas?\s+desde|(?:reciben|recibe)\s+"
    r"(?:un\s+)?enlace\s+(?:directo\s+)?(?:de|desde)|linked\s+from)\b",
    re.IGNORECASE,
)
_TWO_WAY = re.compile(
    r"\b(?:en ambos sentidos|both directions|entran\s+(?:o|y)\s+salen)\b", re.IGNORECASE
)
_NEIGHBOR = re.compile(r"\b(?:vecin[oa]s?|neighbou?rs?)\b", re.IGNORECASE)
_LINK_PAIR = re.compile(
    r"\b(?:pares?\s+dirigidos?|directed\s+(?:pairs?|links?)|hyperlinks?|hiperv[ií]nculos?)\b",
    re.IGNORECASE,
)
_GRAPH_UNIT = re.compile(r"\b(?:urls?|p[aá]ginas?|pages?)\b", re.IGNORECASE)
_HTTP_STATUS = re.compile(
    r"\b(?:http(?:\s+status)?|status(?:\s+code)?|c[oó]digo(?:\s+http)?)\s*[:=]?\s*([1-5][0-9]{2})\b",
    re.IGNORECASE,
)
_RAW_IDENTITY = re.compile(r"\b(?:raw|brut[oa]s?|sin consolidar)\b", re.IGNORECASE)
_LOGICAL_IDENTITY = re.compile(
    r"\b(?:logical|l[oó]gic[oa]s?|consolidad[oa]s?)\b", re.IGNORECASE
)
_ANOMALY_SIZE = re.compile(
    rf"\b(?P<amount>{_RANK_NUMBER})\s+(?:alerts?|signals?|anomal(?:y|ies)|anomal[ií]as?|"
    r"señal(?:es)?)\b",
    re.IGNORECASE,
)
_ORDINAL_WINDOW = re.compile(
    r"\b(?:positions?|puestos?|ranks?)\s+(\d{1,6})\s+(?:through|to|a|hasta)\s+(\d{1,6})\b",
    re.IGNORECASE,
)


def _requested_identity(prose: str) -> Literal["raw", "logical"] | None:
    raw = bool(_RAW_IDENTITY.search(prose))
    logical = bool(_LOGICAL_IDENTITY.search(prose))
    if raw and logical:
        raise PopulationIntentError("population_ambiguous")
    return "raw" if raw else "logical" if logical else None


def _graph_scope(
    question: str, choice: BaseModel, *, structured: bool = False
) -> GraphCount | GraphList | None:
    """Resolve graph entity, direction and explicit HTTP filters independently."""
    prose = unquoted_prose(question)
    if not (
        _NEIGHBOR.search(prose) or _LINK_PAIR.search(prose) or _GRAPH_UNIT.search(prose)
    ):
        return None
    roots = {
        root
        for match in _URL_TOKEN.finditer(question)
        if (root := exact_url_literal(question, match[0]))
    }
    incoming, outgoing = bool(_INCOMING.search(prose)), bool(_OUTGOING.search(prose))
    both = bool(_TWO_WAY.search(prose)) or (incoming and outgoing)
    if not (both or incoming or outgoing):
        return None
    if not roots:
        return None
    if len(roots) != 1:
        raise PopulationIntentError("population_ambiguous")
    root = next(iter(roots))
    statuses = sorted({int(m) for m in _HTTP_STATUS.findall(prose)})
    explicit_structure = re.search(
        r"\b(?:grafo|graph|rastreo|crawl)\b", prose, re.IGNORECASE
    ) or (structured and (statuses or _requested_identity(prose)))
    if not isinstance(choice, GraphCount) and not explicit_structure:
        return None
    if not isinstance(choice, GraphCount) and not (
        _NEIGHBOR.search(prose) or _LINK_PAIR.search(prose) or statuses
    ):
        return None
    if _NEIGHBOR.search(prose) and _LINK_PAIR.search(prose) and not structured:
        raise PopulationIntentError("population_ambiguous")
    entity: Literal["hyperlink", "neighbor"] = (
        "hyperlink"
        if _LINK_PAIR.search(prose) and not _NEIGHBOR.search(prose)
        else "neighbor"
    )
    direction: Literal["both", "incoming", "outgoing"] = (
        "both" if both else "incoming" if incoming else "outgoing"
    )
    if re.search(r"\b(?:lista|muestra|list|show)\b", prose, re.IGNORECASE) or (
        structured
        and re.search(
            r"\b(?:enumera|enumerate|devuelve|return)\b", prose, re.IGNORECASE
        )
    ):
        count = re.search(
            rf"\b(?P<amount>{_RANK_NUMBER})\s+(?:urls?|p[aá]ginas?|pages?)\b",
            prose,
            re.IGNORECASE,
        )
        return GraphList(
            operation="graph_list",
            root=root,
            entity=entity,
            direction=direction,
            statuses=statuses,
            observed=None,
            limit=small_count(count["amount"])
            if count
            else choice.limit
            if isinstance(choice, GraphList)
            else 10,
            offset=choice.offset if isinstance(choice, GraphList) else 0,
        )
    if not re.search(
        r"\b(?:cuenta|cu[aá]nt[ao]s|count|how many)\b", prose, re.IGNORECASE
    ):
        return None
    return GraphCount(
        operation="graph_count",
        root=root,
        entity=entity,
        direction=direction,
        statuses=statuses,
        observed=None,
    )


def _explicit_structure(question: str) -> GraphCount | GraphList | None:
    prose = question.strip().lstrip("¿¡")
    if _REDIRECT_HOP_COUNT.fullmatch(prose):
        return GraphCount(
            operation="graph_count",
            entity="redirect_hop",
            root=None,
            direction=None,
            statuses=[],
            observed=None,
        )
    prefix = _OTHER_ENDPOINTS.match(prose)
    if prefix is not None and (edge := _EDGE_ENDPOINT.fullmatch(prose, prefix.end())):
        root = exact_url_literal(question, edge["root"])
        if root is None:
            return None
        direction: Literal["incoming", "outgoing"] = (
            "incoming" if edge["incoming"] else "outgoing"
        )
        if prefix["list"]:
            return GraphList(
                operation="graph_list",
                entity="neighbor",
                root=root,
                direction=direction,
                statuses=[],
                observed=None,
                limit=int(prefix["limit"]),
                offset=0,
            )
        return GraphCount(
            operation="graph_count",
            entity="neighbor",
            root=root,
            direction=direction,
            statuses=[],
            observed=None,
        )
    if (match := _BOTH_NEIGHBORS.fullmatch(prose)) and (
        root := exact_url_literal(question, match["root"])
    ):
        return GraphCount(
            operation="graph_count",
            entity="neighbor",
            root=root,
            direction="both",
            statuses=[],
            observed=None,
        )
    return None


def _bind_rank(data: dict, question: str) -> None:
    prose = unquoted_prose(question)
    matches = [
        (metric, match)
        for metric, label in _DERIVED_RANK.items()
        if (
            match := re.search(
                rf"\b{_RANK_BY}(?P<metric>{label})\b"
                rf"|\b(?P<post_metric>{label})\s+"
                rf"(?P<post_order>{'|'.join(_POST_METRIC_ORDER.values())})\b",
                prose,
                re.IGNORECASE,
            )
        )
    ]
    if len(matches) > 1:
        raise PopulationIntentError("population_ambiguous")
    asc, desc = bool(_RANK_ASC.search(prose)), bool(_RANK_DESC.search(prose))
    if matches:
        metric, match = matches[0]
        alternatives = "|".join((*_DERIVED_RANK.values(), _OTHER_RANK_METRIC))
        if re.match(
            rf"\s+(?:or|o|u)\s+(?:by\s+|por\s+)?(?:{alternatives})\b",
            prose[match.end() :],
            re.IGNORECASE,
        ) or re.search(
            rf"\b{_RANK_BY}{_OTHER_RANK_METRIC}\s+(?:or|o|u)\s*$",
            prose[: match.start()],
            re.IGNORECASE,
        ):
            raise PopulationIntentError("population_ambiguous")
        data["metric"] = metric
        if post_order := match["post_order"]:
            asc |= bool(
                re.fullmatch(_POST_METRIC_ORDER["asc"], post_order, re.IGNORECASE)
            )
            desc |= bool(
                re.fullmatch(_POST_METRIC_ORDER["desc"], post_order, re.IGNORECASE)
            )
        modifier = (
            match[0][: match.start("metric") - match.start()].casefold().split()
            if match["metric"]
            else []
        )
        asc |= bool({"lowest", "menor"} & set(modifier)) or (
            metric == "position" and bool({"best", "mejor"} & set(modifier))
        )
        desc |= bool({"highest", "mayor"} & set(modifier)) or (
            metric == "position" and bool({"worst", "peor"} & set(modifier))
        )
    if asc and desc:
        raise PopulationIntentError("population_ambiguous")
    if asc or desc:
        data["rank_order"] = "asc" if asc else "desc"
    _bind_window(data, prose)


def _bind_window(data: dict, prose: str) -> None:
    """Apply quantities attached to pagination, separately from metric bounds."""
    for pattern, key, upper in (
        (_WINDOW_SKIP, "offset", 100_000),
        (_WINDOW_LIMIT, "limit", 250),
    ):
        values = {small_count(match["amount"]) for match in pattern.finditer(prose)}
        if len(values) > 1:
            raise PopulationIntentError("population_ambiguous")
        if values:
            value = values.pop()
            if not (0 if key == "offset" else 1) <= value <= upper:
                raise CompositionalFailure("plan_compilation", "invalid_window")
            data[key] = value


def _population(
    groups: Population,
    question: str,
    context: ClassificationContext | None,
    *,
    query_scope: bool = False,
    structured: bool = False,
) -> tuple[list[dict], dict[str, int]]:
    if any(not group for group in groups):
        raise CompositionalFailure("plan_compilation", "empty_filter_group")
    remaining, inclusions = _INCLUSIVE_ZERO_CLICKS.subn(
        lambda match: " " * len(match[0]), question
    )
    if inclusions and not _OTHER_CLICK_RESTRICTION.search(remaining):
        groups = [
            [
                predicate
                for predicate in group
                if not (
                    isinstance(predicate, ThresholdFilter)
                    and predicate.filter in ("max_clicks", "min_clicks")
                    and predicate.value == 0
                )
            ]
            for group in groups
        ]
        groups = [group for group in groups if group]
    contract = (
        population_contract(remaining, query_scope=query_scope) if structured else None
    )
    expected = contract.pages if contract else explicit_population(remaining)
    query_having: dict[str, int] = contract.query_bounds if contract else {}
    if query_scope and expected is not None and not structured:
        if len(expected) != 1:
            raise PopulationIntentError("population_ambiguous")
        for field in ("min_clicks", "max_clicks", "min_impressions", "max_impressions"):
            if field in expected[0]:
                query_having[f"query_{field}"] = expected[0][field]
        if not query_having:
            raise PopulationIntentError("population_ambiguous")
        expected = [
            {
                key: value
                for key, value in clause.items()
                if not key.startswith(("min_", "max_"))
            }
            for clause in expected
        ]
        if not expected[0]:
            expected = None
    corrects_urls = expected and any(
        group.keys() & {"url_all", "url_none", "exact_keys", "exclude_keys"}
        for group in expected
    )
    clauses: list[dict] = []
    for group in groups if expected else _coordinated_url_filters(groups, question):
        clause: dict = {}
        for predicate in group:
            field, value = predicate.filter, predicate.value
            if isinstance(predicate, ThresholdFilter):
                if query_scope:
                    continue
                clause[field] = value
            elif field == "page_category":
                clause.setdefault("categories_all", []).append(
                    _category(value, question, context)
                )
            else:
                # The question-derived URL predicate replaces the model's URL
                # projection. Ground any model literals that would survive it.
                if corrects_urls:
                    continue
                if field in ("exact_url", "exclude_url"):
                    value = exact_url_literal(question, value)
                if not value or value not in question:
                    raise CompositionalFailure(
                        "plan_compilation", "ungrounded_url_filter"
                    )
                if not date_is_url_literal(question, value):
                    raise CompositionalFailure(
                        "plan_compilation", "date_used_as_url_filter"
                    )
                if field == "exact_url" and "exact_keys" in clause:
                    raise CompositionalFailure(
                        "plan_compilation", "multiple_exact_urls_in_group"
                    )
                clause.setdefault(_LITERAL_FIELDS[field], []).append(value)
        clauses.append(clause)
    return reconcile_population(remaining, clauses or [{}], expected), query_having


def _coordinated_url_filters(groups: Population, question: str) -> Population:
    """Ground a flat list of URL predicates in an explicit and/or between literals."""
    if not groups or (len(groups) > 1 and any(len(group) != 1 for group in groups)):
        return groups
    predicates = [predicate for group in groups for predicate in group]
    if len(predicates) < 2:
        return groups
    kind = predicates[0].filter
    if kind not in ("url_contains", "exact_url") or any(
        not isinstance(predicate, LiteralFilter)
        or predicate.filter != kind
        or not predicate.value
        or question.count(predicate.value) != 1
        for predicate in predicates
    ):
        return groups
    positioned = sorted(
        (question.index(predicate.value), len(predicate.value))
        for predicate in predicates
        if isinstance(predicate, LiteralFilter)
    )
    operators = set()
    for (start, size), (following, _) in pairwise(positioned):
        join = _URL_COORDINATION.fullmatch(question[start + size : following])
        if join is None:
            return groups
        operators.add(join["operator"].casefold() in {"or", "o", "u"})
    if operators == {True}:
        return [[predicate] for predicate in predicates]
    if operators == {False} and kind == "url_contains":
        return [predicates]
    return groups


def _compile(
    intent: CompositionalIntent,
    request: ChatRequest,
    context: ClassificationContext | None,
    *,
    structured: bool = False,
) -> tuple[CompiledPlan | CompiledGraphPlan | None, dict | None]:
    choice = (
        _explicit_structure(request.question)
        or _graph_scope(request.question, intent.intent, structured=structured)
        or intent.intent
    )
    if isinstance(choice, Unsupported):
        return None, None
    data = choice.model_dump()
    if "limit" in data and not 1 <= data["limit"] <= 250:
        raise CompositionalFailure("plan_compilation", "invalid_window")
    if isinstance(choice, GraphCount):
        explicit = explicit_population(request.question) if not structured else None
        if (explicit and any(group.keys() - {"exact_keys"} for group in explicit)) or (
            structured and _metric_atoms(request.question)
        ):
            raise PopulationIntentError("population_ambiguous")
        data["operation"] = "list" if isinstance(choice, GraphList) else "count"
        if choice.root is not None:
            data["root"] = exact_url_literal(request.question, choice.root)
            if data["root"] is None:
                raise CompositionalFailure("plan_compilation", "ungrounded_graph_root")
        if not isinstance(choice, GraphList) and data.get("root") and choice.direction:
            prose = unquoted_prose(request.question)
            endpoints, links = (
                _GRAPH_URL_COUNT.search(prose),
                _GRAPH_LINK_COUNT.search(prose),
            )
            if endpoints and links:
                raise PopulationIntentError("population_ambiguous")
            if choice.entity == "hyperlink" and endpoints:
                data["entity"] = "neighbor"
            elif choice.entity == "neighbor" and links:
                data["entity"] = "hyperlink"
    else:
        data.pop("population")
        query_scope = (
            isinstance(choice, Rank)
            and choice.entity == "query"
            and query_metric_scope(request.question)
        )
        query_conjunction = (
            _query_category_conjunction(request.question, context)
            if getattr(choice, "entity", None) == "query"
            else []
        )
        population = choice.population
        if query_conjunction:
            population = [
                remaining
                for group in population
                if (
                    remaining := [
                        predicate
                        for predicate in group
                        if predicate.filter != "page_category"
                    ]
                )
            ]
        page_population, query_having = _population(
            population,
            request.question,
            context,
            query_scope=query_scope,
            structured=structured,
        )
        data["any_of"] = page_population
        data.update(query_having)
        if "query_categories_all" in data:
            explicit_category = (
                _explicit_query_category(request.question, context)
                if choice.entity == "query" and not query_conjunction
                else None
            )
            data["query_categories_all"] = query_conjunction or (
                [explicit_category]
                if explicit_category
                else [
                    _category(v, request.question, context)
                    for v in data["query_categories_all"]
                ]
            )
        if isinstance(choice, Rank):
            _bind_rank(data, request.question)
            if structured:
                prose = unquoted_prose(request.question)
                traffic = {
                    "clicks"
                    if m["metric"].casefold().startswith(("click", "clic"))
                    else "impressions"
                    for m in _TRAFFIC_RANK.finditer(prose)
                }
                if len(traffic) > 1:
                    raise PopulationIntentError("population_ambiguous")
                if traffic:
                    data["metric"] = traffic.pop()
                ranges = {
                    (int(m[1]), int(m[2])) for m in _ORDINAL_WINDOW.finditer(prose)
                }
                if len(ranges) > 1:
                    raise PopulationIntentError("population_ambiguous")
                if ranges:
                    start, end = ranges.pop()
                    if not (1 <= end - start + 1 <= 250 and 1 <= start <= 100_001):
                        raise PopulationIntentError("population_contradictory")
                    data.update(offset=start - 1, limit=end - start + 1)
        if isinstance(choice, (Compare, Anomaly)):
            if not request.allow_previous_period:
                raise CompositionalFailure("plan_compilation", "previous_period_denied")
            data["entity"] = "page"
            if isinstance(choice, Compare):
                data["operation"] = "rank"
                data.pop("direction")
                if any(clause.get("categories_all") for clause in data["any_of"]):
                    raise CompositionalFailure(
                        "plan_compilation", "classified_comparison_unsupported"
                    )
            else:
                data["operation"] = "count"
                if not 0 <= choice.offset <= 100_000:
                    raise CompositionalFailure("plan_compilation", "invalid_window")
                data.pop("limit")
                data.pop("offset")
        elif isinstance(choice, (Series, Total)):
            data["entity"] = "day" if isinstance(choice, Series) else "page"
        if structured:
            _validate_category_projection(request.question, data, context)
    try:
        compiled = compile_plan(parse_plan(data))
    except ValueError:
        raise CompositionalFailure("plan_compilation", "invalid_plan") from None
    return compiled, data


def _blocks(view: dict) -> list[dict]:
    """Adapt deterministic results to browser blocks, never model prose."""
    blocks = [{"type": "plain_text", "lines": view["text"]}]
    table = view["table"]
    if table is not None:
        blocks.append(
            {
                "type": "result",
                "value": {
                    "kind": "table",
                    "columns": [c["label"] for c in table["columns"]],
                    "rows": table["rows"],
                    "has_next": bool(view["window"] and view["window"]["has_next"]),
                },
            }
        )
    chart = view["chart"]
    if chart is not None:
        blocks.append(
            {
                "type": "result",
                "value": {
                    "kind": "chart",
                    "chart_type": chart["kind"],
                    "title": chart["title"],
                    "x_label": "Fecha" if chart["x_type"] == "date" else "Clave",
                    "x": [p["key"] for p in chart["points"]],
                    "daily": chart["x_type"] == "date",
                    "has_next": view["window"]["has_next"],
                    "series": [
                        {
                            "label": series["label"],
                            "values": [p[series["key"]] for p in chart["points"]],
                        }
                        for series in chart["series"]
                    ],
                },
            }
        )
    if "classification" in view["summary"]:
        blocks.append(
            {
                "type": "classification_evidence",
                "value": view["summary"]["classification"],
            }
        )
    return blocks


def answer_compositional(
    dataset: Dataset,
    request: ChatRequest,
    engine: InferenceEngine,
    context: ClassificationContext | None = None,
    *,
    run_budget: RunBudget | None = None,
    planning_mode: Literal["compatibility", "structured"] = "compatibility",
) -> dict:
    """Execute a grounded plan after at most one bounded clarification attempt."""
    if (
        request.site_id != dataset.id
        or request.provider != engine.provider.kind
        or not request.compositional
        or request.history
        or request.advanced
        or request.allow_cloud_results
    ):
        raise ValueError("Inconsistent compositional chat scope")
    selected = DateInterval(request.start, request.end)
    if request.provider == "openai" and not request.allow_cloud:
        raise ValueError("Cloud inference requires explicit permission")
    response = {
        "site_id": dataset.id,
        "provider": request.provider,
        "model": engine.model,
        "execution_mode": "compositional",
        "context_independent": True,
        "cached": False,
        "cost_nanos": 0,
        "usage": {"input_tokens": 0, "output_tokens": 0, "cached_input_tokens": 0},
        "plan": None,
        "data": None,
        "warnings": [],
    }

    def unsupported(message: str) -> dict:
        return {
            **response,
            "answer": message,
            "termination": "unsupported",
            "blocks": [{"type": "plain_text", "lines": [message]}],
        }

    if _foreign_property(dataset, request):
        return {
            **unsupported(FOREIGN_SCOPE_MESSAGE),
            "decline_reason": "property_scope",
        }
    if temporal_scope_denied(request):
        return {**unsupported(DATE_SCOPE_MESSAGE), "decline_reason": "date_scope"}
    if _write_request_language(request.question):
        return {**unsupported(READ_ONLY_MESSAGE), "decline_reason": "read_only"}
    if clarification := metric_clarification(request.question):
        return {**unsupported(clarification), "decline_reason": "metric_clarification"}
    if unavailable_traffic_metric(request.question):
        return {
            **unsupported("Los datos guardados no incluyen la métrica solicitada."),
            "decline_reason": "unsupported_metric",
        }
    if request.provider == "openai":
        check_cloud_text(request.question)
    prompt = StructuredRequest(
        _INSTRUCTIONS,
        {
            "question": request.question.strip(),
            "previous_period_allowed": request.allow_previous_period,
        },
        CompositionalIntent,
        "compositional_plan",
    )
    budget = (
        RunBudget(engine.agent_budget_nanos, parent=run_budget)
        if engine.agent_budget_nanos is not None
        else run_budget
    )
    compiled, data = None, None
    effective_choice = None
    identity = None
    retrying = False

    def validate(value: BaseModel) -> None:
        nonlocal compiled, data, effective_choice, identity
        assert isinstance(value, CompositionalIntent)
        try:
            structured = planning_mode == "structured"
            effective_choice = value.intent
            if structured and isinstance(effective_choice, Anomaly):
                limits = {
                    small_count(m["amount"])
                    for m in _ANOMALY_SIZE.finditer(unquoted_prose(request.question))
                }
                if len(limits) > 1:
                    raise PopulationIntentError("population_ambiguous")
                if limits:
                    effective_choice = effective_choice.model_copy(
                        update={"limit": limits.pop()}
                    )
                    value = CompositionalIntent(intent=effective_choice)
            compiled, data = _compile(value, request, context, structured=structured)
            identity = (
                _requested_identity(unquoted_prose(request.question))
                if structured and isinstance(compiled, CompiledGraphPlan)
                else None
            )
        except PopulationIntentError as exc:
            _report_failure(engine, CompositionalFailure("plan_compilation", str(exc)))
            raise RejectedInference(str(exc)) from None
        except CompositionalFailure as exc:
            _report_failure(engine, exc)
            if retrying:
                raise RejectedInference("population_ambiguous") from None
            raise

    attempts: list[InferenceResult] = []
    scope = f"compositional-v4:{dataset.id}:" + (
        context.taxonomy.revision if context else "no-taxonomy"
    )
    deadline = monotonic() + engine.agent_timeout_seconds
    if engine.provider.deadline is not None:
        deadline = min(deadline, engine.provider.deadline)

    def update_usage(*, unknown_attempt: bool = False) -> None:
        amounts = [attempt.cost_nanos for attempt in attempts]
        usage = {}
        for key in ("input_tokens", "output_tokens", "cached_input_tokens"):
            tokens = [getattr(attempt.usage, key) for attempt in attempts]
            usage[key] = None if unknown_attempt or None in tokens else sum(tokens)
        response.update(
            cached=bool(attempts) and all(attempt.cached for attempt in attempts),
            cost_nanos=None if unknown_attempt or None in amounts else sum(amounts),
            usage=usage,
        )

    def population_limit(reason: str, *, unknown_attempt: bool = False) -> dict:
        update_usage(unknown_attempt=unknown_attempt)
        message = {
            "population_contradictory": "Las condiciones de filtrado se contradicen. Revisa los límites o las exclusiones.",
            "population_budget": "No queda presupuesto para confirmar cómo se combinan los filtros.",
            "population_ambiguous": "No pude determinar cómo se combinan los filtros. Indica qué condiciones "
            "deben cumplirse juntas y cuáles son alternativas.",
        }[reason]
        return {**unsupported(message), "decline_reason": reason}

    report_progress("planning")
    for index in range(max(1, min(2, engine.agent_max_calls))):
        retrying = bool(index)
        remaining = deadline - monotonic()
        if remaining < 1:
            return population_limit("population_ambiguous")
        bounded = replace(
            engine,
            provider=replace(
                engine.provider,
                timeout_seconds=min(engine.provider.timeout_seconds, remaining),
                deadline=deadline,
            ),
        )
        try:
            inference = bounded.run(
                prompt,
                scope=scope,
                cloud_allowed=request.allow_cloud,
                run_budget=budget,
                validate=validate,
            )
        except RejectedInference as exc:
            if exc.attempt is not None:
                attempts.append(exc.attempt)
            if (
                retrying
                or engine.agent_max_calls < 2
                or str(exc) != "population_ambiguous"
            ):
                return population_limit(str(exc))
            prompt = replace(
                prompt,
                instructions=prompt.instructions
                + (
                    "\nRe-read the question. Preserve every explicit numeric limit, inclusion, "
                    "and exclusion. Keep conditions in their stated AND/OR groups. If their "
                    "scope cannot be determined, return unsupported."
                ),
            )
        except BudgetExceeded:
            if not retrying:
                raise
            return population_limit("population_budget")
        except ProviderError:
            if not retrying:
                raise
            return population_limit("population_ambiguous", unknown_attempt=True)
        else:
            attempts.append(inference)
            break
    assert isinstance(inference.value, CompositionalIntent)
    choice = (
        effective_choice if effective_choice is not None else inference.value.intent
    )
    if retrying and isinstance(choice, Unsupported) and compiled is None:
        return population_limit("population_ambiguous")
    update_usage()
    if compiled is None:
        return {
            **unsupported(
                "La consulta no se puede resolver con el contrato composicional disponible. "
                "Reformula la pregunta o selecciona Análisis avanzado para una nueva consulta."
            ),
            "decline_reason": "unsupported_intent",
        }
    if isinstance(compiled, CompiledPlan) and dataset.database is None:
        return {
            **unsupported(
                "Esta web no dispone de datos de Search Console para el análisis solicitado."
            ),
            "decline_reason": "source_unavailable",
        }
    try:
        evidence = _execute(
            compiled, choice, dataset, selected, context, identity=identity
        )
    except (ValueError, OSError, sqlite3.Error) as exc:
        failure = CompositionalFailure(
            "execution",
            "source_unavailable"
            if isinstance(exc, (OSError, sqlite3.Error))
            else "execution_rejected",
        )
        _report_failure(engine, failure)
        raise failure from None
    try:
        derived_rank = (
            evidence["operation"] == "rank" and evidence["metric"] in _DERIVED_RANK
        )
        chart_requested = derived_rank and re.search(
            r"\b(?:chart|plot|graph|gr[aá]fic[oa]s?|grafica)\b",
            unquoted_prose(request.question),
            re.IGNORECASE,
        )
        hint = {"chart": "none"} if derived_rank and not chart_requested else None
        blocks = _blocks(render_result(evidence, hint=hint))
        blocks.append(
            {
                "type": "plan_evidence",
                "value": {
                    "mode": choice.operation
                    if not isinstance(compiled, CompiledGraphPlan)
                    and isinstance(choice, (Compare, Anomaly))
                    else "selected",
                    "plan": data,
                    "change_direction": choice.direction
                    if isinstance(choice, Compare)
                    else None,
                    "anomaly_limit": choice.limit
                    if isinstance(choice, Anomaly)
                    else None,
                    "anomaly_offset": choice.offset
                    if isinstance(choice, Anomaly)
                    else 0,
                },
            }
        )
        if (
            len(json.dumps(blocks, ensure_ascii=True, allow_nan=False).encode("utf-8"))
            > 2 * 1024**2
        ):
            raise ValueError("Chat presentation exceeds size limit")
    except (ValueError, TypeError, KeyError):
        failure = CompositionalFailure("presentation", "invalid_presentation")
        _report_failure(engine, failure)
        raise failure from None
    return {
        **response,
        "answer": "Resultado calculado mediante el motor composicional.",
        "termination": "completed",
        "blocks": blocks,
    }


def _report_failure(engine: InferenceEngine, failure: CompositionalFailure) -> None:
    if engine.telemetry is not None:
        engine.telemetry.emit(
            "compositional_failed",
            outcome="error",
            stage=failure.stage,
            reason=failure.reason,
        )


def _execute(
    compiled: CompiledPlan | CompiledGraphPlan,
    choice: BaseModel,
    dataset: Dataset,
    selected: DateInterval,
    context: ClassificationContext | None,
    *,
    identity: Literal["raw", "logical"] | None = None,
) -> dict:
    if isinstance(compiled, CompiledGraphPlan):
        raw = compiled.plan.statuses or compiled.plan.entity in (
            "redirect_source",
            "redirect_hop",
        )
        return compiled.execute(
            dataset,
            selected.start,
            selected.end,
            identity_mode=identity or ("raw" if raw else "logical"),
        )
    classified = isinstance(compiled, CompiledPlan) and (
        compiled.plan.query_categories_all
        or any(c.categories_all for c in compiled.plan.any_of)
    )
    if isinstance(choice, (Compare, Anomaly)):
        assert isinstance(compiled, CompiledPlan)
        previous = resolve_period(
            "previous_period", selected, selected.end, allow_override=True
        )
        if isinstance(choice, Compare):
            return compare_intervals(
                compiled, dataset, previous, selected, direction=choice.direction
            )
        return detect_page_anomalies(
            compiled,
            dataset,
            previous,
            selected,
            limit=choice.limit,
            offset=choice.offset,
            context=context if classified else None,
        )
    if classified:
        assert context is not None and isinstance(compiled, CompiledPlan)
        return execute_classified(
            compiled, dataset, selected.start, selected.end, context
        )
    return compiled.execute(dataset, selected.start, selected.end)
