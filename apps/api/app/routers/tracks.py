from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.cache import cache
from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import get_current_user
from app.models.entities import (
    KnowledgeEdge,
    KnowledgeNode,
    Lesson,
    LessonCompletion,
    Problem,
    Submission,
    Track,
    User,
    UserMastery,
)
from app.schemas.api import RunCodeRequest
from app.services.adaptive_engine import build_track_graph_for_user, mastery_status
from app.services.judge_client import judge_client

router = APIRouter(tags=["tracks"])


@router.get("/tracks")
async def list_tracks(
    competition: str | None = Query(default=None, pattern="^(oi|llm)$"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    cache_key = f"tracks:{user.tenant_id}:{competition or 'all'}"
    static_tracks = await cache.get_json(cache_key)
    if static_tracks is None:
        stmt = (
            select(Track)
            .where(Track.tenant_id == user.tenant_id, Track.is_active.is_(True))
            .order_by(Track.sort_order, Track.code)
        )
        if competition:
            stmt = stmt.where(Track.competition == competition)
        tracks = (await db.execute(stmt)).scalars().all()
        track_ids = [t.id for t in tracks]

        node_counts: dict[str, int] = {}
        if track_ids:
            rows = (
                await db.execute(
                    select(KnowledgeNode.track_id, func.count(KnowledgeNode.id))
                    .where(KnowledgeNode.track_id.in_(track_ids))
                    .group_by(KnowledgeNode.track_id)
                )
            ).all()
            node_counts = {tid: int(cnt) for tid, cnt in rows}

        static_tracks = [
            {
                "id": t.id,
                "code": t.code,
                "name": t.name,
                "competition": t.competition,
                "stage": t.stage,
                "description": t.description,
                "sort_order": t.sort_order,
                "node_count": node_counts.get(t.id, 0),
            }
            for t in tracks
        ]
        await cache.set_json(cache_key, static_tracks, ttl=300)

    # Single aggregated SQL query for user mastery sum per track (ZERO N+1)
    track_ids = [t["id"] for t in static_tracks]
    mastery_sums: dict[str, float] = {}
    if track_ids:
        m_rows = (
            await db.execute(
                select(KnowledgeNode.track_id, func.sum(UserMastery.mastery_score))
                .join(UserMastery, UserMastery.node_id == KnowledgeNode.id)
                .where(
                    KnowledgeNode.track_id.in_(track_ids),
                    UserMastery.user_id == user.id,
                )
                .group_by(KnowledgeNode.track_id)
            )
        ).all()
        mastery_sums = {tid: float(total or 0.0) for tid, total in m_rows}

    result = []
    for t in static_tracks:
        nc = int(t["node_count"])
        avg = round(mastery_sums.get(t["id"], 0.0) / nc, 1) if nc > 0 else 0.0
        result.append({**t, "mastery_avg": avg})
    return result


@router.get("/tracks/{track_code}/graph")
async def get_track_graph(
    track_code: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    track = (
        await db.execute(
            select(Track).where(Track.tenant_id == user.tenant_id, Track.code == track_code)
        )
    ).scalar_one_or_none()
    if track is None:
        raise AppError(404, "未找到该赛项赛道", "NOT_FOUND")
    return await build_track_graph_for_user(db, user, track)


@router.get("/nodes/{node_id}")
async def get_node_detail(
    node_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    node = (
        await db.execute(
            select(KnowledgeNode)
            .options(joinedload(KnowledgeNode.track))
            .where(KnowledgeNode.id == node_id, KnowledgeNode.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if node is None:
        raise AppError(404, "未找到该知识点", "NOT_FOUND")

    # Prerequisites (batched)
    prereq_ids = (
        await db.execute(
            select(KnowledgeEdge.source_node_id).where(KnowledgeEdge.target_node_id == node.id)
        )
    ).scalars().all()
    all_node_ids = [node.id, *prereq_ids]
    prereq_nodes = (
        await db.execute(select(KnowledgeNode).where(KnowledgeNode.id.in_(prereq_ids)))
    ).scalars().all() if prereq_ids else []

    mastery_rows = (
        await db.execute(
            select(UserMastery).where(
                UserMastery.user_id == user.id,
                UserMastery.node_id.in_(all_node_ids),
            )
        )
    ).scalars().all()
    mastery_map = {m.node_id: m for m in mastery_rows}

    lessons = (
        await db.execute(
            select(Lesson).where(Lesson.node_id == node.id).order_by(Lesson.sort_order)
        )
    ).scalars().all()
    completed_ids = set(
        (
            await db.execute(
                select(LessonCompletion.lesson_id).where(
                    LessonCompletion.user_id == user.id,
                    LessonCompletion.lesson_id.in_([ls.id for ls in lessons]),
                )
            )
        ).scalars().all()
    ) if lessons else set()

    problems = (
        await db.execute(
            select(Problem)
            .where(Problem.node_id == node.id)
            .order_by(Problem.difficulty, Problem.pid)
        )
    ).scalars().all()
    best_scores: dict[str, tuple[int, int]] = {}
    if problems:
        sub_rows = (
            await db.execute(
                select(
                    Submission.problem_id,
                    func.max(Submission.score),
                    func.max(Submission.max_score),
                )
                .where(
                    Submission.user_id == user.id,
                    Submission.problem_id.in_([p.id for p in problems]),
                )
                .group_by(Submission.problem_id)
            )
        ).all()
        best_scores = {pid: (int(bs or 0), int(ms or 100)) for pid, bs, ms in sub_rows}

    cur_m = mastery_map.get(node.id)
    cur_score = round(float(cur_m.mastery_score), 1) if cur_m else 0.0
    cur_attempts = int(cur_m.attempts_count) if cur_m else 0
    unlocked = all(
        (mastery_map.get(pid) is not None and mastery_map[pid].mastery_score >= 50.0)
        for pid in prereq_ids
    )

    return {
        "node": {
            "id": node.id,
            "code": node.code,
            "title": node.title,
            "track_code": node.track.code if node.track else "",
            "competition": node.track.competition if node.track else "oi",
            "category": node.category,
            "difficulty": node.difficulty,
            "exam_weight": node.exam_weight,
            "summary": node.summary,
            "lesson_count": len(lessons),
            "problem_count": len(problems),
            "mastery_score": cur_score,
            "status": mastery_status(cur_score, cur_attempts),
            "unlocked": unlocked,
            "next_review_at": cur_m.next_review_at.isoformat() if cur_m and cur_m.next_review_at else None,
        },
        "prerequisites": [
            {
                "id": pn.id,
                "code": pn.code,
                "title": pn.title,
                "mastery_score": round(float(mastery_map[pn.id].mastery_score), 1)
                if pn.id in mastery_map
                else 0.0,
            }
            for pn in prereq_nodes
        ],
        "lessons": [
            {
                "id": ls.id,
                "title": ls.title,
                "estimated_minutes": ls.estimated_minutes,
                "has_video": bool(ls.video_url),
                "completed": ls.id in completed_ids,
            }
            for ls in lessons
        ],
        "problems": [
            {
                "id": p.id,
                "slug": p.slug,
                "pid": p.pid,
                "title": p.title,
                "kind": p.kind,
                "difficulty": p.difficulty,
                "solved": (
                    p.id in best_scores
                    and best_scores[p.id][1] > 0
                    and best_scores[p.id][0] >= int(best_scores[p.id][1] * 0.8)
                ),
                "best_score": best_scores[p.id][0] if p.id in best_scores else 0,
            }
            for p in problems
        ],
    }


@router.get("/lessons/{lesson_id}")
async def get_lesson(
    lesson_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    lesson = (
        await db.execute(
            select(Lesson)
            .options(joinedload(Lesson.node).joinedload(KnowledgeNode.track))
            .where(Lesson.id == lesson_id, Lesson.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if lesson is None:
        raise AppError(404, "未找到该精学课件", "NOT_FOUND")

    comp = (
        await db.execute(
            select(LessonCompletion.id).where(
                LessonCompletion.user_id == user.id,
                LessonCompletion.lesson_id == lesson.id,
            )
        )
    ).scalar_one_or_none()

    problems = (
        await db.execute(
            select(Problem)
            .where(Problem.node_id == lesson.node_id)
            .order_by(Problem.difficulty, Problem.pid)
        )
    ).scalars().all()
    solved_map: set[str] = set()
    if problems:
        sub_rows = (
            await db.execute(
                select(Submission.problem_id, func.max(Submission.score), func.max(Submission.max_score))
                .where(
                    Submission.user_id == user.id,
                    Submission.problem_id.in_([p.id for p in problems]),
                )
                .group_by(Submission.problem_id)
            )
        ).all()
        for pid, bs, ms in sub_rows:
            if ms and (bs or 0) >= int(ms * 0.8):
                solved_map.add(pid)

    return {
        "id": lesson.id,
        "node_id": lesson.node_id,
        "node_title": lesson.node.title if lesson.node else "",
        "track_code": lesson.node.track.code if lesson.node and lesson.node.track else "",
        "competition": lesson.node.track.competition if lesson.node and lesson.node.track else "oi",
        "title": lesson.title,
        "content_md": lesson.content_md,
        "interactive_blocks": lesson.interactive_blocks or [],
        "video_url": lesson.video_url,
        "estimated_minutes": lesson.estimated_minutes,
        "completed": comp is not None,
        "linked_problems": [
            {
                "id": p.id,
                "pid": p.pid,
                "title": p.title,
                "kind": p.kind,
                "difficulty": p.difficulty,
                "solved": p.id in solved_map,
            }
            for p in problems
        ],
    }


@router.post("/lessons/{lesson_id}/complete")
async def complete_lesson(
    lesson_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    lesson = (
        await db.execute(
            select(Lesson).where(Lesson.id == lesson_id, Lesson.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if lesson is None:
        raise AppError(404, "未找到该精学课件", "NOT_FOUND")

    existing = (
        await db.execute(
            select(LessonCompletion).where(
                LessonCompletion.user_id == user.id,
                LessonCompletion.lesson_id == lesson.id,
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        db.add(
            LessonCompletion(
                tenant_id=user.tenant_id,
                user_id=user.id,
                lesson_id=lesson.id,
            )
        )

    mastery = (
        await db.execute(
            select(UserMastery).where(
                UserMastery.user_id == user.id,
                UserMastery.node_id == lesson.node_id,
            )
        )
    ).scalar_one_or_none()
    if mastery is None:
        mastery = UserMastery(
            tenant_id=user.tenant_id,
            user_id=user.id,
            node_id=lesson.node_id,
            mastery_score=30.0,
            confidence=0.2,
            attempts_count=1,
            correct_count=0,
            updated_at=datetime.now(timezone.utc),
        )
        db.add(mastery)
    elif mastery.mastery_score < 30.0:
        mastery.mastery_score = 30.0
        mastery.updated_at = datetime.now(timezone.utc)

    await db.commit()
    return {
        "ok": True,
        "node_id": lesson.node_id,
        "mastery_score": round(float(mastery.mastery_score), 1),
    }


@router.post("/run-code")
async def run_standalone_code(
    payload: RunCodeRequest,
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    return await judge_client.run_code(
        language=payload.language,
        code=payload.code,
        stdin=payload.stdin,
        time_limit_ms=payload.time_limit_ms,
        memory_limit_mb=payload.memory_limit_mb,
    )
