"""Compose explicitly enabled provider profiles into bounded inference engines."""

from ..telemetry import Telemetry
from .cache import InferenceCache
from .config import AIConfig, private_database
from .pipeline import InferenceEngine
from .local_server import ManagedLlama
from .providers import StructuredProvider
from .usage import UsageLedger


def build_engines(config: AIConfig, telemetry: Telemetry | None = None) -> dict[str, InferenceEngine]:
    if telemetry is None:
        telemetry = Telemetry(private_database(config.state_directory, "telemetry.sqlite"))
    cache = (InferenceCache(private_database(config.state_directory, "ai-cache.sqlite"))
             if config.cache else None)
    ledger = (UsageLedger(private_database(config.state_directory, "ai-usage.sqlite"))
              if any(p.kind == "openai" for p in config.profiles) else None)
    return {
        p.kind: InferenceEngine(
            StructuredProvider(p.kind, p.base_url, p.api_key, p.max_output_tokens,
                               p.timeout_seconds, p.ca_file,
                               managed=ManagedLlama(p.launch, p.base_url, p.model) if p.launch else None,
                               reasoning_effort=p.reasoning_effort),
            p.model, p.revision, cache, ledger if p.kind == "openai" else None,
            p.rates, config.monthly_limit, config.per_call_limit, telemetry,
            config.agent_budget_nanos, config.agent_max_calls, config.agent_timeout_seconds,
            p.classification_batch_size, p.classification_max_output_tokens,
        )
        for p in config.profiles
    }
