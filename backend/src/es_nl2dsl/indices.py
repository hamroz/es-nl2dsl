from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path

import yaml
from pydantic import BaseModel, field_validator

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
    # Local time of the capture as "+HH:MM"/"-HH:MM" (CIC-IDS2017: "-03:00"). The prompt
    # tells the model that zone-less clock times and "morning" mean this local time.
    local_utc_offset: str | None = None

    @field_validator("local_utc_offset")
    @classmethod
    def _offset_format(cls, v: str | None) -> str | None:
        if v is not None and not _OFFSET.fullmatch(v):
            raise ValueError(f"local_utc_offset must look like -03:00 or +05:30, got {v!r}")
        return v

    def local_offset(self) -> timedelta | None:
        """``local_utc_offset`` as a timedelta (local = UTC + offset), or None."""
        if self.local_utc_offset is None:
            return None
        sign = -1 if self.local_utc_offset[0] == "-" else 1
        hours, minutes = int(self.local_utc_offset[1:3]), int(self.local_utc_offset[4:6])
        return sign * timedelta(hours=hours, minutes=minutes)


_OFFSET = re.compile(r"[+-](?:[01]\d|2[0-3]):[0-5]\d")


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
