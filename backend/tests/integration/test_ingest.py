from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from elasticsearch import AsyncElasticsearch

from es_nl2dsl.config import Settings
from es_nl2dsl.es.setup import ensure_setup
from es_nl2dsl.indices import IndexConfig
from es_nl2dsl.ingest.cic import ingest_csv
from es_nl2dsl.ingest.fixture import generate_fixture

pytestmark = pytest.mark.integration

INDEX = "cic-ids2017-ingest-test"
ROWS = 800


@pytest_asyncio.fixture
async def index(
    es_admin: AsyncElasticsearch, settings: Settings, configs: list[IndexConfig]
) -> AsyncIterator[str]:
    await ensure_setup(es_admin, settings, configs)
    await es_admin.indices.delete(index=INDEX, ignore_unavailable=True)
    try:
        yield INDEX
    finally:
        await es_admin.indices.delete(index=INDEX, ignore_unavailable=True)


async def test_ingest_fixture_counts(
    es_admin: AsyncElasticsearch, index: str, tmp_path: Path
) -> None:
    path = tmp_path / "fixture.csv"
    generate_fixture(path, rows=ROWS)
    # a trailing blank row, as in the real files, must be skipped and counted
    with path.open("a", encoding="latin-1") as f:
        f.write("," * 84 + "\n")

    stats = await ingest_csv(es_admin, [path], index, chunk_size=200)
    await es_admin.indices.refresh(index=index)
    count = (await es_admin.count(index=index))["count"]
    assert stats.read == ROWS + 1
    assert stats.skipped == 1 and stats.errors == 0
    assert count == stats.indexed == ROWS

    again = await ingest_csv(es_admin, [path], index, chunk_size=200)
    await es_admin.indices.refresh(index=index)
    assert again.indexed == ROWS
    assert (await es_admin.count(index=index))["count"] == ROWS  # deterministic ids


async def test_ingested_index_uses_template_mapping(
    es_admin: AsyncElasticsearch, index: str, tmp_path: Path
) -> None:
    path = tmp_path / "fixture.csv"
    generate_fixture(path, rows=50)
    await ingest_csv(es_admin, [path], index)
    mapping = await es_admin.indices.get_mapping(index=index)
    props = mapping[index]["mappings"]["properties"]
    assert props["src_ip"]["type"] == "ip"
    assert props["@timestamp"]["type"] == "date"
    assert props["attack_type"]["type"] == "keyword"
