from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from es_nl2dsl.dsl.ir import GeneratedQuery
from es_nl2dsl.guardrails.policy import (
    PolicyReport,
    apply_default_window,
    validate_query,
)
from es_nl2dsl.indices import IndexConfig
from es_nl2dsl.schema.profile import FieldInfo, IndexProfile

SPAN_START = datetime(2017, 7, 3, 11, tzinfo=UTC)
SPAN_END = datetime(2017, 7, 8, tzinfo=UTC)

CHECK_ORDER = [
    "fields_known",
    "field_types",
    "known_values",
    "time_window_present",
    "time_window_valid",
    "time_window_max",
    "time_window_overlaps_data",
    "size_cap",
]


@pytest.fixture
def cfg() -> IndexConfig:
    return IndexConfig(
        name="t",
        description="t",
        time_field="@timestamp",
        data_span=(SPAN_START, SPAN_END),
        reference_now=datetime(2017, 7, 7, 21, tzinfo=UTC),
        field_notes={},
    )


@pytest.fixture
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
        index="t",
        doc_count=10,
        fields=[
            fi("attack_type", "keyword", "keyword", ["BENIGN", "Bot", "PortScan", "DDoS"], True),
            fi("protocol", "keyword", "keyword"),
            fi("src_ip", "ip", "ip"),
            fi("dst_port", "long", "numeric"),
            fi("code", "long", "numeric", [22, 80, 443], True),
            fi("is_fwd", "boolean", "boolean"),
            fi("@timestamp", "date", "date"),
        ],
        built_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def make(**kw: Any) -> GeneratedQuery:
    base: dict[str, Any] = {
        "reasoning": "r",
        "abstain": False,
        "abstain_reason": None,
        "time_range": {
            "gte": datetime(2017, 7, 4, tzinfo=UTC),
            "lte": datetime(2017, 7, 5, tzinfo=UTC),
        },
        "where": {"filter": [], "should": [], "must_not": [], "minimum_should_match": None},
        "size": 10,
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


def term(field: str, value: Any) -> dict[str, Any]:
    return {"kind": "term", "field": field, "value": value}


def rng(field: str, **kw: Any) -> dict[str, Any]:
    b: dict[str, Any] = {"gte": None, "gt": None, "lte": None, "lt": None}
    b.update(kw)
    return {"kind": "range", "field": field, **b}


def failed(report: PolicyReport) -> list[str]:
    return [c.name for c in report.checks if not c.passed]


def detail(report: PolicyReport, name: str) -> str:
    return next(c.detail for c in report.checks if c.name == name)


def test_valid_query_passes_all_checks(profile: IndexProfile, cfg: IndexConfig) -> None:
    q = make(
        where=where(filter=[term("attack_type", "PortScan"), rng("dst_port", gte=1, lte=1024)]),
        sort=[{"field": "@timestamp", "order": "desc"}],
        fields=["src_ip", "@timestamp"],
    )
    report = validate_query(q, profile, cfg)
    assert [c.name for c in report.checks] == CHECK_ORDER
    assert report.passed
    assert failed(report) == []


def test_unknown_field_fails(profile: IndexProfile, cfg: IndexConfig) -> None:
    q = make(
        where=where(filter=[term("attack_typ", "Bot")]), sort=[{"field": "nope", "order": "asc"}]
    )
    report = validate_query(q, profile, cfg)
    assert failed(report) == ["fields_known"]
    d = detail(report, "fields_known")
    assert "attack_typ" in d and "nope" in d and "attack_type" in d


def test_unknown_field_in_fields_list_fails(profile: IndexProfile, cfg: IndexConfig) -> None:
    report = validate_query(make(fields=["src_ip", "bogus"]), profile, cfg)
    assert failed(report) == ["fields_known"]


def test_range_on_keyword_fails(profile: IndexProfile, cfg: IndexConfig) -> None:
    q = make(where=where(filter=[rng("protocol", gte="a")]))
    report = validate_query(q, profile, cfg)
    assert failed(report) == ["field_types"]
    assert "protocol" in detail(report, "field_types")


def test_bad_range_bound_types_fail(profile: IndexProfile, cfg: IndexConfig) -> None:
    q = make(where=where(filter=[rng("dst_port", gte="abc"), rng("@timestamp", gte="yesterday")]))
    report = validate_query(q, profile, cfg)
    assert failed(report) == ["field_types"]
    d = detail(report, "field_types")
    assert "dst_port" in d and "@timestamp" in d


def test_numeric_string_and_date_bounds_pass(profile: IndexProfile, cfg: IndexConfig) -> None:
    q = make(
        where=where(
            filter=[rng("dst_port", gte="80"), rng("@timestamp", gte="2017-07-04T00:00:00Z")]
        )
    )
    assert validate_query(q, profile, cfg).passed


def test_bad_ip_value_fails(profile: IndexProfile, cfg: IndexConfig) -> None:
    q = make(where=where(filter=[term("src_ip", "999.1.1.1")]))
    report = validate_query(q, profile, cfg)
    assert failed(report) == ["field_types"]
    assert "999.1.1.1" in detail(report, "field_types")


def test_cidr_value_passes(profile: IndexProfile, cfg: IndexConfig) -> None:
    q = make(where=where(filter=[term("src_ip", "192.168.10.0/24")]))
    assert validate_query(q, profile, cfg).passed


def test_term_type_mismatches_fail(profile: IndexProfile, cfg: IndexConfig) -> None:
    q = make(
        where=where(
            filter=[term("dst_port", "http"), term("is_fwd", "yes"), term("dst_port", True)]
        )
    )
    report = validate_query(q, profile, cfg)
    assert failed(report) == ["field_types"]
    d = detail(report, "field_types")
    assert d.count("does not fit") == 3
    assert '"http"' in d and '"yes"' in d and "value True" in d


@pytest.mark.parametrize("bad", ["nan", "inf", "-inf", "1_000", " 80", "80 ", "0x10", "", "1e999"])
def test_non_plain_numeric_strings_fail(profile: IndexProfile, cfg: IndexConfig, bad: str) -> None:
    for leaf in (term("dst_port", bad), rng("dst_port", gte=bad)):
        report = validate_query(make(where=where(filter=[leaf])), profile, cfg)
        assert failed(report) == ["field_types"], bad


def test_non_finite_float_fails(profile: IndexProfile, cfg: IndexConfig) -> None:
    q = make(where=where(filter=[term("dst_port", float("inf"))]))
    assert failed(validate_query(q, profile, cfg)) == ["field_types"]


@pytest.mark.parametrize("ok", ["80", "-1", "1.5", "+2", "1e3", ".5"])
def test_plain_numeric_strings_pass(profile: IndexProfile, cfg: IndexConfig, ok: str) -> None:
    q = make(where=where(filter=[term("dst_port", ok), rng("dst_port", gte=ok)]))
    assert validate_query(q, profile, cfg).passed


def test_sort_on_boolean_fails(profile: IndexProfile, cfg: IndexConfig) -> None:
    report = validate_query(make(sort=[{"field": "is_fwd", "order": "asc"}]), profile, cfg)
    assert failed(report) == ["field_types"]


def test_exists_on_any_known_field_passes(profile: IndexProfile, cfg: IndexConfig) -> None:
    q = make(where=where(filter=[{"kind": "exists", "field": "is_fwd"}]))
    assert validate_query(q, profile, cfg).passed


def test_unknown_field_is_not_double_reported(profile: IndexProfile, cfg: IndexConfig) -> None:
    q = make(where=where(filter=[rng("nope", gte=1), term("nope", "x")]))
    assert failed(validate_query(q, profile, cfg)) == ["fields_known"]


def test_unknown_value_on_enumerable_field_fails(profile: IndexProfile, cfg: IndexConfig) -> None:
    q = make(where=where(filter=[term("attack_type", "Port Scan")]))
    report = validate_query(q, profile, cfg)
    assert failed(report) == ["known_values"]
    assert '"PortScan"' in detail(report, "known_values")


def test_terms_values_are_each_checked(profile: IndexProfile, cfg: IndexConfig) -> None:
    q = make(
        where=where(
            filter=[{"kind": "terms", "field": "attack_type", "values": ["Bot", "Nonsense"]}]
        )
    )
    report = validate_query(q, profile, cfg)
    assert failed(report) == ["known_values"]
    d = detail(report, "known_values")
    assert "Nonsense" in d and '"Bot" is not a value' not in d
    assert d.count("is not a value") == 1


def test_no_close_match_lists_real_values(profile: IndexProfile, cfg: IndexConfig) -> None:
    q = make(where=where(filter=[term("attack_type", "zzzzzzzz")]))
    d = detail(validate_query(q, profile, cfg), "known_values")
    assert "BENIGN" in d and "DDoS" in d


def test_case_mismatch_suggests_correct_case(profile: IndexProfile, cfg: IndexConfig) -> None:
    q = make(where=where(filter=[term("attack_type", "bot")]))
    report = validate_query(q, profile, cfg)
    assert failed(report) == ["known_values"]
    assert '"Bot"' in detail(report, "known_values")


def test_numeric_value_matches_enumerable_numeric_field(
    profile: IndexProfile, cfg: IndexConfig
) -> None:
    ok = make(
        where=where(
            filter=[
                term("code", 22),
                term("code", 22.0),
                term("code", "22"),
                {"kind": "terms", "field": "code", "values": [80, "443"]},
            ]
        )
    )
    assert validate_query(ok, profile, cfg).passed
    bad = make(where=where(filter=[term("code", 23)]))
    assert failed(validate_query(bad, profile, cfg)) == ["known_values"]


def test_bool_inner_clauses_are_checked(profile: IndexProfile, cfg: IndexConfig) -> None:
    inner = {
        "kind": "bool",
        "filter": [term("ghost", 1)],
        "should": [term("attack_type", "Port Scan")],
        "must_not": [rng("protocol", gte="a")],
        "minimum_should_match": None,
    }
    q = make(where=where(must_not=[inner]))
    report = validate_query(q, profile, cfg)
    assert set(failed(report)) == {"fields_known", "field_types", "known_values"}


def test_default_window_applied_when_missing(cfg: IndexConfig) -> None:
    q, applied = apply_default_window(make(time_range=None), cfg)
    assert applied
    assert q.time_range is not None
    assert (q.time_range.gte, q.time_range.lte) == cfg.data_span
    q2, applied2 = apply_default_window(make(time_range={"gte": None, "lte": None}), cfg)
    assert applied2 and q2.time_range is not None
    assert q2.time_range.gte == SPAN_START


def test_default_window_fills_one_open_bound(cfg: IndexConfig) -> None:
    gte = datetime(2017, 7, 5, tzinfo=UTC)
    q, applied = apply_default_window(make(time_range={"gte": gte, "lte": None}), cfg)
    assert applied and q.time_range is not None
    assert (q.time_range.gte, q.time_range.lte) == (gte, SPAN_END)
    lte = datetime(2017, 7, 5, tzinfo=UTC)
    q, applied = apply_default_window(make(time_range={"gte": None, "lte": lte}), cfg)
    assert applied and q.time_range is not None
    assert (q.time_range.gte, q.time_range.lte) == (SPAN_START, lte)


def test_default_window_not_applied_when_complete(cfg: IndexConfig) -> None:
    orig = make()
    q, applied = apply_default_window(orig, cfg)
    assert not applied and q == orig


def test_missing_window_fails_present(profile: IndexProfile, cfg: IndexConfig) -> None:
    report = validate_query(make(time_range=None), profile, cfg)
    assert failed(report) == ["time_window_present"]
    half = make(time_range={"gte": datetime(2017, 7, 4, tzinfo=UTC), "lte": None})
    assert failed(validate_query(half, profile, cfg)) == ["time_window_present"]


def test_inverted_window_fails_valid(profile: IndexProfile, cfg: IndexConfig) -> None:
    q = make(
        time_range={
            "gte": datetime(2017, 7, 6, tzinfo=UTC),
            "lte": datetime(2017, 7, 5, tzinfo=UTC),
        }
    )
    assert failed(validate_query(q, profile, cfg)) == ["time_window_valid"]


def test_window_outside_data_span_fails(profile: IndexProfile, cfg: IndexConfig) -> None:
    q = make(
        time_range={
            "gte": datetime(2023, 1, 1, tzinfo=UTC),
            "lte": datetime(2023, 1, 31, tzinfo=UTC),
        }
    )
    report = validate_query(q, profile, cfg)
    assert failed(report) == ["time_window_overlaps_data"]
    assert detail(report, "time_window_overlaps_data") == (
        "Data covers 2017-07-03 to 2017-07-07 (UTC); the requested window does not overlap it."
    )


def test_window_starting_at_exclusive_end_does_not_overlap(
    profile: IndexProfile, cfg: IndexConfig
) -> None:
    q = make(time_range={"gte": SPAN_END, "lte": datetime(2017, 7, 9, tzinfo=UTC)})
    assert failed(validate_query(q, profile, cfg)) == ["time_window_overlaps_data"]


def test_window_too_long_fails(profile: IndexProfile, cfg: IndexConfig) -> None:
    q = make(
        time_range={
            "gte": datetime(2017, 1, 1, tzinfo=UTC),
            "lte": datetime(2017, 7, 5, tzinfo=UTC),
        }
    )
    assert failed(validate_query(q, profile, cfg)) == ["time_window_max"]


def test_size_cap(profile: IndexProfile, cfg: IndexConfig) -> None:
    assert failed(validate_query(make(size=5000), profile, cfg)) == ["size_cap"]
    assert validate_query(make(size=1000), profile, cfg).passed
    assert validate_query(make(size=None), profile, cfg).passed


LOADED = (
    datetime(2017, 7, 7, 11, 59, 10, tzinfo=UTC),
    datetime(2017, 7, 7, 15, 59, 50, tzinfo=UTC),
)


def test_overlap_uses_the_loaded_span_when_profiled(
    profile: IndexProfile, cfg: IndexConfig
) -> None:
    loaded = profile.model_copy(update={"time_span": LOADED})
    # Monday is inside the configured span but holds no loaded documents
    monday = make(
        time_range={
            "gte": datetime(2017, 7, 3, 12, tzinfo=UTC),
            "lte": datetime(2017, 7, 3, 20, tzinfo=UTC),
        }
    )
    assert validate_query(monday, profile, cfg).passed  # config span only
    report = validate_query(monday, loaded, cfg)
    assert failed(report) == ["time_window_overlaps_data"]
    assert detail(report, "time_window_overlaps_data") == (
        "Data covers 2017-07-07 11:59 to 2017-07-07 15:59 (UTC); "
        "the requested window does not overlap it."
    )


def test_loaded_span_bounds_are_inclusive(profile: IndexProfile, cfg: IndexConfig) -> None:
    loaded = profile.model_copy(update={"time_span": LOADED})
    end_touch = make(time_range={"gte": LOADED[1], "lte": datetime(2017, 7, 7, 20, tzinfo=UTC)})
    start_touch = make(time_range={"gte": datetime(2017, 7, 7, 9, tzinfo=UTC), "lte": LOADED[0]})
    assert validate_query(end_touch, loaded, cfg).passed
    assert validate_query(start_touch, loaded, cfg).passed
    after = make(
        time_range={
            "gte": datetime(2017, 7, 7, 15, 59, 51, tzinfo=UTC),
            "lte": datetime(2017, 7, 7, 20, tzinfo=UTC),
        }
    )
    assert failed(validate_query(after, loaded, cfg)) == ["time_window_overlaps_data"]


def test_default_window_still_uses_config_span(profile: IndexProfile, cfg: IndexConfig) -> None:
    # benchmark parity: the default window comes from the config, not the loaded data
    q, applied = apply_default_window(make(time_range=None), cfg)
    assert applied and q.time_range is not None
    assert (q.time_range.gte, q.time_range.lte) == (SPAN_START, SPAN_END)
    loaded = profile.model_copy(update={"time_span": LOADED})
    assert validate_query(q, loaded, cfg).passed
