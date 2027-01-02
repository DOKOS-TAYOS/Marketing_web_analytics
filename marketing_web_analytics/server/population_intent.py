"""Ground explicit population filters in question text before reading data."""

import re
from dataclasses import dataclass
from itertools import pairwise, product

from ..ai.chat_scope import (
    _QUOTED_VALUE,
    _URL_TOKEN,
    date_is_url_literal,
    exact_url_literal,
    unquoted_prose,
)
from .analytical_plan import MAX_CLAUSES, MAX_TERMS

_METRIC = r"clicks?|clics?|impressions?|impresiones|impresi[oó]n"
_SMALL_COUNTS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "un": 1,
    "una": 1,
    "uno": 1,
    "dos": 2,
    "tres": 3,
    "cuatro": 4,
    "cinco": 5,
}
_NUMBER = rf"(?:\d{{1,16}}(?![\d.,]\d)|{'|'.join(_SMALL_COUNTS)}\b)"
_OPERATORS = {
    "ge": r">=|≥|at least|no fewer than|(?:no|not) less than|minimum(?: of)?|al menos|como m[ií]nimo|m[ií]nimo de|no menos de",
    "le": r"<=|≤|at most|(?:no|not) more than|maximum(?: of)?|como m[aá]ximo|m[aá]ximo de|a lo sumo|no m[aá]s de",
    "gt": r">|not at most|more than|greater than|over|m[aá]s de|mayor(?:es)? (?:que|a)",
    "lt": r"<|not at least|less than|fewer than|under|menos de|menor(?:es)? (?:que|a)",
    "ne": r"!=|≠|not equal to|different from|distint[oa]s? de",
    "eq": r"==?|exactly|equal(?:s| to)?|exactamente|igual(?:es)? a",
}
_COMPARATOR = "|".join(f"(?P<{name}>{pattern})" for name, pattern in _OPERATORS.items())
_THRESHOLD = re.compile(
    rf"(?<![\w.,+-])(?:(?P<leading>{_METRIC})\s*(?:(?:is|are|es|son)\s+)?"
    rf")?(?:{_COMPARATOR})\s*(?P<number>{_NUMBER})(?!\d)"
    rf"(?(leading)|\s+(?P<trailing>{_METRIC})\b)",
    re.IGNORECASE,
)
_BETWEEN = re.compile(
    rf"\b(?:(?P<leading>{_METRIC})\s+(?:(?:is|are|es|son)\s+)?)?"
    rf"(?:between|entre)\s+(?P<lo>{_NUMBER})\s+(?:and|y)\s+"
    rf"(?P<hi>{_NUMBER})\b(?(leading)|\s+(?P<trailing>{_METRIC})\b)",
    re.IGNORECASE,
)
_SUFFIX = re.compile(
    rf"(?<![\w.,+-])(?P<number>{_NUMBER})\s+(?P<metric>{_METRIC})\s+"
    r"(?:or|o)\s+(?:(?P<ge>more|higher|m[aá]s)|(?:less|fewer|lower|menos))\b",
    re.IGNORECASE,
)
_ZERO = re.compile(
    r"\b(?:(?:(?:exactly|exactamente)\s+)?(?:zero|cero|0)[\s-]+(?:clicks?|clics?)|"
    r"(?:no|without)\s+clicks?|sin\s+clics?|"
    r"ni\s+un\s+(?:solo\s+)?clic|not\s+(?:even\s+)?(?:one|a single)\s+click|"
    r"no\s+(?:recibieron|tienen|registraron|obtuvieron)\s+(?:(?:ning[uú]n|ningunos)\s+)?clics?)\b",
    re.IGNORECASE,
)
_POSSESSION = (
    r"(?:have|has|received|recorded|tienen?|recibieron|registraron|obtuvieron)"
)
_POSITIVE = re.compile(rf"\b{_POSSESSION}\s+(?P<metric>{_METRIC})\b", re.IGNORECASE)
_POSSESSION_GAP = re.compile(rf"\s+{_POSSESSION}\s+", re.IGNORECASE)
_METRIC_CONTINUES = re.compile(
    r"^\s*(?:\d|[=<>≤≥≠!]|(?:at|under|over|more|less|fewer|entre|mayor|menor|mayores|menores|"
    r"al menos|como m[íi]nimo|como m[áa]ximo|por d[íi]a|per day)\b)",
    re.IGNORECASE,
)
_BARE_COUNT = re.compile(
    rf"\b(?:with|con|received|recibieron|tienen)\s+(?P<number>{_NUMBER})\s+"
    rf"(?P<metric>{_METRIC})\b",
    re.IGNORECASE,
)
_NUMBER_WITH_METRIC = re.compile(
    rf"(?<!\w)[+-]?\d+(?:[.,]\d+)*\s+(?:{_METRIC})\b|"
    rf"\b(?:{_METRIC})\s*(?:[=<>≤≥≠!]+|:)\s*[+-]?\d",
    re.IGNORECASE,
)
_LITERAL = rf"(?:{_QUOTED_VALUE}|https?://[^\s<>\"'«»“”‘’`]+|[^\s,;!?()\"'«»“”‘’`]*[/][^\s,;!?()\"'«»“”‘’`]*)"
_URL_NOUN = (
    r"(?:urls?|paths?|rutas?|direcci[oó]n|direcciones|addresses?|enlaces?|links?)"
)
_URL_SUBJECT = re.compile(
    rf"\b{_URL_NOUN}(?:\s+(?:that|which|must|should|que|debe[n]?))*\s*$",
    re.IGNORECASE,
)
_PAGE_SUBJECT = re.compile(
    r"\b(?:pages?|p[aá]ginas?)(?:\s+(?:observad[ao]s?|registrad[ao]s?|that|which|que|must|debe[n]?))*\s*$",
    re.IGNORECASE,
)
_URL_SORT_KEY = re.compile(
    rf"\b(?:by|por|seg[uú]n)\s+(?:(?:the|la|las|el|los)\s+)?{_URL_NOUN}\b",
    re.IGNORECASE,
)
_URL_LOCATION = (
    rf"(?:in\s+(?:(?:the|its|their)\s+)?{_URL_NOUN}"
    rf"|en\s+(?:(?:la|las|su|sus)\s+)?{_URL_NOUN})\b"
)
_URL_SUFFIX = re.compile(rf"^\s+{_URL_LOCATION}", re.IGNORECASE)
_PLAIN_END = re.compile(
    rf"^\s*(?:$|[.,;!?)]|\b(?:and|or|nor|but|y|o|ni|pero)\b|{_URL_LOCATION})",
    re.IGNORECASE,
)
_URL_CONTINUATION = re.compile(
    r"\s*,?\s*(?:and|or|nor|but|y|e|o|u|ni|pero)\s+", re.IGNORECASE
)
_UNSUPPORTED_URL_OPERATOR = (
    r"(?:(?:do(?:es)? not|not|no)\s+)?"
    r"(?:starts? with|ends? with|empieza[n]? por|termina[n]? en|regex)"
)
_UNSUPPORTED_URL_TEST = re.compile(_UNSUPPORTED_URL_OPERATOR, re.IGNORECASE)
_URL_FILTER = re.compile(
    r"\b(?P<operator>(?:(?:do(?:es)? not|doesn.t)\s+(?:contain|include)|"
    r"not (?:containing|including)|no (?:contiene[n]?|incluye[n]?))|"
    r"without|sin|except(?: for)?|salvo|excepto|exclud(?:e[sd]?|ing)|exclu(?:ye[n]?|ir|yendo)|"
    r"(?:exact (?:page|url|address)|(?:url|p[aá]gina|direcci[oó]n) exacta)(?:\s+(?:is|es)\b)?\s*:?|"
    r"equals?|es igual a|matches?|matching|coincide[n]? con|"
    r"contain(?:s|ing)?|contien(?:e[n]?|en)|contener|"
    r"include[sd]?|including|incluye[n]?|"
    rf"{_UNSUPPORTED_URL_OPERATOR}|"
    r"(?:with|con)\s+(?:(?:the|el|la)\s+)?(?:literal\s+)?(?:text|texto|string|cadena|substring|fragmento))"
    r"\s+(?:(?:the|el|la|literal(?:ly|mente)?|text|texto|substring|fragmento|either|both|ambos)\s+)*"
    rf"(?P<value>{_LITERAL}|[\w%][\w.%~+-]*)",
    re.IGNORECASE,
)
_AFTER_URL = re.compile(
    rf"\b(?:with|con|containing|contiene[n]?)\s+(?P<value>{_QUOTED_VALUE})\s+{_URL_LOCATION}",
    re.IGNORECASE,
)
_NEXT_LITERAL = re.compile(
    r"\s+(?:and|or|nor|y|o|ni|e|u)\s+(?P<negative>not\s+|no\s+)?"
    rf"(?P<value>{_LITERAL}|[\w%][\w.%~+-]*)",
    re.IGNORECASE,
)
_NEGATIVE = re.compile(
    r"^(?:do(?:es)? not|doesn.t|not |no |without|sin|except|salvo|exclu)", re.IGNORECASE
)
_EXACT = re.compile(r"(?:\bexacta?\b|\bequals?\b|es igual a)", re.IGNORECASE)
_CONNECTOR = re.compile(r"\b(?:and|or|but|nor|pero|y|e|o|u|ni)\b|[()]", re.IGNORECASE)
_AND_CUE = re.compile(
    r"[,:;]|\b(?:with|requiring|having|where|whose|except|excluding|con|que|cuy[oa]s?|"
    r"siempre que|adem[aá]s|salvo|excepto|excluyendo)\b",
    re.IGNORECASE,
)
_GLOBAL = re.compile(
    r"\b(?:(?:in|for|across)\s+(?:either|both|each|all)\s+(?:groups?|branches|alternatives)|"
    r"(?:en|para)\s+(?:ambos|cada|todos los|todas las)\s+(?:grupos?|ramas?|alternativas?))\b",
    re.IGNORECASE,
)
_OR = {"or", "o", "u"}
_LITERAL_FIELDS = {"url_all", "url_none", "exact_keys", "exclude_keys"}
_BOUNDS = {"min_clicks", "max_clicks", "min_impressions", "max_impressions"}
_QUERY_SCOPE = re.compile(
    r"\b(?:queries?|search terms?|search queries|consultas|t[eé]rminos? de b[uú]squeda)\b",
    re.IGNORECASE,
)
_PAGE_SCOPE = re.compile(r"\b(?:pages?|p[aá]ginas?)\b", re.IGNORECASE)
_MAX_COUNT = 2**53 - 1

