from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from es_nl2dsl.cli import main
from es_nl2dsl.cli.main import app
from es_nl2dsl.config import Settings
from es_nl2dsl.es.executor import ExecutionResult
from es_nl2dsl.generation.pipeline import (
    GenerationResult,
    GenerationStatus,
    Stage,
    UnknownIndexError,
    UnknownModelError,
)
from es_nl2dsl.guardrails.policy import Check

runner = CliRunner()


def _result(
    status: GenerationStatus = "ok", stage: Stage | None = None, hits: int = 12
) -> GenerationResult:
    return GenerationResult(
        status=status,
        stage=stage,
        question="q",
        index="cic-ids2017",
        model_id="deepseek",
        es_query={"query": {"match_all": {}}, "size": 20},
        checks=[
            Check(name="fields_known", passed=True, detail="ok"),
            Check(name="known_values", passed=False, detail='"Port Scan" unknown'),
        ],
        execution=ExecutionResult(
            total=hits,
            hits=[{"_id": str(i), "_source": {"n": i}} for i in range(hits)],
            took_ms=4,
            checks=[],
            blocked=False,
        ),
    )


class StubAsk:
    def __init__(self, outcome: GenerationResult | Exception) -> None:
        self.outcome = outcome
        self.args: tuple[Any, ...] = ()

    async def __call__(self, *args: Any) -> GenerationResult:
        self.args = args
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def test_ask_renders_status_checks_query_total_and_ten_hits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stub = StubAsk(_result())
    monkeypatch.setattr(main, "_ask", stub)
    out = runner.invoke(app, ["ask", "q", "--index", "i", "--model", "m", "--size", "5"])
    assert out.exit_code == 0, out.output
    assert stub.args == ("q", "i", "m", 5)
    text = out.output
    assert "status: ok" in text
    assert "fields_known" in text and "pass" in text and "FAIL" in text
    assert '"match_all"' in text
    assert "total: 12" in text
    assert text.count('{"n": ') == 10  # only the first 10 hits
    assert '{"n": 9}' in text and '{"n": 10}' not in text


@pytest.mark.parametrize(
    ("status", "stage", "code"),
    [("ok", None, 0), ("abstained", None, 0), ("blocked", "policy", 1), ("failed", "llm", 1)],
)
def test_ask_exit_codes(
    monkeypatch: pytest.MonkeyPatch, status: GenerationStatus, stage: Stage | None, code: int
) -> None:
    monkeypatch.setattr(main, "_ask", StubAsk(_result(status, stage, hits=0)))
    out = runner.invoke(app, ["ask", "q"])
    assert out.exit_code == code
    assert f"status: {status}" in out.output


def test_ask_json_dumps_full_result(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "_ask", StubAsk(_result()))
    out = runner.invoke(app, ["ask", "q", "--json"])
    assert out.exit_code == 0
    data = json.loads(out.stdout)
    assert data["status"] == "ok" and len(data["execution"]["hits"]) == 12
    assert GenerationResult.model_validate(data).model_id == "deepseek"


@pytest.mark.parametrize(
    ("exc", "msg"),
    [
        (UnknownIndexError("unknown index: x"), "unknown index: x"),
        (UnknownModelError("unknown model: x"), "unknown model: x"),
    ],
)
def test_ask_unknown_index_or_model_exits_2(
    monkeypatch: pytest.MonkeyPatch, exc: KeyError, msg: str
) -> None:
    monkeypatch.setattr(main, "_ask", StubAsk(exc))
    out = runner.invoke(app, ["ask", "q"])
    assert out.exit_code == 2
    assert msg in out.output


async def test_ask_closes_clients_even_when_the_run_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    closed: list[str] = []

    class FakeES:
        async def close(self) -> None:
            closed.append("es")

    async def fake_aclose() -> None:
        closed.append("llm")

    class BoomPipeline:
        def __init__(self, *_: Any) -> None: ...

        async def run(self, *_: Any, **__: Any) -> GenerationResult:
            raise RuntimeError("boom")

    def make_fake_es(*_: Any) -> FakeES:
        return FakeES()

    def no_cache(*_: Any) -> None:
        return None

    monkeypatch.setattr(main, "get_settings", no_cache)
    monkeypatch.setattr(main, "make_client", make_fake_es)
    monkeypatch.setattr(main, "ProfileCache", no_cache)
    monkeypatch.setattr(main, "Pipeline", BoomPipeline)
    monkeypatch.setattr(main, "aclose_clients", fake_aclose)
    with pytest.raises(RuntimeError):
        await main._ask("q", "i", "m", 20)  # pyright: ignore[reportPrivateUsage]
    assert closed == ["es", "llm"]


def test_stray_key_error_is_a_crash_not_unknown_index(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "_ask", StubAsk(KeyError("stray")))
    out = runner.invoke(app, ["ask", "q"])
    assert out.exit_code == 1 and isinstance(out.exception, KeyError)
    assert "unknown" not in out.output


def test_ask_invalid_settings_is_one_line_exit_2(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("ES_ADMIN_PASSWORD", raising=False)
    monkeypatch.delenv("ES_READER_PASSWORD", raising=False)
    monkeypatch.setitem(Settings.model_config, "env_file", tmp_path / "none.env")
    main.get_settings.cache_clear()
    try:
        out = runner.invoke(app, ["ask", "q"])
    finally:
        main.get_settings.cache_clear()
    assert out.exit_code == 2
    assert "invalid settings" in out.output and "ES_READER_PASSWORD" in out.output
    assert ("Traceback" not in out.output and out.exception is None) or isinstance(
        out.exception, SystemExit
    )


def test_checks_with_markup_like_text_render_literally(monkeypatch: pytest.MonkeyPatch) -> None:
    r = _result()
    r.checks = [
        Check(name="known_values", passed=False, detail='"[/x]" and [bold]x[/bold] not in data'),
    ]
    monkeypatch.setattr(main, "_ask", StubAsk(r))
    out = runner.invoke(app, ["ask", "q"])
    assert out.exit_code == 0, out.output
    assert "[/x]" in out.output and "[bold]x[/bold]" in out.output
