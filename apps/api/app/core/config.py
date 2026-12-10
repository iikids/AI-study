from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "智竞学堂 API"
    ENV: str = Field(default="development", validation_alias=AliasChoices("APP_ENV", "ENV"))
    DEBUG: bool = False

    # Security - override via environment variables in production
    JWT_SECRET: str = "dev-only-change-in-production-secret-key-32bytes"
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_SECONDS: int = 86400
    JWT_EXPIRE_MINUTES: int | None = None

    # Database
    DATABASE_URL: str = "postgresql+asyncpg://smartlearn:smart_dev_pass@postgres:5432/smartlearn"
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 5

    # Redis
    REDIS_URL: str = "redis://redis:6379/0"

    # Hydro Judge Service
    HYDRO_JUDGE_URL: str = "http://hydro-judge:8080"
    HYDRO_JUDGE_TIMEOUT_SECONDS: float = 30.0
    TESTDATA_ROOT: str = "/data/testdata"
    UPLOAD_ROOT: str = "/data/uploads"

    # Optional default cloud AI provider from env (admin can also configure in DB)
    DEFAULT_AI_BASE_URL: str = Field(
        default="", validation_alias=AliasChoices("AI_DEFAULT_BASE_URL", "DEFAULT_AI_BASE_URL")
    )
    DEFAULT_AI_API_KEY: str = Field(
        default="", validation_alias=AliasChoices("AI_DEFAULT_API_KEY", "DEFAULT_AI_API_KEY")
    )
    DEFAULT_AI_MODEL: str = Field(
        default="deepseek-chat", validation_alias=AliasChoices("AI_DEFAULT_MODEL", "DEFAULT_AI_MODEL")
    )
    DEFAULT_DAILY_TOKEN_LIMIT: int = Field(
        default=50000, validation_alias=AliasChoices("AI_DAILY_TOKEN_LIMIT", "DEFAULT_DAILY_TOKEN_LIMIT")
    )

    # CORS
    CORS_ORIGINS: str = "*"

    # Seeds location
    SHARED_SPECS_DIR: str = ""

    @property
    def effective_jwt_expire_seconds(self) -> int:
        if self.JWT_EXPIRE_MINUTES is not None and self.JWT_EXPIRE_MINUTES > 0:
            return self.JWT_EXPIRE_MINUTES * 60
        return self.JWT_EXPIRE_SECONDS

    @property
    def cors_origin_list(self) -> list[str]:
        raw = self.CORS_ORIGINS.strip()
        if not raw or raw == "*":
            return ["*"]
        return [o.strip() for o in raw.split(",") if o.strip()]

    @property
    def resolved_shared_specs_dir(self) -> Path:
        if self.SHARED_SPECS_DIR:
            return Path(self.SHARED_SPECS_DIR)
        candidates = [
            Path("/packages/shared-specs"),
            Path(__file__).resolve().parents[4] / "packages" / "shared-specs",
            Path.cwd() / "packages" / "shared-specs",
        ]
        for p in candidates:
            if p.exists():
                return p
        return candidates[-1]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
