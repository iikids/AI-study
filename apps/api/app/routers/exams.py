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
from app.models.entities import (
    BootcampMember,
    ClassMember,
    Exam,
    ExamAttempt,
    ExamEvent,
    MistakeBook,
    Problem,
    User,
    UserMastery,
)
from app.routers.problems import (
    execute_problem_submission,
    serialize_problems_detail_batch,
)
from app.schemas.api import (
    ExamEventRequest,
    ExamSubmitRequest,
    SmartExamGenerateRequest,
    SubmitProblemRequest,
)
from app.services.smart_exam_service import (
    PRESET_BY_LEVEL,
    evaluate_exam_award_line,
    generate_student_smart_exam,
    get_student_exam_center_payload,
    serialize_student_exam_card,
    student_can_access_exam,
)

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
    if user.role == "student":
        stmt = stmt.where(Exam.status == "published")
    if competition:
        stmt = stmt.where(Exam.competition == competition)
    if track_code:
        stmt = stmt.where(Exam.track_code == track_code)
    exams = (await db.execute(stmt)).scalars().all()

    if user.role == "student" and exams:
        my_class_ids = set(
            (await db.execute(select(ClassMember.class_id).where(ClassMember.user_id == user.id))).scalars().all()
        )
        my_camp_ids = set(
            (await db.execute(select(BootcampMember.bootcamp_id).where(BootcampMember.user_id == user.id))).scalars().all()
        )
        visible_exams: list[Exam] = []
        for ex in exams:
            if ex.source_type == "smart_personal":
                if ex.owner_student_id == user.id:
                    visible_exams.append(ex)
            elif ex.source_type == "teacher_assigned":
                t_sids = set(ex.target_student_ids or [])
                if (
                    (not t_sids and not ex.target_class_id and not ex.target_bootcamp_id)
                    or (user.id in t_sids)
                    or (ex.target_class_id in my_class_ids)
                    or (ex.target_bootcamp_id in my_camp_ids)
                ):
                    visible_exams.append(ex)
            else:
                visible_exams.append(ex)
        exams = visible_exams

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


