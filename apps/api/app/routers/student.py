from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.entities import (
    Bootcamp,
    BootcampDailyPlan,
    BootcampMember,
    Campus,
    DiagnosticSession,
    KeyboardProgress,
    KnowledgeNode,
    MistakeBook,
    Submission,
    Track,
    User,
    UserMastery,
)
from app.schemas.api import KeyboardProgressRequest
from app.services.adaptive_engine import (
    build_5dim_radar,
    compute_stage_from_profile_and_mastery,
    stage_label_for_rating,
)
from app.services.bootcamp_service import get_benchmark
from app.services.exam_score_estimator import estimate_student_exam_readiness
from app.services.v3_helpers import (
    build_curriculum_68,
    compute_days_until_expiry,
    format_expiry_shanghai,
    normalize_enabled_competitions,
)

router = APIRouter(prefix="/student", tags=["student"])


@router.get("/home")
async def get_student_home(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Ultra-clean single-payload Student Home (stage, 5-dim radar, 1 CTA, optional bootcamp, 6-phase bar)."""
    now = datetime.now(timezone.utc)
    since_today = now - timedelta(hours=24)

    curr = await build_curriculum_68(db, tenant_id=user.tenant_id, user=user, include_teacher_meta=False)

    # Canonical nodes + mastery map for dual-condition stage calculation
    canon_nodes = (
        await db.execute(
            select(KnowledgeNode)
            .join(Track, Track.id == KnowledgeNode.track_id)
            .where(
                KnowledgeNode.tenant_id == user.tenant_id,
                KnowledgeNode.is_canonical.is_(True),
                Track.competition == "oi",
            )
            .order_by(KnowledgeNode.phase.asc(), KnowledgeNode.sort_order.asc())
        )
    ).scalars().all()
    mastery_rows = (
        await db.execute(
            select(UserMastery.node_id, UserMastery.mastery_score).where(
                UserMastery.user_id == user.id,
                UserMastery.node_id.in_([n.id for n in canon_nodes]),
            )
        )
    ).all() if canon_nodes else []
    mastery_map = {nid: float(sc or 0.0) for nid, sc in mastery_rows}
    current_stage = compute_stage_from_profile_and_mastery(
        int(user.oi_rating or 800), list(canon_nodes), mastery_map
    )
    current_stage["promotion_hint"] = (
        f"本阶段已绿 {current_stage['core_green_count']}/{current_stage['core_total_count']} 节，"
        f"达 75% + 过阶段考即晋级下一阶段"
    )

    campus_name: str | None = None
    if user.campus_id:
        campus_name = (
            await db.execute(select(Campus.name).where(Campus.id == user.campus_id))
        ).scalar_one_or_none()

    solved_today = int(
        (
            await db.execute(
                select(func.count(func.distinct(Submission.problem_id))).where(
                    Submission.user_id == user.id,
                    Submission.verdict.in_(["AC", "PASS"]),
                    Submission.created_at >= since_today,
                )
            )
        ).scalar()
        or 0
    )
    open_mistakes = int(
        (
            await db.execute(
                select(func.count(MistakeBook.id)).where(
                    MistakeBook.user_id == user.id,
                    MistakeBook.status != "resolved",
                )
            )
        ).scalar()
        or 0
    )
    due_reviews = int(
        (
            await db.execute(
                select(func.count(MistakeBook.id)).where(
                    MistakeBook.user_id == user.id,
                    MistakeBook.status != "resolved",
                    MistakeBook.next_review_at <= now,
                )
            )
        ).scalar()
        or 0
    )

    # Active bootcamp (embedded right inside Home if student is enrolled!)
    active_bootcamp_out: dict[str, Any] | None = None
    bm_row = (
        await db.execute(
            select(BootcampMember, Bootcamp)
            .join(Bootcamp, Bootcamp.id == BootcampMember.bootcamp_id)
            .where(
                BootcampMember.user_id == user.id,
                Bootcamp.tenant_id == user.tenant_id,
                Bootcamp.status == "active",
            )
            .order_by(Bootcamp.created_at.desc())
            .limit(1)
        )
    ).first()
    if bm_row is not None:
        member, camp = bm_row
        bench = get_benchmark(camp.target_award, camp.province_tier)
        cur_day = (
            max(1, min(camp.days, (date.today() - camp.start_date).days + 1))
            if camp.start_date
            else 1
        )
        plan = (
            await db.execute(
                select(BootcampDailyPlan).where(
                    BootcampDailyPlan.bootcamp_id == camp.id,
                    BootcampDailyPlan.user_id == user.id,
                    BootcampDailyPlan.day_index == cur_day,
                )
            )
        ).scalar_one_or_none()
        if plan is None:
            plan = (
                await db.execute(
                    select(BootcampDailyPlan)
                    .where(
                        BootcampDailyPlan.bootcamp_id == camp.id,
                        BootcampDailyPlan.user_id == user.id,
                    )
                    .order_by(BootcampDailyPlan.day_index.asc())
                    .limit(1)
                )
            ).scalar_one_or_none()
        active_bootcamp_out = {
            "id": camp.id,
            "name": camp.name,
            "target_award": bench["code"],
            "target_award_name": bench["name"],
            "current_day": cur_day,
            "total_days": camp.days,
            "tier": member.tier,
            "feasibility": member.feasibility,
            "sub_goal": member.sub_goal,
            "award_readiness": round(float(member.award_readiness or 0.0), 1),
            "placement_completed": bool(member.placement_completed),
            "upsolve_count": open_mistakes,
            "today_plan": (
                {
                    "day_index": plan.day_index,
                    "day_type": plan.day_type,
                    "theme": plan.theme,
                    "blocks": plan.blocks or [],
                }
                if plan
                else None
            ),
        }

    # Find first node (for zero-basis entry) and active recommended node for ONE primary CTA
    all_nodes_flat = [nd for ph in curr["phases"] for nd in ph["nodes"]]
    first_node = all_nodes_flat[0] if all_nodes_flat else None
    cur_node = next((nd for nd in all_nodes_flat if nd["id"] == curr["current_node_id"]), first_node)

    has_diagnostic = bool(
        (
            await db.execute(
                select(DiagnosticSession.id)
                .where(
                    DiagnosticSession.user_id == user.id,
                    DiagnosticSession.status == "submitted",
                )
                .limit(1)
            )
        ).scalar_one_or_none()
    )

    if not has_diagnostic and not mastery_map and (user.assigned_track_code or "") != "oi_cpp_0":
        primary_cta = {
            "step": "测",
            "title": "开始综合定级测评",
            "subtitle": "初赛客观 + C++ 上机编程混合测，精准点亮 68 节点画像",
            "route": "/student/test",
            "node_id": cur_node["id"] if cur_node else None,
            "lesson_id": cur_node["lesson_id"] if cur_node else None,
            "problem_id": None,
            "exam_id": None,
        }
    elif cur_node and not cur_node["quick_check_passed"]:
        primary_cta = {
            "step": "学",
            "title": f"继续学习：{cur_node['title']}",
            "subtitle": f"Phase {cur_node['phase']} · 完成讲义/PPT 与随堂检验后解锁智能练题",
            "route": "/student/learn",
            "node_id": cur_node["id"],
            "lesson_id": cur_node["lesson_id"],
            "problem_id": None,
            "exam_id": None,
        }
    elif cur_node:
        primary_cta = {
            "step": "练",
            "title": f"智能推题过关：{cur_node['title']}",
            "subtitle": f"当前掌握度 {cur_node['mastery_score']}% · 达 80% 点亮绿灯解锁下一节",
            "route": "/student/practice",
            "node_id": cur_node["id"],
            "lesson_id": cur_node["lesson_id"],
            "problem_id": None,
            "exam_id": None,
        }
    else:
        primary_cta = {
            "step": "考",
            "title": "进入仿真模考检验",
            "subtitle": "全真防切屏仿真赛，检验当前阶段实战得分能力",
            "route": "/student/exam",
            "node_id": None,
            "lesson_id": None,
            "problem_id": None,
            "exam_id": None,
        }

    phase_summary = [
        {
            "phase": ph["phase"],
            "title": ph["title"],
            "subtitle": ph["subtitle"],
            "total_nodes": ph["total_nodes"],
            "mastered_nodes": ph["mastered_nodes"],
            "learning_nodes": ph["learning_nodes"],
            "avg_mastery": ph["avg_mastery"],
        }
        for ph in curr["phases"]
    ]

    return {
        "student": {
            "id": user.id,
            "username": user.username,
            "display_name": user.display_name,
            "oi_rating": int(user.oi_rating or 800),
            "stage_label": stage_label_for_rating(int(user.oi_rating or 800)),
            "assigned_track_code": user.assigned_track_code or user.target_track_code or "oi_csp_j",
            "enabled_competitions": normalize_enabled_competitions(user.enabled_competitions),
            "campus_name": campus_name,
            "expires_at": format_expiry_shanghai(user.expires_at),
            "days_until_expiry": compute_days_until_expiry(user.expires_at),
        },
        "current_stage": current_stage,
        "radar_5dim": build_5dim_radar(user),
        "today_progress": {
            "solved_today": solved_today,
            "target_daily": 3,
            "open_mistakes": open_mistakes,
            "due_reviews": due_reviews,
            "mastered_nodes": curr["mastered_count"],
            "total_nodes": curr["total_nodes"],
        },
        "primary_cta": primary_cta,
        "first_node": (
            {
                "id": first_node["id"],
                "code": first_node["code"],
                "title": first_node["title"],
                "lesson_id": first_node["lesson_id"],
            }
            if first_node
            else None
        ),
        "phase_summary": phase_summary,
        "active_bootcamp": active_bootcamp_out,
    }


@router.get("/curriculum-68")
async def get_student_curriculum_68(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Full 6-Phase 68-Node canonical syllabus tree with mastery, PPT slides & clean problem counts."""
    return await build_curriculum_68(
        db, tenant_id=user.tenant_id, user=user, include_teacher_meta=False
    )


@router.get("/exam-readiness")
async def get_student_exam_readiness(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Real-time official exam score estimation across all 12 GESP/CSP/NOIP/Provincial exams."""
    return await estimate_student_exam_readiness(db, user)


KEYBOARD_STAGES = [
    "stage_1_keywords",
    "stage_2_symbols",
    "stage_3_statements",
    "stage_4_hello",
]


@router.get("/keyboard-progress")
async def get_keyboard_progress(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Phase 0 Beginner Keyboard & C++ Symbol Trainer progress."""
    rows = (
        await db.execute(
            select(KeyboardProgress).where(
                KeyboardProgress.tenant_id == user.tenant_id,
                KeyboardProgress.user_id == user.id,
            )
        )
    ).scalars().all()
    by_code = {r.stage_code: r for r in rows}

    stages = []
    completed = 0
    for code in KEYBOARD_STAGES:
        r = by_code.get(code)
        passed = bool(r.passed) if r else False
        if passed:
            completed += 1
        stages.append(
            {
                "stage_code": code,
                "best_wpm": int(r.best_wpm) if r else 0,
                "best_accuracy": round(float(r.best_accuracy), 1) if r else 0.0,
                "passed": passed,
                "updated_at": r.updated_at.isoformat() if r else None,
            }
        )
    return {
        "stages": stages,
        "completed_count": completed,
        "total_stages": len(KEYBOARD_STAGES),
        "all_passed": completed == len(KEYBOARD_STAGES),
    }


@router.post("/keyboard-progress")
async def save_keyboard_progress(
    payload: KeyboardProgressRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    row = (
        await db.execute(
            select(KeyboardProgress).where(
                KeyboardProgress.user_id == user.id,
                KeyboardProgress.stage_code == payload.stage_code,
            )
        )
    ).scalar_one_or_none()
    passed_now = payload.accuracy >= 90.0

    if row is None:
        row = KeyboardProgress(
            tenant_id=user.tenant_id,
            user_id=user.id,
            stage_code=payload.stage_code,
            best_wpm=payload.wpm,
            best_accuracy=round(payload.accuracy, 1),
            passed=passed_now,
            updated_at=now,
        )
        db.add(row)
    else:
        row.best_wpm = max(int(row.best_wpm or 0), payload.wpm)
        row.best_accuracy = round(max(float(row.best_accuracy or 0.0), payload.accuracy), 1)
        row.passed = bool(row.passed) or passed_now
        row.updated_at = now

    await db.commit()
    await db.refresh(row)

    all_passed_cnt = int(
        (
            await db.execute(
                select(func.count(KeyboardProgress.id)).where(
                    KeyboardProgress.user_id == user.id,
                    KeyboardProgress.passed.is_(True),
                )
            )
        ).scalar()
        or 0
    )
    return {
        "stage_code": row.stage_code,
        "best_wpm": int(row.best_wpm),
        "best_accuracy": round(float(row.best_accuracy), 1),
        "passed": bool(row.passed),
        "updated_at": row.updated_at.isoformat(),
        "completed_count": all_passed_cnt,
        "total_stages": len(KEYBOARD_STAGES),
        "all_passed": all_passed_cnt >= len(KEYBOARD_STAGES),
    }
