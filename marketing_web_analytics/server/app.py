"""Authenticated same-origin analytics API with optional bounded inference."""

import hmac
import sqlite3
from contextlib import asynccontextmanager
from threading import BoundedSemaphore
from time import monotonic
from uuid import uuid4
from starlette.concurrency import run_in_threadpool
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .acquisition_api import AcquisitionManager, acquisition_router
from .data import aggregate, graph_data, reconciliation_data, viewer_data, viewer_dates, viewer_records
from .web_ui import web_router
from .settings import Dataset, Settings, load_settings
from .observability import Observability, process_resources
from ..telemetry import Telemetry, correlation
from ..ai.config import private_database


def create_app(settings: Settings) -> FastAPI:
    runner = None
    state = settings.telemetry_state or (settings.ai.state_directory if settings.ai else settings.analysis_state)
    telemetry = Telemetry(private_database(state, "telemetry.sqlite") if state else None)
    observation = Observability(telemetry)

    @asynccontextmanager
    async def lifespan(app):
        if runner is not None:
            for identifier in runner.store.recover():
                with correlation(job_id=identifier):
                    telemetry.emit("job", outcome="interrupted", error="restart")
        telemetry.emit("service", outcome="started")
        try:
            yield
        finally:
            if acquisition is not None:
                await run_in_threadpool(acquisition.close)
            if runner is not None:
                await run_in_threadpool(runner.close)
            for engine in engines.values():
                if engine.provider.managed is not None:
                    await run_in_threadpool(engine.provider.managed.close)
            telemetry.emit("service", outcome="stopped")

    app = FastAPI(title="Marketing Web Analytics", docs_url=None,
                  redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(settings.hosts))
    basic = HTTPBasic()
    catalog = {dataset.id: dataset for dataset in settings.datasets}
    acquisition = (AcquisitionManager(settings.acquisition_workspace, tuple(catalog))
                   if settings.acquisition_workspace is not None else None)

    def authenticate(credentials: Annotated[HTTPBasicCredentials, Depends(basic)]) -> None:
        username_ok = hmac.compare_digest(credentials.username.encode(), settings.username.encode())
        password_ok = hmac.compare_digest(credentials.password.encode(), settings.password.encode())
        if not (username_ok and password_ok):
            raise HTTPException(401, headers={"WWW-Authenticate": "Basic"})

    def dataset(site_id: str) -> Dataset:
        result = catalog.get(site_id)
        if result is None:
            raise HTTPException(404, "Unknown dataset")
        return result

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        started = monotonic()
        identifier = uuid4().hex
        observation.begin()
        try:
            with correlation(request_id=identifier):
                try:
                    response = await call_next(request)
                except Exception:
                    response = JSONResponse({"detail": "Internal service error"}, status_code=500)
                route = getattr(request.scope.get("route"), "path", "unmatched")
                method = request.method if request.method in {"GET", "POST", "HEAD", "OPTIONS"} else "OTHER"
                await run_in_threadpool(observation.record, method, route, response.status_code,
                                        monotonic() - started)
        finally:
            observation.end()
        response.headers["X-MWA-Request-ID"] = identifier
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        if "Content-Security-Policy" not in response.headers:
            response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_parameters(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse({"detail": "Invalid request parameters"}, status_code=422)

    @app.exception_handler(ValueError)
    async def invalid_data(request: Request, exc: ValueError) -> JSONResponse:
        return JSONResponse({"detail": "Invalid request or unsupported dataset"}, status_code=400)

    @app.exception_handler(OSError)
    @app.exception_handler(sqlite3.Error)
    async def unavailable_data(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse({"detail": "Dataset unavailable or query limit exceeded"}, status_code=503)

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.get("/ready", dependencies=[Depends(authenticate)])
    def ready() -> dict:
        from .web_ui import WEB_ROOT
        if not (WEB_ROOT / "portable.html").is_file() or any(
                not item.graph.is_file() or (item.database is not None and not item.database.is_file())
                for item in settings.datasets):
            raise HTTPException(503, "Configured data or web resources unavailable")
        return {"status": "ready", "network_checked": False}

    @app.get("/api/v1/ai/providers", dependencies=[Depends(authenticate)])
    def providers() -> list[dict]:
        return [{"provider": key, "model": engine.model,
                 **({"compositional": True} if settings.compositional_chat else {})}
                for key, engine in engines.items()]

    def openai_budget() -> dict | None:
        engine = engines.get("openai")
        if engine is None or engine.ledger is None:
            return None
        return {**engine.ledger.summary(),
                "monthly_limit_nanos": engine.monthly_limit,
                "per_call_limit_nanos": engine.per_call_limit}

    @app.get("/api/v1/ai/usage", dependencies=[Depends(authenticate)])
    def usage() -> dict:
        return {"openai": openai_budget()}

    @app.get("/api/v1/status", dependencies=[Depends(authenticate)])
    def status() -> dict:
        return {**observation.summary(), "datasets": len(catalog),
                "providers": providers(),
                "intelligence_enabled": runner is not None,
                "active_jobs": sum(job["state"] in {"queued", "running"}
                                   for job in runner.store.recent()) if runner else 0}

    @app.get("/api/v1/diagnostics", dependencies=[Depends(authenticate)])
    def diagnostics() -> dict:
        budget = openai_budget()
        if budget is not None:
            ledger = engines["openai"].ledger
            budget.update(reservation_states=ledger.diagnostics()["states"],
                          history=ledger.history())
        return {"process": observation.summary(), "resources": process_resources(state),
                "telemetry": telemetry.summary(), "openai_budget": budget,
                "instance": telemetry.instance}

    @app.get("/api/v1/diagnostics/events", dependencies=[Depends(authenticate)])
    def diagnostic_events(limit: Annotated[int, Query(ge=1, le=500)] = 100,
                          identifier: Annotated[str | None, Query(pattern=r"^[0-9a-f]{32}$")] = None) -> dict:
        return {"events": telemetry.recent(limit, identifier=identifier),
                "persistent": telemetry.path is not None, "identifier": identifier}

    @app.get("/api/v1/sites", dependencies=[Depends(authenticate)])
    def sites() -> list[dict]:
        return [{"id": item.id, "label": item.label, "property": item.property,
                 "has_analytics": item.database is not None} for item in settings.datasets]

    @app.get("/api/v1/sites/{site_id}/graph", dependencies=[Depends(authenticate)])
    def graph(site_id: str) -> dict:
        return graph_data(dataset(site_id))

    @app.get("/api/v1/sites/{site_id}/reconciliation", dependencies=[Depends(authenticate)])
    def reconciliation(site_id: str) -> dict | None:
        return reconciliation_data(dataset(site_id))

    @app.get("/api/v1/sites/{site_id}/viewer-data", dependencies=[Depends(authenticate)])
    def viewer(site_id: str, start: date, end: date) -> dict:
        return viewer_data(dataset(site_id), start, end)

    @app.get("/api/v1/sites/{site_id}/metrics", dependencies=[Depends(authenticate)])
    def metrics(site_id: str, start: date, end: date,
                group: Literal["page", "query", "day", "total"] = "page",
                page: Annotated[str | None, Query(max_length=8192)] = None,
                query: Annotated[str | None, Query(max_length=8192)] = None,
                limit: Annotated[int, Query(ge=1, le=500)] = 100,
                offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
                sort: Literal["impressions", "clicks", "ctr", "position"] = "impressions") -> dict:
        return aggregate(dataset(site_id), start, end, group, page=page, query=query,
                         limit=limit, offset=offset, sort=sort)

    @app.get("/api/v1/sites/{site_id}/dates", dependencies=[Depends(authenticate)])
    def dates(site_id: str) -> dict:
        return viewer_dates(dataset(site_id))

    @app.get("/api/v1/sites/{site_id}/viewer-records", dependencies=[Depends(authenticate)])
    def records(site_id: str, start: date, end: date) -> dict:
        return viewer_records(dataset(site_id), start, end)

    app.include_router(web_router(authenticate))
    app.include_router(acquisition_router(acquisition, authenticate))

    gate = BoundedSemaphore(1)
    engines = {}
    labels = None
    if settings.ai is not None:
        from ..ai.runtime import build_engines
        from .chat_api import chat_router

        from ..intelligence.documents import DocumentStore

        documents = DocumentStore(private_database(settings.ai.state_directory, 'documents.sqlite'))
        engines = build_engines(settings.ai, telemetry=telemetry)
        classification = None
        if settings.taxonomy is not None:
            from ..intelligence.semantic import LabelStore, label_scope
            labels = LabelStore(private_database(settings.ai.state_directory, "query-labels.sqlite"))
            if settings.compositional_chat:
                from ..intelligence.taxonomy import load_taxonomy
                from ..intelligence.review import ReviewStore
                from .classification_analytics import ClassificationContext
                taxonomy = load_taxonomy(settings.taxonomy)
                reviews = (ReviewStore(private_database(settings.analysis_state, "manual-labels.sqlite"))
                           if settings.analysis_state is not None else None)

                def classification(selected, engine):
                    return ClassificationContext(
                        taxonomy, documents, reviews, reviews, labels,
                        label_scope(selected.id, taxonomy, engine),
                    )
        app.include_router(chat_router(engines, authenticate, dataset, documents, gate=gate,
                                       compositional_enabled=settings.compositional_chat,
                                       classification=classification))
    if settings.taxonomy is not None and settings.analysis_state is not None:
        from ..intelligence.jobs import JobRunner, JobStore
        from ..intelligence.taxonomy import load_taxonomy
        from ..intelligence.review import ReviewStore
        from .intelligence_api import intelligence_router

        runner = JobRunner(JobStore(private_database(settings.analysis_state, "analysis-jobs.sqlite")),
                           telemetry=telemetry)
        app.include_router(intelligence_router(runner, load_taxonomy(settings.taxonomy),
                                               authenticate, dataset, engines, labels, gate,
                                               ReviewStore(private_database(settings.analysis_state, 'manual-labels.sqlite'))))
    else:
        @app.get("/api/v1/analysis/config", dependencies=[Depends(authenticate)])
        def disabled_analysis() -> dict:
            return {"enabled": False}

    return app


def main(argv: list[str] | None = None) -> None:
    """Run on loopback by default; container mode requires network isolation."""
    import argparse
    import json
    import uvicorn
    from .preflight import check

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--check-config", action="store_true", help="Validate without inference or writes")
    parser.add_argument("--container", action="store_true", help="Bind container interface; publish only to host loopback")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("Invalid port")
    try:
        settings = load_settings(args.config)
        verified = check(settings)
        if args.check_config:
            print(json.dumps(verified, ensure_ascii=True))
            return
        app = create_app(settings)
    except (OSError, ValueError, sqlite3.Error):
        parser.exit(2, "Invalid configuration or dataset; review the operator manual.\n")
    uvicorn.run(app, host="0.0.0.0" if args.container else "127.0.0.1", port=args.port,
                access_log=False, proxy_headers=False, limit_concurrency=8,
                timeout_keep_alive=5, workers=1, timeout_graceful_shutdown=30)


if __name__ == "__main__":
    main()
