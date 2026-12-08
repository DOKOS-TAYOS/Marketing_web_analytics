"""Authenticated, bounded chat HTTP boundary. No cross-origin browser clients."""

from threading import BoundedSemaphore
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from ..intelligence.documents import DocumentStore
from ..ai.agent import answer_agent
from ..ai.chat import MAX_CHAT_BODY, ChatRequest, answer
from ..ai.pipeline import InferenceEngine
from ..ai.providers import ProviderError
from ..ai.usage import BudgetExceeded
from .request_body import read_json_body
from .settings import Dataset


def chat_router(engines: dict[str, InferenceEngine], authenticate: Callable,
                dataset: Callable[[str], Dataset],
                documents: DocumentStore | None = None, *,
                gate: BoundedSemaphore | None = None) -> APIRouter:
    router = APIRouter(prefix="/api/v1", dependencies=[Depends(authenticate)])
    gate = gate if gate is not None else BoundedSemaphore(1)

    def execute(chat: ChatRequest) -> dict:
        engine = engines.get(chat.provider)
        if engine is None:
            raise HTTPException(400, "Selected provider is not configured")
        selected = dataset(chat.site_id)
        if not gate.acquire(blocking=False):
            raise HTTPException(429, "Another inference is in progress")
        try:
            if chat.advanced:
                return answer_agent(selected, chat, engine)
            return answer(selected, chat, engine, documents)
        except BudgetExceeded:
            raise HTTPException(429, "AI budget exhausted") from None
        except ProviderError as exc:
            code = exc.code if exc.code in {"timeout", "transport", "http_status",
                "invalid_response", "incomplete", "response_limit", "incomplete_or_refused",
                "refusal_or_format"} else "provider"
            raise HTTPException(502, {"message": "Provider failed", "code": code}) from None
        finally:
            gate.release()

    @router.post("/chat")
    async def chat(request: Request) -> dict:
        parsed = await read_json_body(request, ChatRequest, operation="chat",
                                      max_bytes=MAX_CHAT_BODY)
        return await run_in_threadpool(execute, parsed)

    return router
