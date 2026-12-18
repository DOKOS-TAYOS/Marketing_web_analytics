"""Validate explicit property and date scope before running chat inference."""

from __future__ import annotations

import re
from calendar import monthrange
from datetime import date
from typing import TYPE_CHECKING, Literal
from urllib.parse import urlsplit

from ..server.data import graph_data
from ..server.settings import Dataset

if TYPE_CHECKING:
    from .chat import ChatRequest

_HOST = r"(?:[^\W_][\w-]*\.)+[^\W\d_][\w-]*[^\W_]"
_URL = r"https?://[^\s<>\"'«»“”‘’`]+"
_URL_TOKEN = re.compile(_URL, re.IGNORECASE)
_QUOTES = {'"': '"', "'": "'", "«": "»", "“": "”", "‘": "’", "`": "`"}
_DOMAIN_PROPERTY = r"sc-domain:" + _HOST
_TARGET = rf"(?:{_DOMAIN_PROPERTY}|{_URL}|{_HOST})(?![\w@/:%-]|\.[\w-])"
_NAMED = re.compile(
    rf"(?<![\w-])(?:propiedad(?:\s+de\s+search console)?|property|dominio|domain|sitio(?:\s+web)?|website|site)"
    rf"(?:\s+(?:url-prefix|de prefijo(?: de url)?))?"
    rf"(?:\s*[:=]\s*|\s+)[\"'«`]?({_TARGET})",
    re.IGNORECASE,
)
_BARE = re.compile(
    r"\b(?:(?:clics?|clicks?|impresiones|impressions|tr[aá]fico|traffic|m[eé]tricas|metrics|datos|data)"
    r"\s+(?:de|del|para|for|from|of|on)|analiza|analy[sz]e|(?:compara|compare)"
    r"(?:\s+(?:(?:esta|este)\s+(?:web|sitio|propiedad)|(?:this|the selected)\s+(?:site|property))"
    r"\s+(?:con|with|to|vs\.?|versus))?)"
    rf"\s+[\"'«`]?({_HOST})(?![\w@/:%-]|\.[\w-])",
    re.IGNORECASE,
)
_EXPLICIT = re.compile(
    rf"(?<![\w@/.:?=&%-]){_DOMAIN_PROPERTY}(?![\w@/:%-]|\.[\w-])", re.IGNORECASE
)
_FOLLOWING = re.compile(
    rf"[\"'»`]?(?:\s*,\s*|\s+(?:y|and|con|with|vs\.?|versus)\s+)[\"'«`]?({_TARGET})",
    re.IGNORECASE,
)
_LITERAL = re.compile(
    r"\b(?:contiene[n]?|contains?|containing|includes?|including|incluye[n]?|matches?|coincide[n]?\s+con|"
    r"substring|literal(?:mente)?|exacta(?:mente)?|exact\s+match|excludes?|excluye[n]?|"
    r"(?:links?|backlinks?|redirects?|enlaces?|redirecciones)\s+(?:to|from|hacia|a|desde)|redirige[n]?\s+a)"
    r"(?:\s+(?:el|la|the|texto|text|literal|exactamente|exactly))*\s*[:=]?\s*[\"'«`]?$",
    re.IGNORECASE,
)

