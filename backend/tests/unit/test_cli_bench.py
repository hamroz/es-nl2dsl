from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from _gen_support import settings
from typer.testing import CliRunner

from es_nl2dsl.cli import main
from es_nl2dsl.cli.main import app
from es_nl2dsl.eval.check import CheckRow
from es_nl2dsl.eval.metrics import SetScores
from es_nl2dsl.eval.runner import ItemResult, RunConfig

runner = CliRunner()

GOLD: dict[str, Any] = {
    "reasoning": "",
    "abstain": False,
    "abstain_reason": None,
    "time_range": None,
    "where": {
        "filter": [{"kind": "term", "field": "attack_type", "value": "Bot"}],
        "should": [],
        "must_not": [],
        "minimum_should_match": None,
    },
    "size": None,
    "sort": [],
    "fields": None,
}


def _questions(tmp_path: Path) -> Path:
    p = tmp_path / "q.jsonl"
    row = {
        "id": "s-1",
        "question": "Show bot traffic",
        "index": "cic-ids2017",
        "category": "attack_type",
        "difficulty": "easy",
        "expected_outcome": "answer",
        "split": "dev",
        "gold": GOLD,
    }
    p.write_text(json.dumps(row) + "\n")
    return p


def _failed_result() -> ItemResult:
    return ItemResult(
        item_id="s-1",
        model_id="deepseek",
        category="attack_type",
        expected_outcome="answer",
        status="failed",
        stage="llm",
        scores=SetScores(exact=False, precision=0, recall=0, f1=0, jaccard=0),
        structure_match=False,
        abstain_correct=None,
        latency_ms=5.0,
        prompt_tokens=None,
        completion_tokens=None,
        cost_usd=None,
        provider=None,
    )


@pytest.fixture
def test_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    s = settings().model_copy(update={"benchmark_dir": tmp_path / "bench"})
    monkeypatch.setattr(main, "get_settings", lambda: s)


@pytest.mark.usefixtures("test_settings")
def test_bench_run_unknown_model_exits_2(tmp_path: Path) -> None:
    res = runner.invoke(
        app, ["bench", "run", "--questions", str(_questions(tmp_path)), "--models", "nope"]
    )
    assert res.exit_code == 2
    assert "unknown model: nope" in res.output


@pytest.mark.usefixtures("test_settings")
def test_bench_run_invalid_questions_exits_2(tmp_path: Path) -> None:
    bad = tmp_path / "bad.jsonl"
    bad.write_text("{not json\n")
    res = runner.invoke(app, ["bench", "run", "--questions", str(bad), "--models", "deepseek"])
    assert res.exit_code == 2
    assert "line 1" in res.output


@pytest.mark.usefixtures("test_settings")
def test_bench_run_exits_0_when_items_fail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    async def fake_run(cfg: RunConfig, items: list[Any], out_dir: Path) -> list[ItemResult]:
        seen["cfg"], seen["out_dir"] = cfg, out_dir
        return [_failed_result()]

    monkeypatch.setattr(main, "_bench_run", fake_run)
    monkeypatch.setattr(main, "git_short_sha", lambda: "abc1234")
    res = runner.invoke(
        app, ["bench", "run", "--questions", str(_questions(tmp_path)), "--models", "deepseek"]
    )
    assert res.exit_code == 0, res.output
    cfg: RunConfig = seen["cfg"]
    assert cfg.models == ["deepseek"]
    assert cfg.git_sha == "abc1234"
    assert cfg.split == "all"
    assert [m.id for m in cfg.model_configs] == ["deepseek"]
    out_dir: Path = seen["out_dir"]
    assert out_dir.parent == tmp_path / "bench" / "results"
    assert out_dir.name == cfg.run_id and cfg.run_id.endswith("Z-abc1234")
    assert "1 item(s), 1 not ok, 0 scoring error(s)" in res.output


