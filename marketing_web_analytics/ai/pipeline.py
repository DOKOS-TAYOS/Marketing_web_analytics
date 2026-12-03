"""Provider-neutral structured inference with a mandatory cloud budget gate."""

import hashlib
import json
from dataclasses import dataclass
from collections.abc import Callable

from pydantic import BaseModel

from .cache import InferenceCache
from .providers import StructuredProvider, StructuredRequest, Usage
from .usage import Rates, UsageLedger


@dataclass(frozen=True)
class InferenceResult:
    value: BaseModel
    usage: Usage
    cached: bool
    cost_nanos: int | None


@dataclass(frozen=True)
class InferenceEngine:
    provider: StructuredProvider
    model: str
    revision: str
    cache: InferenceCache | None = None
    ledger: UsageLedger | None = None
    rates: Rates | None = None
    monthly_limit: int = 0
    per_call_limit: int = 0

    def run(self, request: StructuredRequest, *, scope: str,
            cloud_allowed: bool = False,
            validate: Callable[[BaseModel], None] | None = None) -> InferenceResult:
        cloud = self.provider.kind == "openai"
        if cloud and (not cloud_allowed or self.ledger is None or self.rates is None):
            raise ValueError("Cloud inference requires explicit permission and budget configuration")
        # Use the exact serialized payload and explicit model revision. Scope
        # must include any task-dependent data/taxonomy revision when applicable.
        route, encoded = self.provider.encode(self.model, request)
        key = hashlib.sha256(json.dumps([
            self.provider.kind, self.provider.base_url, self.revision, scope, route,
            hashlib.sha256(encoded).hexdigest(),
        ], ensure_ascii=False).encode("utf-8")).hexdigest()
        if self.cache is not None:
            cached = self.cache.get(key)
            if cached is not None:
                try:
                    value = request.schema.model_validate_json(cached, strict=True)
                    if validate is not None:
                        validate(value)
                except ValueError:
                    pass  # Never trust a stale or damaged cached response.
                else:
                    return InferenceResult(value, Usage(0, 0, 0), True, 0)
        reservation = None
        if cloud:
            assert self.ledger is not None and self.rates is not None
            # Deliberately conservative approximation: one token per serialized
            # UTF-8 byte plus protocol overhead, and the maximum output budget.
            # Provider accounting may differ; settle actual counts when known.
            estimate = self.rates.cost(len(encoded) + 2048, self.provider.max_output_tokens)
            assert estimate is not None
            reservation = self.ledger.reserve(max(1, estimate), monthly_limit=self.monthly_limit,
                                              per_call_limit=self.per_call_limit)
        try:
            value, usage = self.provider.generate(self.model, request)
            value = request.schema.model_validate(value.model_dump(), strict=True)
        except Exception:
            if reservation is not None:
                assert self.ledger is not None
                self.ledger.settle(reservation, None)
            raise
        cost = 0
        if reservation is not None:
            assert self.ledger is not None and self.rates is not None
            try:
                cost = self.rates.cost(usage.input_tokens, usage.output_tokens,
                                       usage.cached_input_tokens)
            except ValueError:
                cost = None
            self.ledger.settle(reservation, cost)
        if validate is not None:
            validate(value)
        if self.cache is not None:
            self.cache.put(key, value.model_dump_json())
        return InferenceResult(value, usage, False, cost)