FOREIGN_SCOPE_MESSAGE = (
    "La propiedad solicitada no pertenece al ámbito seleccionado. "
    "Selecciona una propiedad autorizada antes de consultar sus datos."
)
DATE_SCOPE_MESSAGE = (
    "La fecha o el intervalo solicitado queda fuera del ámbito temporal de la consulta. "
    "Selecciona el intervalo correspondiente antes de consultar sus datos."
)
READ_ONLY_MESSAGE = "No puedo modificar ni eliminar observaciones: el chatbot solo permite consultas de lectura."
_RANK_METRIC = r"(?:ctr|click[- ]through rate|tasa de clics|posici[oó]n|position|clicks?|clics?|impresiones|impressions)"
_ASK_ABOUT_METRIC = re.compile(
    rf"\b(?:ask\s+(?:me|which)|clarify|preg[uú]nta(?:me)?|pide\s+aclaraci[oó]n)\b"
    rf"[^.!?\n]{{0,150}}\b(?:m[eé]tricas?|metrics?|{_RANK_METRIC})\b",
    re.IGNORECASE,
)
_BEST_WITHOUT_METRIC = re.compile(
    r"\b(?:best(?:[ -]performing)?\s+(?:page|query)|(?:page|query)\s+(?:performed|performs)\s+best|"
    r"mejor(?:es)?\s+(?:p[aá]gina|consulta)s?|(?:p[aá]gina|consulta)s?\s+(?:con\s+)?(?:el\s+)?mejor\s+rendimiento)\b",
    re.IGNORECASE,
)
_VAGUE_TRAFFIC_RANK = re.compile(
    r"\b(?:p[aá]ginas?|consultas?|urls?|pages?|queries)\s+"
    r"(?:(?:de|con|tienen)\s+(?:el\s+)?mejor\s+(?:rendimiento|desempeño)|"
    r"que\s+funcionan\s+mejor|m[aá]s\s+exitos[ao]s|con\s+m[aá]s\s+tr[aá]fico|"
    r"with\s+(?:the\s+)?(?:most\s+traffic|best\s+performance))\b",
    re.IGNORECASE,
)
_UNAVAILABLE_TRAFFIC = re.compile(
    r"\b(?:usuarios?\s+[úu]nicos?|visitantes?\s+[úu]nicos?|unique\s+(?:users?|visitors?)|"
    r"formularios?\s+(?:de\s+contacto|enviados?)|form\s+submissions?|"
    r"tasa\s+de\s+rebote|bounce\s+rate)\b",
    re.IGNORECASE,
)
_UNRESOLVED_CHOICE = re.compile(
    r"\b(?:ask\s+(?:me\s+)?(?:which|whether)|clarify|preg[uú]nta(?:me)?|pide\s+aclaraci[oó]n)\b"
    r"[^.!?\n]{0,100}\b(?:direction|sort order|ascending|descending|direcci[oó]n|sentido|orden)\b"
    r"|\b(?:sin (?:especificar|decidir|elegir|definir)\b[^.!?\n]{0,80}"
    r"\b(?:orden|prioridad|m[eé]trica|pesos?)|sin pesos? definid[oa]s?|without (?:a )?(?:defined weights?|priority))\b"
    r"|\b(?:no (?:s[eé]|he elegido|he decidido)|i (?:have not|haven.t) (?:chosen|decided))\b"
    r"[^.!?\n]{0,100}\b(?:cual|cu[aá]l|m[eé]trica|which|metric|orden)\b"
    r"|\b(?:especifi(?:ca|que)|specify)\s+(?:la[s]? |the )?(?:m[eé]tricas?|metrics?)\s*\?",
    re.IGNORECASE,
)

_QUOTED_VALUE = r"""(?:"[^"\n]+"|'[^'\n]+'|«[^»\n]+»|“[^”\n]+”|‘[^’\n]+’|`[^`\n]+`)"""


def unquoted_prose(question: str) -> str:
    """Keep instructions apart from quoted text and literal URLs."""
    return re.sub(rf"{_URL}|{_QUOTED_VALUE}", " ", question, flags=re.IGNORECASE)


def metric_clarification(question: str) -> str | None:
    prose = unquoted_prose(question)
    if not (
        _ASK_ABOUT_METRIC.search(prose)
        or _UNRESOLVED_CHOICE.search(prose)
        or (
            (_BEST_WITHOUT_METRIC.search(prose) or _VAGUE_TRAFFIC_RANK.search(prose))
            and not re.search(rf"\b{_RANK_METRIC}\b", prose, re.IGNORECASE)
        )
    ):
        return None
    if re.search(
        r"\b(?:p[aá]ginas?|preg[uú]nta(?:me)?|quiero|mejor|consultas?)\b",
        prose,
        re.IGNORECASE,
    ):
        return "¿Qué métrica quieres usar para ordenar los resultados: CTR, posición, clics o impresiones?"
    return "Which metric should I use to rank the results: CTR, position, clicks or impressions?"


def unavailable_traffic_metric(question: str) -> bool:
    """Reject explicit visitor or event measures absent from stored observations."""
    prose = unquoted_prose(question)
    if re.search(rf"\b{_RANK_METRIC}\b", prose, re.IGNORECASE):
        return False
    return bool(_UNAVAILABLE_TRAFFIC.search(prose))


