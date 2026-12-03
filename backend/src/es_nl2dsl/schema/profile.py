"""Index profile: field kinds, cardinalities and (for low-cardinality fields) all values."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal, cast

from elasticsearch import AsyncElasticsearch
from pydantic import BaseModel

from es_nl2dsl.indices import IndexConfig

logger = logging.getLogger(__name__)

FieldKind = Literal["keyword", "ip", "numeric", "date", "boolean", "text"]

_NUMERIC_TYPES = {
    "byte",
    "short",
    "integer",
    "long",
    "unsigned_long",
    "float",
    "half_float",
    "double",
    "scaled_float",
}
_KEYWORD_TYPES = {"keyword", "constant_keyword", "wildcard"}
_TEXT_TYPES = {"text", "match_only_text"}
_DATE_TYPES = {"date", "date_nanos"}

_KEYWORD_TERMS_SIZE = 50
_SMALL_TERMS_SIZE = 10


class FieldInfo(BaseModel):
    name: str
    es_type: str
    kind: FieldKind
    top_values: list[str | int | float]
    cardinality: int | None
    enumerable: bool


class IndexProfile(BaseModel):
    index: str
    doc_count: int
    fields: list[FieldInfo]
    built_at: datetime

    def field(self, name: str) -> FieldInfo | None:
        for f in self.fields:
            if f.name == name:
                return f
        return None


def _kind_of(es_type: str) -> FieldKind | None:
    if es_type in _KEYWORD_TYPES:
        return "keyword"
    if es_type == "ip":
        return "ip"
    if es_type in _NUMERIC_TYPES:
        return "numeric"
    if es_type in _DATE_TYPES:
        return "date"
    if es_type == "boolean":
        return "boolean"
    if es_type in _TEXT_TYPES:
        return "text"
    return None


def _flatten(properties: dict[str, Any], prefix: str = "") -> dict[str, str]:
    out: dict[str, str] = {}
    for name, spec in properties.items():
        spec_d = cast(dict[str, Any], spec)
        full = f"{prefix}{name}"
        if "properties" in spec_d:
            out.update(_flatten(cast(dict[str, Any], spec_d["properties"]), f"{full}."))
        elif "type" in spec_d:
            out[full] = str(spec_d["type"])
    return out


def _is_port(name: str) -> bool:
    return name.endswith("_port")


def _terms_size(f: tuple[str, FieldKind], cardinality: int, threshold: int) -> int | None:
    name, kind = f
    enumerable = cardinality <= threshold
    if kind == "keyword":
        return max(_KEYWORD_TERMS_SIZE, threshold) if enumerable else _KEYWORD_TERMS_SIZE
    if kind == "ip" or (kind == "numeric" and _is_port(name)):
        return max(_SMALL_TERMS_SIZE, threshold) if enumerable else _SMALL_TERMS_SIZE
    if kind == "numeric" and enumerable:
        return max(threshold, 1)
    return None  # high-cardinality numeric, text, date, boolean: no terms agg


def _bucket_value(key: Any) -> str | int | float:
    if isinstance(key, bool):
        return int(key)
    if isinstance(key, (int, float)):
        return key
    return str(key)


async def build_profile(es: AsyncElasticsearch, cfg: IndexConfig) -> IndexProfile:
    mapping = await es.indices.get_mapping(index=cfg.name)
    types: dict[str, str] = {}
    for body in mapping.body.values():
        types.update(_flatten(body.get("mappings", {}).get("properties", {})))
    kinds: list[tuple[str, str, FieldKind]] = []
    for name, es_type in sorted(types.items()):
        kind = _kind_of(es_type)
        if kind is not None:
            kinds.append((name, es_type, kind))

    doc_count = int((await es.count(index=cfg.name))["count"])
    threshold = cfg.policy.enumerable_max_cardinality

    agg_fields: list[tuple[str, FieldKind]] = [
        (n, k) for n, _, k in kinds if k in ("keyword", "ip", "numeric")
    ]
    cardinalities: dict[str, int] = {}
    if agg_fields:
        resp = await es.search(
            index=cfg.name,
            size=0,
            aggs={
                f"c{i}": {"cardinality": {"field": n, "precision_threshold": max(3000, threshold)}}
                for i, (n, _) in enumerate(agg_fields)
            },
        )
        for i, (n, _) in enumerate(agg_fields):
            cardinalities[n] = int(resp["aggregations"][f"c{i}"]["value"])

    term_aggs: dict[str, tuple[str, dict[str, Any]]] = {}
    for i, (n, k) in enumerate(agg_fields):
        size = _terms_size((n, k), cardinalities[n], threshold)
        if size is not None:
            term_aggs[n] = (f"t{i}", {"terms": {"field": n, "size": size}})
    top: dict[str, list[str | int | float]] = {}
    if term_aggs:
        resp = await es.search(
            index=cfg.name, size=0, aggs={agg_name: spec for agg_name, spec in term_aggs.values()}
        )
        for n, (agg_name, _) in term_aggs.items():
            buckets = resp["aggregations"][agg_name]["buckets"]
            top[n] = [_bucket_value(b["key"]) for b in buckets]

    fields: list[FieldInfo] = []
    for name, es_type, kind in kinds:
        card = cardinalities.get(name)
        fields.append(
            FieldInfo(
                name=name,
                es_type=es_type,
                kind=kind,
                top_values=top.get(name, []),
                cardinality=card,
                enumerable=card is not None and card <= threshold,
            )
        )
    logger.info("profiled %s: %d docs, %d fields", cfg.name, doc_count, len(fields))
    return IndexProfile(
        index=cfg.name, doc_count=doc_count, fields=fields, built_at=datetime.now(UTC)
    )


class ProfileCache:
    """In-memory per-index profile cache with a TTL. ``clock`` is injectable for tests."""

    def __init__(
        self,
        es: AsyncElasticsearch,
        ttl_s: float = 600,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._es = es
        self._ttl_s = ttl_s
        self._clock = clock
        self._entries: dict[str, tuple[float, IndexProfile]] = {}

    async def get(self, cfg: IndexConfig) -> IndexProfile:
        now = self._clock()
        hit = self._entries.get(cfg.name)
        if hit is not None and now - hit[0] < self._ttl_s:
            return hit[1]
        profile = await build_profile(self._es, cfg)
        self._entries[cfg.name] = (self._clock(), profile)
        return profile
