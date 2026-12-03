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
    # a role left by an older setup that granted `cluster: monitor` is replaced on re-run
    await es_admin.security.put_role(name="nl2dsl_read", cluster=["monitor"])
    await ensure_setup(es_admin, settings, configs)
    second = await ensure_setup(es_admin, settings, configs)
    assert second
    assert all(action.startswith("updated ") for action in second)
    role = await es_admin.security.get_role(name="nl2dsl_read")
    assert role["nl2dsl_read"]["cluster"] == []
    privileges = role["nl2dsl_read"]["indices"]
    assert [p["names"] for p in privileges] == [["cic-ids2017*"]]
    assert set(privileges[0]["privileges"]) == {"read", "view_index_metadata"}
    user = await es_admin.security.get_user(username=settings.es_reader_user)
    assert user[settings.es_reader_user]["roles"] == ["nl2dsl_read"]


async def test_ensure_setup_puts_cic_template(
    es_admin: AsyncElasticsearch, settings: Settings, configs: list[IndexConfig]
) -> None:
    await ensure_setup(es_admin, settings, configs)
    resp = await es_admin.indices.get_index_template(name="cic-ids2017")
    template = resp["index_templates"][0]["index_template"]
    assert template["index_patterns"] == ["cic-ids2017*"]
    assert template["template"]["mappings"]["properties"]["src_ip"] == {"type": "ip"}


async def test_reader_cannot_write(es_reader: AsyncElasticsearch) -> None:
    with pytest.raises(AuthorizationException):
        await es_reader.index(index=TEST_INDEX, document={"a": 1})


async def test_reader_can_read_index(
    es_admin: AsyncElasticsearch, es_reader: AsyncElasticsearch
) -> None:
    await es_admin.indices.delete(index=TEST_INDEX, ignore_unavailable=True)
    try:
        await es_admin.index(index=TEST_INDEX, document={"a": 1}, refresh="true")
        resp = await es_reader.search(index=TEST_INDEX, query={"match_all": {}})
        assert resp["hits"]["total"]["value"] == 1
    finally:
        await es_admin.indices.delete(index=TEST_INDEX, ignore_unavailable=True)