@pytest.mark.usefixtures("test_settings")
def test_bench_run_refuses_existing_run_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_run(cfg: RunConfig, items: list[Any], out_dir: Path) -> list[ItemResult]:
        raise FileExistsError(17, "File exists", str(out_dir))

    monkeypatch.setattr(main, "_bench_run", fake_run)
    res = runner.invoke(
        app, ["bench", "run", "--questions", str(_questions(tmp_path)), "--models", "deepseek"]
    )
    assert res.exit_code == 2
    assert "run directory already exists" in res.output


def test_bench_check_exits_1_on_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [
        CheckRow(item_id="s-1", expected_outcome="answer", passed=True, hits=12, detail="ok"),
        CheckRow(item_id="s-2", expected_outcome="answer", passed=False, hits=0, detail="0 hits"),
    ]

    async def fake_check(items: list[Any]) -> list[CheckRow]:
        return rows

    monkeypatch.setattr(main, "_bench_check", fake_check)
    res = runner.invoke(app, ["bench", "check", str(_questions(tmp_path))])
    assert res.exit_code == 1
    assert "s-2" in res.output and "1/2 passed" in res.output
    rows.pop()
    res = runner.invoke(app, ["bench", "check", str(_questions(tmp_path))])
    assert res.exit_code == 0
    assert "1/1 passed" in res.output


def _run_dir(tmp_path: Path) -> Path:
    run = tmp_path / "run1"
    run.mkdir()
    cfg = RunConfig(
        run_id="run1",
        models=["deepseek"],
        split="all",
        questions_file="q.jsonl",
        git_sha="abc1234",
        started_at=datetime(2026, 12, 3, tzinfo=UTC),
        model_configs=[],
    )
    (run / "config.json").write_text(cfg.model_dump_json())
    (run / "results.jsonl").write_text(_failed_result().model_dump_json() + "\n")
    return run


def test_bench_report_writes_summary_without_touching_readme(tmp_path: Path) -> None:
    run = _run_dir(tmp_path)
    readme = tmp_path / "README.md"
    readme.write_text("<!-- results:start -->\nNo benchmark results yet.\n<!-- results:end -->\n")
    res = runner.invoke(app, ["bench", "report", str(run), "--readme", str(readme)])
    assert res.exit_code == 0, res.output
    summary = json.loads((run / "summary.json").read_text())
    assert summary["run_id"] == "run1"
    assert summary["models"]["deepseek"]["f1"] == 0.0
    assert "| deepseek |" in (run / "summary.md").read_text()
    assert "No benchmark results yet." in readme.read_text()


def test_bench_report_update_readme(tmp_path: Path) -> None:
    run = _run_dir(tmp_path)
    readme = tmp_path / "README.md"
    readme.write_text("<!-- results:start -->\nNo benchmark results yet.\n<!-- results:end -->\n")
    res = runner.invoke(
        app,
        ["bench", "report", str(run), "--update-readme", "--readme", str(readme),
         "--caption", "Seed set."],
    )  # fmt: skip
    assert res.exit_code == 0, res.output
    text = readme.read_text()
    assert "No benchmark results yet." not in text
    assert "Seed set." in text and "| deepseek |" in text


def test_display_path_is_repo_relative_inside_repo(tmp_path: Path) -> None:
    inside = main.REPO_DIR / "benchmark" / "questions" / "seed.jsonl"
    assert main._display_path(inside) == "benchmark/questions/seed.jsonl"  # pyright: ignore[reportPrivateUsage]
    assert main._display_path(tmp_path / "q.jsonl") == (tmp_path / "q.jsonl").resolve().as_posix()  # pyright: ignore[reportPrivateUsage]


def test_bench_report_rejects_non_run_dir(tmp_path: Path) -> None:
    res = runner.invoke(app, ["bench", "report", str(tmp_path)])
    assert res.exit_code == 2
    assert "not a benchmark run directory" in res.output
