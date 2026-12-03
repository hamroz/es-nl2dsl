from __future__ import annotations

import pytest
from elasticsearch import AsyncElasticsearch

from es_nl2dsl.indices import IndexConfig
from es_nl2dsl.schema.profile import build_profile

pytestmark = pytest.mark.integration


async def test_build_profile_on_fixture(
    es_reader: AsyncElasticsearch,
    configs: list[IndexConfig],
    cic_index: str,
) -> None:
    cfg = next(c for c in configs if c.name == cic_index)

    profile = await build_profile(es_reader, cfg)

    assert 2900 <= profile.doc_count <= 3100
    attack = profile.field("attack_type")
    assert attack is not None and attack.enumerable
    assert "PortScan" in attack.top_values
    assert attack.cardinality == len(attack.top_values)
    src_ip = profile.field("src_ip")
    assert src_ip is not None and src_ip.kind == "ip"
    assert src_ip.cardinality is not None
    # the fixture has few distinct IPs, so all of them are listed; otherwise the top 10 are
    assert src_ip.enumerable == (src_ip.cardinality <= cfg.policy.enumerable_max_cardinality)
    if src_ip.enumerable:
        assert len(src_ip.top_values) == src_ip.cardinality
    else:
        assert len(src_ip.top_values) == 10
    dst_port = profile.field("dst_port")
    assert dst_port is not None and dst_port.kind == "numeric"
    assert len(dst_port.top_values) <= max(10, cfg.policy.enumerable_max_cardinality)
    ts = profile.field("@timestamp")
    assert ts is not None and ts.kind == "date" and ts.top_values == []
    assert profile.field("nope") is None
