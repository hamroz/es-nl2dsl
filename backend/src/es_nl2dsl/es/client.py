from __future__ import annotations

from typing import Literal

from elasticsearch import AsyncElasticsearch

from es_nl2dsl.config import Settings


def make_client(settings: Settings, role: Literal["admin", "reader"]) -> AsyncElasticsearch:
    """Build an async client. The API and benchmark must use the reader role only."""
    if role == "admin":
        user, password = settings.es_admin_user, settings.es_admin_password
    else:
        user, password = settings.es_reader_user, settings.es_reader_password
    return AsyncElasticsearch(settings.es_url, basic_auth=(user, password.get_secret_value()))