Clause = dict[str, int | list[str]]


class PopulationIntentError(ValueError):
    """The question does not establish a safe, executable set of filters."""


@dataclass(frozen=True)
class _Atom:
    start: int
    end: int
    alternatives: list[Clause]
    exclusion_list: bool = False


def small_count(value: str) -> int:
    """Decode a bounded decimal or a supported cardinal word."""
    return int(value) if value.isdecimal() else _SMALL_COUNTS[value.casefold()]


def _bound(metric: str, op: str, n: int) -> list[Clause]:
    name = (
        "clicks" if metric.casefold().startswith(("click", "clic")) else "impressions"
    )
    lower, upper = f"min_{name}", f"max_{name}"
    if n > _MAX_COUNT:
        raise PopulationIntentError("population_ambiguous")
    if op == "ne":
        return [{upper: n - 1}, {lower: n + 1}]
    if op in ("ge", "gt"):
        return [{lower: n + (op == "gt")}]
    if op in ("le", "lt"):
        return [{upper: n - (op == "lt")}]
    return [{lower: n, upper: n}]


def _mask(text: str, spans: list[tuple[int, int]]) -> str:
    masked = list(text)
    for start, end in spans:
        masked[start:end] = " " * (end - start)
    return "".join(masked)


def _metric_atoms(question: str) -> list[_Atom]:
    text = _mask(
        question,
        [m.span() for m in _URL_TOKEN.finditer(question)]
        + [m.span() for m in re.finditer(_QUOTED_VALUE, question)],
    )
    atoms: list[_Atom] = []
    for match in _BETWEEN.finditer(text):
        metric = match["leading"] or match["trailing"]
        bounds = _bound(metric, "ge", small_count(match["lo"]))[0]
        bounds.update(_bound(metric, "le", small_count(match["hi"]))[0])
        atoms.append(_Atom(*match.span(), [bounds]))
    for pattern in (_THRESHOLD, _SUFFIX, _ZERO, _BARE_COUNT):
        unparsed = _mask(text, [(atom.start, atom.end) for atom in atoms])
        for match in pattern.finditer(unparsed):
            if pattern is _THRESHOLD:
                operator = next(name for name in _OPERATORS if match[name] is not None)
                bounds = _bound(
                    match["leading"] or match["trailing"],
                    operator,
                    small_count(match["number"]),
                )
            elif pattern is _ZERO:
                bounds = [{"max_clicks": 0}]
            else:
                operator = (
                    "eq" if pattern is _BARE_COUNT else "ge" if match["ge"] else "le"
                )
                bounds = _bound(match["metric"], operator, small_count(match["number"]))
            atoms.append(_Atom(*match.span(), bounds))
    unparsed = _mask(text, [(atom.start, atom.end) for atom in atoms])
    if _NUMBER_WITH_METRIC.search(unparsed):
        raise PopulationIntentError("population_ambiguous")
    for match in _POSITIVE.finditer(unparsed):
        if not _METRIC_CONTINUES.match(text[match.end() :]) and not re.search(
            r"\b(?:no|not|never|nunca|ni)\s*$", text[: match.start()], re.IGNORECASE
        ):
            atoms.append(_Atom(*match.span(), _bound(match["metric"], "ge", 1)))
    unparsed = _mask(text, [(atom.start, atom.end) for atom in atoms])
    if any(
        re.match(
            rf"\s+(?:and|or|y|o)\s+(?:{_METRIC})\b",
            unparsed[atom.end :],
            re.IGNORECASE,
        )
        for atom in atoms
    ):
        raise PopulationIntentError("population_ambiguous")
    return atoms


