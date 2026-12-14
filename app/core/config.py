from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Hyper View Cloud"
    environment: str = "development"
    api_v1_prefix: str = "/api/v1"
    database_url: str = "sqlite:////data/hyper_view.db"
    private_api_key: SecretStr | None = None
    ingest_api_key: SecretStr | None = None
    allowed_origins: str = ""
    confidence_threshold: float = Field(default=85, ge=50, le=99)
    allow_uncalibrated_signals: bool = False
    stale_after_seconds: int = Field(default=20, ge=5, le=3600)
    log_level: str = "INFO"
    model_version: str = "rules-0.1-un-calibrated"

    @property
    def origin_list(self) -> list[str]:
        return [item.strip() for item in self.allowed_origins.split(",") if item.strip()]

    @property
    def sqlite_path(self) -> Path | None:
        if self.database_url.startswith("sqlite:///"):
            return Path(self.database_url.removeprefix("sqlite:///"))
        return None


@lru_cache
def get_settings() -> Settings:
    return Settings()
