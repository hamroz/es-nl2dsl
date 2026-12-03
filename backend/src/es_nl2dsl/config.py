from __future__ import annotations

from functools import cache
from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# Repo layout: <repo>/backend/src/es_nl2dsl/config.py
_BACKEND_DIR = Path(__file__).resolve().parents[2]
_REPO_DIR = _BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="", extra="ignore")

    es_url: str = "http://localhost:9200"
    es_admin_user: str = "elastic"
    es_admin_password: SecretStr
    es_reader_user: str = "nl2dsl_reader"
    es_reader_password: SecretStr
    openrouter_api_key: SecretStr | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    llm_timeout_s: float = 60.0
    config_dir: Path = _BACKEND_DIR / "config"
    benchmark_dir: Path = _REPO_DIR / "benchmark"
    data_dir: Path = _REPO_DIR / "data"
    enable_fake_model: bool = False


@cache
def get_settings() -> Settings:
    return Settings()  # pyright: ignore[reportCallIssue]
