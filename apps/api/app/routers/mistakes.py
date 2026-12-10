from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import get_current_user
from app.models.entities import MistakeBook, Problem, User
from app.schemas.api import MistakeResolveRequest
from app.services.adaptive_engine import next_ebbinghaus_interval

router = APIRouter(prefix="/mistakes", tags=["mistakes"])


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def _serialize_mistake(m: MistakeBook, now: datetime) -> dict[str, Any]:
    prob = m.problem
    track = prob.track if prob else None
    node = m.node
    due = m.status != "resolved" and _as_utc(m.next_review_at) <= now
    return {
        "id": m.id,
        "problem_id": m.problem_id,
        "problem_title": prob.title if prob else "",
        "problem_pid": prob.pid if prob else "",
        "problem_kind": prob.kind if prob else "oi_code",
        "competition": prob.competition if prob else "oi",
        "track_code": track.code if track else "",
        "node_id": m.node_id,
        "node_title": node.title if node else "",
        "error_tag": m.error_tag,
        "last_score": m.last_score,
        "status": m.status,
        "review_count": m.review_count,
        "next_review_at": m.next_review_at.isoformat(),
        "is_due": due,
        "wrong_detail": m.wrong_detail or {},
        "note": m.note,
        "updated_at": m.updated_at.isoformat(),
    }


@router.get("")
async def list_mistakes(
    competition: str | None = Query(default=None, pattern="^(oi|llm)$"),
    track_code: str | None = Query(default=None),
    node_id: str | None = Query(default=None),
    status: str | None = Query(default=None, pattern="^(open|reviewing|resolved)$"),
    due_only: bool = Query(default=False),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = (
        select(MistakeBook)
        .options(
            joinedload(MistakeBook.problem).joinedload(Problem.track),
            joinedload(MistakeBook.node),
        )
        .where(MistakeBook.tenant_id == user.tenant_id, MistakeBook.user_id == user.id)
        .order_by(MistakeBook.next_review_at.asc(), MistakeBook.updated_at.desc())
    )
    if node_id:
        stmt = stmt.where(MistakeBook.node_id == node_id)
    if status:
        stmt = stmt.where(MistakeBook.status == status)

    rows = (await db.execute(stmt)).scalars().all()
    now = datetime.now(timezone.utc)

    filtered: list[dict[str, Any]] = []
    due_count = 0
    for m in rows:
        item = _serialize_mistake(m, now)
        if competition and item["competition"] != competition:
            continue
        if track_code and item["track_code"] != track_code:
            continue
        if item["is_due"]:
            due_count += 1
        if due_only and not item["is_due"]:
            continue
        filtered.append(item)

    return {"items": filtered, "due_count": due_count, "total": len(filtered)}


@router.post("/{mistake_id}/resolve")
async def resolve_mistake(
    mistake_id: str,
    payload: MistakeResolveRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    m = (
        await db.execute(
            select(MistakeBook)
            .options(
                joinedload(MistakeBook.problem).joinedload(Problem.track),
                joinedload(MistakeBook.node),
            )
            .where(MistakeBook.id == mistake_id, MistakeBook.user_id == user.id)
        )
    ).scalar_one_or_none()
    if m is None:
        raise AppError(404, "未找到该错题记录", "NOT_FOUND")

    now = datetime.now(timezone.utc)
    m.review_count += 1
    m.status = "resolved"
    m.next_review_at = now + next_ebbinghaus_interval(m.review_count)
    if payload.note is not None:
        m.note = payload.note.strip()
    m.updated_at = now
    await db.commit()
    await db.refresh(m)
    return _serialize_mistake(m, now)


@router.get("/{mistake_id}/variants")
async def get_mistake_variants(
    mistake_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    m = (
        await db.execute(
            select(MistakeBook)
            .options(joinedload(MistakeBook.problem), joinedload(MistakeBook.node))
            .where(MistakeBook.id == mistake_id, MistakeBook.user_id == user.id)
        )
    ).scalar_one_or_none()
    if m is None:
        raise AppError(404, "未找到该错题记录", "NOT_FOUND")

    same_node = (
        await db.execute(
            select(Problem)
            .options(joinedload(Problem.track), joinedload(Problem.node))
            .where(
                Problem.tenant_id == user.tenant_id,
                Problem.node_id == m.node_id,
                Problem.id != m.problem_id,
            )
            .order_by(Problem.difficulty)
            .limit(4)
        )
    ).scalars().all()

    variants = list(same_node)
    if len(variants) < 3 and m.problem is not None:
        more = (
            await db.execute(
                select(Problem)
                .options(joinedload(Problem.track), joinedload(Problem.node))
                .where(
                    Problem.tenant_id == user.tenant_id,
                    Problem.track_id == m.problem.track_id,
                    Problem.id.notin_([m.problem_id, *[v.id for v in variants]]),
                )
                .order_by(Problem.difficulty)
                .limit(3 - len(variants))
            )
        ).scalars().all()
        variants.extend(more)

    return {
        "node_id": m.node_id,
        "node_title": m.node.title if m.node else "",
        "variants": [
            {
                "id": p.id,
                "slug": p.slug,
                "pid": p.pid,
                "title": p.title,
                "competition": p.competition,
                "kind": p.kind,
                "difficulty": p.difficulty,
                "track_code": p.track.code if p.track else "",
                "node_id": p.node_id,
                "node_title": p.node.title if p.node else "",
                "tags": p.tags or [],
            }
            for p in variants
        ],
    }
