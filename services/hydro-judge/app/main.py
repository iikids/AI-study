from __future__ import annotations

import asyncio
import json
import logging
import uuid
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException
from redis.asyncio import Redis

from .config import get_settings
from .go_judge_client import GoJudgeClient
from .judge_service import HydroJudgeService
from .models import (
    GenerateTestdataRequest,
    GenerateTestdataResponse,
    HealthResponse,
    JudgeRequest,
    JudgeResponse,
    RunRequest,
    RunResponse,
    StressTestRequest,
    StressTestResponse,
    SubmitJobResponse,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("hydro-judge")

QUEUE_KEY = "hydro:judge:queue"
RESULT_PREFIX = "hydro:judge:result:"

_state: dict[str, Any] = {}


async def _redis_worker_loop(service: HydroJudgeService, redis: Redis) -> None:
    logger.info("Starting Redis judge queue worker on '%s'", QUEUE_KEY)
    while True:
        try:
            item = await redis.blpop(QUEUE_KEY, timeout=5)
            if not item:
                continue
            _, raw = item
            payload = json.loads(raw)
            job_id = payload["job_id"]
            req = JudgeRequest.model_validate(payload["request"])
            result = await service.evaluate(req)
            await redis.set(
                f"{RESULT_PREFIX}{job_id}",
                json.dumps({"job_id": job_id, "status": "done", "result": result.model_dump()}),
                ex=3600,
            )
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.exception("Redis judge worker error: %s", exc)
            await asyncio.sleep(1.0)


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    client = GoJudgeClient(
        settings.go_judge_url,
        compile_timeout_ms=settings.compile_timeout_ms,
        compile_memory_mb=settings.compile_memory_mb,
        max_output_bytes=settings.max_output_bytes,
    )
    redis: Redis | None = None
    if settings.redis_url:
        try:
            redis = Redis.from_url(settings.redis_url, decode_responses=True)
            await redis.ping()
            logger.info("Connected to Redis at %s", settings.redis_url)
        except Exception as exc:
            logger.warning("Redis unavailable (%s); continuing in HTTP-only mode", exc)
            redis = None

    service = HydroJudgeService(settings=settings, client=client, redis=redis)
    _state["settings"] = settings
    _state["client"] = client
    _state["redis"] = redis
    _state["service"] = service

    worker_task: asyncio.Task[None] | None = None
    if settings.enable_redis_worker and redis is not None:
        worker_task = asyncio.create_task(_redis_worker_loop(service, redis))

    try:
        yield
    finally:
        if worker_task is not None:
            worker_task.cancel()
            try:
                await worker_task
            except asyncio.CancelledError:
                pass
        if redis is not None:
            await redis.aclose()
        await client.close()


app = FastAPI(
    title="Hydro OI Judge Service",
    version="1.0.0",
    lifespan=lifespan,
)


def _get_service() -> HydroJudgeService:
    return _state["service"]


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    client: GoJudgeClient = _state["client"]
    service: HydroJudgeService = _state["service"]
    settings = _state["settings"]
    ok, version = await client.health()
    return HealthResponse(
        status="ok" if ok else "degraded",
        go_judge="ok" if ok else "error",
        go_judge_ok=ok,
        go_judge_version=version,
        languages=service.supported_languages(),
        max_concurrency=settings.max_concurrency,
        active_jobs=service.active_jobs,
    )


@app.post("/api/run", response_model=RunResponse)
@app.post("/api/judge/run", response_model=RunResponse)
async def run_code(req: RunRequest) -> RunResponse:
    service = _get_service()
    try:
        return await service.run_custom(req)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/judge", response_model=JudgeResponse)
@app.post("/api/judge/evaluate", response_model=JudgeResponse)
async def judge_submission(req: JudgeRequest) -> JudgeResponse:
    service = _get_service()
    try:
        return await service.evaluate(req)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/generate-testdata", response_model=GenerateTestdataResponse)
@app.post("/api/judge/generate-testdata", response_model=GenerateTestdataResponse)
async def generate_testdata(req: GenerateTestdataRequest) -> GenerateTestdataResponse:
    service = _get_service()
    try:
        return await service.generate_testdata(req)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/stress-test", response_model=StressTestResponse)
@app.post("/api/judge/stress-test", response_model=StressTestResponse)
async def stress_test(req: StressTestRequest) -> StressTestResponse:
    service = _get_service()
    try:
        return await service.stress_test(req)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/judge/submit", response_model=SubmitJobResponse, status_code=202)
async def submit_async_job(req: JudgeRequest) -> SubmitJobResponse:
    redis: Redis | None = _state.get("redis")
    if redis is None:
        raise HTTPException(status_code=503, detail="Redis queue is not enabled")
    job_id = req.submission_id or str(uuid.uuid4())
    await redis.set(
        f"{RESULT_PREFIX}{job_id}",
        json.dumps({"job_id": job_id, "status": "queued", "result": None}),
        ex=3600,
    )
    await redis.rpush(QUEUE_KEY, json.dumps({"job_id": job_id, "request": req.model_dump()}))
    return SubmitJobResponse(job_id=job_id, status="queued")


@app.get("/api/judge/jobs/{job_id}")
async def get_async_job(job_id: str) -> dict[str, Any]:
    redis: Redis | None = _state.get("redis")
    if redis is None:
        raise HTTPException(status_code=503, detail="Redis queue is not enabled")
    raw = await redis.get(f"{RESULT_PREFIX}{job_id}")
    if not raw:
        raise HTTPException(status_code=404, detail="Job not found")
    return json.loads(raw)
