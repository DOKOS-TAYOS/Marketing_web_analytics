"""Bounded structured inference adapters.

Adapted from message-extraction-pipeline/app/providers.py (MIT); see
THIRD_PARTY_NOTICES.md. No fallback or automatic retries.
"""

import ipaddress
import json
import ssl
from pathlib import Path
from time import monotonic
from dataclasses import dataclass, field, replace
from typing import Literal, Protocol
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ValidationError

from .config import MAX_OUTPUT_TOKENS, REASONING_EFFORTS
from .local_server import LocalServerError, ManagedLlama

MAX_REQUEST_BYTES = 512 * 1024
MAX_RESPONSE_BYTES = 2 * 1024 * 1024


@dataclass(frozen=True)
class StructuredRequest:
    instructions: str
    data: dict
    schema: type[BaseModel]
    name: str


@dataclass(frozen=True)
class Usage:
    input_tokens: int | None
    output_tokens: int | None
    cached_input_tokens: int | None = None


class Provider(Protocol):
    def generate(self, model: str, request: StructuredRequest) -> tuple[BaseModel, Usage]: ...


PROVIDER_FAILURE_REASONS = frozenset({"token_limit", "empty_content", "reasoning_only",
                                      "invalid_json", "schema_mismatch", "unexpected_envelope"})


