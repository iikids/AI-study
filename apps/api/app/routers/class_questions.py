"""Classroom help stays within the student's current class and teacher."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import require_roles
from app.models.entities import (
    ClassMember,
    ClassQuestion,
    ClassRoom,
    KnowledgeNode,
    Lesson,
    Problem,
    Track,
    User,
)
from app.services.ai_gateway import ensure_not_exam_locked, mask_shared_text
from app.services.practice_rules import choose_followup, student_practice_filters, unseen_practice_filters

router = APIRouter(prefix="/class-questions", tags=["class-questions"])
participant = require_roles({"student", "coach"})


class Note(BaseModel):
    text: str = Field(min_length=1, max_length=500)


class Ask(Note):
    class_id: str = Field(max_length=36)
    lesson_id: str | None = Field(default=None, max_length=36)
    problem_id: str | None = Field(default=None, max_length=36)
    diagnostic_context: dict[str, str] | None = None


def _scrub_diagnostic_context(raw: dict[str, str] | None, user: User) -> dict[str, str] | None:
    if not raw or not isinstance(raw, dict):
        return None
    allowed = {"source", "preset_name", "node_title", "item_title", "verdict", "summary"}
    cleaned: dict[str, str] = {}
    for k, v in raw.items():
        if k in allowed and isinstance(v, str) and v.strip():
            cleaned[k] = mask_shared_text(v.strip()[:240], user)
    return cleaned or None


def message(user: User, text: str) -> dict[str, str]:
    text = text.strip()
    if not text:
        raise AppError(400, "先写下你想说的话。", "EMPTY_MESSAGE")
    text = mask_shared_text(text, user)
    return {"role": user.role, "text": text, "at": datetime.now(timezone.utc).isoformat()}


def classrooms(user: User):
    return (
        select(ClassRoom.id, ClassRoom.name)
        .join(ClassMember, ClassMember.class_id == ClassRoom.id)
        .join(User, User.id == ClassRoom.coach_id)
        .where(
            ClassRoom.tenant_id == user.tenant_id,
            ClassMember.tenant_id == user.tenant_id,
            ClassRoom.track_code.startswith("oi"),
            ClassMember.user_id == user.id,
            User.tenant_id == user.tenant_id,
            User.is_active.is_(True),
            User.role == "coach",
        )
    )


def permitted(user: User):
    return (
        select(ClassQuestion)
        .join(ClassRoom, ClassRoom.id == ClassQuestion.class_id)
        .join(
            ClassMember,
            and_(ClassMember.class_id == ClassRoom.id, ClassMember.user_id == ClassQuestion.student_id),
        )
        .where(
            ClassQuestion.tenant_id == user.tenant_id,
            ClassRoom.tenant_id == user.tenant_id,
            ClassMember.tenant_id == user.tenant_id,
            ClassRoom.track_code.startswith("oi"),
            ClassRoom.coach_id == user.id if user.role == "coach" else ClassQuestion.student_id == user.id,
        )
    )


@router.get("")
async def inbox(user: User = Depends(participant), db: AsyncSession = Depends(get_db)):
    groups = []
    if user.role == "student":
        await ensure_not_exam_locked(db, user)
        groups = [dict(r) for r in (await db.execute(classrooms(user))).mappings()]
    rows = (
        await db.execute(
            permitted(user)
            .join(User, User.id == ClassQuestion.student_id)
            .outerjoin(KnowledgeNode, KnowledgeNode.id == ClassQuestion.node_id)
            .outerjoin(Problem, Problem.id == ClassQuestion.problem_id)
            .add_columns(ClassRoom.name, User.display_name, KnowledgeNode.title, Problem.title)
            .order_by(ClassQuestion.updated_at.desc())
        )
    ).all()
    return {
        "classes": groups,
        "items": [
            {
                "id": q.id,
                "class_id": q.class_id,
                "class_name": name,
                "student": student,
                "topic": title or lesson or "学习问题",
                "node_id": q.node_id,
                "state": q.state,
                "diagnostic_context": q.diagnostic_context,
                "messages": [
                    {**item, "text": mask_shared_text(item["text"])} for item in q.messages
                ],
                "updated_at": q.updated_at.isoformat(),
            }
            for q, name, student, lesson, title in rows
        ],
    }


@router.post("", status_code=201)
async def ask(
    payload: Ask, user: User = Depends(require_roles({"student"})), db: AsyncSession = Depends(get_db)
):
    await ensure_not_exam_locked(db, user)
    if not await db.scalar(classrooms(user).where(ClassRoom.id == payload.class_id)):
        raise AppError(403, "请先确认自己所在的班级。", "NO_CLASS")
    node_id = None
    if payload.problem_id:
        node_id = await db.scalar(
            select(Problem.node_id).where(
                Problem.id == payload.problem_id,
                Problem.tenant_id == user.tenant_id,
                *student_practice_filters(),
            )
        )
    elif payload.lesson_id:
        node_id = await db.scalar(
            select(Lesson.node_id)
            .join(KnowledgeNode, KnowledgeNode.id == Lesson.node_id)
            .join(Track, Track.id == KnowledgeNode.track_id)
            .where(
                Lesson.id == payload.lesson_id, Lesson.tenant_id == user.tenant_id, Track.competition == "oi"
            )
        )
    if (payload.problem_id or payload.lesson_id) and not node_id:
        raise AppError(400, "这道题暂时不能附在问题里。请回到讲义再提问。", "NO_CONTEXT")
    note = message(user, payload.text)
    await db.execute(select(User.id).where(User.id == user.id).with_for_update())
    pending = (
        await db.scalars(
            permitted(user)
            .where(
                ClassQuestion.class_id == payload.class_id,
                ClassQuestion.node_id == node_id,
                ClassQuestion.problem_id == payload.problem_id,
                ClassQuestion.state == "waiting",
            )
            .with_for_update()
        )
    ).first()
    diag_ctx = _scrub_diagnostic_context(payload.diagnostic_context, user)
    if pending:
        if pending.messages[-1]["text"] != note["text"]:
            pending.messages = [*pending.messages, note]
        if diag_ctx and not pending.diagnostic_context:
            pending.diagnostic_context = diag_ctx
        question = pending
    else:
        question = ClassQuestion(
            tenant_id=user.tenant_id,
            student_id=user.id,
            class_id=payload.class_id,
            node_id=node_id,
            problem_id=payload.problem_id,
            diagnostic_context=diag_ctx,
            messages=[note],
        )
        db.add(question)
    await db.commit()
    return {"id": question.id}


async def find_question(db: AsyncSession, user: User, qid: str) -> ClassQuestion:
    if user.role == "student":
        await ensure_not_exam_locked(db, user)
    question = await db.scalar(permitted(user).where(ClassQuestion.id == qid).with_for_update())
    if not question:
        raise AppError(404, "找不到这条提问。", "NOT_FOUND")
    return question


@router.post("/{qid}/reply")
async def reply(
    qid: str, payload: Note, user: User = Depends(participant), db: AsyncSession = Depends(get_db)
):
    question = await find_question(db, user, qid)
    note = message(user, payload.text)
    if question.messages[-1]["role"] == user.role and question.messages[-1]["text"] == note["text"]:
        return {"id": question.id}
    question.messages = [*question.messages, note]
    question.state = "answered" if user.role == "coach" else "waiting"
    question.check_id = None
    await db.commit()
    return {"id": question.id}


@router.post("/{qid}/practice")
async def practice(
    qid: str, user: User = Depends(require_roles({"student"})), db: AsyncSession = Depends(get_db)
):
    await db.execute(select(User.id).where(User.id == user.id).with_for_update())
    question = await find_question(db, user, qid)
    if not question.node_id or question.state not in ("answered", "checking", "retry"):
        raise AppError(400, "先看看老师的回复。", "NOT_READY")
    query = select(Problem.id).where(
        Problem.tenant_id == user.tenant_id,
        Problem.node_id == question.node_id,
        *unseen_practice_filters(user.id),
    )
    query = query.where(
        ~select(ClassQuestion.id)
        .where(
            ClassQuestion.student_id == user.id,
            ClassQuestion.id != qid,
            ClassQuestion.check_id == Problem.id,
            ClassQuestion.state == "checking",
        )
        .exists()
    )
    original = None
    if question.problem_id:
        original = await db.get(Problem, question.problem_id)
        query = query.where(Problem.id != question.problem_id, Problem.kind == original.kind)
    if question.check_id and await db.scalar(query.where(Problem.id == question.check_id)):
        return {"problem_id": question.check_id}
    reserved = set(await db.scalars(select(ClassQuestion.check_id).where(
        ClassQuestion.student_id == user.id, ClassQuestion.tenant_id == user.tenant_id,
        ClassQuestion.state == "checking", ClassQuestion.check_id.is_not(None), ClassQuestion.id != qid,
    )))
    tasks = await choose_followup(
        db, user, node_id=question.node_id, original=original, exclude_ids=reserved, limit=1,
    )
    pid = tasks[0].id if tasks else None
    if not pid:
        raise AppError(404, "这一课暂时没有合适的新题。可以先回到讲义，或把你的想法发给老师。", "NO_EXERCISE")
    question.state = "checking"
    question.check_id = pid
    await db.commit()
    return {"problem_id": pid}