def _url_atom(
    question: str,
    start: int,
    end: int,
    value: str,
    operator: str,
    *,
    inherited: bool = False,
    negated: bool = False,
) -> _Atom:
    quoted = value[0] in "\"'«“‘`"
    value = value[1:-1] if quoted else value
    absolute = value.lower().startswith(("http://", "https://"))
    exact = bool(_EXACT.search(operator)) or (
        absolute
        and operator.casefold().startswith(
            ("exclu", "except", "salvo", "match", "coincid")
        )
    )
    negative = negated or bool(_NEGATIVE.search(operator))
    if exact:
        value = exact_url_literal(question, value)
        if value is None:
            raise PopulationIntentError("population_ambiguous")
    elif not quoted and not absolute:
        value = value.rstrip(".,;:!?")
    if not value or not date_is_url_literal(question, value):
        raise PopulationIntentError("population_ambiguous")
    field = (
        ("exclude_keys" if exact else "url_none")
        if negative
        else ("exact_keys" if exact else "url_all")
    )
    return _Atom(
        start,
        end,
        [{field: [value]}],
        exclusion_list=inherited and negative and not negated,
    )


def _url_atoms(question: str) -> list[_Atom]:
    atoms: list[_Atom] = []
    context = _mask(
        question,
        [match.span() for match in _URL_SORT_KEY.finditer(question)]
        + [match.span() for match in _URL_TOKEN.finditer(question)]
        + [match.span() for match in re.finditer(_QUOTED_VALUE, question)],
    )
    consumed = 0
    for match in _URL_FILTER.finditer(question):
        # A bare zero-click phrase is a metric condition. Quotes delimit URL text.
        if match.start() < consumed or _ZERO.match(question, match.start()):
            continue
        operator = match["operator"]
        prefix = context[: match.start()]
        value = match["value"]
        end = match.end()
        following_values: list[re.Match[str]] = []
        while following := _NEXT_LITERAL.match(question, end):
            term = following["value"]
            if not re.fullmatch(_LITERAL, term, re.IGNORECASE) and (
                re.fullmatch(_METRIC, term, re.IGNORECASE)
                or not _PLAIN_END.match(question[following.end() :])
            ):
                break
            following_values.append(following)
            end = following.end()
        coordinated = atoms and _URL_CONTINUATION.fullmatch(
            context[consumed : match.start()]
        )
        path_for_page = "/" in value and (
            _PAGE_SUBJECT.search(prefix) or _EXACT.search(operator)
        )
        if not (
            _URL_SUBJECT.search(prefix)
            or _URL_SUFFIX.match(question[end:])
            or coordinated
            or path_for_page
        ):
            continue
        if _UNSUPPORTED_URL_TEST.fullmatch(operator) or (
            not re.fullmatch(_LITERAL, value, re.IGNORECASE)
            and not _PLAIN_END.match(question[match.end() :])
        ):
            raise PopulationIntentError("population_ambiguous")
        consumed = end
        atoms.append(_url_atom(question, match.start(), match.end(), value, operator))
        for following in following_values:
            start, stop = following.span("value")
            negated = following["negative"] is not None
            if negated:
                start = following.start("negative")
            atoms.append(
                _url_atom(
                    question,
                    start,
                    stop,
                    following["value"],
                    operator,
                    inherited=True,
                    negated=negated,
                )
            )
    for match in _AFTER_URL.finditer(question):
        if not any(
            atom.start < match.end() and match.start() < atom.end for atom in atoms
        ):
            atoms.append(_url_atom(question, *match.span(), match["value"], "contains"))
    return atoms


