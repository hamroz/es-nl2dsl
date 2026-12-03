from __future__ import annotations

from functools import cache
from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Repo layout: <repo>/backend/src/es_nl2dsl/config.py
_BACKEND_DIR = Path(__file__).resolve().parents[2]
_REPO_DIR = _BACKEND_DIR.parent
REPO_DIR = _REPO_DIR
README_PATH = _REPO_DIR / "README.md"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=_REPO_DIR / ".env", env_prefix="", extra="ignore")

    es_url: str = "http://localhost:9200"
    es_admin_user: str = "elastic"
    # Only `setup` and `ingest` need it; the API container runs without it.
    es_admin_password: SecretStr | None = None
    es_reader_user: str = "nl2dsl_reader"
    es_reader_password: SecretStr
    openrouter_api_key: SecretStr | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    llm_timeout_s: float = 60.0
    config_dir: Path = _BACKEND_DIR / "config"
    benchmark_dir: Path = _REPO_DIR / "benchmark"
    data_dir: Path = _REPO_DIR / "data"
    enable_fake_model: bool = False
    cors_origins: list[str] = ["http://localhost:3000"]

    @field_validator("openrouter_api_key", "es_admin_password")
    @classmethod
    def _empty_key_is_unset(cls, v: SecretStr | None) -> SecretStr | None:
        # `.env.example` ships `OPENROUTER_API_KEY=`; blank means not set (also the admin password).
        return None if v is not None and not v.get_secret_value().strip() else v


class _DataDirSettings(BaseSettings):
    """Just ``data_dir``, so commands that never touch Elasticsearch need no credentials."""

    model_config = SettingsConfigDict(env_file=_REPO_DIR / ".env", env_prefix="", extra="ignore")

    data_dir: Path = _REPO_DIR / "data"


def resolve_data_dir() -> Path:
    return _DataDirSettings().data_dir


@cache
def get_settings() -> Settings:
    return Settings()  # pyright: ignore[reportCallIssue]
