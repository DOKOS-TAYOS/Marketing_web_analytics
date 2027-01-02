"""Ground explicit population constraints before compiling a model proposal."""

import re
from dataclasses import dataclass
from itertools import pairwise

from ..ai.chat_scope import _QUOTED_VALUE, _URL_TOKEN
from .analytical_plan import MAX_CLAUSES, MAX_TERMS
from .population_intent import (
    _BOUNDS,
    _LITERAL_FIELDS,
    Clause,
    PopulationIntentError,
    _and,
    _Atom,
    _expression,
    _mask,
    _metric_atoms,
    _possible,
    _url_atom,
    _url_atoms,
)

_PATH = re.compile(_QUOTED_VALUE)
_URL_CONTEXT = re.compile(
    r"\b(?:url(?:s)?|path(?:s)?|address(?:es)?|rutas?|direcci[oó]n(?:es)?|"
    r"fragment(?:o)?s?)\b",
    re.IGNORECASE,
)
_INCLUDE = re.compile(
    r"\b(?:contains?|contains? the|contien[ea]n?|inclu[dy][\w]*|with|con)\b",
    re.IGNORECASE,
)
_EXCLUDE = re.compile(
    r"\b(?:without|excluding|exclude[sd]?|except|omit|leave\s+out|"
    r"sin|salvo|excepto|exclu\w*|elimin\w*|ni|neither|nor|"
    r"(?:no|not|doesn.t|does not)\s+(?:contain|include|contien\w*|tien\w*|inclu\w*))\b",
    re.IGNORECASE,
)
_CHOICE = re.compile(r"\b(?:or|o|u)\b", re.IGNORECASE)
_NEGATION = re.compile(r"\b(?:not|no|never|nunca|ni)\b", re.IGNORECASE)
_COORDINATION = re.compile(r"[\s,]*(?:(?:and|or|y|o|e|u|ni|nor)\s+)?", re.IGNORECASE)
_BOUNDARY = re.compile(r"[.!?;]|,(?=\s+\w)")
_SEPARATE = re.compile(
    r"[.!?;,:]|\b(?:but|pero|except|salvo|"
    r"(?:and|y)\s+(?:take|select|require|filter|toma|selecciona|exige|filtra))\b",
    re.IGNORECASE,
)
_PER_ENTITY = re.compile(
    r"\s+(?:in total\s+)?(?:per|por)\s+(?:(?:each|cada)\s+)?"
    r"(?P<entity>queries|query|search (?:terms?|queries)|consultas?|pages?|p[aá]ginas?)\b",
    re.IGNORECASE,
)
_QUERY = re.compile(r"\b(?:quer(?:y|ies)|search terms?|consultas?)\b", re.IGNORECASE)
_SCOPE_BREAK = re.compile(r"[,.;:!?]", re.IGNORECASE)


@dataclass(frozen=True)
class PopulationContract:
    """Source spans and normalized predicates, before model reconciliation."""

    atoms: tuple[_Atom, ...]
    pages: list[Clause] | None
    query_bounds: dict[str, int]


def _literal_atoms(question: str, prose: str) -> list[_Atom]:
    inherited = _url_atoms(question)
    supplemental: list[_Atom] = []
    previous_end = 0
    prior: str | None = None
    for token in _PATH.finditer(question):
        value = token[0][1:-1]
        if not value.startswith("/") or value.startswith("//"):
            previous_end, prior = token.end(), None
            continue
        lead = prose[previous_end : token.start()]
        related = list(_BOUNDARY.finditer(lead))
        clause = lead[related[-1].end() :] if related else lead
        context = clause + prose[token.end() : token.end() + 38]
        operator = None
        start = token.start()
        if match := _EXCLUDE.search(clause):
            operator = "without"
            start = previous_end + len(lead) - len(clause) + match.start()
        elif match := _INCLUDE.search(clause):
            operator = "contains"
            start = previous_end + len(lead) - len(clause) + match.start()
        elif prior and _COORDINATION.fullmatch(lead):
            operator = prior
        elif _URL_CONTEXT.search(context) and not _NEGATION.search(clause):
            operator = "contains"
        overlap = [
            atom
            for atom in inherited
            if atom.start < token.end() and token.start() < atom.end
        ]
        if operator and (_URL_CONTEXT.search(prose) or overlap or prior):
            inherited = [atom for atom in inherited if atom not in overlap]
            supplemental.append(
                _url_atom(
                    question,
                    start,
                    token.end(),
                    token[0],
                    operator,
                    inherited=bool(prior and _COORDINATION.fullmatch(lead)),
                )
            )
            prior = operator
        elif overlap:
            prior = None
        elif _URL_CONTEXT.search(prose):
            raise PopulationIntentError("population_ambiguous")
        previous_end = token.end()
    return [*inherited, *supplemental]