def _and(left: list[Clause], right: list[Clause]) -> list[Clause]:
    if len(left) * len(right) > MAX_CLAUSES:
        raise PopulationIntentError("population_ambiguous")
    result: list[Clause] = []
    for a, b in product(left, right):
        clause = a.copy()
        for key, value in b.items():
            earlier = clause.get(key)
            if earlier is None:
                clause[key] = value
            elif isinstance(earlier, list) and isinstance(value, list):
                clause[key] = sorted(set(earlier + value))
            elif isinstance(earlier, int) and isinstance(value, int):
                clause[key] = (max if key.startswith("min_") else min)(earlier, value)
        result.append(clause)
    return result


def _possible(clause: Clause) -> bool:
    for metric in ("clicks", "impressions"):
        if (
            not 0
            <= clause.get(f"min_{metric}", 0)
            <= clause.get(f"max_{metric}", _MAX_COUNT)
            <= _MAX_COUNT
        ):
            return False
    exact = clause.get("exact_keys", [])
    included = {value.casefold() for value in clause.get("url_all", [])}
    excluded = {value.casefold() for value in clause.get("url_none", [])}
    return len(exact) <= 1 and not (
        included & excluded
        or set(exact) & set(clause.get("exclude_keys", []))
        or exact
        and (
            any(value not in exact[0].casefold() for value in included)
            or any(value in exact[0].casefold() for value in excluded)
        )
    )


