"""Benchmark runner end to end on the fixture index with a scripted fake model.

Fixture facts used (``ingest/fixture.py``): every Bot flow goes to 205.174.165.73:8080, and
benign traffic also uses port 8080, so "port 8080" is a strict superset of "Bot".
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from elasticsearch import AsyncElasticsearch

from es_nl2dsl.config import Settings
from es_nl2dsl.eval.dataset import BenchItem
from es_nl2dsl.eval.report import write_report
from es_nl2dsl.eval.runner import RunConfig, run_benchmark
from es_nl2dsl.generation.pipeline import Pipeline
from es_nl2dsl.llm.base import LLMClient
from es_nl2dsl.llm.fake import FakeLLMClient
from es_nl2dsl.llm.models import ModelConfig
from es_nl2dsl.schema.profile import ProfileCache

pytestmark = pytest.mark.integration


def _ir(filters: list[dict[str, Any]], reasoning: str = "") -> dict[str, Any]:
    return {
        "reasoning": reasoning,
        "abstain": False,
        "abstain_reason": None,
        "time_range": None,
        "where": {"filter": filters, "should": [], "must_not": [], "minimum_should_match": None},
        "size": None,
        "sort": [],
        "fields": None,
    }


BOT = [{"kind": "term", "field": "attack_type", "value": "Bot"}]
PORT_8080 = [{"kind": "term", "field": "dst_port", "value": 8080}]

SCRIPT = {
    "Show bot traffic": json.dumps(_ir(BOT, "exact")),
    "Show bot command-and-control flows": json.dumps(_ir(PORT_8080, "superset")),
    "Show bot flows please": "this is not JSON {",
}


def _item(item_id: str, question: str) -> BenchItem:
    return BenchItem.model_validate(
        {
            "id": item_id,
            "question": question,
            "index": "cic-ids2017",
            "category": "attack_type",
            "difficulty": "easy",
            "expected_outcome": "answer",
            "split": "dev",
            "gold": _ir(BOT),
        }
    )


def _factory(model: ModelConfig, settings: Settings) -> LLMClient:
    def lookup(messages: list[dict[str, str]]) -> str:
        return SCRIPT[messages[-1]["content"]]

    return FakeLLMClient(lookup)


async def test_runner_end_to_end_with_fake_model(
    es_reader: AsyncElasticsearch, cic_index: str, settings: Settings, tmp_path: Path
) -> None:
    fake_settings = settings.model_copy(update={"enable_fake_model": True})
    pipeline = Pipeline(es_reader, ProfileCache(es_reader), fake_settings, llm_factory=_factory)
    items = [
        _item("exact", "Show bot traffic"),
        _item("partial", "Show bot command-and-control flows"),
        _item("garbage", "Show bot flows please"),
    ]
    cfg = RunConfig(
        run_id="it",
        models=["fake"],
        split="all",
        questions_file="inline",
        git_sha="unknown",
        started_at=datetime.now(UTC),
        model_configs=[],
    )
    out = tmp_path / "run"
    results = await run_benchmark(cfg, items, pipeline, es_reader, out)

    by_id = {r.item_id: r for r in results}
    exact, partial, garbage = by_id["exact"], by_id["partial"], by_id["garbage"]

    assert exact.status == "ok" and exact.scores is not None
    assert exact.scores.f1 == 1.0 and exact.scores.exact
    assert exact.structure_match is True
    assert exact.gold_hits is not None and exact.gold_hits > 0

    assert partial.status == "ok" and partial.scores is not None
    assert 0.0 < partial.scores.f1 < 1.0
    assert partial.scores.recall == 1.0  # port 8080 contains every Bot flow
    assert partial.structure_match is False

    assert garbage.status == "failed" and garbage.stage == "parse"
    assert garbage.scores is not None and garbage.scores.f1 == 0.0

    assert len((out / "results.jsonl").read_text().splitlines()) == 3
    assert json.loads((out / "config.json").read_text())["run_id"] == "it"
    assert sorted(p.name for p in (out / "raw" / "fake").iterdir()) == [
        "exact.json",
        "garbage.json",
        "partial.json",
    ]

    md = write_report(out)
    summary = json.loads((out / "summary.json").read_text())["models"]["fake"]
    assert summary["n"] == 3
    assert summary["valid_rate"] == pytest.approx(2 / 3)
    assert summary["f1"] == pytest.approx((1.0 + partial.scores.f1 + 0.0) / 3)
    assert md.read_text().count("| fake |") == 1
