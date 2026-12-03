"""Conservative cloud input guard; not anonymization or comprehensive DLP."""

import re

# Reject recognizable identifiers rather than altering exact-match SEO terms.
# These intentionally conservative patterns can reject legitimate queries.
_PATTERNS = (
    re.compile(r"\b[^\s@]+@[^\s@]+\.[^\s@]+\b"),
    re.compile(r"\b(?:[0-9]{8}|[XYZ][0-9]{7})[- ]?[A-Z]\b", re.I),
    re.compile(r"\b[A-Z]{2}[0-9]{2}(?:[ -]?[A-Z0-9]){11,30}\b", re.I),
    re.compile(r"(?<!\w)(?:\+?\d[ .()-]?){9,15}(?!\w)"),
    re.compile(r"\b(?:sk-[A-Za-z0-9_-]{12,}|Bearer\s+\S+)", re.I),
    re.compile(r"https?://[^/\s]+:[^/\s]+@", re.I),
)


def check_cloud_text(value: str) -> None:
    """Fail closed for recognizable sensitive strings; consent is still required."""
    if any(pattern.search(value) for pattern in _PATTERNS):
        raise ValueError("Recognizable sensitive identifier; remove it or use local inference")
