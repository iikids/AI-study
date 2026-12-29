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
        debug_asan: bool = False,
    ) -> dict[str, Any]:
        payload = {
            "language": language,
            "code": code,
            "stdin": stdin,
            "time_limit_ms": time_limit_ms,
            "memory_limit_mb": memory_limit_mb,
            "debug_asan": bool(debug_asan),
        }
        try:
            resp = await self._get_client().post("/api/run", json=payload)
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPError as exc:
            raise AppError(503, f"判题沙箱服务暂不可用: {exc}", "JUDGE_UNAVAILABLE") from exc

    async def stress_test(
        self,
        *,
        brute_code: str,
        sol_code: str,
        gen_code: str,
        gen_lang: str = "python3",
        rounds: int = 20,
        language: str = "cpp17",
        time_limit_ms: int = 1000,
        memory_limit_mb: int = 256,
    ) -> dict[str, Any]:
        payload = {
            "brute_code": brute_code,
            "sol_code": sol_code,
            "gen_code": gen_code,
            "gen_lang": gen_lang,
            "rounds": max(1, min(int(rounds), 30)),
            "language": language,
            "time_limit_ms": max(100, min(int(time_limit_ms), 3000)),
            "memory_limit_mb": max(16, min(int(memory_limit_mb), 512)),
            "max_wall_seconds": 12.0,
        }
        try:
            resp = await self._get_client().post(
                "/api/stress-test",
                json=payload,
                timeout=httpx.Timeout(25.0, connect=5.0),
            )
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPError as exc:
            raise AppError(503, f"在线对拍沙箱暂不可用: {exc}", "JUDGE_UNAVAILABLE") from exc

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

    async def generate_testdata(
        self,
        *,
        std_code: str,
        language: str,
        samples: list[dict[str, str]],
        gen_code: str,
        target_dir: str,
        validator_code: str = "",
        case_count: int = 10,
        time_limit_ms: int = 1000,
        memory_limit_mb: int = 256,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "std_code": std_code,
            "language": language,
            "samples": samples,
            "gen_code": gen_code,
            "validator_code": validator_code,
            "case_count": case_count,
            "time_limit_ms": time_limit_ms,
            "memory_limit_mb": memory_limit_mb,
            "target_dir": target_dir,
        }
        try:
            resp = await self._get_client().post(
                "/api/generate-testdata",
                json=payload,
                timeout=httpx.Timeout(90.0, connect=5.0),
            )
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPError as exc:
            raise AppError(503, f"沙箱造数据服务暂不可用: {exc}", "JUDGE_UNAVAILABLE") from exc


judge_client = HydroJudgeClient()
