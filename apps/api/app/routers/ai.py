from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache
from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import get_current_user
from app.models.entities import AIProvider, AISession, User
from app.schemas.api import AITutorRequest
from app.services.ai_gateway import is_user_exam_locked, run_socratic_tutor

router = APIRouter(prefix="/ai", tags=["ai"])


@router.post("/tutor")
async def ai_tutor(
    payload: AITutorRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await run_socratic_tutor(
        db,
        user=user,
        level=payload.level,
        message=payload.message,
        problem_id=payload.problem_id,
        lesson_id=payload.lesson_id,
        code=payload.code,
        prompt_draft=payload.prompt_draft,
        last_verdict=payload.last_verdict,
        session_id=payload.session_id,
        selected_text=payload.selected_text,
        action_hint=payload.action_hint,
    )
    await db.commit()
    return res


@router.get("/sessions")
async def list_ai_sessions(
    problem_id: str | None = Query(default=None),
    lesson_id: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = (
        select(AISession)
        .where(AISession.tenant_id == user.tenant_id, AISession.user_id == user.id)
        .order_by(AISession.updated_at.desc())
        .limit(10)
    )
    if problem_id:
        stmt = stmt.where(AISession.problem_id == problem_id)
    if lesson_id:
        stmt = stmt.where(AISession.lesson_id == lesson_id)
    sessions = (await db.execute(stmt)).scalars().all()
    return {
        "sessions": [
            {
                "id": s.id,
                "problem_id": s.problem_id,
                "lesson_id": s.lesson_id,
                "messages": s.messages or [],
                "updated_at": s.updated_at.isoformat(),
            }
            for s in sessions
        ]
    }


@router.get("/quota")
async def get_ai_quota(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    provider_limit = (
        await db.execute(
            select(AIProvider.daily_token_limit_per_student)
            .where(AIProvider.tenant_id == user.tenant_id, AIProvider.is_active.is_(True))
            .order_by(AIProvider.is_default.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    daily_limit = int(provider_limit or get_settings().DEFAULT_DAILY_TOKEN_LIMIT)
    used_today = await cache.get_daily_tokens_used(user.id)
    locked, _ = await is_user_exam_locked(db, user)
    return {
        "used_today": used_today,
        "daily_limit": daily_limit,
        "remaining": max(0, daily_limit - used_today),
        "locked_by_exam": locked,
    }
