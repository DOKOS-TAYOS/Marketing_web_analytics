"""Administrator-owned AI profiles. Secrets are process-environment only."""

import os
import re
from urllib.parse import urlsplit
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from .usage import MAX_NANOS, Rates

REASONING_EFFORTS = frozenset({"none", "minimal", "low", "medium", "high", "xhigh", "max"})
MAX_OUTPUT_TOKENS = 32768
MAX_CLASSIFICATION_BATCH_SIZE = 48


@dataclass(frozen=True)
class LocalLaunch:
    """Trusted administrator settings for an application-owned WSL server."""
    distribution: str | None
    executable: str
    model_path: str | None
    hf_repo: str | None
    context_size: int
    gpu_layers: int
    threads: int
    startup_timeout_seconds: int
    idle_timeout_seconds: int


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
    launch: LocalLaunch | None = None
    reasoning_effort: str | None = None
    classification_batch_size: int = 12
    classification_max_output_tokens: int | None = None


@dataclass(frozen=True)
class AIConfig:
    state_directory: Path
    profiles: tuple[Profile, ...]
    monthly_limit: int
    per_call_limit: int
    cache: bool
    agent_budget_nanos: int | None = None
    agent_max_calls: int = 12
    agent_timeout_seconds: int = 300


def _integer(value: object, minimum: int, maximum: int) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError("Invalid AI integer configuration")
    return value


def _string(value: object) -> str:
    if (not isinstance(value, str) or not 1 <= len(value) <= 256
            or any(ord(char) < 33 or ord(char) == 127 for char in value)):
        raise ValueError("Invalid AI model, revision or endpoint")
    return value


def _launch_text(value: object) -> str:
    if (not isinstance(value, str) or not 1 <= len(value) <= 4096
            or value != value.strip() or any(ord(c) < 32 or ord(c) == 127 for c in value)):
        raise ValueError("Invalid local launch setting")
    return value


def _local_launch(value: object, endpoint: str, model: str, api_key: str) -> LocalLaunch:
    allowed = {"backend", "distribution", "executable", "model_path", "hf_repo",
               "context_size", "gpu_layers", "threads", "startup_timeout_seconds",
               "idle_timeout_seconds"}
    if not isinstance(value, dict) or set(value) - allowed or value.get("backend") != "wsl":
        raise ValueError("Managed local inference requires backend=wsl")
    parts = urlsplit(endpoint)
    if (parts.scheme != "http" or parts.hostname != "127.0.0.1" or parts.port is None
            or parts.netloc != f"127.0.0.1:{parts.port}" or parts.path.rstrip("/") != "/v1"
            or parts.query or parts.fragment or api_key or "," in model):
        raise ValueError("Managed WSL requires a dedicated loopback endpoint and generated authentication")
    distribution = _launch_text(value["distribution"]) if "distribution" in value else None
    if distribution is not None and distribution.startswith("-"):
        raise ValueError("Invalid WSL distribution")
    executable = _launch_text(value.get("executable", "llama-server"))
    if executable != "llama-server" and not executable.startswith("/"):
        raise ValueError("Use llama-server or an absolute Linux executable path")
    model_path = _launch_text(value["model_path"]) if "model_path" in value else None
    hf_repo = _launch_text(value["hf_repo"]) if "hf_repo" in value else None
    if (model_path is None) == (hf_repo is None):
        raise ValueError("Configure exactly one GGUF path or Hugging Face repository")
    if model_path is not None and not (model_path.startswith("/") and model_path.lower().endswith(".gguf")):
        raise ValueError("Use an absolute WSL GGUF path")
    if hf_repo is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*(?::[A-Za-z0-9_.-]+)?", hf_repo):
        raise ValueError("Invalid Hugging Face repository")
    return LocalLaunch(
        distribution, executable, model_path, hf_repo,
        _integer(value.get("context_size", 16384), 512, 262144),
        _integer(value.get("gpu_layers", 99), 0, 999),
        _integer(value.get("threads", 4), 1, 128),
        _integer(value.get("startup_timeout_seconds", 600), 5, 1800),
        _integer(value.get("idle_timeout_seconds", 300), 5, 86400),
    )


def load_ai_config(value: object, config_directory: Path) -> AIConfig:
    if not isinstance(value, dict):
        raise ValueError("Invalid ai table")
    required = {"state_directory", "monthly_budget_nanos", "per_call_budget_nanos", "cache"}
    allowed = required | {"openai", "llama_cpp", "agent_budget_nanos",
                          "agent_max_calls", "agent_timeout_seconds"}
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
    agent_budget = (_integer(value["agent_budget_nanos"], 0, monthly)
                    if "agent_budget_nanos" in value else None)
    agent_calls = _integer(value.get("agent_max_calls", 12), 2, 24)
    agent_timeout = _integer(value.get("agent_timeout_seconds", 300), 30, 600)
    profiles = []
    common = {"model", "revision", "max_output_tokens", "timeout_seconds"}
    for kind in ("openai", "llama_cpp"):
        if kind not in value:
            continue
        entry = value[kind]
        extra = ({"input_rate", "output_rate", "cached_input_rate", "reasoning_effort"} if kind == "openai"
                 else {"base_url", "ca_file", "launch"})
        needed = common | ({"input_rate", "output_rate"} if kind == "openai" else {"base_url"})
        optional = {"classification_batch_size", "classification_max_output_tokens"}
        if not isinstance(entry, dict) or not needed <= set(entry) <= common | extra | optional:
            raise ValueError("Invalid AI profile keys")
        model, revision = _string(entry["model"]), _string(entry["revision"])
        output = _integer(entry["max_output_tokens"], 1, MAX_OUTPUT_TOKENS)
        timeout = _integer(entry["timeout_seconds"], 1, 600)
        classification_batch = _integer(entry.get("classification_batch_size", 12),
                                        1, MAX_CLASSIFICATION_BATCH_SIZE)
        classification_output = (_integer(entry["classification_max_output_tokens"], 1, output)
                                 if "classification_max_output_tokens" in entry else None)
        rates = None
        ca_file = None
        launch = None
        effort = None
        if kind == "openai":
            if "reasoning_effort" in entry:
                effort = entry["reasoning_effort"]
                if not isinstance(effort, str) or effort not in REASONING_EFFORTS:
                    raise ValueError("Invalid OpenAI reasoning effort")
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
            if "launch" in entry:
                launch = _local_launch(entry["launch"], endpoint, model, key)
        profiles.append(Profile(kind, model, revision, endpoint, key, output, timeout, rates,
                                ca_file, launch, effort, classification_batch, classification_output))
    return AIConfig(root, tuple(profiles), monthly, per_call, value["cache"],
                    agent_budget, agent_calls, agent_timeout)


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
