from __future__ import annotations

from pathlib import Path

import pytest

from es_nl2dsl.config import Settings
from es_nl2dsl.llm.models import ModelConfig, load_models


def _settings(config_dir: Path | None = None, *, fake: bool = False) -> Settings:
    s = Settings(  # pyright: ignore[reportCallIssue]
        _env_file=None,  # pyright: ignore[reportCallIssue]
        es_admin_password="a",  # pyright: ignore[reportArgumentType]
        es_reader_password="r",  # pyright: ignore[reportArgumentType]
        enable_fake_model=fake,
    )
    if config_dir is not None:
        s.config_dir = config_dir
    return s


def test_committed_registry_has_pinned_deepseek() -> None:
    models = load_models(_settings())
    assert [m.id for m in models] == ["deepseek"]
    m = models[0]
    assert m.backend == "openai_compat"
    assert m.provider_order == ["DeepInfra"]
    assert m.quantizations == ["fp8"]
    assert (m.temperature, m.seed, m.max_tokens) == (0, 7, 2048)


def test_fake_model_only_when_enabled() -> None:
    assert "fake" not in [m.id for m in load_models(_settings(fake=False))]
    fake = [m for m in load_models(_settings(fake=True)) if m.id == "fake"]
    assert fake == [ModelConfig(id="fake", model="fake", provider_order=[], backend="fake")]


def test_custom_registry_defaults(tmp_path: Path) -> None:
    (tmp_path / "models.yaml").write_text(
        "models:\n  - id: x\n    model: a/b\n    provider_order: [P]\n    reasoning_effort: low\n"
    )
    (m,) = load_models(_settings(tmp_path))
    assert m.quantizations is None and m.reasoning_effort == "low" and m.seed == 7


def test_invalid_registry_rejected(tmp_path: Path) -> None:
    (tmp_path / "models.yaml").write_text(
        "models:\n  - id: x\n    model: a/b\n    provider_order: [P]\n    reasoning_effort: huge\n"
    )
    with pytest.raises(ValueError):
        load_models(_settings(tmp_path))
