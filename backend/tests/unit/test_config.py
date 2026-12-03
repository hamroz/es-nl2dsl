from __future__ import annotations

from pathlib import Path

import pytest

from es_nl2dsl.config import Settings, resolve_data_dir


def test_settings_read_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ES_ADMIN_PASSWORD", "admin-secret-123")
    monkeypatch.setenv("ES_READER_PASSWORD", "reader-secret-456")
    monkeypatch.setenv("ES_URL", "http://es:9200")
    s = Settings(_env_file=None)  # pyright: ignore[reportCallIssue]
    assert s.es_url == "http://es:9200"
    assert s.es_reader_password.get_secret_value() == "reader-secret-456"
    assert "admin-secret-123" not in repr(s)  # secrets never printed
    assert "reader-secret-456" not in repr(s)


def test_env_file_is_absolute_and_anchored_at_repo_root() -> None:
    env_file = Settings.model_config.get("env_file")
    assert isinstance(env_file, Path)
    assert env_file.is_absolute()
    assert env_file == Path(__file__).resolve().parents[3] / ".env"


def test_resolve_data_dir_needs_no_es_credentials(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("ES_ADMIN_PASSWORD", raising=False)
    monkeypatch.delenv("ES_READER_PASSWORD", raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    assert resolve_data_dir() == tmp_path
