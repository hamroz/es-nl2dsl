"""Strict JSON Schema for ``GeneratedQuery``, specialised to one index's fields.

Only the portable strict subset is used: ``type``, ``enum``, ``const``, ``properties``,
``required``, ``additionalProperties: false``, ``items``, ``anyOf`` and ``description``.
Bounds (lengths, item counts, "range needs a bound") are left to the Pydantic models.

Empty enums are never emitted (providers reject them). A leaf variant whose field kind has
no fields in the profile (for example ``range`` with no numeric or date field) is omitted
from the ``anyOf``. ``sort`` items cannot be omitted, so with no sortable field the enum
falls back to ``["_score"]``, which is a valid Elasticsearch sort key. A profile with no
fields at all raises ``ValueError``.
"""

from __future__ import annotations

from typing import Any

from es_nl2dsl.indices import IndexConfig
from es_nl2dsl.schema.profile import FieldKind, IndexProfile

Schema = dict[str, Any]


def _obj(properties: dict[str, Schema]) -> Schema:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def _names(profile: IndexProfile, kinds: set[FieldKind], exclude: str | None = None) -> list[str]:
    return [f.name for f in profile.fields if f.kind in kinds and f.name != exclude]


def _field(names: list[str]) -> Schema:
    return {"type": "string", "enum": names}


_SCALAR: Schema = {
    "anyOf": [{"type": "string"}, {"type": "number"}, {"type": "boolean"}],
}
_LIST_SCALAR: Schema = {"anyOf": [{"type": "string"}, {"type": "number"}]}
_BOUND: Schema = {
    "anyOf": [{"type": "number"}, {"type": "string"}, {"type": "null"}],
    "description": "number, or an ISO-8601 string for date fields; null if unused",
}


def _leaf_variants(profile: IndexProfile, cfg: IndexConfig) -> list[Schema]:
    term_fields = _names(profile, {"keyword", "ip", "numeric", "boolean"})
    range_fields = _names(profile, {"numeric", "date"}, exclude=cfg.time_field)
    all_fields = _names(profile, {"keyword", "ip", "numeric", "date", "boolean", "text"})
    variants: list[Schema] = []
    if term_fields:
        variants.append(
            _obj(
                {
                    "kind": {"const": "term"},
                    "field": _field(term_fields),
                    "value": _SCALAR,
                }
            )
        )
        variants.append(
            _obj(
                {
                    "kind": {"const": "terms"},
                    "field": _field(term_fields),
                    "values": {"type": "array", "items": _LIST_SCALAR},
                }
            )
        )
    if range_fields:
        variants.append(
            _obj(
                {
                    "kind": {"const": "range"},
                    "field": _field(range_fields),
                    "gte": _BOUND,
                    "gt": _BOUND,
                    "lte": _BOUND,
                    "lt": _BOUND,
                }
            )
        )
    if all_fields:
        variants.append(_obj({"kind": {"const": "exists"}, "field": _field(all_fields)}))
    return variants


def _clause_lists(item: Schema) -> dict[str, Schema]:
    return {
        "filter": {"type": "array", "items": item},
        "should": {"type": "array", "items": item},
        "must_not": {"type": "array", "items": item},
        "minimum_should_match": {"type": ["integer", "null"]},
    }


def build_output_schema(profile: IndexProfile, cfg: IndexConfig) -> Schema:
    if not profile.fields:
        raise ValueError(f"index {profile.index!r} has no profiled fields")
    leaves = _leaf_variants(profile, cfg)
    leaf_item: Schema = {"anyOf": leaves}
    inner = _obj({"kind": {"const": "bool"}, **_clause_lists(leaf_item)})
    outer_item: Schema = {"anyOf": [*leaves, inner]}

    iso: Schema = {
        "anyOf": [{"type": "string"}, {"type": "null"}],
        "description": "UTC ISO-8601 timestamp, e.g. 2017-07-05T00:00:00Z; null if open-ended",
    }
    sort_fields = _names(profile, {"numeric", "date", "keyword"}) or ["_score"]
    all_names = [f.name for f in profile.fields]

    return _obj(
        {
            "reasoning": {"type": "string", "description": "short explanation of the mapping"},
            "abstain": {"type": "boolean"},
            "abstain_reason": {"type": ["string", "null"]},
            "time_range": {
                "anyOf": [{"type": "null"}, _obj({"gte": iso, "lte": iso})],
                "description": f"time window on {cfg.time_field}; null if none",
            },
            "where": _obj(_clause_lists(outer_item)),
            "size": {"type": ["integer", "null"]},
            "sort": {
                "type": "array",
                "items": _obj({"field": _field(sort_fields), "order": {"enum": ["asc", "desc"]}}),
            },
            "fields": {
                "anyOf": [{"type": "null"}, {"type": "array", "items": _field(all_names)}],
                "description": "fields to return; null for all",
            },
        }
    )
