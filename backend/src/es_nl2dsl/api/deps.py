"""FastAPI dependencies. Tests replace them through ``app.dependency_overrides``."""

from __future__ import annotations

from typing import cast

from fastapi import Request

from es_nl2dsl.config import Settings
from es_nl2dsl.generation.pipeline import Pipeline
from es_nl2dsl.indices import IndexConfig, list_index_configs
from es_nl2dsl.schema.profile import ProfileCache


def get_settings_dep(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def get_pipeline(request: Request) -> Pipeline:
    return cast(Pipeline, request.app.state.pipeline)


def get_profile_cache(request: Request) -> ProfileCache:
    return cast(ProfileCache, request.app.state.profile_cache)


def get_index_configs(request: Request) -> list[IndexConfig]:
    return list_index_configs(get_settings_dep(request))
