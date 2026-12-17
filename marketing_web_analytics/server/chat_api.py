"""Authenticated, bounded chat HTTP boundary. No cross-origin browser clients."""

import re
from collections.abc import Callable
from threading import BoundedSemaphore

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from ..ai.agent import answer_agent
from ..ai.chat import MAX_CHAT_BODY, ChatRequest, answer
from ..ai.pipeline import InferenceEngine
from ..ai.providers import ProviderError
from ..ai.usage import BudgetExceeded
from ..chat_progress import ChatProgress, ProgressKey
from ..intelligence.documents import DocumentStore
from .classification_analytics import ClassificationContext
from .compositional_chat import CompositionalFailure, answer_compositional
from .request_body import read_json_body
from .settings import Dataset

_PROGRESS_ID = re.compile(r"[0-9a-f]{32}")
_PROGRESS_ACTOR = re.compile(r"[0-9a-f]{32,64}")


def _progress_key(request: Request) -> ProgressKey | None:
    ids = request.headers.getlist("x-mwa-chat-progress")
    actors = request.headers.getlist("x-mwa-progress-actor")
    if len(ids) != 1 or not _PROGRESS_ID.fullmatch(ids[0]):
        return None
    if actors and (len(actors) != 1 or not _PROGRESS_ACTOR.fullmatch(actors[0])):
        return None
    return (actors[0] if actors else "", ids[0])


def chat_router(
    engines: dict[str, InferenceEngine],
    authenticate: Callable,
    dataset: Callable[[str], Dataset],
    documents: DocumentStore | None = None,
    *,
    gate: BoundedSemaphore | None = None,
    compositional_enabled: bool = False,
    classification: Callable[[Dataset, InferenceEngine], ClassificationContext]
    | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/v1", dependencies=[Depends(authenticate)])
    gate = gate if gate is not None else BoundedSemaphore(1)

    progress = ChatProgress()

    def execute(chat: ChatRequest, key: ProgressKey | None = None) -> dict:
        engine = engines.get(chat.provider)
        if engine is None:
            raise HTTPException(
                400,
                {
                    "message": "Selected provider is not configured",
                    "code": "provider_not_configured",
                },
            )
        if chat.compositional and not compositional_enabled:
            raise HTTPException(
                400,
                {
                    "message": "Compositional chat not enabled",
                    "code": "compositional_disabled",
                },
            )
        selected = dataset(chat.site_id)
        if not gate.acquire(blocking=False):
            raise HTTPException(
                429,
                {
                    "message": "Another inference is in progress",
                    "code": "inference_busy",
                },
            )
        try:
            with progress.track(key):
                if chat.compositional:
                    context = (
                        classification(selected, engine)
                        if classification is not None
                        else None
                    )
                    return answer_compositional(selected, chat, engine, context)
                if chat.advanced:
                    return answer_agent(selected, chat, engine, documents)
                return answer(selected, chat, engine, documents)
        except BudgetExceeded:
            raise HTTPException(
                429, {"message": "AI budget exhausted", "code": "budget_denied"}
            ) from None
        except CompositionalFailure as exc:
            if exc.reason == "source_unavailable":
                raise HTTPException(
                    503, "Dataset unavailable or query limit exceeded"
                ) from None
            raise
        except ProviderError as exc:
            code = (
                exc.code
                if exc.code
                in {
                    "timeout",
                    "transport",
                    "http_status",
                    "invalid_response",
                    "incomplete",
                    "response_limit",
                    "incomplete_or_refused",
                    "refusal_or_format",
                }
                else "provider"
            )
            detail: dict[str, str | int] = {"message": "Provider failed", "code": code}
            if exc.reason is not None:
                detail["reason"] = exc.reason
            if (
                code == "http_status"
                and type(exc.status) is int
                and 400 <= exc.status <= 599
            ):
                detail["provider_status"] = exc.status
            raise HTTPException(502, detail) from None
        finally:
            gate.release()

    @router.get("/chat/progress")
    async def chat_progress(request: Request) -> dict:
        return {"stages": progress.snapshot(_progress_key(request))}

    @router.post("/chat")
    async def chat(request: Request) -> dict:
        parsed = await read_json_body(
            request, ChatRequest, operation="chat", max_bytes=MAX_CHAT_BODY
        )
        return await run_in_threadpool(execute, parsed, _progress_key(request))

    return router
