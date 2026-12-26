from __future__ import annotations

from collections import defaultdict
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import require_coach
from app.models.entities import (
    Assignment,
    ClassMember,
    ClassRoom,
    Exam,
    ExamAttempt,
    ExamEvent,
    GoalTrackNode,
    KnowledgeNode,
    MistakeBook,
    MistakeReflection,
    Submission,
    Track,
    User,
    UserMastery,
    UserNodeOverride,
)
from app.schemas.api import (
    BatchStudentIdsRequest,
    CoachReviewSubmissionRequest,
    CoachUnlockNodeRequest,
    CreateAssignmentRequest,
    CreateClassRequest,
    CreateExamRequest,
)
from app.services.adaptive_engine import (
    build_5dim_radar,
    mastery_status,
    stage_label_for_rating,
)
from app.services.normalizers import REFLECTION_TAG_META

router = APIRouter(prefix="/coach", tags=["coach"])


@router.get("/classes")
async def list_coach_classes(
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = select(ClassRoom).where(ClassRoom.tenant_id == user.tenant_id).order_by(ClassRoom.created_at)
    if user.role == "coach":
        stmt = stmt.where(ClassRoom.coach_id == user.id)
    classes = (await db.execute(stmt)).scalars().all()
    c_ids = [c.id for c in classes]

    counts: dict[str, int] = {}
    if c_ids:
        rows = (
            await db.execute(
                select(ClassMember.class_id, func.count(ClassMember.id))
                .where(ClassMember.class_id.in_(c_ids))
                .group_by(ClassMember.class_id)
            )
        ).all()
        counts = {cid: int(cnt) for cid, cnt in rows}

    return [
        {
            "id": c.id,
            "name": c.name,
            "track_code": c.track_code,
            "campus_id": c.campus_id,
            "student_count": counts.get(c.id, 0),
        }
        for c in classes
    ]


@router.post("/classes", status_code=201)
async def create_coach_class(
    payload: CreateClassRequest,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cls = ClassRoom(
        tenant_id=user.tenant_id,
        campus_id=payload.campus_id or user.campus_id,
        coach_id=user.id,
        name=payload.name.strip(),
        track_code=payload.track_code.strip() or "oi_csp_j",
    )
    db.add(cls)
    await db.commit()
    await db.refresh(cls)
    return {
        "id": cls.id,
        "name": cls.name,
        "track_code": cls.track_code,
        "campus_id": cls.campus_id,
        "student_count": 0,
    }


@router.post("/classes/{class_id}/students/batch")
async def batch_add_students_to_class(
    class_id: str,
    payload: BatchStudentIdsRequest,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cls = (
        await db.execute(
            select(ClassRoom).where(ClassRoom.id == class_id, ClassRoom.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if cls is None:
        raise AppError(404, "未找到该班级", "NOT_FOUND")
    if user.role == "coach" and cls.coach_id != user.id:
        raise AppError(403, "无权操作其他教练的班级", "FORBIDDEN")

    target_ids = list(dict.fromkeys(x.strip() for x in (payload.student_ids or []) if x and x.strip()))
    added = 0
    if target_ids:
        existing = set(
            (
                await db.execute(
                    select(ClassMember.user_id).where(
                        ClassMember.class_id == cls.id, ClassMember.user_id.in_(target_ids)
                    )
                )
            ).scalars().all()
        )
        valid_students = (
            await db.execute(
                select(User.id).where(
                    User.tenant_id == user.tenant_id,
                    User.role == "student",
                    User.id.in_(target_ids),
                )
            )
        ).scalars().all()
        for uid in valid_students:
            if uid not in existing:
                db.add(ClassMember(tenant_id=user.tenant_id, class_id=cls.id, user_id=uid))
                added += 1
    await db.commit()
    total_cnt = int(
        (await db.execute(select(func.count(ClassMember.id)).where(ClassMember.class_id == cls.id))).scalar()
        or 0
    )
    return {"ok": True, "added_count": added, "total_students": total_cnt}


@router.delete("/classes/{class_id}/students/{student_id}")
async def remove_student_from_class(
    class_id: str,
    student_id: str,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, bool]:
    cls = (
        await db.execute(
            select(ClassRoom).where(ClassRoom.id == class_id, ClassRoom.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if cls is None:
        raise AppError(404, "未找到该班级", "NOT_FOUND")
    if user.role == "coach" and cls.coach_id != user.id:
        raise AppError(403, "无权操作其他教练的班级", "FORBIDDEN")

    member = (
        await db.execute(
            select(ClassMember).where(
                ClassMember.class_id == cls.id, ClassMember.user_id == student_id
            )
        )
    ).scalar_one_or_none()
    if member is not None:
        await db.delete(member)
        await db.commit()
    return {"ok": True}


@router.get("/classes/{class_id}/heatmap")
async def get_class_heatmap(
    class_id: str,
    track_code: str | None = Query(default=None),
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cls = (
        await db.execute(
            select(ClassRoom).where(ClassRoom.id == class_id, ClassRoom.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if cls is None:
        raise AppError(404, "未找到该班级", "NOT_FOUND")
    if user.role == "coach" and cls.coach_id != user.id:
        raise AppError(403, "无权访问其他教练的班级", "FORBIDDEN")

    eff_track_code = track_code or cls.track_code
    track = (
        await db.execute(
            select(Track).where(Track.tenant_id == user.tenant_id, Track.code == eff_track_code)
        )
    ).scalar_one_or_none()
    if track is None:
        track = (
            await db.execute(
                select(Track).where(Track.tenant_id == user.tenant_id).order_by(Track.sort_order).limit(1)
            )
        ).scalar_one_or_none()

    nodes: list[KnowledgeNode] = []
    if track is not None:
        gtn_nodes = (
            await db.execute(
                select(KnowledgeNode)
                .join(GoalTrackNode, GoalTrackNode.node_id == KnowledgeNode.id)
                .where(GoalTrackNode.track_id == track.id)
                .order_by(GoalTrackNode.sort_order)
            )
        ).scalars().all()
        nodes = (
            list(gtn_nodes)
            if gtn_nodes
            else list(
                (
                    await db.execute(
                        select(KnowledgeNode)
                        .where(KnowledgeNode.tenant_id == user.tenant_id, KnowledgeNode.track_id == track.id)
                        .order_by(KnowledgeNode.sort_order)
                    )
                ).scalars().all()
            )
        )
    node_ids = [n.id for n in nodes]

    students = (
        await db.execute(
            select(User)
            .join(ClassMember, ClassMember.user_id == User.id)
            .where(ClassMember.class_id == cls.id)
            .order_by(User.username)
        )
    ).scalars().all()
    student_ids = [s.id for s in students]

    mastery_grid: dict[str, dict[str, float]] = defaultdict(dict)
    if student_ids and node_ids:
        m_rows = (
            await db.execute(
                select(UserMastery.user_id, UserMastery.node_id, UserMastery.mastery_score).where(
                    UserMastery.user_id.in_(student_ids),
                    UserMastery.node_id.in_(node_ids),
                )
            )
        ).all()
        for uid, nid, sc in m_rows:
            mastery_grid[uid][nid] = round(float(sc), 1)

    solved_counts: dict[str, int] = defaultdict(int)
    if student_ids:
        sub_rows = (
            await db.execute(
                select(
                    Submission.user_id,
                    Submission.problem_id,
                    func.max(Submission.score),
                    func.max(Submission.max_score),
                )
                .where(Submission.user_id.in_(student_ids))
                .group_by(Submission.user_id, Submission.problem_id)
            )
        ).all()
        for uid, _, bs, ms in sub_rows:
            if ms and (bs or 0) >= int(ms * 0.8):
                solved_counts[uid] += 1

    student_rows = []
    for s in students:
        scores = {nid: mastery_grid[s.id].get(nid, 0.0) for nid in node_ids}
        avg = round(sum(scores.values()) / len(node_ids), 1) if node_ids else 0.0
        risk = "high" if avg < 45 else ("medium" if avg < 70 else "low")
        student_rows.append(
            {
                "user_id": s.id,
                "username": s.username,
                "display_name": s.display_name,
                "oi_rating": int(s.oi_rating or 800),
                "stage_label": stage_label_for_rating(int(s.oi_rating or 800)),
                "avg_mastery": avg,
                "solved_count": solved_counts.get(s.id, 0),
                "risk_level": risk,
                "scores": scores,
            }
        )

    return {
        "class_info": {"id": cls.id, "name": cls.name, "track_code": cls.track_code},
        "track_code": track.code if track else eff_track_code,
        "nodes": [
            {"id": n.id, "code": n.code, "title": n.title, "category": n.category, "phase": int(n.phase or 0)}
            for n in nodes
        ],
        "students": student_rows,
    }


async def _ensure_coach_owns_student(db: AsyncSession, coach: User, student: User) -> None:
    if coach.role != "coach":
        return
    if student.role != "student":
        raise AppError(403, "无权查看或操作非学生账号", "FORBIDDEN")
    in_own_class = (
        await db.execute(
            select(ClassMember.id)
            .join(ClassRoom, ClassRoom.id == ClassMember.class_id)
            .where(
                ClassMember.user_id == student.id,
                ClassRoom.coach_id == coach.id,
                ClassRoom.tenant_id == coach.tenant_id,
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if in_own_class is None:
        raise AppError(403, "该学生不在您所带班级中", "FORBIDDEN")


@router.get("/students/{student_id}")
async def get_student_drilldown(
    student_id: str,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    student = (
        await db.execute(
            select(User).where(User.id == student_id, User.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if student is None:
        raise AppError(404, "未找到该学生", "NOT_FOUND")
    await _ensure_coach_owns_student(db, user, student)

    m_rows = (
        await db.execute(
            select(UserMastery, KnowledgeNode, Track)
            .join(KnowledgeNode, KnowledgeNode.id == UserMastery.node_id)
            .join(Track, Track.id == KnowledgeNode.track_id)
            .where(UserMastery.user_id == student.id)
            .order_by(KnowledgeNode.phase, KnowledgeNode.sort_order)
        )
    ).all()

    recent_subs = (
        await db.execute(
            select(Submission)
            .options(joinedload(Submission.problem))
            .where(Submission.user_id == student.id)
            .order_by(Submission.created_at.desc())
            .limit(20)
        )
    ).scalars().all()

    open_mistakes = int(
        (
            await db.execute(
                select(func.count(MistakeBook.id)).where(
                    MistakeBook.user_id == student.id,
                    MistakeBook.status != "resolved",
                )
            )
        ).scalar()
        or 0
    )

    ref_rows = (
        await db.execute(
            select(MistakeReflection.tag, func.count(MistakeReflection.id))
            .where(MistakeReflection.user_id == student.id)
            .group_by(MistakeReflection.tag)
        )
    ).all()
    pitfalls = [
        {
            "tag": tag,
            "label": REFLECTION_TAG_META.get(tag, (tag, ""))[0],
            "count": int(cnt),
        }
        for tag, cnt in sorted(ref_rows, key=lambda x: x[1], reverse=True)
    ]

    overrides = (
        await db.execute(
            select(UserNodeOverride).where(UserNodeOverride.user_id == student.id)
        )
    ).scalars().all()

    attempts = (
        await db.execute(
            select(ExamAttempt)
            .options(joinedload(ExamAttempt.exam))
            .where(ExamAttempt.user_id == student.id)
            .order_by(ExamAttempt.started_at.desc())
            .limit(10)
        )
    ).scalars().all()
    att_ids = [a.id for a in attempts]

    events_by_att: dict[str, list[dict[str, Any]]] = defaultdict(list)
    if att_ids:
        ev_rows = (
            await db.execute(
                select(ExamEvent)
                .where(ExamEvent.attempt_id.in_(att_ids))
                .order_by(ExamEvent.created_at.asc())
            )
        ).scalars().all()
        for ev in ev_rows:
            events_by_att[ev.attempt_id].append(
                {
                    "event_type": ev.event_type,
                    "detail": ev.detail,
                    "created_at": ev.created_at.isoformat(),
                }
            )

    return {
        "student": {
            "id": student.id,
            "username": student.username,
            "display_name": student.display_name,
            "target_track_code": student.target_track_code,
            "oi_rating": int(student.oi_rating or 800),
            "stage_label": stage_label_for_rating(int(student.oi_rating or 800)),
            "study_mode": student.study_mode or "foundation",
            "learning_pace": student.learning_pace or "junior",
        },
        "radar_5dim": build_5dim_radar(student),
        "pitfalls": pitfalls,
        "node_overrides": [
            {
                "node_id": o.node_id,
                "override_type": o.override_type,
                "reason": o.reason,
                "created_at": o.created_at.isoformat(),
            }
            for o in overrides
        ],
        "mastery": [
            {
                "node_id": node.id,
                "node_code": node.code,
                "node_title": node.title,
                "phase": int(node.phase or 0),
                "track_code": track.code,
                "mastery_score": round(float(m.mastery_score), 1),
                "status": mastery_status(float(m.mastery_score), m.attempts_count),
            }
            for m, node, track in m_rows
        ],
        "recent_submissions": [
            {
                "id": s.id,
                "problem_id": s.problem_id,
                "problem_title": s.problem.title if s.problem else "",
                "kind": s.kind,
                "verdict": s.verdict,
                "score": s.score,
                "max_score": s.max_score,
                "coach_comment": s.coach_comment,
                "created_at": s.created_at.isoformat(),
            }
            for s in recent_subs
        ],
        "mistakes_open_count": open_mistakes,
        "exam_attempts": [
            {
                "attempt_id": a.id,
                "exam_id": a.exam_id,
                "exam_title": a.exam.title if a.exam else "",
                "score": a.score,
                "max_score": a.max_score,
                "focus_loss_count": a.focus_loss_count,
                "status": a.status,
                "started_at": a.started_at.isoformat(),
                "events": events_by_att.get(a.id, []),
            }
            for a in attempts
        ],
    }


@router.post("/students/{student_id}/unlock-node")
async def coach_unlock_student_node(
    student_id: str,
    payload: CoachUnlockNodeRequest,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    student = (
        await db.execute(
            select(User).where(User.id == student_id, User.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if student is None:
        raise AppError(404, "未找到该学生", "NOT_FOUND")
    await _ensure_coach_owns_student(db, user, student)

    node = (
        await db.execute(
            select(KnowledgeNode).where(
                KnowledgeNode.id == payload.node_id, KnowledgeNode.tenant_id == user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if node is None:
        raise AppError(404, "未找到该知识点", "NOT_FOUND")

    existing = (
        await db.execute(
            select(UserNodeOverride).where(
                UserNodeOverride.user_id == student.id, UserNodeOverride.node_id == node.id
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        db.add(
            UserNodeOverride(
                tenant_id=user.tenant_id,
                user_id=student.id,
                node_id=node.id,
                override_type="coach_override",
                granted_by_id=user.id,
                reason=payload.reason.strip(),
            )
        )
    else:
        existing.override_type = "coach_override"
        existing.granted_by_id = user.id
        existing.reason = payload.reason.strip()
    await db.commit()
    return {
        "ok": True,
        "student_id": student.id,
        "node_id": node.id,
        "override_type": "coach_override",
    }


@router.get("/assignments")
async def list_assignments(
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = (
        select(Assignment)
        .where(Assignment.tenant_id == user.tenant_id)
        .order_by(Assignment.created_at.desc())
        .limit(50)
    )
    if user.role == "coach":
        coach_class_ids = (
            await db.execute(
                select(ClassRoom.id).where(
                    ClassRoom.tenant_id == user.tenant_id, ClassRoom.coach_id == user.id
                )
            )
        ).scalars().all()
        if not coach_class_ids:
            return []
        stmt = stmt.where(Assignment.class_id.in_(coach_class_ids))
    rows = (await db.execute(stmt)).scalars().all()
    return [
        {
            "id": a.id,
            "class_id": a.class_id,
            "title": a.title,
            "description": a.description,
            "track_code": a.track_code,
            "problem_ids": a.problem_ids or [],
            "due_at": a.due_at.isoformat() if a.due_at else None,
            "created_at": a.created_at.isoformat(),
        }
        for a in rows
    ]


@router.post("/assignments", status_code=201)
async def create_assignment(
    payload: CreateAssignmentRequest,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    cls = (
        await db.execute(
            select(ClassRoom).where(
                ClassRoom.id == payload.class_id,
                ClassRoom.tenant_id == user.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if cls is None:
        raise AppError(404, "未找到目标班级", "NOT_FOUND")
    if user.role == "coach" and cls.coach_id != user.id:
        raise AppError(403, "无权向其他教练的班级布置作业", "FORBIDDEN")

    assignment = Assignment(
        tenant_id=user.tenant_id,
        class_id=cls.id,
        created_by_id=user.id,
        title=payload.title.strip(),
        description=payload.description.strip(),
        track_code=payload.track_code,
        problem_ids=payload.problem_ids,
        due_at=payload.due_at,
    )
    db.add(assignment)
    await db.commit()
    await db.refresh(assignment)
    return {
        "id": assignment.id,
        "class_id": assignment.class_id,
        "title": assignment.title,
        "description": assignment.description,
        "track_code": assignment.track_code,
        "problem_ids": assignment.problem_ids,
        "due_at": assignment.due_at.isoformat() if assignment.due_at else None,
        "created_at": assignment.created_at.isoformat(),
    }


@router.post("/exams", status_code=201)
async def create_coach_exam(
    payload: CreateExamRequest,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    track = (
        await db.execute(
            select(Track).where(Track.tenant_id == user.tenant_id, Track.code == payload.track_code)
        )
    ).scalar_one_or_none()
    if track is None:
        raise AppError(404, "未找到目标赛项", "NOT_FOUND")

    exam = Exam(
        tenant_id=user.tenant_id,
        track_id=track.id,
        created_by_id=user.id,
        title=payload.title.strip(),
        competition=payload.competition,
        track_code=track.code,
        duration_minutes=payload.duration_minutes,
        problem_ids=payload.problem_ids,
        strict_fullscreen=payload.strict_fullscreen,
        source_type="teacher_assigned",
        status="published",
    )
    db.add(exam)
    await db.commit()
    await db.refresh(exam)
    return {
        "id": exam.id,
        "title": exam.title,
        "competition": exam.competition,
        "track_code": exam.track_code,
        "duration_minutes": exam.duration_minutes,
        "problem_count": len(exam.problem_ids),
        "strict_fullscreen": exam.strict_fullscreen,
    }


@router.patch("/submissions/{submission_id}/review")
async def review_submission(
    submission_id: str,
    payload: CoachReviewSubmissionRequest,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    sub = (
        await db.execute(
            select(Submission).where(
                Submission.id == submission_id,
                Submission.tenant_id == user.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if sub is None:
        raise AppError(404, "未找到该提交记录", "NOT_FOUND")

    if payload.override_score is not None:
        sub.score = payload.override_score
        if sub.max_score > 0 and sub.score >= int(sub.max_score * 0.8):
            sub.verdict = "PASS" if sub.kind == "llm_prompt" else "AC"
    sub.coach_comment = payload.coach_comment.strip()
    await db.commit()
    return {
        "id": sub.id,
        "score": sub.score,
        "verdict": sub.verdict,
        "coach_comment": sub.coach_comment,
    }
