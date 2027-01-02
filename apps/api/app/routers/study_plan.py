"""Student-owned reading settings and class-scoped progress summaries."""

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import require_roles
from app.models.entities import User
from app.services.class_progress import class_progress
from app.services.study_plan import load_plan, preferences
from app.services.v3_helpers import build_curriculum_68, normalize_enabled_competitions

router = APIRouter(tags=["oi-study"])
student = require_roles({"student"})


class Choice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reading_mode: Literal["early", "guided", "standard", "contest"] | None = None
    goal: Literal["learn", "practice", "exam"] | None = None
    minutes: Literal[10, 20, 40] | None = None
    node_id: str | None = Field(None, max_length=36)
    step: Literal["lecture", "drill"] | None = None
    checkpoint: int | None = Field(None, ge=0, le=200)


def check_access(user):
    if "oi" not in normalize_enabled_competitions(user.enabled_competitions):
        raise AppError(403, "当前账号没有开通信奥课程。", "NO_OI")


@router.get("/student/study-plan")
async def plan(user: User = Depends(student), db: AsyncSession = Depends(get_db)):
    check_access(user)
    return preferences(await load_plan(db, user))


@router.patch("/student/study-plan")
async def save_plan(payload: Choice, user: User = Depends(student), db: AsyncSession = Depends(get_db)):
    check_access(user)
    await db.execute(select(User.id).where(User.id == user.id).with_for_update())
    entry = await load_plan(db, user)
    if payload.step or payload.node_id is not None or payload.checkpoint is not None:
        if not payload.node_id or not payload.step:
            raise AppError(400, "请选择一节课再保存进度。", "INCOMPLETE")
        curr = await build_curriculum_68(db, tenant_id=user.tenant_id, user=user, include_teacher_meta=False)
        node = next((n for phase in curr["phases"] for n in phase["nodes"]
                     if n["id"] == payload.node_id and n["unlocked"] and n["lesson_id"]), None)
        if not node:
            raise AppError(403, "这节课可以先看看，学完前面的课再记进度。", "PREVIEW_ONLY")
        entry.step = payload.step
        entry.node_id = payload.node_id
        entry.checkpoint = payload.checkpoint or 0
    for key in ("reading_mode", "goal", "minutes"):
        value = getattr(payload, key)
        if value is not None:
            setattr(entry, key, value)
    db.add(entry)
    await db.commit()
    return preferences(entry)


@router.get("/coach/classes/{class_id}/attention")
async def attention(
    class_id: str, user: User = Depends(require_roles({"coach"})), db: AsyncSession = Depends(get_db),
):
    return await class_progress(db, user, class_id)
