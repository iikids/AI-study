from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload

from app.core.cache import cache
from app.core.config import get_settings
from app.core.database import close_engine, ensure_v7_schema_columns, get_session_factory
from app.core.errors import (
    AppError,
    app_error_handler,
    http_exception_handler,
    integrity_error_handler,
)
from app.core.security import decode_access_token
from app.models.entities import Submission
from app.routers import (
    adaptive,
    admin,
    ai,
    auth,
    authoring,
    bootcamps,
    class_questions,
    study_plan,
    goal_checks,
    coach,
    console,
    diagnostic_v3,
    exams,
    health,
    mistakes,
    problems,
    student,
    teacher,
    tracks,
)
from app.routers.problems import serialize_submission
from app.services.ai_gateway import close_ai_http_client
from app.services.judge_client import judge_client
from app.services.ws_manager import ws_manager


@asynccontextmanager
async def lifespan(_: FastAPI):
    await cache.connect()
    try:
        await ensure_v7_schema_columns()
    except Exception:
        if get_settings().ENV.lower() in {"prod", "production"}:
            await cache.close()
            await close_engine()
            raise
    yield
    await close_ai_http_client()
    await judge_client.close()
    await cache.close()
    await close_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.APP_NAME,
        version="1.0.0",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(HTTPException, http_exception_handler)
    app.add_exception_handler(IntegrityError, integrity_error_handler)

    prefix = "/api/v1"
    app.include_router(health.router, prefix=prefix)
    app.include_router(auth.router, prefix=prefix)
    app.include_router(student.router, prefix=prefix)
    app.include_router(class_questions.router, prefix=prefix)
    app.include_router(study_plan.router, prefix=prefix)
    app.include_router(goal_checks.router, prefix=prefix)
    app.include_router(diagnostic_v3.router, prefix=prefix)
    app.include_router(teacher.router, prefix=prefix)
    app.include_router(console.router, prefix=prefix)
    app.include_router(tracks.router, prefix=prefix)
    app.include_router(adaptive.router, prefix=prefix)
    app.include_router(problems.router, prefix=prefix)
    app.include_router(mistakes.router, prefix=prefix)
    app.include_router(ai.router, prefix=prefix)
    app.include_router(exams.router, prefix=prefix)
    app.include_router(coach.router, prefix=prefix)
    app.include_router(admin.router, prefix=prefix)
    app.include_router(authoring.router, prefix=prefix)
    app.include_router(bootcamps.router, prefix=prefix)

    @app.websocket("/ws/submissions/{submission_id}")
    async def submission_ws(
        ws: WebSocket,
        submission_id: str,
        token: str | None = Query(default=None),
    ) -> None:
        if not token:
            await ws.close(code=4401)
            return
        try:
            claims = decode_access_token(token)
        except AppError:
            await ws.close(code=4401)
            return

        user_id = claims.get("sub")
        tenant_id = claims.get("tid")
        role = claims.get("role", "student")

        # Authorize tenant + ownership BEFORE accepting or subscribing to broadcasts
        async with get_session_factory()() as db:
            stmt = (
                select(Submission)
                .options(joinedload(Submission.problem))
                .where(Submission.id == submission_id, Submission.tenant_id == tenant_id)
            )
            if role == "student":
                stmt = stmt.where(Submission.user_id == user_id)
            sub = (await db.execute(stmt)).scalar_one_or_none()

        if sub is None:
            await ws.close(code=4403)
            return

        await ws_manager.connect(submission_id, ws)
        try:
            await ws.send_json(
                {
                    "type": "result" if sub.status == "completed" else "status",
                    "submission": serialize_submission(sub),
                }
            )
            while True:
                await ws.receive_text()
        except WebSocketDisconnect:
            ws_manager.disconnect(submission_id, ws)
        except Exception:
            ws_manager.disconnect(submission_id, ws)

    return app


app = create_app()
