from __future__ import annotations

import pytest

from es_nl2dsl.config import Settings


def test_settings_read_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ES_ADMIN_PASSWORD", "admin-secret-123")
    monkeypatch.setenv("ES_READER_PASSWORD", "reader-secret-456")
    monkeypatch.setenv("ES_URL", "http://es:9200")
    s = Settings(_env_file=None)  # pyright: ignore[reportCallIssue]
    assert s.es_url == "http://es:9200"
    assert s.es_reader_password.get_secret_value() == "reader-secret-456"
    assert "admin-secret-123" not in repr(s)  # secrets never printed
    assert "reader-secret-456" not in repr(s)
