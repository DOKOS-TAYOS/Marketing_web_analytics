"""Conservative URL admission rules; never rewrite a discovered URL."""

import re
from dataclasses import dataclass
from urllib.parse import unquote_plus, urlsplit

from .network import NetworkPolicy


def _prefixes(values: tuple[str, ...]) -> None:
    if not isinstance(values, tuple) or len(values) > 128:
        raise ValueError("Expected at most 128 route prefixes")
    for value in values:
        if (not isinstance(value, str) or not re.fullmatch(r"/[A-Za-z0-9_./~-]*", value)
                or "//" in value or any(part in (".", "..") for part in value.split("/"))):
            raise ValueError("Route prefixes must be unambiguous ASCII paths")


def _matches(path: str, prefix: str) -> bool:
    prefix = prefix.rstrip("/")
    return path == prefix or path.startswith(prefix + "/")


@dataclass(frozen=True)
class Scope:
    additional_hosts: tuple[str, ...] = ()
    include_paths: tuple[str, ...] = ()
    exclude_paths: tuple[str, ...] = ()
    exclude_query_parameters: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _prefixes(self.include_paths)
        _prefixes(self.exclude_paths)
        values = self.exclude_query_parameters
        if not isinstance(values, tuple) or len(values) > 128 or any(
            not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_.~-]+", value)
            for value in values
        ):
            raise ValueError("Expected explicit query parameter names")

    def policy(self, seed: str) -> NetworkPolicy:
        return NetworkPolicy(seed, self.additional_hosts)

    def allows(self, policy: NetworkPolicy, url: str) -> bool:
        try:
            target = urlsplit(policy.validate_url(url))
        except ValueError:
            return False
        # Never change scheme implicitly. Each admitted origin has its own robots.
        if target.scheme != urlsplit(policy.start_url).scheme:
            return False
        path = target.path
        # Reject ambiguous path traversal even without optional route filters.
        if re.search(r"%(?:2f|5c|25|00)", path, re.IGNORECASE):
            return False
        dot_path = re.sub(r"%2e", ".", path, flags=re.IGNORECASE)
        if any(part in (".", "..") for part in dot_path.split("/")):
            return False
        if self.include_paths or self.exclude_paths:
            # Encoded or ambiguous routes cannot safely be classified across servers.
            if "%" in path or ";" in path or "//" in path or any(
                part in (".", "..") for part in path.split("/")
            ):
                return False
            if self.include_paths and not any(_matches(path, p) for p in self.include_paths):
                return False
            if any(_matches(path, p) for p in self.exclude_paths):
                return False
        if self.exclude_query_parameters:
            # Filter, never strip or merge tracking variants. Names are case-sensitive.
            for field in re.split("[&;]", target.query):
                name = unquote_plus(field.partition("=")[0])
                if name in self.exclude_query_parameters:
                    return False
        return True
