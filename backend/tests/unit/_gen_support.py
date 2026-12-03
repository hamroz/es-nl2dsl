"""Shared builders for the prompt and pipeline unit tests."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from es_nl2dsl.config import Settings
from es_nl2dsl.indices import IndexConfig, load_index_config
from es_nl2dsl.schema.profile import FieldInfo, IndexProfile


def settings() -> Settings:
    return Settings(  # pyright: ignore[reportCallIssue]
        _env_file=None,  # pyright: ignore[reportCallIssue]
        es_admin_password="a",  # pyright: ignore[reportArgumentType]
        es_reader_password="r",  # pyright: ignore[reportArgumentType]
    )


def cic_cfg() -> IndexConfig:
    return load_index_config("cic-ids2017", settings())


def profile() -> IndexProfile:
    def fi(
        name: str,
        es_type: str,
        kind: str,
        top: list[str | int | float] | None = None,
        enumerable: bool = False,
    ) -> FieldInfo:
        return FieldInfo.model_validate(
            {
                "name": name,
                "es_type": es_type,
                "kind": kind,
                "top_values": top or [],
                "cardinality": len(top) if top else None,
                "enumerable": enumerable,
            }
        )

    return IndexProfile(
        index="cic-ids2017",
        doc_count=100,
        fields=[
            fi("attack_type", "keyword", "keyword", ["BENIGN", "Bot", "PortScan"], True),
            fi("src_ip", "ip", "ip", ["172.16.0.1", "192.168.10.5"]),
            fi("dst_ip", "ip", "ip"),
            fi("dst_port", "long", "numeric"),
            fi("bytes_out", "long", "numeric"),
            fi("@timestamp", "date", "date"),
        ],
        built_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def empty_where(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "filter": [],
        "should": [],
        "must_not": [],
        "minimum_should_match": None,
    }
    base.update(kw)
    return base


def ir_dict(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "reasoning": "r",
        "abstain": False,
        "abstain_reason": None,
        "time_range": {"gte": "2017-07-07T09:00:00Z", "lte": "2017-07-07T15:00:00Z"},
        "where": empty_where(filter=[{"kind": "term", "field": "attack_type", "value": "Bot"}]),
        "size": None,
        "sort": [],
        "fields": None,
    }
    base.update(kw)
    return base


def ir_json(**kw: Any) -> str:
    return json.dumps(ir_dict(**kw))
