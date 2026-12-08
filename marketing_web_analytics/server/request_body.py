"""Shared same-origin and bounded JSON validation for private mutation routes."""

from typing import Literal, TypeVar

from fastapi import HTTPException, Request
from pydantic import BaseModel

Operation = Literal["chat", "analysis", "acquisition"]
Model = TypeVar("Model", bound=BaseModel)


def require_same_origin(request: Request, operation: Operation) -> None:
    # A custom non-simple header plus JSON disallows classic cross-origin
    # form submissions. Reject foreign origins even if a future proxy
    # mistakenly adds permissive CORS.
    origin = request.headers.get("origin")
    expected = f"{request.url.scheme}://{request.url.netloc}"
    if (request.headers.get("x-mwa-request") != operation
            or (origin is not None and origin != expected)
            or request.headers.get("sec-fetch-site") not in (None, "same-origin", "none")):
        raise HTTPException(403, f"Same-origin {operation} request required")


async def read_json_body(request: Request, schema: type[Model], *,
                         operation: Operation, max_bytes: int) -> Model:
    require_same_origin(request, operation)
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise HTTPException(415, "JSON required")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > max_bytes:
            raise HTTPException(413, "Request too large")
        body.extend(chunk)
    try:
        return schema.model_validate_json(body, strict=True)
    except ValueError:
        raise HTTPException(400, f"Invalid {operation} request") from None
