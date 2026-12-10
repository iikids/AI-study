from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import get_current_user
from app.models.entities import KnowledgeNode, Problem, Track, User, UserMastery
from app.schemas.api import DiagnosticSubmitRequest
from app.services.adaptive_engine import build_adaptive_dashboard, mastery_status
from app.services.hydro_parser import grade_objective, public_objective_schema

router = APIRouter(tags=["adaptive"])


@router.get("/adaptive/dashboard")
async def get_adaptive_dashboard(
    track_code: str | None = Query(default=None),
    competition: str | None = Query(default=None, pattern="^(oi|llm)$"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    track: Track | None = None
    target_code = track_code or (None if competition else user.target_track_code)
    if target_code:
        track = (
            await db.execute(
                select(Track).where(Track.tenant_id == user.tenant_id, Track.code == target_code)
            )
        ).scalar_one_or_none()
    if track is None:
        stmt = (
            select(Track)
            .where(Track.tenant_id == user.tenant_id, Track.is_active.is_(True))
            .order_by(Track.sort_order)
        )
        if competition:
            stmt = stmt.where(Track.competition == competition)
        track = (await db.execute(stmt.limit(1))).scalar_one_or_none()
    if track is None:
        raise AppError(404, "暂无可用赛项", "NOT_FOUND")
    return await build_adaptive_dashboard(db, user, track)


@router.get("/diagnostic/{track_code}")
async def get_diagnostic_quiz(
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
        raise AppError(404, "未找到该赛项", "NOT_FOUND")

    # Prefer objective diagnostic problems in this track; fall back to same-competition objective problems
    problems = (
        await db.execute(
            select(Problem)
            .options(joinedload(Problem.node))
            .where(
                Problem.tenant_id == user.tenant_id,
                Problem.track_id == track.id,
                Problem.kind.in_(["oi_objective", "llm_objective"]),
            )
            .order_by(Problem.is_diagnostic.desc(), Problem.difficulty, Problem.pid)
            .limit(6)
        )
    ).scalars().all()

    if not problems:
        problems = (
            await db.execute(
                select(Problem)
                .options(joinedload(Problem.node))
                .where(
                    Problem.tenant_id == user.tenant_id,
                    Problem.competition == track.competition,
                    Problem.kind.in_(["oi_objective", "llm_objective"]),
                )
                .order_by(Problem.is_diagnostic.desc(), Problem.difficulty, Problem.pid)
                .limit(4)
            )
        ).scalars().all()

    return {
        "track": {
            "id": track.id,
            "code": track.code,
            "name": track.name,
            "competition": track.competition,
            "stage": track.stage,
        },
        "duration_minutes": 15,
        "questions": [
            {
                "problem_id": p.id,
                "node_id": p.node_id,
                "node_title": p.node.title if p.node else "",
                "title": p.title,
                "kind": p.kind,
                "content_md": p.content_md,
                "objective_schema": public_objective_schema(p.eval_spec or {}),
            }
            for p in problems
        ],
    }


@router.post("/diagnostic/{track_code}/submit")
async def submit_diagnostic_quiz(
    track_code: str,
    payload: DiagnosticSubmitRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    track = (
        await db.execute(
            select(Track).where(Track.tenant_id == user.tenant_id, Track.code == track_code)
        )
    ).scalar_one_or_none()
    if track is None:
        raise AppError(404, "未找到该赛项", "NOT_FOUND")

    prob_ids = list(payload.answers.keys())
    problems = (
        await db.execute(
            select(Problem)
            .options(joinedload(Problem.node))
            .where(Problem.tenant_id == user.tenant_id, Problem.id.in_(prob_ids))
        )
    ).scalars().all() if prob_ids else []

    track_nodes = (
        await db.execute(
            select(KnowledgeNode)
            .where(KnowledgeNode.tenant_id == user.tenant_id, KnowledgeNode.track_id == track.id)
            .order_by(KnowledgeNode.sort_order)
        )
    ).scalars().all()
    node_map = {n.id: n for n in track_nodes}
    for p in problems:
        if p.node and p.node_id not in node_map:
            node_map[p.node_id] = p.node

    existing_mastery = (
        await db.execute(
            select(UserMastery).where(
                UserMastery.user_id == user.id,
                UserMastery.node_id.in_(list(node_map.keys())),
            )
        )
    ).scalars().all() if node_map else []
    mastery_map = {m.node_id: m for m in existing_mastery}

    total_score = 0
    total_max = 0
    node_scores: dict[str, list[float]] = defaultdict(list)

    for p in problems:
        user_ans = payload.answers.get(p.id) or {}
        graded = grade_objective(p.eval_spec or {}, user_ans)
        s = int(graded["score"])
        ms = int(graded["max_score"])
        total_score += s
        total_max += ms
        pct = (s / ms * 100.0) if ms > 0 else 0.0
        node_scores[p.node_id].append(pct)

    now = datetime.now(timezone.utc)
    avg_diag = (total_score / total_max * 100.0) if total_max > 0 else 50.0
    node_results: list[dict[str, Any]] = []

    for n in track_nodes:
        direct_vals = node_scores.get(n.id)
        computed = (
            round(sum(direct_vals) / len(direct_vals), 1)
            if direct_vals
            else round(max(20.0, min(75.0, avg_diag * (0.95 - (n.difficulty - 1) * 0.08))), 1)
        )
        m = mastery_map.get(n.id)
        old_score = round(float(m.mastery_score), 1) if m else 0.0
        if m is None:
            m = UserMastery(
                tenant_id=user.tenant_id,
                user_id=user.id,
                node_id=n.id,
                mastery_score=computed,
                confidence=0.45 if direct_vals else 0.2,
                attempts_count=1,
                correct_count=1 if computed >= 80 else 0,
                next_review_at=now + timedelta(days=3 if computed >= 70 else 1),
                updated_at=now,
            )
            db.add(m)
            mastery_map[n.id] = m
        else:
            m.mastery_score = round(old_score * 0.35 + computed * 0.65, 1) if old_score > 0 else computed
            m.attempts_count += 1
            m.updated_at = now
        node_results.append(
            {
                "node_id": n.id,
                "node_title": n.title,
                "old_mastery": old_score,
                "new_mastery": round(float(m.mastery_score), 1),
                "status": mastery_status(float(m.mastery_score), m.attempts_count),
            }
        )

    # Also update user's target_track_code if none set
    if not user.target_track_code:
        user.target_track_code = track.code

    await db.commit()

    cat_scores: dict[str, list[float]] = defaultdict(list)
    for n in track_nodes:
        cat_scores[n.category].append(float(mastery_map[n.id].mastery_score))
    radar = [
        {"dimension": cat, "score": round(sum(v) / len(v), 1), "full_mark": 100}
        for cat, v in cat_scores.items()
    ]

    recommended = None
    if track_nodes:
        weakest = sorted(
            track_nodes,
            key=lambda n: (mastery_map[n.id].mastery_score, n.sort_order),
        )[0]
        recommended = {
            "id": weakest.id,
            "code": weakest.code,
            "title": weakest.title,
            "mastery_score": round(float(mastery_map[weakest.id].mastery_score), 1),
        }

    return {
        "score": total_score,
        "max_score": total_max or 100,
        "accuracy": round((total_score / total_max) * 100.0, 1) if total_max else 0.0,
        "radar": radar,
        "node_results": node_results,
        "recommended_start_node": recommended,
    }
