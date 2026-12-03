from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, cast

import jsonschema
import pytest

from es_nl2dsl.dsl.ir import GeneratedQuery
from es_nl2dsl.indices import IndexConfig
from es_nl2dsl.schema.output_schema import build_output_schema
from es_nl2dsl.schema.profile import FieldInfo, FieldKind, IndexProfile, ProfileCache

ALLOWED_KEYWORDS = {
    "type",
    "enum",
    "const",
    "properties",
    "required",
    "additionalProperties",
    "items",
    "anyOf",
    "description",
}


def _cfg() -> IndexConfig:
    return IndexConfig(
        name="t",
        description="d",
        time_field="@timestamp",
        data_span=(datetime(2017, 7, 3, tzinfo=UTC), datetime(2017, 7, 8, tzinfo=UTC)),
        reference_now=datetime(2017, 7, 7, tzinfo=UTC),
        field_notes={},
    )


def _fi(name: str, kind: FieldKind) -> FieldInfo:
    return FieldInfo(
        name=name,
        es_type=kind,
        kind=kind,
        top_values=[],
        cardinality=None,
        enumerable=False,
    )


def _profile(*fields: FieldInfo) -> IndexProfile:
    return IndexProfile(index="t", doc_count=10, fields=list(fields), built_at=datetime.now(UTC))


def _six() -> IndexProfile:
    return _profile(
        _fi("attack_type", "keyword"),
        _fi("src_ip", "ip"),
        _fi("dst_port", "numeric"),
        _fi("bytes_out", "numeric"),
        _fi("@timestamp", "date"),
        _fi("flagged", "boolean"),
    )


def _variants(schema: dict[str, Any], clause_path: str) -> list[dict[str, Any]]:
    props = schema["properties"]["where"]["properties"][clause_path]["items"]["anyOf"]
    return cast(list[dict[str, Any]], props)


