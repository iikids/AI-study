from __future__ import annotations

from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    host: str = "0.0.0.0"
    port: int = 8080
    go_judge_url: str = "http://go-judge:5050"
    testdata_root: str = "/data/testdata"
    redis_url: str = ""
    max_concurrency: int = 2
    default_time_limit_ms: int = 1000
    default_memory_limit_mb: int = 256
    max_time_limit_ms: int = 10000
    max_memory_limit_mb: int = 512
    compile_timeout_ms: int = 15000
    compile_memory_mb: int = 768
    max_output_bytes: int = 16 * 1024 * 1024  # 16 MiB
    preview_chars: int = 256
    enable_redis_worker: bool = False


@lru_cache
def get_settings() -> Settings:
    return Settings()
