"""Authenticated, bounded chat HTTP boundary. No cross-origin browser clients."""

from threading import BoundedSemaphore
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from ..intelligence.documents import DocumentStore
from ..ai.chat import MAX_CHAT_BODY, ChatRequest, answer
from ..ai.pipeline import InferenceEngine
from ..ai.providers import ProviderError
from ..ai.usage import BudgetExceeded
from .settings import Dataset


def chat_router(engines: dict[str, InferenceEngine], authenticate: Callable,
                dataset: Callable[[str], Dataset],
                documents: DocumentStore | None = None, *,
                gate: BoundedSemaphore | None = None) -> APIRouter:
    router = APIRouter(prefix="/api/v1", dependencies=[Depends(authenticate)])
    gate = gate if gate is not None else BoundedSemaphore(1)

    @router.get("/ai/providers")
    def providers() -> list[dict]:
        return [{"provider": key, "model": engine.model} for key, engine in engines.items()]

    @router.get("/ai/usage")
    def usage() -> dict:
        engine = engines.get("openai")
        if engine is None or engine.ledger is None:
            return {"openai": None}
        return {"openai": {**engine.ledger.summary(),
                           "monthly_limit_nanos": engine.monthly_limit,
                           "per_call_limit_nanos": engine.per_call_limit}}

    def execute(chat: ChatRequest) -> dict:
        engine = engines.get(chat.provider)
        if engine is None:
            raise HTTPException(400, "Selected provider is not configured")
        selected = dataset(chat.site_id)
        if not gate.acquire(blocking=False):
            raise HTTPException(429, "Another inference is in progress")
        try:
            return answer(selected, chat, engine, documents)
        except BudgetExceeded:
            raise HTTPException(429, "AI budget exhausted") from None
        except ProviderError:
            raise HTTPException(502, "Provider failed or returned an invalid response") from None
        finally:
            gate.release()

    @router.post("/chat")
    async def chat(request: Request) -> dict:
        # A custom non-simple header plus JSON disallows classic cross-origin
        # form submissions. No CORS middleware is enabled. Reject foreign
        # origins even if a future proxy mistakenly adds permissive CORS.
        origin = request.headers.get("origin")
        expected = f"{request.url.scheme}://{request.url.netloc}"
        if (request.headers.get("x-mwa-request") != "chat"
                or (origin is not None and origin != expected)
                or request.headers.get("sec-fetch-site") not in (None, "same-origin", "none")):
            raise HTTPException(403, "Same-origin chat request required")
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            raise HTTPException(415, "JSON required")
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_CHAT_BODY:
                raise HTTPException(413, "Request too large")
            body.extend(chunk)
        try:
            parsed = ChatRequest.model_validate_json(body, strict=True)
        except ValueError:
            raise HTTPException(400, "Invalid chat request") from None
        return await run_in_threadpool(execute, parsed)

    return router