def _evaluate_tokens(tokens: list[str | _Atom]) -> list[Clause]:
    groups: list[tuple[list[Clause], str | None]] = []
    clauses: list[Clause] = []
    op = None
    needs_value = True
    for token in tokens:
        if token == "(" and needs_value:
            groups.append((clauses, op))
            clauses, op = [], None
            continue
        if token == ")" and not needs_value and groups:
            current, (clauses, op) = clauses, groups.pop()
        elif isinstance(token, _Atom) and needs_value:
            current = token.alternatives
        elif token in ("and", "or") and not needs_value and op in (None, token):
            op, needs_value = token, True
            continue
        else:
            raise PopulationIntentError("population_ambiguous")
        clauses = _and(clauses, current) if op == "and" else clauses + current
        if len(clauses) > MAX_CLAUSES:
            raise PopulationIntentError("population_ambiguous")
        needs_value = False
    if needs_value or groups:
        raise PopulationIntentError("population_ambiguous")
    return clauses


def _expression(
    question: str, atoms: list[_Atom], *, coordinated_list: bool = False
) -> list[Clause]:
    prefix = re.search(
        r"(?:\(\s*(?:(?:the|la|el|urls?|paths?|rutas?|pages?|p[aá]ginas?)\s+)*)+$",
        question[: atoms[0].start],
        re.IGNORECASE,
    )
    tokens: list[str | _Atom] = ["("] * prefix[0].count("(") if prefix else []
    gaps = [question[left.end : right.start] for left, right in pairwise(atoms)]
    list_or = (
        coordinated_list
        and len(gaps) >= 2
        and all(re.fullmatch(r"\s*,\s*", gap) for gap in gaps[:-1])
        and re.fullmatch(r"\s*,?\s*(?:or|o|u)\s*", gaps[-1], re.IGNORECASE)
        and all(atom.alternatives[0].keys() == {"url_all"} for atom in atoms)
    )
    for previous, atom, gap in zip(atoms, atoms[1:], gaps, strict=False):
        tokens.append(previous)
        connectors = [match[0].casefold() for match in _CONNECTOR.finditer(gap)]
        logic = [item for item in connectors if item not in "()"]
        follows_url = (
            previous.alternatives[0].keys() <= _LITERAL_FIELDS
            and atom.alternatives[0].keys() <= _BOUNDS
            and _POSSESSION_GAP.fullmatch(gap)
        )
        if not logic and (_AND_CUE.search(gap) or not gap.strip() or follows_url):
            at = connectors.index("(") if "(" in connectors else len(connectors)
            connectors.insert(at, "or" if list_or else "and")
        elif len(logic) != 1:
            raise PopulationIntentError("population_ambiguous")
        tokens.extend(
            item
            if item in "()"
            else "or"
            if item in _OR and not atom.exclusion_list
            else "and"
            for item in connectors
        )
    tokens.append(atoms[-1])
    suffix = re.match(r"(?:\s*\))+", question[atoms[-1].end :])
    if suffix:
        tokens.extend(")" for _ in range(suffix[0].count(")")))
    return _evaluate_tokens(tokens)


