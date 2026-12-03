from __future__ import annotations

import math
from pathlib import Path

import pytest

from es_nl2dsl.eval.metrics import SetScores, percentile, set_scores
from es_nl2dsl.eval.report import (
    readme_blockers,
    render_table,
    summarize,
    update_readme_table,
    write_report,
)
from es_nl2dsl.eval.runner import ItemResult, RunConfig
from es_nl2dsl.llm.models import ModelConfig


def test_set_scores_perfect() -> None:
    s = set_scores({"a", "b"}, {"a", "b"})
    assert s == SetScores(exact=True, precision=1.0, recall=1.0, f1=1.0, jaccard=1.0)


def test_set_scores_partial() -> None:
    s = set_scores({"a", "b", "c", "d"}, {"a", "b", "e"})
    assert not s.exact
    assert math.isclose(s.precision, 2 / 3)
    assert math.isclose(s.recall, 1 / 2)
    assert math.isclose(s.f1, 4 / 7)
    assert math.isclose(s.jaccard, 2 / 5)


def test_set_scores_empty_pred() -> None:
    s = set_scores({"a"}, set())
    assert s == SetScores(exact=False, precision=0.0, recall=0.0, f1=0.0, jaccard=0.0)


def test_set_scores_both_empty() -> None:
    s = set_scores(set(), set())
    assert s == SetScores(exact=True, precision=1.0, recall=1.0, f1=1.0, jaccard=1.0)


def test_set_scores_empty_gold_nonempty_pred() -> None:
    s = set_scores(set(), {"a"})
    assert s == SetScores(exact=False, precision=0.0, recall=0.0, f1=0.0, jaccard=0.0)


def test_percentile_nearest_rank() -> None:
    values = [40.0, 10.0, 30.0, 20.0]
    assert percentile(values, 50) == 20.0
    assert percentile(values, 95) == 40.0
    assert percentile(values, 0) == 10.0
    assert percentile(values, 100) == 40.0
    assert percentile([7.0], 95) == 7.0


def test_percentile_empty_is_none() -> None:
    assert percentile([], 50) is None


def _r(
    item_id: str,
    status: str = "ok",
    f1: float | None = 1.0,
    expected: str = "answer",
    abstain_correct: bool | None = None,
    structure: bool | None = True,
    latency: float = 100.0,
    cost: float | None = None,
    model: str = "m",
    scoring_error: str | None = None,
    gold_error: str | None = None,
    precision: float | None = None,
    recall: float | None = None,
) -> ItemResult:
    scores = (
        None
        if f1 is None
        else SetScores(
            exact=f1 == 1.0,
            precision=f1 if precision is None else precision,
            recall=f1 if recall is None else recall,
            f1=f1,
            jaccard=f1,
        )
    )
    return ItemResult.model_validate(
        {
            "item_id": item_id,
            "model_id": model,
            "category": "c",
            "expected_outcome": expected,
            "status": status,
            "stage": None,
            "scores": scores,
            "structure_match": structure,
            "abstain_correct": abstain_correct,
            "latency_ms": latency,
            "prompt_tokens": None,
            "completion_tokens": None,
            "cost_usd": cost,
            "provider": None,
            "scoring_error": scoring_error,
            "gold_error": gold_error,
        }
    )


def test_summary_counts_failures_as_zero() -> None:
    ok = _r("a", f1=1.0)
    failed = _r("b", status="failed", f1=0.0, structure=False)
    s = summarize([ok, failed])["m"]
    assert s["n"] == 2
    assert s["f1"] == 0.5
    assert s["jaccard"] == 0.5
    assert s["exact_rate"] == 0.5
    assert s["valid_rate"] == 0.5
    assert s["structure_match_rate"] == 0.5


