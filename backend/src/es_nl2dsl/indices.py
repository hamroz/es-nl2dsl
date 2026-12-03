from __future__ import annotations

from datetime import datetime
from pathlib import Path

import yaml
from pydantic import BaseModel

from es_nl2dsl.config import Settings


class PolicyConfig(BaseModel):
    max_window_days: int = 90
    max_size: int = 1000
    max_hits: int = 10000
    enumerable_max_cardinality: int = 50


class IndexConfig(BaseModel):
    name: str
    description: str
    time_field: str
    data_span: tuple[datetime, datetime]
    reference_now: datetime
    policy: PolicyConfig = PolicyConfig()
    field_notes: dict[str, str]


def _indices_dir(settings: Settings) -> Path:
    return settings.config_dir / "indices"


def _read(path: Path) -> IndexConfig:
    return IndexConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def load_index_config(name: str, settings: Settings) -> IndexConfig:
    path = _indices_dir(settings) / f"{name}.yaml"
    if not path.is_file():
        raise KeyError(name)
    return _read(path)


def list_index_configs(settings: Settings) -> list[IndexConfig]:
    return [_read(p) for p in sorted(_indices_dir(settings).glob("*.yaml"))]