def _shared_metric_tail(question: str, atoms: list[_Atom]) -> int | None:
    """Bind a comma-separated restriction on the full cohort of URL alternatives."""
    for pos, (left, right) in enumerate(pairwise(atoms), start=1):
        gap = question[left.end : right.start]
        if not (
            re.match(r"\s*,\s*(?:and|y|e|plus|adem[aá]s)\b", gap, re.IGNORECASE)
            and all(a.alternatives[0].keys() <= _LITERAL_FIELDS for a in atoms[:pos])
            and all(a.alternatives[0].keys() <= _BOUNDS for a in atoms[pos:])
        ):
            continue
        prefix = question[atoms[0].end : left.start]
        if re.search(r"\b(?:or|o|u)\b", prefix, re.IGNORECASE):
            return pos
    return None


def explicit_population(question: str) -> list[Clause] | None:
    """Parse supported explicit filters, independent of the model's candidate."""
    atoms = sorted(
        [*_metric_atoms(question), *_url_atoms(question)], key=lambda atom: atom.start
    )
    if not atoms:
        return None
    if (
        len(atoms) > MAX_CLAUSES * MAX_TERMS
        or any(a.end > b.start for a, b in pairwise(atoms))
        or any(
            re.search(
                r"\b(?:not|no|neither)\s+(?:\(\s*)?(?:(?:the|la|el|url|path|ruta)\s+)*$",
                question[: atom.start],
                re.IGNORECASE,
            )
            for atom in atoms
        )
    ):
        raise PopulationIntentError("population_ambiguous")
    split = _shared_metric_tail(question, atoms)
    if split is not None:
        clauses = _and(
            _expression(question, atoms[:split]), _expression(question, atoms[split:])
        )
    elif len(atoms) > 1 and _GLOBAL.search(question[atoms[-1].end :]):
        global_atom = atoms[-1]
        gap = question[atoms[-2].end : global_atom.start]
        if any(match[0].casefold() in _OR for match in _CONNECTOR.finditer(gap)):
            raise PopulationIntentError("population_ambiguous")
        clauses = _and(_expression(question, atoms[:-1]), global_atom.alternatives)
    else:
        clauses = _expression(question, atoms)
    possible = [clause for clause in clauses if _possible(clause)]
    if not possible:
        raise PopulationIntentError("population_contradictory")
    return possible