@router.get("/student-center")
async def get_student_exam_center(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """V4 Student Smart Exam Center: pinned teacher-assigned exams + personal smart exams (zero static template dump)."""
    return await get_student_exam_center_payload(db, user)


@router.post("/smart-generate", status_code=201)
async def create_student_smart_exam(
    payload: SmartExamGenerateRequest | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Generate a personalized zero-duplicate smart exam matching official duration & rating gradient."""
    req = payload or SmartExamGenerateRequest()
    exam = await generate_student_smart_exam(db, user=user, exam_level=req.exam_level)
    await db.commit()
    await db.refresh(exam)
    card = serialize_student_exam_card(exam, None)
    card["paper_blueprint"] = list(exam.paper_blueprint or [])
    return card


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
    if not await student_can_access_exam(db, user, exam):
        raise AppError(403, "无权访问该模考场次", "FORBIDDEN")
    preset = PRESET_BY_LEVEL.get(exam.exam_level or "")
    return {
        "id": exam.id,
        "title": exam.title,
        "competition": exam.competition,
        "track_code": exam.track_code,
        "source_type": exam.source_type or "template",
        "exam_level": exam.exam_level,
        "exam_level_label": preset["name"] if preset else "专项模考",
        "duration_minutes": exam.duration_minutes,
        "problem_count": len(exam.problem_ids or []),
        "strict_fullscreen": exam.strict_fullscreen,
        "paper_blueprint": list(exam.paper_blueprint or []),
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
    if not await student_can_access_exam(db, user, exam):
        raise AppError(403, "无权参加该模考场次", "FORBIDDEN")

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

    blueprint = list(exam.paper_blueprint or [])
    slot_score_by_pid = {
        str(s["problem_id"]): int(s.get("score", 100)) for s in blueprint if s.get("problem_id")
    }
    planned_max = (
        sum(slot_score_by_pid.values())
        if slot_score_by_pid
        else len(exam.problem_ids or []) * 100
    )

    if attempt is None or _as_utc(attempt.ends_at) <= now:
        ends_at = now + timedelta(minutes=exam.duration_minutes)
        attempt = ExamAttempt(
            tenant_id=user.tenant_id,
            exam_id=exam.id,
            user_id=user.id,
            status="in_progress",
            started_at=now,
            ends_at=ends_at,
            max_score=planned_max or 100,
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
    ordered_problems = await serialize_problems_detail_batch(
        db, user, ordered_entities, hide_solutions=True
    )
    slot_label_by_pid = {
        str(s["problem_id"]): s.get("slot_label", "") for s in blueprint if s.get("problem_id")
    }
    for op in ordered_problems:
        pid_key = str(op["id"])
        if pid_key in slot_score_by_pid:
            op["exam_slot_score"] = slot_score_by_pid[pid_key]
            op["exam_slot_label"] = slot_label_by_pid.get(pid_key, "")

    await db.commit()
    preset = PRESET_BY_LEVEL.get(exam.exam_level or "")
    return {
        "attempt_id": attempt.id,
        "exam_id": exam.id,
        "title": exam.title,
        "exam_level": exam.exam_level,
        "exam_level_label": preset["name"] if preset else "专项模考",
        "started_at": attempt.started_at.isoformat(),
        "ends_at": attempt.ends_at.isoformat(),
        "duration_minutes": exam.duration_minutes,
        "max_score": planned_max or 100,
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
    if not await student_can_access_exam(db, user, exam):
        raise AppError(403, "无权提交该模考场次", "FORBIDDEN")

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

    blueprint = list(exam.paper_blueprint or [])
    slot_score_by_pid = {
        str(s["problem_id"]): int(s.get("score", 100)) for s in blueprint if s.get("problem_id")
    }

    now = datetime.now(timezone.utc)
    total_score = 0
    total_max = 0
    item_results: list[dict[str, Any]] = []
    node_scores: dict[str, list[tuple[int, int]]] = defaultdict(list)
    node_titles: dict[str, str] = {}

    async def _record_unanswered_feedback(prob: Problem) -> None:
        """V6: Record unanswered/blank exam problems into MistakeBook and gently pull back node mastery."""
        mb = (
            await db.execute(
                select(MistakeBook).where(
                    MistakeBook.user_id == user.id,
                    MistakeBook.problem_id == prob.id,
                )
            )
        ).scalar_one_or_none()
        payload_detail = {
            "summary": "模考未作答或提交空代码，已自动收入错题本回流「学/练」补强",
            "verdict": "UNANSWERED",
            "wrong_items": [],
            "failed_rules": [],
        }
        if mb is None:
            db.add(
                MistakeBook(
                    tenant_id=user.tenant_id,
                    user_id=user.id,
                    problem_id=prob.id,
                    node_id=prob.node_id,
                    last_submission_id=None,
                    error_tag="UNANSWERED",
                    last_score=0,
                    wrong_detail=payload_detail,
                    status="open",
                    review_count=0,
                    next_review_at=now + timedelta(days=1),
                )
            )
        else:
            mb.error_tag = "UNANSWERED"
            mb.last_score = 0
            mb.wrong_detail = payload_detail
            mb.status = "open"
            mb.next_review_at = now + timedelta(days=1)
            mb.updated_at = now

        if prob.node_id:
            um = (
                await db.execute(
                    select(UserMastery).where(
                        UserMastery.user_id == user.id,
                        UserMastery.node_id == prob.node_id,
                    )
                )
            ).scalar_one_or_none()
            if um is None:
                db.add(
                    UserMastery(
                        tenant_id=user.tenant_id,
                        user_id=user.id,
                        node_id=prob.node_id,
                        mastery_score=15.0,
                        confidence=0.2,
                        attempts_count=1,
                        correct_count=0,
                        next_review_at=now + timedelta(days=1),
                        updated_at=now,
                    )
                )
            else:
                old_sc = float(um.mastery_score or 0.0)
                if old_sc > 20.0:
                    um.mastery_score = max(20.0, round(old_sc - 8.0, 1))
                um.attempts_count += 1
                um.next_review_at = now + timedelta(days=1)
                um.updated_at = now

    for pid in p_ids:
        prob = prob_by_id.get(pid)
        if prob is None:
            continue
        slot_max = slot_score_by_pid.get(prob.id, 100)
        n_title = prob.node.title if prob.node else ""
        node_titles[prob.node_id] = n_title
        ans_raw = payload.answers.get(pid)
        if not ans_raw:
            await _record_unanswered_feedback(prob)
            total_max += slot_max
            node_scores[prob.node_id].append((0, slot_max))
            item_results.append(
                {
                    "problem_id": prob.id,
                    "title": prob.title,
                    "kind": prob.kind,
                    "node_id": prob.node_id,
                    "node_title": n_title,
                    "verdict": "UNANSWERED",
                    "score": 0,
                    "max_score": slot_max,
                    "submission_id": None,
                    "subtasks": [],
                }
            )
            continue

        # Normalize direct objective dict vs wrapped SubmitProblemRequest
        if prob.kind in ("oi_objective", "llm_objective") and "answers" not in ans_raw:
            sub_req = SubmitProblemRequest(answers=ans_raw)
        else:
            sub_req = SubmitProblemRequest(**ans_raw)

        # Skip blank code/prompt answers cleanly as 0 score + MistakeBook feedback instead of 422
        if prob.kind == "oi_code" and not (sub_req.code or "").strip():
            await _record_unanswered_feedback(prob)
            total_max += slot_max
            node_scores[prob.node_id].append((0, slot_max))
            item_results.append(
                {
                    "problem_id": prob.id,
                    "title": prob.title,
                    "kind": prob.kind,
                    "node_id": prob.node_id,
                    "node_title": n_title,
                    "verdict": "UNANSWERED",
                    "score": 0,
                    "max_score": slot_max,
                    "submission_id": None,
                    "subtasks": [],
                }
            )
            continue

        if prob.kind == "llm_prompt" and not (sub_req.system_prompt or "").strip() and not (sub_req.user_prompt or "").strip():
            await _record_unanswered_feedback(prob)
            total_max += slot_max
            node_scores[prob.node_id].append((0, slot_max))
            item_results.append(
                {
                    "problem_id": prob.id,
                    "title": prob.title,
                    "kind": prob.kind,
                    "node_id": prob.node_id,
                    "node_title": n_title,
                    "verdict": "UNANSWERED",
                    "score": 0,
                    "max_score": slot_max,
                    "submission_id": None,
                    "subtasks": [],
                }
            )
            continue

        sub, *_ = await execute_problem_submission(
            db,
            user=user,
            problem=prob,
            payload=sub_req,
            exam_attempt_id=attempt.id,
        )
        scaled_s = (
            int(round((sub.score / sub.max_score) * slot_max))
            if (slot_score_by_pid and sub.max_score > 0)
            else int(sub.score)
        )
        eff_max = slot_max if slot_score_by_pid else int(sub.max_score)
        total_score += scaled_s
        total_max += eff_max
        node_scores[prob.node_id].append((scaled_s, eff_max))
        sub_details = sub.details or {}
        item_results.append(
            {
                "problem_id": prob.id,
                "title": prob.title,
                "kind": prob.kind,
                "node_id": prob.node_id,
                "node_title": n_title,
                "verdict": sub.verdict,
                "score": scaled_s,
                "max_score": eff_max,
                "submission_id": sub.id,
                "subtasks": list(sub_details.get("subtasks") or []),
            }
        )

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
    award_eval = evaluate_exam_award_line(exam.exam_level, total_score, total_max or 100)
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
        **award_eval,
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
