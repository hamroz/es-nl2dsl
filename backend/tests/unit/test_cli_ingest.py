from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from es_nl2dsl.cli import main
from es_nl2dsl.cli.main import app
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
