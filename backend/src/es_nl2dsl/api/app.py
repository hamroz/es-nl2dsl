from __future__ import annotations

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from elasticsearch import ApiError, TransportError
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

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
_ERRORS: dict[int | str, dict[str, Any]] = {
    404: {"model": ErrorDetail},
    503: {"model": ErrorDetail},
}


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
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cfg_settings.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["content-type"],
    )

    @app.get("/health")
    def health() -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        return {"status": "ok", "version": __version__}

    @app.get("/indices", responses={503: {"model": ErrorDetail}})
    async def list_indices(  # pyright: ignore[reportUnusedFunction]
        configs: Annotated[list[IndexConfig], Depends(get_index_configs)],
        cache: Annotated[ProfileCache, Depends(get_profile_cache)],
    ) -> list[IndexSummary]:
        out: list[IndexSummary] = []
        try:
            for cfg in configs:
                profile = await cache.get(cfg)
                out.append(
                    IndexSummary(
                        name=cfg.name,
                        description=cfg.description,
                        doc_count=profile.doc_count,
                        data_span=cfg.data_span,
                    )
                )
        except (ApiError, TransportError) as e:
            logger.warning("indices: elasticsearch error: %s", e)
            raise HTTPException(status_code=503, detail=_ES_DOWN) from e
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
            raise HTTPException(status_code=503, detail=_ES_DOWN) from e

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
