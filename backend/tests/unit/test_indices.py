from __future__ import annotations

from datetime import UTC, datetime

import pytest

from es_nl2dsl.config import Settings
from es_nl2dsl.indices import PolicyConfig, list_index_configs, load_index_config


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("ES_ADMIN_PASSWORD", "a")
    monkeypatch.setenv("ES_READER_PASSWORD", "b")
    return Settings(_env_file=None)  # pyright: ignore[reportCallIssue]


def test_load_index_config(settings: Settings) -> None:
    cfg = load_index_config("cic-ids2017", settings)
    assert cfg.name == "cic-ids2017"
    assert cfg.time_field == "@timestamp"
    assert cfg.reference_now == datetime(2017, 7, 7, 21, tzinfo=UTC)
    assert cfg.data_span == (
        datetime(2017, 7, 3, 11, tzinfo=UTC),
        datetime(2017, 7, 8, tzinfo=UTC),
    )
    assert cfg.policy == PolicyConfig(
        max_window_days=90, max_size=1000, max_hits=10000, enumerable_max_cardinality=50
    )
    assert cfg.field_notes["bytes_out"].startswith("bytes sent by the flow initiator")


def test_unknown_index_raises(settings: Settings) -> None:
    with pytest.raises(KeyError):
        load_index_config("nope", settings)


def test_list_index_configs(settings: Settings) -> None:
    assert [c.name for c in list_index_configs(settings)] == ["cic-ids2017"]
