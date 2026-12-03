from __future__ import annotations

import math
from pathlib import Path

import pytest

from es_nl2dsl.eval.metrics import SetScores, percentile, set_scores
from es_nl2dsl.eval.report import render_table, summarize, update_readme_table
from es_nl2dsl.eval.runner import ItemResult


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
) -> ItemResult:
    scores = (
        None
        if f1 is None
        else SetScores(exact=f1 == 1.0, precision=f1, recall=f1, f1=f1, jaccard=f1)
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
    update_readme_table(readme, summary, "20261203T120000Z-abc1234", caption="Seed set check.")
    text = readme.read_text()
    assert "No benchmark results yet." not in text
    assert text.startswith("# T\n\n## Results\n\n<!-- results:start -->\n")
    assert text.endswith("<!-- results:end -->\n\n## License\n")
    assert "Seed set check." in text
    assert "20261203T120000Z-abc1234" in text
    assert "| m |" in text
    # replacing again keeps exactly one table
    update_readme_table(readme, summary, "run-2")
    text = readme.read_text()
    assert text.count("<!-- results:start -->") == 1
    assert "run-2" in text and "20261203T120000Z-abc1234" not in text


def test_update_readme_table_requires_markers(tmp_path: Path) -> None:
    readme = tmp_path / "README.md"
    readme.write_text("# no markers\n")
    with pytest.raises(ValueError, match="markers"):
        update_readme_table(readme, {}, "r")