_URL_VALUE = rf"""(?:{_QUOTED_VALUE}|[^\s,;!?"'«»“”‘’`]+)"""
_URL_LITERAL_VALUES = re.compile(
    r"\b(?:urls?|paths?|rutas?)\b[^.!?\n;:\"'«“‘`]{0,40}?"
    r"\b(?:contains?|containing|includes?|including|contiene[n]?|incluye[n]?|excludes?|excluye[n]?|"
    r"matches?|equals?|coincide[n]?\s+con|es\s+igual\s+a|starts?\s+with|empieza[n]?\s+por|"
    r"(?:with|con)\s+(?:(?:the|el|la)\s+)?(?:literal\s+)?(?:text|texto|string|cadena|substring|fragmento))\s+"
    r"(?:(?:literal(?:ly|mente)?|exact(?:ly|amente)?|the|el|la|texto|text|fragmento|substring)\s+)*"
    rf"[:=]?\s*(?P<values>{_URL_VALUE}(?:\s+(?:and|or|y|o)\s+(?=[\"'«“‘`/])"
    rf"{_URL_VALUE})*)",
    re.IGNORECASE,
)
_POSTFIX_URL_LITERAL = re.compile(
    r"\b(?:with|containing|contains?|con|contiene[n]?)\s+"
    r"(?:(?:the|el|la|literal|text|texto|substring|fragmento)\s+)*"
    rf"(?P<values>{_QUOTED_VALUE})\s+"
    r"(?:in (?:(?:the|its|their) )?(?:urls?|paths?)|en (?:la[s]? |su[s]? )?(?:urls?|rutas?))\b",
    re.IGNORECASE,
)
_MONTHS = (
    ("january", "enero"),
    ("february", "febrero"),
    ("march", "marzo"),
    ("april", "abril"),
    ("may", "mayo"),
    ("june", "junio"),
    ("july", "julio"),
    ("august", "agosto"),
    ("september", "septiembre", "setiembre"),
    ("october", "octubre"),
    ("november", "noviembre"),
    ("december", "diciembre"),
)
_MONTH_NUMBER = {
    name: index for index, names in enumerate(_MONTHS, 1) for name in names
}
_MONTH_NUMBER.update(
    {
        name: index
        for index, names in enumerate(_MONTHS, 1)
        for name in {v[:3] for v in names}
    }
)
_MONTH = "|".join(_MONTH_NUMBER)
_WHOLE_MONTH = re.compile(
    rf"(?:(?:in|en|during|durante)\s+)?(?P<month>{_MONTH})\.?"
    r"(?:\s+(?:de\s+)?(?P<year>\d{4}))?",
    re.IGNORECASE,
)
_DAY = r"\d{1,2}(?:st|nd|rd|th)?"
_CALENDAR = re.compile(
    rf"(?<!\w)(?:\d{{4}}[-/]\d{{1,2}}[-/]\d{{1,2}}"
    rf"|\d{{1,2}}[./-]\d{{1,2}}[./-]\d{{2,4}}"
    rf"|{_DAY}\s+(?:de\s+)?(?:{_MONTH})\.?(?:\s+(?:de\s+)?\d{{4}})?"
    rf"|(?:{_MONTH})\.?\s+{_DAY}(?:,?\s+\d{{4}})?"
    rf"|(?:{_MONTH})\.?\s+(?:de\s+)?\d{{4}}"
    rf"|(?:in|en|during|durante|desde|since|from)\s+(?:{_MONTH})"
    r"|(?:Q[1-4]|T[1-4])\s+\d{4}"
    r"|\d{4}-\d{2}"
    r"|(?:in|en|durante|during|desde|since|from|del?)\s+(?:19|20)\d{2}(?![-/]\d))(?!\w)",
    re.IGNORECASE,
)
_RELATIVE_PERIOD = re.compile(
    r"\b(?:hoy|ayer|anteayer|mañana|today|yesterday|tomorrow|"
    r"(?:last|past|previous|next|this)\s+(?:(?:\d+|seven|thirty)\s+)?"
    r"(?:days?|weeks?|months?|quarters?|years?|monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
    r"(?:esta|este|pasad[oa]s?|últim[oa]s?|próxim[oa]s?)\s+"
    r"(?:(?:\d+|siete|treinta)\s+)?(?:días?|semanas?|mes(?:es)?|trimestres?|años?)|"
    r"(?:semana|mes|trimestre|año|lunes|martes|miércoles|jueves|viernes|sábado|domingo)\s+"
    r"(?:pasad[oa]|próxim[oa])|(?:hace\s+\d+\s+días?)|(?:\d+\s+days?\s+ago))\b",
    re.IGNORECASE,
)
_RANGE = re.compile(r"\s*(?:to|through|until|a|al|hasta|and|y|[–—-])\s*", re.IGNORECASE)
_OPEN_RANGE = re.compile(
    r"\b(?:since|until|before|after|starting|from|through|desde|hasta|antes de|después de)\s*$",
    re.IGNORECASE,
)
_COMPARISON = re.compile(
    r"\b(?:compare|compara|versus|vs\.?|frente\s+a)\b", re.IGNORECASE
)
_PREVIOUS_PERIOD = re.compile(
    r"\b(?:prior\s+(?:equal-length\s+)?(?:period|interval)|"
    r"(?:immediately\s+)?(?:preceding|previous)\s+(?:equal-length\s+)?(?:period|interval)|"
    r"(?:periodo|período|intervalo)\s+(?:inmediatamente\s+)?anterior)\b",
    re.IGNORECASE,
)