def test_summary_abstain_items_excluded_from_means_but_counted() -> None:
    results = [
        _r("a", f1=1.0),
        _r("b", status="abstained", f1=0.0, structure=False, abstain_correct=False),
        _r("x", status="abstained", f1=None, expected="abstain", structure=None,
           abstain_correct=True),
    ]  # fmt: skip
    s = summarize(results)["m"]
    assert s["n"] == 3
    assert s["n_answer"] == 2
    assert s["n_abstain"] == 1
    assert s["f1"] == 0.5  # the abstain item is not in the mean
    assert s["valid_rate"] == 0.5  # answer items only
    assert "abstain_accuracy" not in s
    assert s["abstain_recall"] == 1.0
    assert s["abstain_precision"] == 0.5


def test_summary_latency_and_cost() -> None:
    results = [
        _r("a", latency=10.0, cost=0.001),
        _r("b", latency=20.0, cost=None),
        _r("c", latency=30.0, cost=0.002),
        _r("d", latency=40.0, cost=None),
    ]
    s = summarize(results)["m"]
    assert s["p50_latency_ms"] == 20.0
    assert s["p95_latency_ms"] == 40.0
    assert s["total_cost_usd"] == pytest.approx(0.003)


def test_summary_cost_none_when_never_reported() -> None:
    s = summarize([_r("a"), _r("b")])["m"]
    assert s["total_cost_usd"] is None
    assert s["abstain_precision"] is None  # no predicted abstentions
    assert s["abstain_recall"] is None  # no abstain items


def test_summary_counts_scoring_errors() -> None:
    results = [_r("a"), _r("b", f1=0.0, structure=False, scoring_error="exceed limit")]
    s = summarize(results)["m"]
    assert s["n_scoring_errors"] == 1
    assert s["valid_rate"] == 1.0  # an over-limit prediction is valid but scores 0
    assert s["f1"] == 0.5


def test_render_table_shows_abstain_precision_recall_and_na() -> None:
    table = render_table(summarize([_r("a"), _r("b")]))
    header = table.splitlines()[0]
    assert "abstain P" in header and "abstain R" in header and "scoring errors" in header
    assert "acc." not in header
    row = table.splitlines()[2].split("|")
    cols = [c.strip() for c in header.split("|")]
    assert row[cols.index("abstain P")].strip() == "n/a"
    assert row[cols.index("abstain R")].strip() == "n/a"
    defined = render_table(
        summarize([_r("x", status="abstained", f1=None, expected="abstain", structure=None,
                      abstain_correct=True)])
    )  # fmt: skip
    drow = defined.splitlines()[2].split("|")
    assert drow[cols.index("abstain P")].strip() == "100.0%"
    assert drow[cols.index("abstain R")].strip() == "100.0%"


def test_summary_is_per_model() -> None:
    s = summarize([_r("a", model="m1", f1=1.0), _r("a", model="m2", f1=0.0, status="failed")])
    assert s["m1"]["f1"] == 1.0
    assert s["m2"]["f1"] == 0.0


def test_update_readme_table_replaces_between_markers(tmp_path: Path) -> None:
    readme = tmp_path / "README.md"
    readme.write_text(
        "# T\n\n## Results\n\n<!-- results:start -->\nNo benchmark results yet.\n"
        "<!-- results:end -->\n\n## License\n"
    )
    summary = summarize([_r("a", f1=1.0), _r("b", status="failed", f1=0.0, structure=False)])
    update_readme_table(readme, summary, _run_cfg(), caption="Seed set check.")
    text = readme.read_text()
    assert "No benchmark results yet." not in text
    assert text.startswith("# T\n\n## Results\n\n<!-- results:start -->\n")
    assert text.endswith("<!-- results:end -->\n\n## License\n")
    assert "Seed set check." in text
    # what was measured is rendered from the run config, not left to the caption
    assert (
        "Run `20261203T120000Z-abc1234`: `benchmark/questions/seed.jsonl`, split dev, "
        "2 questions, commit `abc1234`." in text
    )
    assert "| m |" in text
    assert "execute=False" in text  # latency note
    # replacing again keeps exactly one table
    update_readme_table(readme, summary, _run_cfg(run_id="run-2"), caption="Again.")
    text = readme.read_text()
    assert text.count("<!-- results:start -->") == 1
    assert "run-2" in text and "20261203T120000Z-abc1234" not in text


