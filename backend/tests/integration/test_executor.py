from __future__ import annotations

import pytest
from elasticsearch import AsyncElasticsearch, AuthorizationException, BadRequestError

from es_nl2dsl.es.executor import execute, fetch_all_ids
from es_nl2dsl.indices import PolicyConfig

pytestmark = pytest.mark.integration

MATCH_ALL: dict[str, object] = {"match_all": {}}


async def test_execute_returns_hits_and_total(
    es_reader: AsyncElasticsearch, cic_index: str
) -> None:
    q = {"query": MATCH_ALL, "size": 5}
    res = await execute(es_reader, cic_index, q, PolicyConfig())
    assert not res.blocked
    assert res.total == 3000
    assert len(res.hits) == 5
    assert set(res.hits[0]) == {"_id", "_source"}
    assert res.took_ms >= 0
    assert not any(not c.passed for c in res.checks)


async def test_execute_handles_sort_and_source_includes(
    es_reader: AsyncElasticsearch, cic_index: str
) -> None:
    q = {
        "query": MATCH_ALL,
        "size": 3,
        "sort": [{"dst_port": {"order": "desc"}}],
        "_source": {"includes": ["dst_port"]},
    }
    res = await execute(es_reader, cic_index, q, PolicyConfig())
    ports = [h["_source"]["dst_port"] for h in res.hits]
    assert ports == sorted(ports, reverse=True)
    assert all(set(h["_source"]) == {"dst_port"} for h in res.hits)


async def test_count_precheck_blocks_large_hit_queries(
    es_reader: AsyncElasticsearch, cic_index: str
) -> None:
    q = {"query": MATCH_ALL, "size": 20}
    res = await execute(es_reader, cic_index, q, PolicyConfig(max_hits=100))
    assert res.blocked
    assert res.hits == []
    failed = [c for c in res.checks if not c.passed]
    assert [c.name for c in failed] == ["hit_count_cap"]
    assert failed[0].detail == (
        "Matches 3,000 documents (limit 100). Narrow the time window or filters."
    )


async def test_count_precheck_passes_and_reports_check(
    es_reader: AsyncElasticsearch, cic_index: str
) -> None:
    q = {"query": MATCH_ALL, "size": 3}
    res = await execute(es_reader, cic_index, q, PolicyConfig(max_hits=10000))
    assert not res.blocked
    cap = [c for c in res.checks if c.name == "hit_count_cap"]
    assert len(cap) == 1 and cap[0].passed


async def test_size_zero_skips_precheck(es_reader: AsyncElasticsearch, cic_index: str) -> None:
    q = {
        "query": MATCH_ALL,
        "size": 0,
        "aggs": {"n": {"value_count": {"field": "dst_port"}}},
    }
    res = await execute(es_reader, cic_index, q, PolicyConfig(max_hits=100))
    assert not res.blocked
    assert res.hits == []
    assert res.total == 3000
    assert all(c.name != "hit_count_cap" for c in res.checks)


async def test_malformed_query_raises(es_reader: AsyncElasticsearch, cic_index: str) -> None:
    q = {"query": {"range": {"dst_port": "not-an-object"}}, "size": 1}
    with pytest.raises(BadRequestError):
        await execute(es_reader, cic_index, q, PolicyConfig())


async def test_fetch_all_ids_ignores_size(es_reader: AsyncElasticsearch, cic_index: str) -> None:
    query = {"term": {"attack_type": "PortScan"}}
    count = (await es_reader.count(index=cic_index, query=query))["count"]
    assert count > 5
    ids = await fetch_all_ids(es_reader, cic_index, {"query": query, "size": 5})
    assert len(ids) == count


async def test_fetch_all_ids_pages_past_one_page(
    es_reader: AsyncElasticsearch, cic_index: str
) -> None:
    ids = await fetch_all_ids(es_reader, cic_index, {"query": MATCH_ALL}, limit=5000)
    assert len(ids) == 3000


async def test_fetch_all_ids_over_limit_raises(
    es_reader: AsyncElasticsearch, cic_index: str
) -> None:
    with pytest.raises(ValueError, match="exceed limit 10"):
        await fetch_all_ids(es_reader, cic_index, {"query": MATCH_ALL}, limit=10)


async def test_executor_uses_reader_cannot_write(
    es_reader: AsyncElasticsearch, cic_index: str
) -> None:
    with pytest.raises(AuthorizationException) as exc:
        await es_reader.index(index=cic_index, document={"x": 1})
    assert exc.value.status_code == 403
