"""Administrator-owned AI profiles. Secrets are process-environment only."""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from .usage import MAX_NANOS, Rates


@dataclass(frozen=True)
class Profile:
    kind: Literal["openai", "llama_cpp"]
    model: str
    revision: str
    base_url: str
    api_key: str = field(repr=False)
    max_output_tokens: int = 512
    timeout_seconds: int = 60
    rates: Rates | None = None
    ca_file: Path | None = None


@dataclass(frozen=True)
class AIConfig:
    state_directory: Path
    profiles: tuple[Profile, ...]
    monthly_limit: int
    per_call_limit: int
    cache: bool


def _integer(value: object, minimum: int, maximum: int) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError("Invalid AI integer configuration")
    return value


def _string(value: object) -> str:
    if (not isinstance(value, str) or not 1 <= len(value) <= 256
            or any(ord(char) < 33 or ord(char) == 127 for char in value)):
        raise ValueError("Invalid AI model, revision or endpoint")
    return value


def load_ai_config(value: object, config_directory: Path) -> AIConfig:
    if not isinstance(value, dict):
        raise ValueError("Invalid ai table")
    required = {"state_directory", "monthly_budget_nanos", "per_call_budget_nanos", "cache"}
    allowed = required | {"openai", "llama_cpp"}
    if not required <= set(value) <= allowed or type(value["cache"]) is not bool:
        raise ValueError("Invalid AI configuration keys")
    root_value = value["state_directory"]
    if not isinstance(root_value, str) or not root_value:
        raise ValueError("Invalid AI state directory")
    root = (config_directory / root_value).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("AI state directory must already exist and be private")
    monthly = _integer(value["monthly_budget_nanos"], 0, MAX_NANOS)
    per_call = _integer(value["per_call_budget_nanos"], 0, monthly)
    profiles = []
    common = {"model", "revision", "max_output_tokens", "timeout_seconds"}
    for kind in ("openai", "llama_cpp"):
        if kind not in value:
            continue
        entry = value[kind]
        extra = ({"input_rate", "output_rate", "cached_input_rate"} if kind == "openai"
                 else {"base_url", "ca_file"})
        needed = common | ({"input_rate", "output_rate"} if kind == "openai" else {"base_url"})
        if not isinstance(entry, dict) or not needed <= set(entry) <= common | extra:
            raise ValueError("Invalid AI profile keys")
        model, revision = _string(entry["model"]), _string(entry["revision"])
        output = _integer(entry["max_output_tokens"], 1, 8192)
        timeout = _integer(entry["timeout_seconds"], 1, 600)
        rates = None
        ca_file = None
        if kind == "openai":
            key = os.environ.get("OPENAI_API_KEY", "")
            if not key:
                raise ValueError("OPENAI_API_KEY required for configured OpenAI profile")
            rates = Rates(_integer(entry["input_rate"], 1, MAX_NANOS),
                          _integer(entry["output_rate"], 1, MAX_NANOS),
                          entry.get("cached_input_rate"))
            endpoint = "https://api.openai.com/v1"
        else:
            key = os.environ.get("MWA_LLAMA_API_KEY", "")
            endpoint = _string(entry["base_url"])
            if "ca_file" in entry:
                ca_value = entry["ca_file"]
                if not isinstance(ca_value, str) or not ca_value or not endpoint.startswith("https://"):
                    raise ValueError("A private CA requires an HTTPS llama.cpp endpoint")
                ca_file = (config_directory / ca_value).resolve(strict=True)
                if not ca_file.is_file() or ca_file.stat().st_size > 1024**2:
                    raise ValueError("Invalid CA certificate file")
        profiles.append(Profile(kind, model, revision, endpoint, key, output, timeout, rates, ca_file))
    if not profiles:
        raise ValueError("Configure at least one provider or omit the ai table")
    return AIConfig(root, tuple(profiles), monthly, per_call, value["cache"])


def private_database(root: Path, name: str) -> Path:
    """Create only a designated application-owned file in a trusted directory."""
    if name not in {"ai-usage.sqlite", "ai-cache.sqlite", "documents.sqlite", "query-labels.sqlite", "analysis-jobs.sqlite", "manual-labels.sqlite", "telemetry.sqlite"}:
        raise ValueError("Unexpected AI database name")
    path = root / name
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError("Invalid AI state file") from None
    else:
        os.close(fd)
    return path