def test_update_readme_table_requires_markers(tmp_path: Path) -> None:
    readme = tmp_path / "README.md"
    readme.write_text("# no markers\n")
    with pytest.raises(ValueError, match="markers"):
        update_readme_table(readme, {}, _run_cfg(), caption="c")


def _run_cfg(**kw: object) -> RunConfig:
    base: dict[str, object] = {
        "run_id": "20261203T120000Z-abc1234",
        "models": ["m"],
        "split": "dev",
        "questions_file": "benchmark/questions/seed.jsonl",
        "git_sha": "abc1234",
        "started_at": "2026-12-03T12:00:00Z",
        "model_configs": [ModelConfig(id="m", model="vendor/m", provider_order=["P"])],
        "n_expected": 2,
        "git_dirty": False,
    }
    return RunConfig.model_validate({**base, **kw})


def test_summary_means_precision_and_recall() -> None:
    results = [
        _r("a", f1=0.5, precision=1.0, recall=1 / 3),
        _r("b", status="failed", f1=0.0, structure=False),
    ]
    s = summarize(results)["m"]
    assert s["precision"] == 0.5
    assert s["recall"] == pytest.approx(1 / 6)
    header = render_table(summarize(results)).splitlines()[0]
    cols = [c.strip() for c in header.split("|")]
    assert "P" in cols and "R" in cols and "gold errors" in cols


def test_gold_errors_counted_apart_from_scoring_errors() -> None:
    results = [_r("a"), _r("b", f1=0.0, structure=False, gold_error="gold query failed: x")]
    s = summarize(results)["m"]
    assert s["n_gold_errors"] == 1
    assert s["n_scoring_errors"] == 0


def test_readme_blockers_accept_a_complete_clean_real_run() -> None:
    assert readme_blockers(_run_cfg(), [_r("a"), _r("b")]) == []


@pytest.mark.parametrize(
    ("cfg_update", "results", "reason"),
    [
        ({}, [_r("a")], "incomplete: 1 of 2"),
        ({"models": ["m", "m2"]}, [_r("a"), _r("b")], "incomplete: 2 of 4"),
        ({"git_dirty": True}, [_r("a"), _r("b")], "uncommitted changes"),
        ({"git_dirty": None}, [_r("a"), _r("b")], "lacks n_expected/git_dirty"),
        ({"n_expected": None}, [_r("a"), _r("b")], "lacks n_expected/git_dirty"),
        ({"git_sha": "unknown"}, [_r("a"), _r("b")], "commit is unknown"),
        (
            {"model_configs": [ModelConfig(id="fake", model="fake", provider_order=[],
                                           backend="fake")]},
            [_r("a"), _r("b")],
            "fake",
        ),
        ({}, [_r("a"), _r("b", gold_error="gold query failed: x")], "1 gold query failed"),
    ],
)  # fmt: skip
def test_readme_blockers_refuse_misleading_runs(
    cfg_update: dict[str, object], results: list[ItemResult], reason: str
) -> None:
    blockers = readme_blockers(_run_cfg(**cfg_update), results)
    assert any(reason in b for b in blockers), blockers


def test_summary_md_states_count_dirty_state_and_latency_note(tmp_path: Path) -> None:
    run = tmp_path / "run"
    run.mkdir()
    (run / "config.json").write_text(_run_cfg(git_dirty=True).model_dump_json())
    (run / "results.jsonl").write_text(_r("a").model_dump_json() + "\n")
    md = write_report(run).read_text()
    assert "(split: dev, 2 per model)" in md
    assert "`abc1234` (uncommitted changes)" in md
    assert "execute=False" in md
