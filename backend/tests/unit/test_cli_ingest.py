from __future__ import annotations

import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from es_nl2dsl.cli import main
from es_nl2dsl.cli.main import app
from es_nl2dsl.config import Settings
from es_nl2dsl.es.client import MissingAdminPasswordError, make_client
from es_nl2dsl.ingest.cic import IngestStats, MalformedRowError

runner = CliRunner()


class StubIngest:
    def __init__(self, outcome: IngestStats | Exception) -> None:
        self.outcome = outcome
        self.calls: list[tuple[list[Path], str]] = []

    async def __call__(self, paths: list[Path], index: str) -> IngestStats:
        self.calls.append((paths, index))
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


@pytest.fixture
def csv_file(tmp_path: Path) -> Path:
    p = tmp_path / "x.csv"
    p.write_text("a\n")
    return p


def test_ingest_exits_nonzero_when_errors(monkeypatch: pytest.MonkeyPatch, csv_file: Path) -> None:
    monkeypatch.setattr(main, "_ingest", StubIngest(IngestStats(read=2, indexed=1, errors=1)))
    result = runner.invoke(app, ["ingest", "cic", str(csv_file)])
    assert result.exit_code == 1
    assert "errors=1" in result.output


def test_ingest_exits_zero_without_errors(monkeypatch: pytest.MonkeyPatch, csv_file: Path) -> None:
    monkeypatch.setattr(main, "_ingest", StubIngest(IngestStats(read=2, indexed=2)))
    result = runner.invoke(app, ["ingest", "cic", str(csv_file)])
    assert result.exit_code == 0, result.output


def test_ingest_rejects_foreign_index(monkeypatch: pytest.MonkeyPatch, csv_file: Path) -> None:
    stub = StubIngest(IngestStats())
    monkeypatch.setattr(main, "_ingest", stub)
    result = runner.invoke(app, ["ingest", "cic", str(csv_file), "--index", "users"])
    assert result.exit_code == 2
    assert "cic-ids2017" in result.output
    assert stub.calls == []


def test_ingest_accepts_suffixed_index(monkeypatch: pytest.MonkeyPatch, csv_file: Path) -> None:
    monkeypatch.setattr(main, "_ingest", StubIngest(IngestStats(read=1, indexed=1)))
    result = runner.invoke(app, ["ingest", "cic", str(csv_file), "--index", "cic-ids2017-test"])
    assert result.exit_code == 0, result.output


def test_malformed_row_is_reported_not_traced(
    monkeypatch: pytest.MonkeyPatch, csv_file: Path
) -> None:
    err = MalformedRowError("x.csv: row 7: bad timestamp")
    monkeypatch.setattr(main, "_ingest", StubIngest(err))
    result = runner.invoke(app, ["ingest", "cic", str(csv_file)])
    assert result.exit_code == 1
    assert "x.csv: row 7" in result.output


