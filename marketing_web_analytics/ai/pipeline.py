"""Provider-neutral structured inference with a mandatory cloud budget gate."""

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic
from uuid import uuid4

from pydantic import BaseModel

from ..telemetry import Telemetry
from .cache import InferenceCache
from .providers import ProviderError, StructuredProvider, StructuredRequest, Usage
from .usage import MAX_NANOS, BudgetExceeded, Rates, UsageLedger


@dataclass(frozen=True)
class InferenceResult:
    value: BaseModel
    usage: Usage
    cached: bool
    cost_nanos: int | None


class RejectedInference(ValueError):
    """A validation rejection that keeps usage available to a bounded retry."""

    attempt: InferenceResult | None = None


@dataclass
class RunBudget:
    """Single sequential job's local admission limit; the durable ledger is authoritative."""

    limit: int
    committed: int = 0
    parent: "RunBudget | None" = None

    def __post_init__(self) -> None:
        if type(self.limit) is not int or not 0 <= self.limit <= MAX_NANOS:
            raise ValueError("Invalid job budget")

    def check(self, amount: int) -> None:
        if self.committed + amount > self.limit:
            raise BudgetExceeded("Job budget exhausted")
        if self.parent is not None:
            self.parent.check(amount)

    def hold(self, amount: int) -> None:
        self.committed += amount
        if self.parent is not None:
            self.parent.hold(amount)

    def settle(self, amount: int, actual: int | None) -> None:
        if actual is not None:
            self.committed += actual - amount
        if self.parent is not None:
            self.parent.settle(amount, actual)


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
    telemetry: Telemetry | None = None
    agent_budget_nanos: int | None = None
    agent_max_calls: int = 12
    agent_timeout_seconds: int = 300
    classification_batch_size: int = 12
    classification_max_output_tokens: int | None = None

    def run(
        self,
        request: StructuredRequest,
        *,
        scope: str,
        cloud_allowed: bool = False,
        validate: Callable[[BaseModel], None] | None = None,
        run_budget: RunBudget | None = None,
    ) -> InferenceResult:
        started = monotonic()
        attempt = uuid4().hex
        task = (
            request.name
            if request.name
            in {
                "chat_plan",
                "chat_agent",
                "compositional_plan",
                "query_labels",
                "label_batch",
                "query_label_batch",
            }
            else "other"
        )
        common = {
            "attempt_id": attempt,
            "provider": self.provider.kind,
            "model": self.model,
            "revision": self.revision,
            "task": task,
        }
        reservation = None
        estimate = 0
        called = False
        provider_ms = None
        usage = Usage(None, None)
        cost = 0 if self.provider.kind == "llama_cpp" else None
        outcome = "error"
        error = "internal"
        http_status = None
        provider_reason = None
        cloud = self.provider.kind == "openai"
        try:
            if cloud and (
                not cloud_allowed or self.ledger is None or self.rates is None
            ):
                error = "permission_or_configuration"
                raise ValueError(
                    "Cloud inference requires explicit permission and budget configuration"
                )
            route, encoded = self.provider.encode(self.model, request)
            if self.cache is not None:
                key = hashlib.sha256(
                    json.dumps(
                        [
                            self.provider.kind,
                            self.provider.base_url,
                            self.revision,
                            scope,
                            route,
                            hashlib.sha256(encoded).hexdigest(),
                        ],
                        ensure_ascii=False,
                    ).encode("utf-8")
                ).hexdigest()
                cached = self.cache.get(key)
                if cached is not None:
                    try:
                        value = request.schema.model_validate_json(cached, strict=True)
                        if validate is not None:
                            validate(value)
                    except ValueError:
                        pass
                    else:
                        outcome, error, usage, cost = (
                            "cache_hit",
                            None,
                            Usage(0, 0, 0),
                            0,
                        )
                        return InferenceResult(value, usage, True, cost)
            if cloud:
                assert self.ledger is not None and self.rates is not None
                estimate = self.rates.cost(
                    len(encoded) + 2048, self.provider.max_output_tokens
                )
                assert estimate is not None
                estimate = max(1, estimate)
                if run_budget is not None:
                    run_budget.check(estimate)
                reservation = self.ledger.reserve(
                    estimate,
                    monthly_limit=self.monthly_limit,
                    per_call_limit=self.per_call_limit,
                )
                if run_budget is not None:
                    run_budget.hold(estimate)
            if self.telemetry is not None:
                self.telemetry.emit(
                    "ai_started",
                    **common,
                    reservation_id=reservation,
                    reserved_nanos=estimate,
                    request_bytes=len(encoded),
                    input_rate=self.rates.input if self.rates else None,
                    output_rate=self.rates.output if self.rates else None,
                    cached_input_rate=self.rates.cached_input if self.rates else None,
                )
            called = True
            provider_started = monotonic()
            try:
                try:
                    value, usage = self.provider.generate(self.model, request)
                finally:
                    provider_ms = round((monotonic() - provider_started) * 1000, 2)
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
                    cost = self.rates.cost(
                        usage.input_tokens,
                        usage.output_tokens,
                        usage.cached_input_tokens,
                    )
                except ValueError:
                    cost = None
                self.ledger.settle(reservation, cost)
                if run_budget is not None:
                    run_budget.settle(estimate, cost)
            if validate is not None:
                try:
                    validate(value)
                except RejectedInference as exc:
                    exc.attempt = InferenceResult(value, usage, False, cost)
                    raise
            if self.cache is not None:
                self.cache.put(key, value.model_dump_json())
            outcome, error = "success", None
            return InferenceResult(value, usage, False, cost)
        except BudgetExceeded:
            outcome, error = "budget_denied", "budget"
            raise
        except ProviderError as exc:
            outcome, error, http_status = "provider_error", exc.code, exc.status
            provider_reason = exc.reason
            raise
        except ValueError:
            outcome = "validation_error"
            if error == "internal":
                error = "validation"
            raise
        finally:
            if self.telemetry is not None:
                self.telemetry.emit(
                    "ai_finished",
                    **common,
                    reservation_id=reservation,
                    reserved_nanos=estimate,
                    provider_called=called,
                    outcome=outcome,
                    error=error,
                    http_status=http_status,
                    provider_ms=provider_ms,
                    provider_reason=provider_reason,
                    elapsed_ms=round((monotonic() - started) * 1000, 2),
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    cached_input_tokens=usage.cached_input_tokens,
                    cost_nanos=cost,
                )