class ProviderError(RuntimeError):
    """Sanitized failure; do not log provider response bodies."""

    def __init__(self, message: str, *, code: str = "provider", status: int | None = None,
                 reason: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.status = status
        self.reason = reason if reason in PROVIDER_FAILURE_REASONS else None


def _tokens(value: object) -> int | None:
    return value if type(value) is int and value >= 0 else None


def _endpoint(kind: str, url: str) -> str:
    if kind == "openai":
        if url != "https://api.openai.com/v1":
            raise ValueError("Unsupported OpenAI endpoint")
        return url
    if kind != "llama_cpp":
        raise ValueError("Unknown provider")
    parts = urlsplit(url)
    if (not parts.hostname or parts.username is not None or parts.password is not None
            or parts.query or parts.fragment or parts.path.rstrip("/") != "/v1"
            or any(ord(c) <= 32 or ord(c) == 127 for c in url)):
        raise ValueError("Invalid llama.cpp endpoint")
    # Admin-configured HTTPS supports a separate inference host; plain HTTP is
    # restricted to literal loopback IPs. Never accept this URL from a user prompt.
    if parts.scheme == "http":
        try:
            if not ipaddress.ip_address(parts.hostname).is_loopback:
                raise ValueError("HTTP requires loopback")
        except ValueError:
            raise ValueError("HTTP requires a literal loopback IP") from None
    elif parts.scheme != "https":
        raise ValueError("HTTPS required for non-loopback inference")
    if parts.port is not None and not 1 <= parts.port <= 65535:
        raise ValueError("Invalid endpoint port")
    return url.rstrip("/")


@dataclass(frozen=True)
class StructuredProvider:
    kind: Literal["openai", "llama_cpp"]
    base_url: str
    api_key: str = field(repr=False)
    max_output_tokens: int = 1024
    timeout_seconds: float = 60.0
    ca_file: Path | None = None
    deadline: float | None = None
    managed: ManagedLlama | None = field(default=None, repr=False, compare=False)
    reasoning_effort: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "base_url", _endpoint(self.kind, self.base_url))
        if self.ca_file is not None:
            if self.kind != "llama_cpp" or not self.base_url.startswith("https://"):
                raise ValueError("Custom CA only supports HTTPS llama.cpp")
            ssl.create_default_context(cafile=str(self.ca_file))
        if self.kind == "openai" and not self.api_key:
            raise ValueError("OpenAI key required")
        if type(self.max_output_tokens) is not int or not 1 <= self.max_output_tokens <= MAX_OUTPUT_TOKENS:
            raise ValueError("Invalid output token limit")
        if self.reasoning_effort is not None and (
                self.kind != "openai" or not isinstance(self.reasoning_effort, str)
                or self.reasoning_effort not in REASONING_EFFORTS):
            raise ValueError("Invalid provider reasoning effort")
        if not 1 <= self.timeout_seconds <= 600:
            raise ValueError("Invalid provider timeout")

    def encode(self, model: str, request: StructuredRequest) -> tuple[str, bytes]:
        """Build the exact bounded outbound payload for accounting and transport."""
        schema = request.schema.model_json_schema()
        # Advanced chat is never cached; compact JSON reduces repeated context
        # without invalidating existing basic-plan or classification cache keys.
        separators = (",", ":") if request.name == "chat_agent" else None
        data = json.dumps(request.data, ensure_ascii=False, allow_nan=False, separators=separators)
        if self.kind == "openai":
            route = "/responses"
            body = {"model": model, "store": False, "instructions": request.instructions,
                    "input": data, "max_output_tokens": self.max_output_tokens,
                    "text": {"format": {"type": "json_schema", "name": request.name,
                                       "strict": True, "schema": schema}}}
            if self.reasoning_effort is not None:
                body["reasoning"] = {"effort": self.reasoning_effort}
        else:
            route = "/chat/completions"
            body = {"model": model, "messages": [
                {"role": "system", "content": request.instructions},
                {"role": "user", "content": data}], "stream": False,
                "max_tokens": self.max_output_tokens, "temperature": 0.0,
                "response_format": {"type": "json_schema", "schema": schema}}
        encoded = json.dumps(body, ensure_ascii=False, allow_nan=False,
                             separators=separators).encode("utf-8")
        if len(encoded) > MAX_REQUEST_BYTES:
            raise ValueError("Inference request exceeds size limit")
        return route, encoded

    def generate(self, model: str, request: StructuredRequest) -> tuple[BaseModel, Usage]:
        if self.managed is not None:
            try:
                with self.managed.session(self.deadline) as key:
                    return replace(self, api_key=key, managed=None)._generate(model, request)
            except LocalServerError:
                raise ProviderError("Managed WSL llama.cpp unavailable", code="transport") from None
        return self._generate(model, request)

    def _generate(self, model: str, request: StructuredRequest) -> tuple[BaseModel, Usage]:
        route, encoded = self.encode(model, request)
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = "Bearer " + self.api_key
        try:
            timeout = self.timeout_seconds
            if self.deadline is not None:
                timeout = min(timeout, self.deadline - monotonic())
                if timeout <= 0:
                    raise ProviderError("Provider deadline exceeded", code="timeout")
            verify = ssl.create_default_context(cafile=str(self.ca_file)) if self.ca_file else True
            with httpx.Client(timeout=timeout, trust_env=False,
                              follow_redirects=False, verify=verify) as client:
                with client.stream("POST", self.base_url + route, headers=headers,
                                   content=encoded) as response:
                    response.raise_for_status()
                    if self.deadline is not None and monotonic() >= self.deadline:
                        raise ProviderError("Provider deadline exceeded", code="timeout")
                    raw = bytearray()
                    for chunk in response.iter_bytes():
                        if self.deadline is not None and monotonic() >= self.deadline:
                            raise ProviderError("Provider deadline exceeded", code="timeout")
                        raw.extend(chunk)
                        if len(raw) > MAX_RESPONSE_BYTES:
                            raise ProviderError("Provider response exceeds size limit", code="response_limit")
            payload = json.loads(raw)
            usage = payload.get("usage") or {}
            if self.kind == "openai":
                if payload.get("status") != "completed":
                    raise ProviderError("Incomplete model response", code="incomplete")
                parts = [part for item in payload.get("output", [])
                         if item.get("type") == "message"
                         for part in item.get("content", [])]
                if not parts or any(part.get("type") != "output_text" for part in parts):
                    raise ProviderError("Refused or unexpected model output", code="refusal_or_format")
                text = "".join(part["text"] for part in parts)
                counts = Usage(_tokens(usage.get("input_tokens")),
                               _tokens(usage.get("output_tokens")),
                               _tokens((usage.get("input_tokens_details") or {}).get("cached_tokens")))
            else:
                choice = payload["choices"][0]
                if choice["message"].get("refusal"):
                    raise ProviderError("Refused model response", code="incomplete_or_refused")
                if choice.get("finish_reason") == "length":
                    raise ProviderError("Truncated model response", code="incomplete", reason="token_limit")
                if choice.get("finish_reason") != "stop":
                    raise ProviderError("Incomplete or refused model response", code="incomplete_or_refused")
                text = choice["message"].get("content")
                if not isinstance(text, str) or not text.strip():
                    reason = ("reasoning_only" if choice["message"].get("reasoning_content")
                              else "empty_content")
                    raise ProviderError("Missing structured response", code="invalid_response", reason=reason)
                counts = Usage(_tokens(usage.get("prompt_tokens")),
                               _tokens(usage.get("completion_tokens")))
            try:
                value = request.schema.model_validate_json(text, strict=True)
            except ValidationError as exc:
                types = {error["type"] for error in exc.errors(
                    include_url=False, include_context=False, include_input=False)}
                reason = "invalid_json" if types & {"json_invalid", "json_type"} else "schema_mismatch"
                raise ProviderError("Provider response validation failed", code="invalid_response",
                                    reason=reason) from None
            return value, counts
        except ProviderError:
            raise
        except httpx.TimeoutException:
            raise ProviderError("Provider timed out", code="timeout") from None
        except httpx.HTTPStatusError as exc:
            raise ProviderError("Provider HTTP error", code="http_status",
                                status=exc.response.status_code) from None
        except httpx.HTTPError:
            raise ProviderError("Provider transport failed", code="transport") from None
        except (ValueError, TypeError, KeyError, IndexError, AttributeError):
            raise ProviderError("Provider response validation failed", code="invalid_response",
                                reason="unexpected_envelope") from None
