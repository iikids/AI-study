from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import get_current_user
from app.models.entities import MistakeBook, MistakeReflection, Problem, User
from app.schemas.api import MistakeReflectRequest, MistakeResolveRequest
from app.services.adaptive_engine import next_ebbinghaus_interval
from app.services.normalizers import REFLECTION_TAG_META
from app.services.practice_rules import choose_followup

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


@router.post("/reflect", status_code=201)
async def create_mistake_reflection(
    payload: MistakeReflectRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """1-second post-AC reflection feeding the student's Personal Pre-Exam Pitfall Checklist."""
    prob = (
        await db.execute(
            select(Problem).where(Problem.id == payload.problem_id, Problem.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if prob is None:
        raise AppError(404, "未找到该题目", "NOT_FOUND")

    ref = MistakeReflection(
        tenant_id=user.tenant_id,
        user_id=user.id,
        problem_id=prob.id,
        submission_id=payload.submission_id,
        tag=payload.tag,
        note=payload.note.strip(),
    )
    db.add(ref)
    await db.commit()
    await db.refresh(ref)
    label, _ = REFLECTION_TAG_META.get(ref.tag, (ref.tag, ""))
    return {
        "id": ref.id,
        "problem_id": ref.problem_id,
        "tag": ref.tag,
        "label": label,
        "note": ref.note,
        "created_at": ref.created_at.isoformat(),
    }


@router.get("/pitfalls")
async def get_personal_pitfalls(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    rows = (
        await db.execute(
            select(MistakeReflection)
            .options(joinedload(MistakeReflection.problem))
            .where(MistakeReflection.tenant_id == user.tenant_id, MistakeReflection.user_id == user.id)
            .order_by(MistakeReflection.created_at.desc())
            .limit(200)
        )
    ).scalars().all()

    grouped: dict[str, list[MistakeReflection]] = defaultdict(list)
    for r in rows:
        grouped[r.tag].append(r)

    items = []
    for tag, group in sorted(grouped.items(), key=lambda kv: len(kv[1]), reverse=True):
        label, advice = REFLECTION_TAG_META.get(tag, (tag, ""))
        items.append(
            {
                "tag": tag,
                "label": label,
                "count": len(group),
                "advice": advice,
                "recent_problems": [
                    {
                        "problem_id": r.problem_id,
                        "title": r.problem.title if r.problem else "",
                        "note": r.note,
                        "created_at": r.created_at.isoformat(),
                    }
                    for r in group[:5]
                ],
            }
        )

    return {"total_reflections": len(rows), "items": items}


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
    # OI self-assessment can update a note, never fabricate a review or silently close the error.
    if m.problem.competition != "oi":
        m.review_count += 1
        m.status = "resolved"
        m.next_review_at = now + next_ebbinghaus_interval(m.review_count)
    if payload.note is not None:
        m.note = payload.note.strip()
    await db.commit()
    await db.refresh(m)
    item = _serialize_mistake(m, now)
    if m.problem.competition == "oi" and m.status != "resolved":
        item["message"] = "这道题先留着。隔天独立做对一道新的同类题，就能把它收起来。"
    return item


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

    if m.problem.competition == "oi":
        variants = await choose_followup(
            db, user, node_id=m.node_id, original=m.problem, verdict=m.error_tag,
        )
    else:
        same_node = (
            await db.execute(
                select(Problem)
                .options(joinedload(Problem.track), joinedload(Problem.node))
                .where(
                    Problem.tenant_id == user.tenant_id,
                    Problem.node_id == m.node_id,
                    Problem.id != m.problem_id,
                    Problem.copyright_status == "clean",
                )
                .order_by(Problem.difficulty_rating)
                .limit(8)
            )
        ).scalars().all()
        variants = [p for p in same_node if "exam_reserved" not in (p.usage_pools or [])][:4]

        if len(variants) < 3 and m.problem is not None:
            more = (
                await db.execute(
                    select(Problem)
                    .options(joinedload(Problem.track), joinedload(Problem.node))
                    .where(
                        Problem.tenant_id == user.tenant_id,
                        Problem.track_id == m.problem.track_id,
                        Problem.copyright_status == "clean",
                        Problem.id.notin_([m.problem_id, *[v.id for v in variants]]),
                    )
                    .order_by(Problem.difficulty_rating)
                    .limit(6)
                )
            ).scalars().all()
            for p in more:
                if "exam_reserved" not in (p.usage_pools or []):
                    variants.append(p)
                    if len(variants) >= 3:
                        break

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
                "difficulty_rating": int(p.difficulty_rating or 1000),
                "cognitive_level": p.cognitive_level,
                "quality_tier": p.quality_tier,
                "track_code": p.track.code if p.track else "",
                "node_id": p.node_id,
                "node_title": p.node.title if p.node else "",
                "tags": p.tags or [],
            }
            for p in variants
        ],
    }
