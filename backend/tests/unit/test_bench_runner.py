"""Runner scoring rules with a stub pipeline and a stub ID fetcher (no Elasticsearch)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
from _gen_support import cic_cfg, ir_dict, profile, settings
from elasticsearch import AsyncElasticsearch
from elasticsearch import ConnectionError as ESConnectionError

from es_nl2dsl.config import Settings
from es_nl2dsl.dsl.compile import to_es
from es_nl2dsl.dsl.ir import GeneratedQuery
from es_nl2dsl.eval.check import check_items
from es_nl2dsl.eval.dataset import BenchItem
from es_nl2dsl.eval.runner import RunConfig, run_benchmark
from es_nl2dsl.generation.pipeline import GenerationResult, GenerationStatus, Stage
from es_nl2dsl.guardrails.policy import apply_default_window
from es_nl2dsl.indices import IndexConfig
from es_nl2dsl.llm.base import LLMResponse, Usage

ES = cast(AsyncElasticsearch, object())


def _gold(**kw: Any) -> GeneratedQuery:
    return GeneratedQuery.model_validate(ir_dict(reasoning="", time_range=None, **kw))


def _item(item_id: str, question: str, outcome: str = "answer") -> BenchItem:
    return BenchItem.model_validate(
        {
            "id": item_id,
            "question": question,
            "index": "cic-ids2017",
            "category": "c",
            "difficulty": "easy",
            "expected_outcome": outcome,
            "split": "dev",
            "gold": _gold() if outcome == "answer" else None,
        }
    )


def _llm() -> LLMResponse:
    return LLMResponse(
        content="{}",
        model="x",
        provider="DeepInfra",
        usage=Usage(prompt_tokens=11, completion_tokens=7),
        cost_usd=0.0005,
        latency_ms=1.0,
        finish_reason="stop",
    )


def _result(
    status: GenerationStatus, stage: Stage | None = None, es_query: dict[str, Any] | None = None
) -> GenerationResult:
    return GenerationResult(
        status=status,
        stage=stage,
        question="q",
        index="cic-ids2017",
        model_id="m",
        es_query=es_query,
        llm=_llm() if status != "failed" else None,
        error="boom" if status == "failed" else None,
    )


def _gold_es(cfg: IndexConfig) -> dict[str, Any]:
    return to_es(apply_default_window(_gold(), cfg)[0], cfg)


class StubPipeline:
    def __init__(self, outcomes: dict[str, GenerationResult]) -> None:
        self.outcomes = outcomes
        self.calls: list[tuple[str, str, str, bool]] = []

    @property
    def settings(self) -> Settings:
        return settings()

    async def run(
        self, question: str, index: str, model_id: str, execute: bool = True, size: int = 20
    ) -> GenerationResult:
        self.calls.append((question, index, model_id, execute))
        return self.outcomes[question]


class StubFetch:
    """Gold query -> {a, b}; anything else -> the mapped set, or ValueError for 'huge'."""

    def __init__(self, cfg: IndexConfig, pred: set[str] | None) -> None:
        self.gold_query = _gold_es(cfg)["query"]
        self.pred = pred
        self.calls = 0

    async def __call__(
        self, es: AsyncElasticsearch, index: str, es_query: dict[str, Any]
    ) -> set[str]:
        self.calls += 1
        if es_query["query"] == self.gold_query:
            return {"a", "b"}
        if self.pred is None:
            raise ValueError("cic-ids2017: 50000 matches exceed limit 10000")
        return self.pred


def _cfg(tmp_path: Path) -> RunConfig:
    return RunConfig(
        run_id="r1",
        models=["m"],
        split="all",
        questions_file=str(tmp_path / "q.jsonl"),
        git_sha="abc1234",
        started_at=datetime(2026, 12, 3, tzinfo=UTC),
        model_configs=[],
    )


async def test_ok_item_scored_against_gold_and_files_written(tmp_path: Path) -> None:
    cfg = cic_cfg()
    pred_es = {"query": {"term": {"dst_port": 8080}}, "size": 20}
    pipe = StubPipeline({"q1": _result("ok", es_query=pred_es)})
    fetch = StubFetch(cfg, pred={"a", "c"})
    out = tmp_path / "run"
    results = await run_benchmark(
        _cfg(tmp_path), [_item("i1", "q1")], pipe, ES, out, fetch_ids=fetch
    )
    (r,) = results
    assert pipe.calls == [("q1", "cic-ids2017", "m", False)]
    assert r.status == "ok"
    assert r.scores is not None and r.scores.f1 == 0.5 and not r.scores.exact
    assert r.structure_match is False
    assert r.abstain_correct is None
    assert (r.prompt_tokens, r.completion_tokens, r.cost_usd, r.provider) == (
        11,
        7,
        0.0005,
        "DeepInfra",
    )
    assert (r.gold_hits, r.pred_hits) == (2, 2)
    assert json.loads((out / "config.json").read_text())["run_id"] == "r1"
    lines = (out / "results.jsonl").read_text().splitlines()
    assert [json.loads(line)["item_id"] for line in lines] == ["i1"]
    raw = json.loads((out / "raw" / "m" / "i1.json").read_text())
    assert raw["result"]["status"] == "ok"
    assert raw["gold_es_query"]["query"] == fetch.gold_query


async def test_structure_match_true_for_gold_equivalent_prediction(tmp_path: Path) -> None:
    cfg = cic_cfg()
    pipe = StubPipeline({"q1": _result("ok", es_query=_gold_es(cfg))})
    results = await run_benchmark(
        _cfg(tmp_path), [_item("i1", "q1")], pipe, ES, tmp_path / "run",
        fetch_ids=StubFetch(cfg, pred=set()),
    )  # fmt: skip
    (r,) = results
    assert r.structure_match is True
    assert r.scores is not None and r.scores.exact


async def test_non_ok_answer_items_score_zero_and_are_kept(tmp_path: Path) -> None:
    pipe = StubPipeline(
        {
            "q-failed": _result("failed", stage="parse"),
            "q-blocked": _result("blocked", stage="policy"),
            "q-abstained": _result("abstained"),
        }
    )
    items = [_item("f", "q-failed"), _item("b", "q-blocked"), _item("a", "q-abstained")]
    fetch = StubFetch(cic_cfg(), pred=set())
    out = tmp_path / "run"
    results = await run_benchmark(_cfg(tmp_path), items, pipe, ES, out, fetch_ids=fetch)
    assert [r.item_id for r in results] == ["f", "b", "a"]
    for r in results:
        assert r.scores is not None
        assert (r.scores.exact, r.scores.f1, r.scores.jaccard) == (False, 0.0, 0.0)
        assert r.structure_match is False
    assert [r.abstain_correct for r in results] == [None, None, False]
    assert fetch.calls == 0  # nothing to compare
    assert results[0].provider is None and results[0].prompt_tokens is None
    assert len((tmp_path / "run" / "results.jsonl").read_text().splitlines()) == 3


async def test_abstain_item_has_no_scores(tmp_path: Path) -> None:
    pipe = StubPipeline(
        {"q-good": _result("abstained"), "q-bad": _result("ok", es_query={"query": {}})}
    )
    items = [_item("g", "q-good", "abstain"), _item("x", "q-bad", "abstain")]
    results = await run_benchmark(
        _cfg(tmp_path), items, pipe, ES, tmp_path / "run", fetch_ids=StubFetch(cic_cfg(), set())
    )
    assert [(r.scores, r.structure_match, r.abstain_correct) for r in results] == [
        (None, None, True),
        (None, None, False),
    ]


async def test_prediction_over_limit_scores_zero_with_reason(tmp_path: Path) -> None:
    pred_es: dict[str, Any] = {"query": {"match_all": {}}, "size": 20}
    pipe = StubPipeline({"q1": _result("ok", es_query=pred_es)})
    out = tmp_path / "run"
    results = await run_benchmark(
        _cfg(tmp_path), [_item("i1", "q1")], pipe, ES, out, fetch_ids=StubFetch(cic_cfg(), None)
    )
    (r,) = results
    assert r.status == "ok"
    assert r.scores is not None and r.scores.f1 == 0.0
    assert r.scoring_error is not None and "exceed limit" in r.scoring_error
    raw = json.loads((out / "raw" / "m" / "i1.json").read_text())
    assert "exceed limit" in raw["scoring_error"]


class GoldFailsFetch(StubFetch):
    async def __call__(
        self, es: AsyncElasticsearch, index: str, es_query: dict[str, Any]
    ) -> set[str]:
        self.calls += 1
        if es_query["query"] == self.gold_query:
            raise ESConnectionError("gold fetch down")
        return {"a"}


async def test_gold_fetch_failure_is_a_gold_error_not_a_scoring_error(tmp_path: Path) -> None:
    cfg = cic_cfg()
    pipe = StubPipeline({"q1": _result("ok", es_query={"query": {"match_all": {}}})})
    out = tmp_path / "run"
    (r,) = await run_benchmark(
        _cfg(tmp_path), [_item("i1", "q1")], pipe, ES, out, fetch_ids=GoldFailsFetch(cfg, None)
    )
    assert r.scores is not None and r.scores.f1 == 0.0
    assert r.scoring_error is None
    assert r.gold_error is not None and "gold query failed" in r.gold_error
    raw = json.loads((out / "raw" / "m" / "i1.json").read_text())
    assert "gold query failed" in raw["gold_error"]


async def test_split_filter_and_gold_ids_cached_per_item(tmp_path: Path) -> None:
    cfg = cic_cfg()
    pred_es = _gold_es(cfg)
    pipe = StubPipeline({"q1": _result("ok", es_query=pred_es)})
    test_item = _item("t", "q1").model_copy(update={"split": "test"})
    run_cfg = _cfg(tmp_path).model_copy(update={"models": ["m", "m2"], "split": "dev"})
    fetch = StubFetch(cfg, pred=set())
    results = await run_benchmark(
        run_cfg, [_item("i1", "q1"), test_item], pipe, ES, tmp_path / "run", fetch_ids=fetch
    )
    assert [(r.model_id, r.item_id) for r in results] == [("m", "i1"), ("m2", "i1")]
    assert fetch.calls == 3  # gold once, prediction once per model


async def test_existing_run_dir_is_never_reused(tmp_path: Path) -> None:
    out = tmp_path / "run"
    out.mkdir()
    (out / "results.jsonl").write_text("earlier\n")
    pipe = StubPipeline({"q1": _result("abstained")})
    with pytest.raises(FileExistsError):
        await run_benchmark(
            _cfg(tmp_path), [_item("i1", "q1")], pipe, ES, out,
            fetch_ids=StubFetch(cic_cfg(), set()),
        )  # fmt: skip
    assert (out / "results.jsonl").read_text() == "earlier\n"
    assert pipe.calls == []


class StubCount:
    def __init__(self, counts: list[int | Exception]) -> None:
        self.counts = counts

    async def count(self, index: str, query: dict[str, Any]) -> dict[str, int]:
        c = self.counts.pop(0)
        if isinstance(c, Exception):
            raise c
        return {"count": c}


class StubProfiles:
    async def get(self, cfg: IndexConfig) -> Any:
        return profile()


async def test_check_items_reports_validity_and_hit_bounds() -> None:
    bad_field = _item("bad", "q").model_copy(
        update={"gold": _gold(where={**ir_dict()["where"], "filter": [
            {"kind": "term", "field": "no_such_field", "value": 1}]})}
    )  # fmt: skip
    items = [
        _item("ok", "q"),
        _item("zero", "q"),
        _item("huge", "q"),
        bad_field,
        _item("abst", "q", "abstain"),
    ]
    es = cast(AsyncElasticsearch, StubCount([12, 0, 10001]))
    rows = await check_items(items, es, StubProfiles(), settings())
    by_id = {r.item_id: r for r in rows}
    assert by_id["ok"].passed and by_id["ok"].hits == 12
    assert not by_id["zero"].passed and by_id["zero"].hits == 0
    assert not by_id["huge"].passed and by_id["huge"].hits == 10001
    assert not by_id["bad"].passed and "fields_known" in by_id["bad"].detail
    assert by_id["bad"].hits is None
    assert by_id["abst"].passed and by_id["abst"].hits is None


async def test_check_items_reports_es_errors_as_failed_rows() -> None:
    es = cast(AsyncElasticsearch, StubCount([ESConnectionError("connection refused"), 5]))
    rows = await check_items([_item("down", "q"), _item("up", "q")], es, StubProfiles(), settings())
    assert [(r.item_id, r.passed, r.hits) for r in rows] == [("down", False, None), ("up", True, 5)]
    assert rows[0].detail.startswith("elasticsearch error: ConnectionError")
