from __future__ import annotations

from typing import Any

import httpx

from app.core.config import get_settings
from app.core.errors import AppError


class HydroJudgeClient:
    """Async HTTP client communicating with services/hydro-judge (go-judge)."""

    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            settings = get_settings()
            self._client = httpx.AsyncClient(
                base_url=settings.HYDRO_JUDGE_URL.rstrip("/"),
                timeout=httpx.Timeout(settings.HYDRO_JUDGE_TIMEOUT_SECONDS, connect=5.0),
                limits=httpx.Limits(max_connections=40, max_keepalive_connections=15),
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    async def health(self) -> str:
        try:
            resp = await self._get_client().get("/health", timeout=3.0)
            if resp.status_code == 200:
                data = resp.json()
                return "ok" if data.get("status") == "ok" else "degraded"
            return "degraded"
        except Exception:
            return "unavailable"

    async def run_code(
        self,
        *,
        language: str,
        code: str,
        stdin: str = "",
        time_limit_ms: int = 2000,
        memory_limit_mb: int = 256,
    ) -> dict[str, Any]:
        payload = {
            "language": language,
            "code": code,
            "stdin": stdin,
            "time_limit_ms": time_limit_ms,
            "memory_limit_mb": memory_limit_mb,
        }
        try:
            resp = await self._get_client().post("/api/run", json=payload)
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPError as exc:
            raise AppError(503, f"判题沙箱服务暂不可用: {exc}", "JUDGE_UNAVAILABLE") from exc

    async def judge_submission(
        self,
        *,
        submission_id: str,
        language: str,
        code: str,
        time_limit_ms: int = 1000,
        memory_limit_mb: int = 256,
        testdata_dir: str | None = None,
        config_yaml: str | None = None,
        testcases: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "submission_id": submission_id,
            "language": language,
            "code": code,
            "time_limit_ms": time_limit_ms,
            "memory_limit_mb": memory_limit_mb,
        }
        if testdata_dir:
            payload["testdata_dir"] = testdata_dir
        if config_yaml:
            payload["config_yaml"] = config_yaml
        if testcases:
            payload["testcases"] = testcases

        try:
            resp = await self._get_client().post("/api/judge", json=payload)
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPError as exc:
            raise AppError(503, f"Hydro 判题引擎暂不可用: {exc}", "JUDGE_UNAVAILABLE") from exc


judge_client = HydroJudgeClient()
