from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "auditlog-engine"
    debug: bool = False
    storage_backend: Literal["postgres", "sqlite"] = "postgres"
    database_url: str = "postgresql+asyncpg://auditlog_engine:auditlog_engine@localhost:5432/auditlog"
    sqlite_path: str = "./data/auditlog.db"

    # Signing (Phase 3)
    signing_key_path: str = "./data/signing_key.pem"
    seal_every_n_events: int = 100
    seal_every_minutes: int = 5
    seal_export_path: str = "./data/seals.jsonl"
    seal_webhook_url: str | None = None

    # Rate limits (Phase 6)
    rate_limit_per_minute: int = 120
    default_max_events_per_day: int = 100_000
    default_max_streams: int = 50
    default_max_batch_size: int = 100

    cors_origins: list[str] = ["http://localhost:5173", "http://localhost:3000"]

    demo_mode: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()