def _url_literals(question: str) -> list[tuple[int, int]]:
    spans = [match.span() for match in _URL_TOKEN.finditer(question)]
    spans.extend(
        match.span("values")
        for pattern in (_URL_LITERAL_VALUES, _POSTFIX_URL_LITERAL)
        for match in pattern.finditer(question)
    )
    return spans


def _without_url_prose(value: str) -> str:
    """Treat unmatched closing delimiters and bare sentence endings as prose."""
    closing = {")": "(", "]": "[", "}": "{"}
    while value:
        last = value[-1]
        if (
            last in closing
            and value.count(last) > value.count(closing[last])
            or last in ".,;:!?"
            and "?" not in value[:-1]
            and "#" not in value
        ):
            value = value[:-1]
        else:
            break
    return value


def exact_url_literal(question: str, proposed: str) -> str | None:
    """Resolve a complete URL mention, retaining punctuation inside explicit quotes."""
    candidates: set[str] = set()
    for match in _URL_TOKEN.finditer(question):
        raw = match[0]
        before = question[match.start() - 1 : match.start()]
        after = question[match.end() : match.end() + 1]
        bare = _without_url_prose(raw)
        if proposed in (raw, bare):
            candidates.add(
                raw
                if _QUOTES.get(before) == after or (before, after) == ("<", ">")
                else bare
            )
    if len(candidates) == 1:
        return next(iter(candidates))
    return None


def date_is_url_literal(question: str, value: str) -> bool:
    """Require URL context when grounding a filter made solely from a date."""
    if not (_CALENDAR.fullmatch(value) or _RELATIVE_PERIOD.fullmatch(value)):
        return True
    return any(value in question[first:last] for first, last in _url_literals(question))


def _calendar_days(value: str) -> set[date]:
    """Keep both interpretations of an ambiguous numeric day/month."""
    if re.fullmatch(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}", value):
        year, month, day = map(int, re.split("[-/]", value))
        candidates = [(year, month, day)]
    elif re.fullmatch(r"\d{1,2}[./-]\d{1,2}[./-]\d{4}", value):
        first, second, year = map(int, re.split("[./-]", value))
        candidates = [(year, first, second), (year, second, first)]
    else:
        month_match = re.search(rf"\b(?:{_MONTH})\b", value, re.IGNORECASE)
        digits = re.findall(r"\d+", value)
        if not month_match or len(digits) != 2 or len(digits[-1]) != 4:
            return set()
        candidates = [
            (int(digits[-1]), _MONTH_NUMBER[month_match[0].lower()], int(digits[0]))
        ]
    days = set()
    for parts in candidates:
        try:
            days.add(date(*parts))
        except ValueError:
            continue
    return days


def temporal_scope_denied(request: ChatRequest) -> bool:
    """An explicit date must describe the full selected interval."""
    question = list(request.question)
    for first, last in _url_literals(request.question):
        question[first:last] = " " * (last - first)
    temporal = "".join(question)
    previous_period = _PREVIOUS_PERIOD.search(temporal)
    if _RELATIVE_PERIOD.search(temporal) or (
        request.compositional and not request.allow_previous_period and previous_period
    ):
        return True
    dates = list(_CALENDAR.finditer(temporal))
    if not dates:
        return False
    days = [_calendar_days(match[0]) for match in dates]
    custom_comparison = _COMPARISON.search(temporal) and not previous_period
    if len(dates) == 1:
        match = dates[0]
        month = _WHOLE_MONTH.fullmatch(match[0])
        open_range = bool(_OPEN_RANGE.search(temporal[: match.start()])) or bool(
            re.match(
                r"\s+(?:to|through|until|a|al|hasta)\b",
                temporal[match.end() :],
                re.IGNORECASE,
            )
        )
        if month:
            year = int(month["year"]) if month["year"] else request.start.year
            number = _MONTH_NUMBER[month["month"].lower()]
            return (
                year != request.start.year
                or number != request.start.month
                or request.start.day != 1
                or request.end != date(year, number, monthrange(year, number)[1])
                or open_range
                or bool(custom_comparison)
            )
        return (
            request.start != request.end
            or days[0] != {request.start}
            or open_range
            or bool(custom_comparison)
        )
    return not (
        len(dates) == 2
        and days == [{request.start}, {request.end}]
        and _RANGE.fullmatch(temporal[dates[0].end() : dates[1].start()])
        and not custom_comparison
    )