def test_fixture_regenerate_no_ingest_needs_no_es_credentials(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    def boom(*_: object, **__: object) -> None:
        raise AssertionError("ES credentials/client must not be needed")

    monkeypatch.setattr(main, "get_settings", boom)
    monkeypatch.setattr(main, "make_client", boom)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    result = runner.invoke(app, ["ingest", "fixture", "--regenerate", "--no-ingest"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "fixtures" / "cic_fixture.csv").is_file()


class StubIndexOps:
    """Stands in for the Elasticsearch calls the fixture command makes around ingest."""

    def __init__(self, count: int) -> None:
        self.count = count
        self.deleted: list[str] = []

    async def doc_count(self, index: str) -> int:
        return self.count

    async def delete(self, index: str) -> None:
        self.deleted.append(index)
        self.count = 0


def _stub_fixture_env(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, existing_docs: int
) -> tuple[StubIngest, StubIndexOps]:
    ingest = StubIngest(IngestStats(read=3, indexed=3))
    ops = StubIndexOps(existing_docs)
    monkeypatch.setattr(main, "_ingest", ingest)
    monkeypatch.setattr(main, "_doc_count", ops.doc_count)
    monkeypatch.setattr(main, "_delete_index", ops.delete)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    return ingest, ops


def test_fixture_refuses_non_empty_index(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ingest, ops = _stub_fixture_env(monkeypatch, tmp_path, existing_docs=191033)
    result = runner.invoke(app, ["ingest", "fixture", "--regenerate"])
    assert result.exit_code == 2
    assert (
        "Index cic-ids2017 already has 191033 documents; refusing to mix fixture rows into it. "
        "Use --replace to delete and recreate it (destroys existing data)."
    ) in " ".join(result.output.split())
    assert ingest.calls == []
    assert ops.deleted == []


def test_fixture_ingests_into_empty_index(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ingest, ops = _stub_fixture_env(monkeypatch, tmp_path, existing_docs=0)
    result = runner.invoke(app, ["ingest", "fixture", "--regenerate"])
    assert result.exit_code == 0, result.output
    assert len(ingest.calls) == 1
    assert ops.deleted == []


def test_fixture_replace_asks_then_deletes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ingest, ops = _stub_fixture_env(monkeypatch, tmp_path, existing_docs=5)
    result = runner.invoke(app, ["ingest", "fixture", "--regenerate", "--replace"], input="y\n")
    assert result.exit_code == 0, result.output
    assert ops.deleted == ["cic-ids2017"]
    assert len(ingest.calls) == 1


def test_fixture_replace_declined_changes_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    ingest, ops = _stub_fixture_env(monkeypatch, tmp_path, existing_docs=5)
    result = runner.invoke(app, ["ingest", "fixture", "--regenerate", "--replace"], input="n\n")
    assert result.exit_code != 0
    assert ops.deleted == []
    assert ingest.calls == []


def test_fixture_replace_yes_skips_prompt(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    ingest, ops = _stub_fixture_env(monkeypatch, tmp_path, existing_docs=5)
    result = runner.invoke(app, ["ingest", "fixture", "--regenerate", "--replace", "--yes"])
    assert result.exit_code == 0, result.output
    assert ops.deleted == ["cic-ids2017"]
    assert len(ingest.calls) == 1


def test_fixture_help_lists_replace() -> None:
    result = runner.invoke(app, ["ingest", "fixture", "--help"])
    plain = re.sub(r"\x1b\[[0-9;]*m", "", result.output)  # CI renders help with colour codes
    assert "--replace" in plain
    assert "--yes" in plain


def _no_admin_settings() -> Settings:
    return Settings(
        es_admin_password="",  # pyright: ignore[reportArgumentType]
        es_reader_password="r",  # pyright: ignore[reportArgumentType]
    )


def test_blank_admin_password_is_none() -> None:
    assert _no_admin_settings().es_admin_password is None


def test_admin_client_requires_password() -> None:
    with pytest.raises(MissingAdminPasswordError, match="ES_ADMIN_PASSWORD"):
        make_client(_no_admin_settings(), "admin")
    make_client(_no_admin_settings(), "reader")  # the reader role still works


@pytest.mark.parametrize(
    "args",
    [["setup"], ["ingest", "fixture"], ["ingest", "fixture", "--replace", "--yes"]],
)
def test_admin_commands_exit_2_without_password(
    monkeypatch: pytest.MonkeyPatch, csv_file: Path, args: list[str]
) -> None:
    monkeypatch.setattr(main, "get_settings", _no_admin_settings)
    result = runner.invoke(app, args)
    assert result.exit_code == 2
    assert "ES_ADMIN_PASSWORD is not set" in result.output
    assert "Traceback" not in result.output


def test_setup_without_reader_password_is_one_line_exit_2(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("ES_ADMIN_PASSWORD", "a")
    monkeypatch.delenv("ES_READER_PASSWORD", raising=False)
    monkeypatch.setitem(Settings.model_config, "env_file", tmp_path / "none.env")
    main.get_settings.cache_clear()
    try:
        result = runner.invoke(app, ["setup"])
    finally:
        main.get_settings.cache_clear()
    assert result.exit_code == 2
    assert "invalid settings (ES_READER_PASSWORD)" in result.output
    assert "Traceback" not in result.output


def test_setup_help_mentions_index_template() -> None:
    result = runner.invoke(app, ["setup", "--help"])
    plain = " ".join(re.sub(r"\x1b\[[0-9;]*m", "", result.output).split())  # help wraps
    assert "index template" in plain
