"""Authenticated, bounded job API for commercial reports and classification."""

from datetime import date
from threading import BoundedSemaphore
from typing import Callable, Literal, Self

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, model_validator

from ..intelligence.analysis import report
from ..intelligence.jobs import JobBusy, JobRunner
from ..intelligence.review import ReviewStore
from ..server.data import aggregate
from ..intelligence.taxonomy import Taxonomy
from ..intelligence.trends import analyze_terms


class JobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    site_id: str
    start: date
    end: date
    kind: Literal["report", "classify"]
    provider: Literal["openai", "llama_cpp"] | None = None
    allow_cloud: bool = False
    clusters: bool = False
    max_new: int = 120
    max_cost_nanos: int | None = None

    @model_validator(mode="after")
    def check(self) -> Self:
        days = (self.end - self.start).days + 1
        if (not 1 <= days <= 250 or self.start.toordinal() <= days
                or not 1 <= len(self.site_id) <= 64 or not 1 <= self.max_new <= 1200):
            raise ValueError("Invalid analysis scope")
        if self.kind == "classify" and (self.provider is None or self.clusters):
            raise ValueError("Classification requires a provider; no clustering")
        if self.kind == "classify" and self.provider == "openai" and not self.allow_cloud:
            raise ValueError("Explicit cloud permission required")
        if self.max_cost_nanos is not None and (
                self.kind != "classify" or self.provider != "openai"
                or not 0 <= self.max_cost_nanos <= 10**15):
            raise ValueError("Invalid classification cost limit")
        if self.kind == "report" and self.allow_cloud:
            raise ValueError("Reports do not call a model")
        return self


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    site_id: str
    start: date
    end: date
    term: str
    revision: str
    labels: list[str] | None

    @model_validator(mode="after")
    def check(self) -> Self:
        if (not 1 <= len(self.term) <= 8192 or not 1 <= len(self.site_id) <= 64
                or not 0 <= (self.end - self.start).days < 250
                or (self.labels is not None and len(self.labels) > 200)):
            raise ValueError("Invalid review scope")
        return self


async def _json_body(request: Request, schema):
    _same_origin(request)
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise HTTPException(415, "JSON required")
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > 32 * 1024:
            raise HTTPException(413, "Request too large")
        raw.extend(chunk)
    try:
        return schema.model_validate_json(raw)
    except ValueError:
        raise HTTPException(400, "Invalid analysis request") from None


def _same_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if (request.headers.get("x-mwa-request") != "analysis"
            or (origin is not None and origin != f"{request.url.scheme}://{request.url.netloc}")
            or request.headers.get("sec-fetch-site") not in (None, "same-origin", "none")):
        raise HTTPException(403, "Same-origin analysis request required")


def intelligence_router(runner: JobRunner, taxonomy: Taxonomy, authenticate: Callable,
                        dataset: Callable, engines: dict, labels, gate: BoundedSemaphore,
                        reviews: ReviewStore) -> APIRouter:
    router = APIRouter(prefix="/api/v1", dependencies=[Depends(authenticate)])

    @router.get("/analysis/config")
    def config() -> dict:
        return {"enabled": True, "taxonomy": taxonomy.version, "revision": taxonomy.revision,
                "categories": [{"id": c.id, "dimension": c.dimension, "label": c.label}
                               for c in taxonomy.categories]}

    @router.post("/analysis/review")
    async def review(request: Request) -> dict:
        spec = await _json_body(request, ReviewRequest)
        if spec.revision != taxonomy.revision:
            raise HTTPException(409, "Taxonomy revision changed")
        selected = dataset(spec.site_id)
        from starlette.concurrency import run_in_threadpool

        def apply_review():
            evidence = aggregate(selected, spec.start, spec.end, "query", query=spec.term, limit=1)
            if not evidence["items"]:
                raise HTTPException(400, "Term not visible in selected interval")
            reviews.set(selected.id, taxonomy, spec.term, spec.labels)
        await run_in_threadpool(apply_review)
        return {"saved": True, "manual": spec.labels is not None}

    @router.get("/jobs")
    def recent() -> list[dict]:
        return runner.store.recent()

    @router.get("/jobs/{identifier}")
    def get(identifier: str) -> dict:
        result = runner.store.get(identifier)
        if result is None:
            raise HTTPException(404, "Unknown job")
        return result

    @router.post("/jobs/{identifier}/cancel")
    def cancel(identifier: str, request: Request) -> dict:
        _same_origin(request)
        if not runner.store.cancel(identifier):
            raise HTTPException(409, "Job is not active")
        return {"cancel_requested": True}

    @router.post("/jobs", status_code=202)
    async def submit(request: Request) -> dict:
        spec = await _json_body(request, JobRequest)
        selected = dataset(spec.site_id)
        if selected.database is None:
            raise HTTPException(400, "Dataset has no Search Console data")
        engine = engines.get(spec.provider) if spec.provider else None
        if spec.provider and (engine is None or labels is None):
            raise HTTPException(400, "Selected provider is not configured")

        def operation(checkpoint) -> dict:
            if spec.kind == "report":
                loader = None
                if engine is not None:
                    from ..intelligence.semantic import label_scope
                    scope = label_scope(selected.id, taxonomy, engine)
                    loader = lambda terms: labels.get(scope, terms)
                checkpoint(0, 1)
                result = report(selected, spec.start, spec.end, taxonomy, include_clusters=spec.clusters,
                                semantic_loader=loader,
                                manual_loader=lambda terms: reviews.get(selected.id, taxonomy, terms))
                checkpoint(1, 1)
                return result
            from ..intelligence.semantic import classify_terms
            if not gate.acquire(blocking=False):
                raise JobBusy("Inference busy")
            try:
                data = analyze_terms(selected, spec.start, spec.end)
                terms = [term["query"] for term in data["terms"] if term["current"] is not None]
                reviewed = reviews.get(selected.id, taxonomy, terms)
                terms = [term for term in terms if term not in reviewed]
                return classify_terms(selected.id, terms, taxonomy, engine, labels,
                                      max_new=spec.max_new, allow_cloud=spec.allow_cloud,
                                      checkpoint=checkpoint, max_cost_nanos=spec.max_cost_nanos)
            finally:
                gate.release()

        try:
            identifier = runner.submit({**spec.model_dump(mode="json"),
                                        "taxonomy_revision": taxonomy.revision,
                                        "model": engine.model if engine else None}, operation)
        except JobBusy:
            raise HTTPException(429, "Another analysis is active") from None
        return {"id": identifier}

    return router
