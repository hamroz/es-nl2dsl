from __future__ import annotations

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from elasticsearch import (
    ApiError,
    AuthenticationException,
    AuthorizationException,
    NotFoundError,
    TransportError,
)
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from es_nl2dsl import __version__
from es_nl2dsl.api.deps import (
    get_index_configs,
    get_pipeline,
    get_profile_cache,
    get_settings_dep,
)
from es_nl2dsl.api.schemas import AskRequest, ErrorDetail, IndexSummary, ModelSummary
from es_nl2dsl.config import Settings, get_settings
from es_nl2dsl.es.client import make_client
from es_nl2dsl.generation.pipeline import (
    GenerationResult,
    Pipeline,
    UnknownIndexError,
    UnknownModelError,
)
from es_nl2dsl.indices import IndexConfig
from es_nl2dsl.llm.models import load_models
from es_nl2dsl.llm.openai_compat import aclose_clients
from es_nl2dsl.schema.profile import IndexProfile, ProfileCache

logger = logging.getLogger(__name__)

_ES_DOWN = "Elasticsearch unavailable"
_ES_AUTH = "Elasticsearch rejected the reader credentials; re-run setup"
# Errors from talking to Elasticsearch, shared by /indices and /indices/{name}/profile.
_ES_ERRORS: dict[int | str, dict[str, Any]] = {
    409: {
        "model": ErrorDetail,
        "description": "The index is configured but does not exist in Elasticsearch yet.",
    },
    502: {"model": ErrorDetail, "description": "Elasticsearch rejected the reader user."},
    503: {"model": ErrorDetail, "description": "Elasticsearch is unreachable or failing."},
}
_ERRORS: dict[int | str, dict[str, Any]] = {404: {"model": ErrorDetail}, **_ES_ERRORS}


def _es_error(e: ApiError | TransportError, index: str) -> HTTPException:
    """Say what went wrong: a missing index (409), rejected credentials (502), or
    Elasticsearch down or failing (503). 404 stays reserved for an index name that is
    not configured at all."""
    if isinstance(e, NotFoundError):
        return HTTPException(
            status_code=409,
            detail=f"Index {index} has no data yet: run `make fixture` or `es-nl2dsl ingest cic`",
        )
    if isinstance(e, (AuthenticationException, AuthorizationException)):
        return HTTPException(status_code=502, detail=_ES_AUTH)
    return HTTPException(status_code=503, detail=_ES_DOWN)


class InternalErrorMiddleware:
    """Turn an unhandled exception into ``500 {"detail": "Internal server error"}``.

    Added before ``CORSMiddleware`` so it runs inside it and the 500 still carries CORS
    headers (Starlette's own 500 handler sits outside every middleware, so a browser would
    only see a CORS failure)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = False

        async def tracking_send(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, tracking_send)
        except Exception:
            logger.exception("unhandled error on %s %s", scope.get("method"), scope.get("path"))
            if started:
                raise
            response = JSONResponse(status_code=500, content={"detail": "Internal server error"})
            await response(scope, receive, send)


def _find_index(name: str, configs: list[IndexConfig]) -> IndexConfig:
    for cfg in configs:
        if cfg.name == name:
            return cfg
    raise HTTPException(status_code=404, detail=f"unknown index: {name}")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the app. Settings are resolved here, but Elasticsearch is only contacted
    (and its client only created) once the lifespan starts, so import and
    ``openapi()`` need no running services."""
    cfg_settings = settings if settings is not None else get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
        es = make_client(cfg_settings, "reader")  # the API never uses the admin user
        try:
            cache = ProfileCache(es)
            app.state.settings = cfg_settings
            app.state.profile_cache = cache
            app.state.pipeline = Pipeline(es, cache, cfg_settings)
            yield
        finally:
            await es.close()
            await aclose_clients()

    app = FastAPI(title="es-nl2dsl", version=__version__, lifespan=lifespan)
    app.state.settings = cfg_settings
    app.add_middleware(InternalErrorMiddleware)  # first added = innermost: inside CORS
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg_settings.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["content-type"],
    )

    @app.get("/health")
    def health() -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        return {"status": "ok", "version": __version__}

    @app.get("/indices", responses=_ES_ERRORS)
    async def list_indices(  # pyright: ignore[reportUnusedFunction]
        configs: Annotated[list[IndexConfig], Depends(get_index_configs)],
        cache: Annotated[ProfileCache, Depends(get_profile_cache)],
    ) -> list[IndexSummary]:
        out: list[IndexSummary] = []
        for cfg in configs:
            try:
                profile = await cache.get(cfg)
            except (ApiError, TransportError) as e:
                logger.warning("indices: elasticsearch error on %s: %s", cfg.name, e)
                raise _es_error(e, cfg.name) from e
            out.append(
                IndexSummary(
                    name=cfg.name,
                    description=cfg.description,
                    doc_count=profile.doc_count,
                    data_span=cfg.data_span,
                    loaded_span=profile.time_span,
                )
            )
        return out

    @app.get("/indices/{name}/profile", responses=_ERRORS)
    async def index_profile(  # pyright: ignore[reportUnusedFunction]
        name: str,
        configs: Annotated[list[IndexConfig], Depends(get_index_configs)],
        cache: Annotated[ProfileCache, Depends(get_profile_cache)],
    ) -> IndexProfile:
        cfg = _find_index(name, configs)
        try:
            return await cache.get(cfg)
        except (ApiError, TransportError) as e:
            logger.warning("profile %s: elasticsearch error: %s", name, e)
            raise _es_error(e, cfg.name) from e

    @app.get("/models")
    def list_models(  # pyright: ignore[reportUnusedFunction]
        settings: Annotated[Settings, Depends(get_settings_dep)],
    ) -> list[ModelSummary]:
        return [
            ModelSummary(id=m.id, model=m.model, provider_order=m.provider_order)
            for m in load_models(settings)
        ]

    @app.post(
        "/ask",
        response_model=GenerationResult,
        responses={
            404: {"model": ErrorDetail},
            502: {"model": GenerationResult, "description": "The LLM provider call failed."},
        },
    )
    async def ask(  # pyright: ignore[reportUnusedFunction]
        body: AskRequest,
        pipeline: Annotated[Pipeline, Depends(get_pipeline)],
        configs: Annotated[list[IndexConfig], Depends(get_index_configs)],
    ) -> Any:
        cfg = _find_index(body.index, configs)
        if body.size > cfg.policy.max_size:
            raise HTTPException(
                status_code=422, detail=f"size must be <= {cfg.policy.max_size} for this index"
            )
        try:
            result = await pipeline.run(body.question, body.index, body.model_id, size=body.size)
        except (UnknownIndexError, UnknownModelError) as e:
            raise HTTPException(status_code=404, detail=str(e.args[0])) from e
        if result.status == "failed" and result.stage == "llm":
            return JSONResponse(status_code=502, content=result.model_dump(mode="json"))
        return result

    return app