def query_metric_scope(question: str) -> bool:
    """Return whether an explicit traffic threshold describes query aggregates."""
    prose = _mask(
        question,
        [m.span() for m in _URL_TOKEN.finditer(question)]
        + [m.span() for m in re.finditer(_QUOTED_VALUE, question)],
    )
    for atom in _metric_atoms(question):
        if not any(clause.keys() & _BOUNDS for clause in atom.alternatives):
            continue
        nearby = prose[max(0, atom.start - 100) : min(len(prose), atom.end + 60)]
        suffix = re.match(
            r"\s+(?:per|por)\s+(?:(?:cada|each)\s+)?(?P<entity>[\w ]+)",
            prose[atom.end :],
            re.IGNORECASE,
        )
        if suffix and _PAGE_SCOPE.match(suffix["entity"]):
            continue
        if suffix and _QUERY_SCOPE.match(suffix["entity"]):
            return True
        if _QUERY_SCOPE.search(nearby) and not _PAGE_SCOPE.search(nearby):
            return True
    return False


def filter_group_clarification(question: str) -> str | None:
    """Request grouping when mixed Boolean connectors cannot be resolved."""
    prose = unquoted_prose(question)
    operators = {match[0].casefold() for match in _CONNECTOR.finditer(prose)}
    if not operators & _OR:
        return None
    mixed = bool(operators & {"and", "y", "e"} or _AND_CUE.search(prose))
    if not mixed:
        return None
    try:
        filters = explicit_population(question)
    except PopulationIntentError as exc:
        unresolved = str(exc) == "population_ambiguous"
    else:
        unresolved = (
            bool(filters)
            and all(group.keys() <= _BOUNDS for group in filters)
            and bool(re.search(rf"\b{_URL_NOUN}\b", prose, re.IGNORECASE))
            and bool(
                re.search(
                    rf"{_QUOTED_VALUE}\s+(?:or|o|u)\s+{_QUOTED_VALUE}",
                    question,
                    re.IGNORECASE,
                )
            )
        )
    if not unresolved:
        return None
    if operators & {"y", "e", "o", "u"}:
        return (
            "¿Qué filtros deben cumplirse juntos y cuáles forman grupos alternativos?"
        )
    return "Which filters must apply together, and which belong to alternative groups?"


def reconcile_population(
    question: str, proposed: list[Clause], expected: list[Clause] | None
) -> list[Clause]:
    """Change the explicit part only when the rest retains its logical scope."""
    if expected is None:
        if any(clause.keys() & _BOUNDS for clause in proposed):
            raise PopulationIntentError("population_ambiguous")
        return proposed
    fields = {key for clause in expected for key in clause}
    covered = fields | (_BOUNDS if fields & _BOUNDS else set())
    covered |= _LITERAL_FIELDS if fields & _LITERAL_FIELDS else set()
    if fields & _LITERAL_FIELDS:
        explicit = {
            value
            for clause in expected
            for key, values in clause.items()
            if key in _LITERAL_FIELDS
            for value in values
        }
        for mention in _URL_TOKEN.finditer(question):
            exact = exact_url_literal(question, mention[0])
            if exact not in explicit and mention[0] not in explicit:
                raise PopulationIntentError("population_ambiguous")
    if any((clause.keys() & _BOUNDS) - covered for clause in proposed):
        raise PopulationIntentError("population_ambiguous")
    extra = [
        {key: value for key, value in group.items() if key not in covered}
        for group in proposed
    ]
    if any(group != extra[0] for group in extra):
        raise PopulationIntentError("population_ambiguous")
    if extra[0] and re.search(r"\b(?:or|o|u|nor|ni)\b", question, re.IGNORECASE):
        raise PopulationIntentError("population_ambiguous")
    return [{**extra[0], **clause} for clause in expected]
