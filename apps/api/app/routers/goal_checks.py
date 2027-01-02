"""Optional self-checks for three pilot lessons. Answers never set course mastery."""

import json
import random
import re
import unicodedata
from datetime import datetime, time, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import require_roles
from app.models.entities import GoalCheck, KnowledgeNode, Lesson, Track, User
from app.services.ai_gateway import ensure_not_exam_locked
from app.services.v3_helpers import TZ_SHANGHAI

router = APIRouter(prefix="/lessons", tags=["oi-goals"])
student = require_roles({"student"})


@lru_cache(maxsize=2)
def bank(root: Path):
    path = root / "v8" / "goal_checks.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


class Response(BaseModel):
    goal: int = Field(ge=0, le=3)
    form: Literal["A", "B", "C"]
    answers: list[str] = Field(min_length=1, max_length=2)


async def load(db, user, lesson_id, *, lock=False):
    await ensure_not_exam_locked(db, user)
    code = await db.scalar(select(KnowledgeNode.code)
                           .join(Lesson, Lesson.node_id == KnowledgeNode.id)
                           .join(Track, Track.id == KnowledgeNode.track_id)
                           .where(Lesson.id == lesson_id, Lesson.tenant_id == user.tenant_id,
                                  Track.competition == "oi", Track.tenant_id == user.tenant_id,
                                  KnowledgeNode.tenant_id == user.tenant_id))
    groups = bank(get_settings().resolved_shared_specs_dir).get(code)
    if not groups:
        raise AppError(404, "这节课没有分步小测。", "NO_GROUP")
    if lock:
        await db.scalar(select(User.id).where(User.id == user.id).with_for_update())
    rows = await db.scalars(select(GoalCheck).where(
        GoalCheck.tenant_id == user.tenant_id, GoalCheck.user_id == user.id, GoalCheck.lesson_id == lesson_id,
    ))
    return groups, {(r.goal, r.form): r for r in rows}


def upcoming(rows, i, now):
    first = rows.get((i, "A"))
    if not first:
        return "A", None
    second = rows.get((i, "B"))
    if not all(first.correct) and not second:
        return "B", None
    if (i, "C") in rows:
        return None, None
    due = (second or first).due_at
    if due and not due.tzinfo:
        due = due.replace(tzinfo=timezone.utc)
    return ("C", None) if due and now >= due else (None, due)


def normalized(text):
    value = unicodedata.normalize("NFKC", text).replace("−", "-").strip()
    return re.sub(r"[\s、,]+", " ", value)


def review(group, row):
    if not row:
        return None
    return {
        "form": row.form, "correct": row.correct,
        "explanations": [q["why"] for q in group[row.form]],
        "expected": [q["answer"] for q in group[row.form]],
        "review": None if all(row.correct) else group["review"],
    }


def view(groups, rows, user_id):
    now = datetime.now(timezone.utc)
    output = []
    for i, group in enumerate(groups):
        form, due = upcoming(rows, i, now)
        questions = []
        for question in group.get(form, []):
            choices = list(question["choices"])
            random.Random(user_id + question["id"]).shuffle(choices)
            questions.append({"id": question["id"], "prompt": question["prompt"], "choices": choices})
        last = next((rows[i, f] for f in "CBA" if (i, f) in rows), None)
        output.append({
            "title": group["title"] if form != "C" else "换个情境再试试",
            "form": form, "questions": questions, "due": due,
            "last": None if form == "C" else review(group, last),
        })
    return {"groups": output}


@router.get("/{lesson_id}/goals")
async def goals(lesson_id: str, user: User = Depends(student), db: AsyncSession = Depends(get_db)):
    groups, rows = await load(db, user, lesson_id)
    return view(groups, rows, user.id)


@router.post("/{lesson_id}/goals")
async def answer(lesson_id: str, payload: Response,
                 user: User = Depends(student), db: AsyncSession = Depends(get_db)):
    groups, rows = await load(db, user, lesson_id, lock=True)
    i, form = payload.goal, payload.form
    now = datetime.now(timezone.utc)
    if (i, form) in rows:
        return view(groups, rows, user.id)
    if upcoming(rows, i, now)[0] != form:
        raise AppError(409, "这组题已经更新，重新打开看看。", "CHECK_NOT_READY")
    questions = groups[i][form]
    if len(questions) != len(payload.answers) or any(not a.strip() or len(a) > 180 for a in payload.answers):
        raise AppError(400, "请先答完这一组。", "INCOMPLETE")
    correct = []
    for item, result in zip(questions, payload.answers):
        if item["choices"]:
            if result not in item["choices"]:
                raise AppError(400, "请从题目给出的选项里选一个。", "BAD_CHOICE")
            correct.append(item["answer"] == result)
        else:
            correct.append(normalized(item["answer"]) == normalized(result))
    due = None
    if form == "B" or (form == "A" and all(correct)):
        day = now.astimezone(TZ_SHANGHAI).date() + timedelta(days=7)
        due = datetime.combine(day, time.min, tzinfo=TZ_SHANGHAI).astimezone(timezone.utc)
    if form == "C":
        for previous in ("A", "B"):
            if (i, previous) in rows:
                rows[i, previous].due_at = None
    record = GoalCheck(tenant_id=user.tenant_id, user_id=user.id, lesson_id=lesson_id,
                       goal=i, form=form, correct=correct, due_at=due)
    db.add(record)
    rows[i, form] = record
    await db.commit()
    return view(groups, rows, user.id)