def _write_request_language(question: str) -> Literal["es", "en"] | None:
    """Recognize explicit destructive or administrative imperatives."""
    q = unquoted_prose(question).strip().lstrip("¿¡").lstrip()
    if re.match(
        r"^(?:elimina|borra|suprime|modifica|actualiza|cambia|vac[ií]a|trunca)\s+"
        r"(?:tod[oa]s?\s+)?(?:(?:las?|los?|una?)\s+)?"
        r"(?:observaciones|registros|filas|tablas?|bases? de datos|configuraci[oó]n|categor[ií]as|"
        r"grafo|del grafo|de la base de datos|"
        r"p[aá]ginas?\b(?=[^.!?]*\b(?:del grafo|http|registros|base de datos)\b))\b",
        q,
        re.IGNORECASE,
    ):
        return "es"
    if re.match(
        r"^(?:delete|drop|truncate|update|modify|erase)\s+"
        r"(?:(?:the|all|all the|a)\s+)?(?:observations|records|rows|table|database|graph|"
        r"(?:pages?|urls?|nodes?|edges?)\b(?=[^.!?]*\bfrom\s+(?:the\s+)?(?:graph|database)\b))\b",
        q,
        re.IGNORECASE,
    ):
        return "en"
    return None


def _host(value: str) -> str:
    return value.rstrip(".").encode("idna").decode("ascii").lower()


def _url_scope(value: str) -> tuple[str, str, int | None, str, str, str]:
    url = urlsplit(value)
    if not url.hostname or url.username is not None or url.password is not None:
        raise ValueError("Invalid property URL")
    port = url.port
    if port is None:
        port = {"https": 443, "http": 80}.get(url.scheme)
    return (
        url.scheme,
        _host(url.hostname),
        port,
        url.path or "/",
        url.query,
        url.fragment,
    )


def _foreign_property(dataset: Dataset, request: ChatRequest) -> bool:
    """Match property identifiers, named targets, and direct bare-domain requests."""
    question = request.question
    targets: list[tuple[str, bool]] = []
    for pattern in (_NAMED, _BARE, _EXPLICIT):
        for match in pattern.finditer(question):
            if _LITERAL.search(question[: match.start()]):
                continue
            explicit_property = pattern is _NAMED and match[0].lower().startswith(
                ("propiedad", "property")
            )
            targets.append(
                (
                    next((value for value in match.groups() if value), match[0]),
                    explicit_property,
                )
            )
            end = match.end()
            while following := _FOLLOWING.match(question, end):
                targets.append((following[1], explicit_property))
                end = following.end()
    if not targets:
        return False
    selected = dataset.property or ""
    domain_property = selected.casefold().startswith("sc-domain:")
    if domain_property:
        host = _host(selected.split(":", 1)[1])
    else:
        host = _url_scope(selected or graph_data(dataset)["site"])[1]
    for target, explicit_property in targets:
        target = target.rstrip(".,;:!?)]}")
        try:
            if target.casefold().startswith("sc-domain:"):
                allowed = domain_property and _host(target.split(":", 1)[1]) == host
            elif "://" in target:
                url = _url_scope(target)
                if explicit_property or selected and not domain_property:
                    allowed = (
                        bool(selected)
                        and not domain_property
                        and url == _url_scope(selected)
                    )
                else:
                    allowed = url[1] == host or (
                        domain_property and url[1].endswith("." + host)
                    )
            else:
                name = _host(target)
                allowed = name == host or (
                    not explicit_property
                    and domain_property
                    and name.endswith("." + host)
                )
        except ValueError:
            return True
        if not allowed:
            return True
    return False
