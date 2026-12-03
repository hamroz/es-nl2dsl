from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from es_nl2dsl.dsl.compile import to_es
from es_nl2dsl.dsl.ir import (
    BoolInner,
    BoolOuter,
    GeneratedQuery,
    RangeFilter,
    TermFilter,
    TimeRange,
)
from es_nl2dsl.indices import IndexConfig


@pytest.fixture
def cfg() -> IndexConfig:
    return IndexConfig(
        name="t",
        description="t",
        time_field="@timestamp",
        data_span=(datetime(2017, 7, 3, tzinfo=UTC), datetime(2017, 7, 8, tzinfo=UTC)),
        reference_now=datetime(2017, 7, 7, tzinfo=UTC),
        field_notes={},
    )


def make(**kw: Any) -> GeneratedQuery:
    base: dict[str, Any] = {
        "reasoning": "r",
        "abstain": False,
        "abstain_reason": None,
        "time_range": None,
        "where": {"filter": [], "should": [], "must_not": [], "minimum_should_match": None},
        "size": None,
        "sort": [],
        "fields": None,
    }
    base.update(kw)
    return GeneratedQuery.model_validate(base)


def where(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "filter": [],
        "should": [],
        "must_not": [],
        "minimum_should_match": None,
    }
    base.update(kw)
    return base


def test_compile_time_and_term(cfg: IndexConfig) -> None:
    q = make(
        time_range=TimeRange(
            gte=datetime(2017, 7, 5, 0, 0, 0, tzinfo=UTC),
            lte=datetime(2017, 7, 5, 23, 59, 59, tzinfo=UTC),
        ),
        where=where(filter=[{"kind": "term", "field": "src_ip", "value": "192.168.10.50"}]),
    )
    assert to_es(q, cfg) == {
        "query": {
            "bool": {
                "filter": [
                    {
                        "range": {
                            "@timestamp": {
                                "gte": "2017-07-05T00:00:00Z",
                                "lte": "2017-07-05T23:59:59Z",
                            }
                        }
                    },
                    {"term": {"src_ip": "192.168.10.50"}},
                ]
            }
        },
        "size": 20,
    }


def test_compile_should_with_minimum(cfg: IndexConfig) -> None:
    q = make(
        where=where(
            should=[
                {"kind": "term", "field": "dst_port", "value": 22},
                {"kind": "term", "field": "dst_port", "value": 23},
            ],
            must_not=[{"kind": "exists", "field": "attack_type"}],
            minimum_should_match=1,
        ),
        size=5,
        sort=[{"field": "@timestamp", "order": "desc"}],
        fields=["src_ip"],
    )
    assert to_es(q, cfg) == {
        "query": {
            "bool": {
                "should": [
                    {"term": {"dst_port": 22}},
                    {"term": {"dst_port": 23}},
                ],
                "must_not": [{"exists": {"field": "attack_type"}}],
                "minimum_should_match": 1,
            }
        },
        "size": 5,
        "sort": [{"@timestamp": {"order": "desc"}}],
        "_source": {"includes": ["src_ip"]},
    }


def test_compile_nested_bool_inner(cfg: IndexConfig) -> None:
    q = make(
        where=where(
            filter=[
                {
                    "kind": "bool",
                    "filter": [],
                    "should": [
                        {"kind": "terms", "field": "protocol", "values": [6, 17]},
                        {
                            "kind": "range",
                            "field": "bytes_in",
                            "gte": 10,
                            "gt": None,
                            "lte": None,
                            "lt": None,
                        },
                    ],
                    "must_not": [],
                    "minimum_should_match": 1,
                }
            ]
        )
    )
    assert to_es(q, cfg, default_size=7) == {
        "query": {
            "bool": {
                "filter": [
                    {
                        "bool": {
                            "should": [
                                {"terms": {"protocol": [6, 17]}},
                                {"range": {"bytes_in": {"gte": 10.0}}},
                            ],
                            "minimum_should_match": 1,
                        }
                    }
                ]
            }
        },
        "size": 7,
    }


def test_empty_where_is_match_all(cfg: IndexConfig) -> None:
    assert to_es(make(), cfg)["query"] == {"match_all": {}}


def test_abstain_not_compiled(cfg: IndexConfig) -> None:
    with pytest.raises(ValueError, match="abstain"):
        to_es(make(abstain=True, abstain_reason="no"), cfg)


def test_range_requires_a_bound() -> None:
    with pytest.raises(ValidationError):
        RangeFilter.model_validate(
            {"kind": "range", "field": "x", "gte": None, "gt": None, "lte": None, "lt": None}
        )


def test_extra_keys_rejected() -> None:
    with pytest.raises(ValidationError):
        TermFilter.model_validate({"kind": "term", "field": "a", "value": 1, "boost": 2})


def test_depth_three_rejected() -> None:
    inner: dict[str, Any] = {
        "kind": "bool",
        "filter": [],
        "should": [],
        "must_not": [],
        "minimum_should_match": None,
    }
    with pytest.raises(ValidationError):
        BoolInner.model_validate({**inner, "filter": [inner]})
    BoolOuter.model_validate(where(filter=[inner]))


def test_naive_datetime_rejected() -> None:
    with pytest.raises(ValidationError):
        TimeRange.model_validate({"gte": datetime(2017, 7, 5), "lte": None})


def test_terms_bounds() -> None:
    with pytest.raises(ValidationError):
        make(where=where(filter=[{"kind": "terms", "field": "a", "values": []}]))


def test_should_only_with_time_range_keeps_minimum(cfg: IndexConfig) -> None:
    q = make(
        time_range=TimeRange(gte=datetime(2017, 7, 5, tzinfo=UTC), lte=None),
        where=where(
            should=[
                {"kind": "term", "field": "dst_port", "value": 22},
                {"kind": "term", "field": "dst_port", "value": 23},
            ]
        ),
    )
    assert to_es(q, cfg) == {
        "query": {
            "bool": {
                "should": [{"term": {"dst_port": 22}}, {"term": {"dst_port": 23}}],
                "filter": [{"range": {"@timestamp": {"gte": "2017-07-05T00:00:00Z"}}}],
                "minimum_should_match": 1,
            }
        },
        "size": 20,
    }


def test_should_only_without_filter_has_no_minimum(cfg: IndexConfig) -> None:
    q = make(where=where(should=[{"kind": "term", "field": "a", "value": 1}]))
    assert to_es(q, cfg)["query"] == {"bool": {"should": [{"term": {"a": 1}}]}}


def test_bool_inner_filter_plus_should_gets_minimum(cfg: IndexConfig) -> None:
    q = make(
        where=where(
            filter=[
                {
                    "kind": "bool",
                    "filter": [{"kind": "term", "field": "a", "value": 1}],
                    "should": [{"kind": "term", "field": "b", "value": 2}],
                    "must_not": [],
                    "minimum_should_match": None,
                }
            ]
        )
    )
    assert to_es(q, cfg)["query"] == {
        "bool": {
            "filter": [
                {
                    "bool": {
                        "filter": [{"term": {"a": 1}}],
                        "should": [{"term": {"b": 2}}],
                        "minimum_should_match": 1,
                    }
                }
            ]
        }
    }