def _compose(question: str, atoms: list[_Atom]) -> list[Clause]:
    if not atoms:
        return [{}]
    if len(atoms) > MAX_CLAUSES * MAX_TERMS or any(
        a.end > b.start for a, b in pairwise(atoms)
    ):
        raise PopulationIntentError("population_ambiguous")
    # Separate sentence-level restrictions only across predicate families.
    # Within one family preserve the original logic and require grouping.
    for j, (left, right) in enumerate(pairwise(atoms), start=1):
        gap = question[left.end : right.start]
        family_change = bool(left.alternatives[0].keys() & _BOUNDS) != bool(
            right.alternatives[0].keys() & _BOUNDS
        )
        excluded_cohort = right.alternatives[0].keys() <= {
            "url_none",
            "exclude_keys",
        } and bool(_SCOPE_BREAK.search(gap))
        if (
            (family_change or excluded_cohort)
            and _SEPARATE.search(gap)
            and not _CHOICE.search(gap)
            and not re.search(r"[()]", gap)
        ):
            return _and(
                _compose(question[: right.start], atoms[:j]),
                _compose(question, atoms[j:]),
            )
    return _expression(question, atoms, coordinated_list=True)


def population_contract(question: str, *, query_scope: bool) -> PopulationContract:
    prose = _mask(
        question,
        [m.span() for m in _PATH.finditer(question)]
        + [m.span() for m in _URL_TOKEN.finditer(question)],
    )
    metric_atoms = _metric_atoms(question)
    literal_atoms = _literal_atoms(question, prose)
    query_atoms: list[_Atom] = []
    page_atoms = literal_atoms.copy()
    for atom in metric_atoms:
        owner = _PER_ENTITY.match(prose[atom.end :])
        if _QUERY.search(owner["entity"]) if owner else query_scope:
            query_atoms.append(atom)
        else:
            page_atoms.append(atom)
    all_atoms = sorted(page_atoms + query_atoms, key=lambda a: a.start)
    if (
        query_atoms
        and page_atoms
        and any(
            (left in query_atoms) != (right in query_atoms)
            and _CHOICE.search(prose[left.end : right.start])
            for left, right in pairwise(all_atoms)
        )
    ):
        raise PopulationIntentError("population_ambiguous")
    pages = _compose(question, sorted(page_atoms, key=lambda a: a.start))
    query_groups = _compose(question, sorted(query_atoms, key=lambda a: a.start))
    if len(query_groups) != 1:
        raise PopulationIntentError("population_ambiguous")
    possible = [clause for clause in pages if _possible(clause)]
    if not possible or not _possible(query_groups[0]):
        raise PopulationIntentError("population_contradictory")
    if any(
        atom.alternatives[0].keys() - (_BOUNDS | _LITERAL_FIELDS) for atom in all_atoms
    ):
        raise PopulationIntentError("population_ambiguous")
    return PopulationContract(
        tuple(all_atoms),
        possible if page_atoms else None,
        {
            f"query_{key}": val
            for key, val in query_groups[0].items()
            if isinstance(val, int)
        },
    )
