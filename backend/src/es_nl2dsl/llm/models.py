"""Model registry: ``config/models.yaml`` plus the optional built-in fake model."""

from __future__ import annotations

from typing import Literal

import yaml
from pydantic import BaseModel

from es_nl2dsl.config import Settings


class ModelConfig(BaseModel):
    id: str
    model: str
    provider_order: list[str]
    quantizations: list[str] | None = None
    temperature: float = 0
    seed: int | None = 7
    max_tokens: int = 2048
    reasoning_effort: Literal["low", "medium", "high"] | None = None
    backend: Literal["openai_compat", "fake"] = "openai_compat"


def load_models(settings: Settings) -> list[ModelConfig]:
    raw = yaml.safe_load((settings.config_dir / "models.yaml").read_text())
    models = [ModelConfig.model_validate(m) for m in raw["models"]]
    if settings.enable_fake_model:
        models.append(ModelConfig(id="fake", model="fake", provider_order=[], backend="fake"))
    return models