def _by_kind(variants: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {v["properties"]["kind"]["const"]: v for v in variants}


def test_range_field_enum_excludes_keywords_and_time_field() -> None:
    schema = build_output_schema(_six(), _cfg())
    rng = _by_kind(_variants(schema, "filter"))["range"]
    assert sorted(rng["properties"]["field"]["enum"]) == ["bytes_out", "dst_port"]


def test_term_field_enum() -> None:
    schema = build_output_schema(_six(), _cfg())
    kinds = _by_kind(_variants(schema, "filter"))
    expected = ["attack_type", "bytes_out", "dst_port", "flagged", "src_ip"]
    assert sorted(kinds["term"]["properties"]["field"]["enum"]) == expected
    assert sorted(kinds["terms"]["properties"]["field"]["enum"]) == expected  # R8
    assert len(kinds["exists"]["properties"]["field"]["enum"]) == 6
    sort_enum = schema["properties"]["sort"]["items"]["properties"]["field"]["enum"]
    assert sorted(sort_enum) == ["@timestamp", "attack_type", "bytes_out", "dst_port"]
    assert len(schema["properties"]["fields"]["anyOf"][1]["items"]["enum"]) == 6


def _walk(node: Any, visit: Any) -> None:
    if isinstance(node, dict):
        d = cast(dict[str, Any], node)
        visit(d)
        for key, value in d.items():
            if key == "properties":
                for sub in cast(dict[str, Any], value).values():
                    _walk(sub, visit)
            elif key in ("items", "additionalProperties"):
                _walk(value, visit)
            elif key == "anyOf":
                for sub in cast(list[Any], value):
                    _walk(sub, visit)


def test_schema_is_strict() -> None:
    schema = build_output_schema(_six(), _cfg())
    jsonschema.Draft202012Validator.check_schema(schema)
    seen_objects = 0

    def check(node: dict[str, Any]) -> None:
        nonlocal seen_objects
        assert "oneOf" not in node and "$ref" not in node
        if node.get("type") == "object":
            seen_objects += 1
            assert node["additionalProperties"] is False
            assert sorted(node["required"]) == sorted(node["properties"])

    _walk(schema, check)
    assert seen_objects >= 8


def test_schema_uses_only_portable_keywords() -> None:
    schema = build_output_schema(_six(), _cfg())

    def check(node: dict[str, Any]) -> None:
        assert set(node) <= ALLOWED_KEYWORDS, set(node) - ALLOWED_KEYWORDS

    _walk(schema, check)
    text = json.dumps(schema)
    for banned in ("format", "minLength", "maxLength", "minItems", "maxItems", "pattern"):
        assert f'"{banned}"' not in text


def _instance() -> dict[str, Any]:
    return {
        "reasoning": "port scans against ssh",
        "abstain": False,
        "abstain_reason": None,
        "time_range": {"gte": "2017-07-05T00:00:00Z", "lte": None},
        "where": {
            "filter": [
                {"kind": "term", "field": "attack_type", "value": "PortScan"},
                {"kind": "terms", "field": "dst_port", "values": [22, 80]},
                {
                    "kind": "range",
                    "field": "bytes_out",
                    "gte": 100,
                    "gt": None,
                    "lte": None,
                    "lt": "5000",
                },
                {
                    "kind": "bool",
                    "filter": [],
                    "should": [
                        {"kind": "term", "field": "flagged", "value": True},
                        {"kind": "exists", "field": "src_ip"},
                    ],
                    "must_not": [],
                    "minimum_should_match": 1,
                },
            ],
            "should": [],
            "must_not": [{"kind": "term", "field": "src_ip", "value": "10.0.0.1"}],
            "minimum_should_match": None,
        },
        "size": 10,
        "sort": [{"field": "bytes_out", "order": "desc"}],
        "fields": ["src_ip", "attack_type"],
    }


def test_valid_instance_parses_as_generated_query() -> None:
    schema = build_output_schema(_six(), _cfg())
    inst = _instance()
    jsonschema.validate(inst, schema)
    GeneratedQuery.model_validate(inst)


def test_abstain_instance_with_nulls() -> None:
    schema = build_output_schema(_six(), _cfg())
    inst = _instance()
    inst.update(abstain=True, abstain_reason="no", time_range=None, size=None, fields=None)
    inst["sort"] = []
    inst["where"] = {"filter": [], "should": [], "must_not": [], "minimum_should_match": None}
    jsonschema.validate(inst, schema)
    GeneratedQuery.model_validate(inst)


def test_schema_rejects_unknown_field() -> None:
    schema = build_output_schema(_six(), _cfg())
    inst = _instance()
    inst["where"]["filter"][0]["field"] = "bytes_transferred"
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(inst, schema)


def test_schema_rejects_keyword_in_range_and_time_field() -> None:
    schema = build_output_schema(_six(), _cfg())
    for bad in ("attack_type", "@timestamp"):
        inst = _instance()
        inst["where"]["filter"][2]["field"] = bad
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(inst, schema)


def test_leaf_variant_omitted_when_no_field_of_kind() -> None:
    profile = _profile(_fi("attack_type", "keyword"), _fi("note", "text"))
    schema = build_output_schema(profile, _cfg())
    kinds = _by_kind(_variants(schema, "filter"))
    assert set(kinds) == {"term", "terms", "exists", "bool"}  # no numeric/date: no range
    inner = _by_kind(kinds["bool"]["properties"]["filter"]["items"]["anyOf"])
    assert set(inner) == {"term", "terms", "exists"}
    assert "note" not in kinds["term"]["properties"]["field"]["enum"]
    # sort has no eligible field except attack_type; with no keyword either, falls back to _score
    only_text = build_output_schema(_profile(_fi("note", "text")), _cfg())
    assert only_text["properties"]["sort"]["items"]["properties"]["field"]["enum"] == ["_score"]
    jsonschema.Draft202012Validator.check_schema(only_text)


def test_empty_profile_rejected() -> None:
    with pytest.raises(ValueError):
        build_output_schema(_profile(), _cfg())


class _FakeEs:
    pass


async def test_profile_cache_expiry(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    async def fake_build(es: object, cfg: IndexConfig) -> IndexProfile:
        calls.append(cfg.name)
        return _six()

    monkeypatch.setattr("es_nl2dsl.schema.profile.build_profile", fake_build)
    now = [100.0]
    cache = ProfileCache(cast(Any, _FakeEs()), ttl_s=600, clock=lambda: now[0])
    cfg = _cfg()
    first = await cache.get(cfg)
    assert await cache.get(cfg) is first
    now[0] += 599
    assert await cache.get(cfg) is first
    assert len(calls) == 1
    now[0] += 2
    second = await cache.get(cfg)
    assert second is not first
    assert len(calls) == 2
