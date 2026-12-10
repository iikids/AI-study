from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.cache import cache
from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import get_current_user
from app.models.entities import Exam, ExamAttempt, ExamEvent, Problem, User, UserMastery
from app.routers.problems import (
    execute_problem_submission,
    serialize_problems_detail_batch,
)
from app.schemas.api import ExamEventRequest, ExamSubmitRequest, SubmitProblemRequest

router = APIRouter(prefix="/exams", tags=["exams"])


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


@router.get("")
async def list_exams(
    competition: str | None = Query(default=None, pattern="^(oi|llm)$"),
    track_code: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = (
        select(Exam)
        .where(Exam.tenant_id == user.tenant_id, Exam.is_active.is_(True))
        .order_by(Exam.created_at.desc())
    )
    if competition:
        stmt = stmt.where(Exam.competition == competition)
    if track_code:
        stmt = stmt.where(Exam.track_code == track_code)
    exams = (await db.execute(stmt)).scalars().all()
    exam_ids = [e.id for e in exams]

    latest_by_exam: dict[str, ExamAttempt] = {}
    if exam_ids:
        attempts = (
            await db.execute(
                select(ExamAttempt)
                .where(ExamAttempt.user_id == user.id, ExamAttempt.exam_id.in_(exam_ids))
                .order_by(ExamAttempt.started_at.desc())
            )
        ).scalars().all()
        for a in attempts:
            if a.exam_id not in latest_by_exam:
                latest_by_exam[a.exam_id] = a

    result = []
    for e in exams:
        att = latest_by_exam.get(e.id)
        result.append(
            {
                "id": e.id,
                "title": e.title,
                "competition": e.competition,
                "track_code": e.track_code,
                "duration_minutes": e.duration_minutes,
                "problem_count": len(e.problem_ids or []),
                "strict_fullscreen": e.strict_fullscreen,
                "latest_attempt": (
                    {
                        "id": att.id,
                        "status": att.status,
                        "score": att.score,
                        "max_score": att.max_score,
                        "focus_loss_count": att.focus_loss_count,
                        "started_at": att.started_at.isoformat(),
                        "submitted_at": att.submitted_at.isoformat() if att.submitted_at else None,
                    }
                    if att
                    else None
                ),
            }
        )
    return result


@router.get("/{exam_id}")
async def get_exam_meta(
    exam_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    exam = (
        await db.execute(
            select(Exam).where(Exam.id == exam_id, Exam.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if exam is None:
        raise AppError(404, "未找到该模考场次", "NOT_FOUND")
    return {
        "id": exam.id,
        "title": exam.title,
        "competition": exam.competition,
        "track_code": exam.track_code,
        "duration_minutes": exam.duration_minutes,
        "problem_count": len(exam.problem_ids or []),
        "strict_fullscreen": exam.strict_fullscreen,
    }


@router.post("/{exam_id}/start")
async def start_exam(
    exam_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    exam = (
        await db.execute(
            select(Exam).where(Exam.id == exam_id, Exam.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if exam is None:
        raise AppError(404, "未找到该模考场次", "NOT_FOUND")

    now = datetime.now(timezone.utc)
    attempt = (
        await db.execute(
            select(ExamAttempt)
            .where(
                ExamAttempt.exam_id == exam.id,
                ExamAttempt.user_id == user.id,
                ExamAttempt.status == "in_progress",
            )
            .order_by(ExamAttempt.started_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()

    if attempt is None or _as_utc(attempt.ends_at) <= now:
        ends_at = now + timedelta(minutes=exam.duration_minutes)
        attempt = ExamAttempt(
            tenant_id=user.tenant_id,
            exam_id=exam.id,
            user_id=user.id,
            status="in_progress",
            started_at=now,
            ends_at=ends_at,
            max_score=len(exam.problem_ids or []) * 100,
        )
        db.add(attempt)
        await db.flush()

    ttl = max(300, int((_as_utc(attempt.ends_at) - now).total_seconds()) + 300)
    await cache.set_exam_lock(user.id, exam.id, attempt.id, ttl)

    p_ids = list(exam.problem_ids or [])
    problems = (
        await db.execute(
            select(Problem)
            .options(joinedload(Problem.track), joinedload(Problem.node))
            .where(Problem.id.in_(p_ids), Problem.tenant_id == user.tenant_id)
        )
    ).scalars().all() if p_ids else []
    prob_by_id = {p.id: p for p in problems}
    ordered_entities = [prob_by_id[pid] for pid in p_ids if pid in prob_by_id]
    ordered_problems = await serialize_problems_detail_batch(db, user, ordered_entities)

    await db.commit()
    return {
        "attempt_id": attempt.id,
        "exam_id": exam.id,
        "title": exam.title,
        "started_at": attempt.started_at.isoformat(),
        "ends_at": attempt.ends_at.isoformat(),
        "duration_minutes": exam.duration_minutes,
        "exam_locked": True,
        "problems": ordered_problems,
    }


@router.post("/{exam_id}/events")
async def record_exam_event(
    exam_id: str,
    payload: ExamEventRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    attempt = (
        await db.execute(
            select(ExamAttempt).where(
                ExamAttempt.id == payload.attempt_id,
                ExamAttempt.exam_id == exam_id,
                ExamAttempt.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if attempt is None:
        raise AppError(404, "未找到该场考试记录", "NOT_FOUND")
    if attempt.status != "in_progress":
        raise AppError(400, "该场考试已交卷，无法继续上报切屏事件", "VALIDATION_ERROR")

    ev = ExamEvent(
        tenant_id=user.tenant_id,
        attempt_id=attempt.id,
        user_id=user.id,
        event_type=payload.event_type,
        detail=payload.detail,
        created_at=payload.timestamp or datetime.now(timezone.utc),
    )
    db.add(ev)
    attempt.focus_loss_count += 1
    await db.commit()
    return {"ok": True, "focus_loss_count": attempt.focus_loss_count}


@router.post("/{exam_id}/submit")
async def submit_exam(
    exam_id: str,
    payload: ExamSubmitRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    exam = (
        await db.execute(
            select(Exam).where(Exam.id == exam_id, Exam.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if exam is None:
        raise AppError(404, "未找到该模考场次", "NOT_FOUND")

    attempt = (
        await db.execute(
            select(ExamAttempt).where(
                ExamAttempt.id == payload.attempt_id,
                ExamAttempt.exam_id == exam.id,
                ExamAttempt.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if attempt is None:
        raise AppError(404, "未找到考试记录", "NOT_FOUND")

    if attempt.status == "submitted" and attempt.report:
        await cache.clear_exam_lock(user.id)
        return attempt.report

    p_ids = list(exam.problem_ids or [])
    problems = (
        await db.execute(
            select(Problem)
            .options(joinedload(Problem.node))
            .where(Problem.id.in_(p_ids), Problem.tenant_id == user.tenant_id)
        )
    ).scalars().all() if p_ids else []
    prob_by_id = {p.id: p for p in problems}

    total_score = 0
    total_max = 0
    item_results: list[dict[str, Any]] = []
    node_scores: dict[str, list[tuple[int, int]]] = defaultdict(list)
    node_titles: dict[str, str] = {}

    for pid in p_ids:
        prob = prob_by_id.get(pid)
        if prob is None:
            continue
        node_titles[prob.node_id] = prob.node.title if prob.node else ""
        ans_raw = payload.answers.get(pid)
        if not ans_raw:
            total_max += 100
            node_scores[prob.node_id].append((0, 100))
            item_results.append(
                {
                    "problem_id": prob.id,
                    "title": prob.title,
                    "kind": prob.kind,
                    "verdict": "UNANSWERED",
                    "score": 0,
                    "max_score": 100,
                    "submission_id": None,
                }
            )
            continue

        # Normalize direct objective dict vs wrapped SubmitProblemRequest
        if prob.kind in ("oi_objective", "llm_objective") and "answers" not in ans_raw:
            sub_req = SubmitProblemRequest(answers=ans_raw)
        else:
            sub_req = SubmitProblemRequest(**ans_raw)

        # Skip blank code/prompt answers cleanly as 0 score instead of 422
        if prob.kind == "oi_code" and not (sub_req.code or "").strip():
            total_max += 100
            node_scores[prob.node_id].append((0, 100))
            item_results.append(
                {
                    "problem_id": prob.id,
                    "title": prob.title,
                    "kind": prob.kind,
                    "verdict": "UNANSWERED",
                    "score": 0,
                    "max_score": 100,
                    "submission_id": None,
                }
            )
            continue

        if prob.kind == "llm_prompt" and not (sub_req.system_prompt or "").strip() and not (sub_req.user_prompt or "").strip():
            total_max += 100
            node_scores[prob.node_id].append((0, 100))
            item_results.append(
                {
                    "problem_id": prob.id,
                    "title": prob.title,
                    "kind": prob.kind,
                    "verdict": "UNANSWERED",
                    "score": 0,
                    "max_score": 100,
                    "submission_id": None,
                }
            )
            continue

        sub, _, _ = await execute_problem_submission(
            db,
            user=user,
            problem=prob,
            payload=sub_req,
            exam_attempt_id=attempt.id,
        )
        total_score += sub.score
        total_max += sub.max_score
        node_scores[prob.node_id].append((sub.score, sub.max_score))
        item_results.append(
            {
                "problem_id": prob.id,
                "title": prob.title,
                "kind": prob.kind,
                "verdict": sub.verdict,
                "score": sub.score,
                "max_score": sub.max_score,
                "submission_id": sub.id,
            }
        )

    now = datetime.now(timezone.utc)
    # Fetch updated mastery for nodes in one query
    n_ids = list(node_scores.keys())
    masteries = (
        await db.execute(
            select(UserMastery).where(UserMastery.user_id == user.id, UserMastery.node_id.in_(n_ids))
        )
    ).scalars().all() if n_ids else []
    m_map = {m.node_id: round(float(m.mastery_score), 1) for m in masteries}

    node_breakdown = []
    weak_nodes = []
    for nid, pairs in node_scores.items():
        ns = sum(x[0] for x in pairs)
        nm = sum(x[1] for x in pairs)
        entry = {
            "node_id": nid,
            "node_title": node_titles.get(nid, ""),
            "score": ns,
            "max_score": nm,
            "mastery_after": m_map.get(nid, 0.0),
        }
        node_breakdown.append(entry)
        if nm > 0 and (ns / nm) < 0.7:
            weak_nodes.append(entry)

    duration_seconds = max(1, int((now - _as_utc(attempt.started_at)).total_seconds()))
    report = {
        "attempt_id": attempt.id,
        "exam_id": exam.id,
        "exam_title": exam.title,
        "score": total_score,
        "max_score": total_max or 100,
        "accuracy": round((total_score / total_max) * 100.0, 1) if total_max else 0.0,
        "duration_seconds": duration_seconds,
        "focus_loss_count": attempt.focus_loss_count,
        "submitted_at": now.isoformat(),
        "item_results": item_results,
        "node_breakdown": node_breakdown,
        "weak_nodes": weak_nodes,
    }

    attempt.status = "submitted"
    attempt.submitted_at = now
    attempt.score = total_score
    attempt.max_score = total_max or 100
    attempt.report = report
    await db.commit()

    # Release HARD EXAM LOCK immediately on submission!
    await cache.clear_exam_lock(user.id)
    return report


@router.get("/{exam_id}/attempts/{attempt_id}/report")
async def get_exam_report(
    exam_id: str,
    attempt_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(ExamAttempt).where(
        ExamAttempt.id == attempt_id,
        ExamAttempt.exam_id == exam_id,
        ExamAttempt.tenant_id == user.tenant_id,
    )
    if user.role == "student":
        stmt = stmt.where(ExamAttempt.user_id == user.id)
    attempt = (await db.execute(stmt)).scalar_one_or_none()
    if attempt is None:
        raise AppError(404, "未找到考试成绩单", "NOT_FOUND")
    if attempt.report:
        return attempt.report
    return {
        "attempt_id": attempt.id,
        "exam_id": attempt.exam_id,
        "status": attempt.status,
        "score": attempt.score,
        "max_score": attempt.max_score,
        "focus_loss_count": attempt.focus_loss_count,
        "item_results": [],
        "node_breakdown": [],
        "weak_nodes": [],
    }
