from __future__ import annotations

import pytest
from elasticsearch import AsyncElasticsearch, AuthorizationException

from es_nl2dsl.config import Settings
from es_nl2dsl.es.setup import ensure_setup
from es_nl2dsl.indices import IndexConfig

pytestmark = pytest.mark.integration

TEST_INDEX = "cic-ids2017-test"


async def test_ensure_setup_is_idempotent(
    es_admin: AsyncElasticsearch, settings: Settings, configs: list[IndexConfig]
) -> None:
    await ensure_setup(es_admin, settings, configs)
    await ensure_setup(es_admin, settings, configs)
    role = await es_admin.security.get_role(name="nl2dsl_read")
    assert "nl2dsl_read" in role.body
    user = await es_admin.security.get_user(username=settings.es_reader_user)
    assert user[settings.es_reader_user]["roles"] == ["nl2dsl_read"]


async def test_reader_cannot_write(es_reader: AsyncElasticsearch) -> None:
    with pytest.raises(AuthorizationException):
        await es_reader.index(index=TEST_INDEX, document={"a": 1})


async def test_reader_can_read_index(
    es_admin: AsyncElasticsearch, es_reader: AsyncElasticsearch
) -> None:
    await es_admin.index(index=TEST_INDEX, document={"a": 1}, refresh="true")
    resp = await es_reader.search(index=TEST_INDEX, query={"match_all": {}})
    assert resp["hits"]["total"]["value"] == 1
    await es_admin.indices.delete(index=TEST_INDEX)
