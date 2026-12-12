"""Application settings. Everything environment-specific comes from the environment (.env in development)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = BACKEND_DIR.parent
FIXTURES_DIR = BACKEND_DIR / "data" / "fixtures"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(REPO_DIR / ".env", BACKEND_DIR / ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    app_env: Literal["development", "test", "production"] = "development"
    app_port: int = 8410
    secret_key: str = "change-me"
    cors_origins: str = "http://localhost:5190"
    session_hours: int = 12

    database_url: str = "postgresql+psycopg://tenderos:tenderos@localhost:5437/tenderos"
    document_storage_path: Path = BACKEND_DIR / "data" / "documents"
    frontend_dist: Path | None = None

    inference_mode: Literal["live", "auto", "fixture"] = "auto"
    llm_timeout_seconds: float = 90
    llm_max_retries: int = 2
    llm_concurrency: int = 10

    llm_base_url: str = ""
    llm_api_key: str = "local-dev-key"
    llm_model: str = "qwen-chat"
    reasoning_base_url: str = ""
    reasoning_model: str = ""
    vision_base_url: str = ""
    vision_model: str = ""
    ocr_base_url: str = ""
    ocr_model: str = ""
    embedding_base_url: str = ""
    embedding_model: str = ""
    embedding_dimensions: int = 1024
    reranker_base_url: str = ""
    reranker_model: str = ""

    max_upload_mb: int = 40

    # Public notice source (PPRA EPMS). Interval 0 disables the background sync; it can still be run on demand.
    ppra_sync_interval_minutes: int = 0
    ppra_sync_limit: int = Field(default=15, ge=1, le=50, description="New notices ingested per run")
    ppra_sync_keywords: str = Field(default="", description="Comma-separated listing keywords; empty = latest notices")
    tender_sources: str = Field(default="ppra,worldbank,ted", description="Enabled public sources, comma-separated")
    worldbank_countries: str = Field(default="Pakistan", description="Project countries to read; empty = all")
    ted_countries: str = Field(default="", description="ISO-3 buyer countries to read from TED; empty = all")
    expensive_calls_per_minute: int = Field(default=20, description="Per-user limit on workflow launches")
    unverified_daily_workflows: int = Field(
        default=25, description="Agent workflow runs per day for an organisation that is not yet verified")
    wellknown_base_url: str = Field(default="https://wellknown.network", description="Agent and tool index; empty disables it")
    wellknown_api_key: str = Field(default="", description="Optional key that raises the index's rate limit")
    wellknown_handle: str = Field(default="", description="This deployment's own record in the index, if announced")
    demo_lock_template: bool = Field(
        default=False, description="Refuse password sign-in to the sample template; visitors use private demo copies")
    proxy_shared_secret: str = Field(
        default="", description="When set, every request must carry it in X-Proxy-Secret (public demo instance)")

    @field_validator("document_storage_path", mode="after")
    @classmethod
    def _absolute_storage(cls, value: Path) -> Path:
        return value if value.is_absolute() else (BACKEND_DIR / value).resolve()

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @staticmethod
    def _csv(value: str) -> list[str]:
        return [v.strip() for v in value.split(",") if v.strip()]

    @property
    def source_keys(self) -> list[str]:
        return [k.lower() for k in self._csv(self.tender_sources)]

    @property
    def ppra_keyword_list(self) -> list[str]:
        return [k.strip() for k in self.ppra_sync_keywords.split(",") if k.strip()]

    @property
    def psycopg_dsn(self) -> str:
        """Plain libpq DSN (for the LangGraph checkpointer, which talks psycopg directly)."""
        return self.database_url.replace("postgresql+psycopg://", "postgresql://")

    @staticmethod
    def is_placeholder(url: str) -> bool:
        return not url or "YOUR_LOCAL" in url


@lru_cache
def get_settings() -> Settings:
    return Settings()
