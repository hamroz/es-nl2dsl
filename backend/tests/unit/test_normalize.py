from __future__ import annotations

from es_nl2dsl.dsl.normalize import normalize


def test_normalize_equivalent_queries_equal() -> None:
    a = {
        "bool": {
            "filter": [
                {"term": {"src_ip": "1.1.1.1"}},
                {"range": {"@timestamp": {"gte": "2017-07-05T00:00:00Z"}}},
            ],
        }
    }
    b = {
        "bool": {
            "must": [
                {"range": {"@timestamp": {"gte": "2017-07-05T03:00:00+03:00"}}},
                {"terms": {"src_ip": ["1.1.1.1"]}},
            ],
        }
    }
    assert normalize(a) == normalize(b)


def test_normalize_single_clause_and_numbers() -> None:
    a = {"bool": {"filter": [{"range": {"bytes_in": {"gte": 10}}}]}}
    b = {"range": {"bytes_in": {"gte": 10.0}}}
    assert normalize(a) == normalize(b)


def test_normalize_whole_request_body() -> None:
    a = {"query": {"bool": {"filter": [{"term": {"a": 1}}]}}, "size": 5}
    assert normalize(a) == {"query": {"term": {"a": 1}}, "size": 5}


def test_normalize_nested_filter_bool_merged() -> None:
    a = {"bool": {"filter": [{"term": {"a": 1}}, {"bool": {"filter": [{"term": {"b": 2}}]}}]}}
    b = {"bool": {"filter": [{"term": {"b": 2}}, {"term": {"a": 1}}]}}
    assert normalize(a) == normalize(b)


def test_normalize_different_queries_differ() -> None:
    a = {"bool": {"filter": [{"term": {"src_ip": "1.1.1.1"}}]}}
    b = {"bool": {"filter": [{"term": {"src_ip": "1.1.1.2"}}]}}
    c = {"bool": {"must_not": [{"term": {"src_ip": "1.1.1.1"}}]}}
    assert normalize(a) != normalize(b)
    assert normalize(a) != normalize(c)
    assert normalize({"terms": {"p": [1, 2]}}) != normalize({"term": {"p": 1}})
