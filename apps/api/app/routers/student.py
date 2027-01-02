from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.entities import (
    Bootcamp,
    BootcampDailyPlan,
    BootcampMember,
    Campus,
    ClassMember,
    ClassQuestion,
    ClassRoom,
    DiagnosticSession,
    ExampleAttempt,
    KeyboardProgress,
    KnowledgeNode,
    Lesson,
    LessonCompletion,
    LessonPractice,
    MistakeBook,
    Problem,
    ProblemKnowledgeNode,
    ProblemSolution,
    Submission,
    Track,
    User,
    UserMastery,
    UserNodeOverride,
)
from app.schemas.api import (
    KeyboardProgressRequest,
    StudentOnboardingRequest,
    StudentProfileUpdateRequest,
)
from app.services.adaptive_engine import (
    build_5dim_radar,
    compute_stage_from_profile_and_mastery,
)
from app.services.study_plan import load_plan, today
from app.services.bootcamp_service import get_benchmark
from app.services.exam_score_estimator import estimate_student_exam_readiness
from app.services.practice_rules import choose_followup, judged_attempt, student_practice_filters, unseen_practice_filters
from app.services.v3_helpers import (
    TZ_SHANGHAI,
    build_curriculum_68,
    compute_days_until_expiry,
    format_expiry_shanghai,
    normalize_enabled_competitions,
    quality_tier_sort_expr,
    source_series_sort_expr,
)

router = APIRouter(prefix="/student", tags=["student"])


@router.get("/home")
async def get_student_home(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Ultra-clean single-payload Student Home (stage, 5-dim radar, 1 CTA, optional bootcamp, 6-phase bar)."""
    now = datetime.now(timezone.utc)
    # V7: Use UTC+8 (Asia/Shanghai) natural day 00:00:00 instead of rolling 24h window
    since_today = (
        now.astimezone(TZ_SHANGHAI)
        .replace(hour=0, minute=0, second=0, microsecond=0)
        .astimezone(timezone.utc)
    )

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
    override_nids = set(
        (
            await db.execute(
                select(UserNodeOverride.node_id).where(UserNodeOverride.user_id == user.id)
            )
        ).scalars().all()
    )
    current_stage = compute_stage_from_profile_and_mastery(
        int(user.oi_rating or 800),
        list(canon_nodes),
        mastery_map,
        override_nids=override_nids,
    )
    current_stage["promotion_hint"] = (
        f"本阶段已掌握 {current_stage['core_green_count']}/{current_stage['core_total_count']} 节。"
        "先把会做的题换个条件，再试一次。"
    )

    campus_name: str | None = None
    if user.campus_id:
        campus_name = (
            await db.execute(select(Campus.name).where(Campus.id == user.campus_id))
        ).scalar_one_or_none()

    # V6: solved_today counts distinct passed problems from BOTH Submission AND ExampleAttempt in past 24h!
    sub_today_pids = set(
        (
            await db.execute(
                select(Submission.problem_id)
                .where(
                    Submission.user_id == user.id,
                    Submission.verdict.in_(["AC", "PASS"]),
                    Submission.created_at >= since_today,
                )
                .distinct()
            )
        ).scalars().all()
    )
    ex_today_pids = set(
        (
            await db.execute(
                select(ExampleAttempt.problem_id)
                .where(
                    ExampleAttempt.user_id == user.id,
                    ExampleAttempt.verdict.in_(["AC", "PASS"]),
                    ExampleAttempt.created_at >= since_today,
                )
                .distinct()
            )
        ).scalars().all()
    )
    solved_today = len(sub_today_pids | ex_today_pids)
    open_mistakes = int(
        (
            await db.execute(
                select(func.count(MistakeBook.id)).where(
                    MistakeBook.user_id == user.id,
                    MistakeBook.node_id.in_([n.id for n in canon_nodes]),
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
                    MistakeBook.node_id.in_([n.id for n in canon_nodes]),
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
    cur_node = next((nd for nd in all_nodes_flat if nd["id"] == curr["current_node_id"]), None)

    review_nodes = [n for n in all_nodes_flat if n["review_due"] and n["unlocked"]]
    # Avoid returning a student to a completed quiz forever when no independent practice is available.
    if cur_node and cur_node["quick_check_passed"]:
        fresh = set((await db.scalars(select(Problem.node_id).distinct().where(
            Problem.tenant_id == user.tenant_id, *unseen_practice_filters(user.id)
        ))).all())
        if cur_node["id"] not in fresh:
            cur_node = next((n for n in all_nodes_flat if n["unlocked"] and not n["exempt"]
                             and n["status"] != "mastered" and not n["independent"]
                             and (not n["quick_check_passed"] or n["id"] in fresh)), cur_node)
    review = None
    if review_nodes:
        # Keep the study path usable when the pool has no fresh item for a due skill.
        available = set((await db.scalars(
            select(Problem.node_id).distinct().where(
                Problem.tenant_id == user.tenant_id, Problem.node_id.in_([n["id"] for n in review_nodes]),
                *unseen_practice_filters(user.id),
            )
        )).all())
        review = next((n for n in review_nodes if n["id"] in available), None)

    # Keep an unanswered mistake visible, but don't keep sending a learner
    # back to a review they can't finish because there are no new questions.
    actionable_review = False
    if due_reviews:
        due_items = (await db.execute(
            select(MistakeBook.node_id, Problem, MistakeBook.status)
            .join(Problem, Problem.id == MistakeBook.problem_id)
            .where(MistakeBook.user_id == user.id, MistakeBook.status != "resolved",
                   MistakeBook.tenant_id == user.tenant_id, Problem.tenant_id == user.tenant_id,
                   MistakeBook.node_id.in_([n.id for n in canon_nodes]),
                   MistakeBook.next_review_at <= now, Problem.competition == "oi")
        )).all()
        actionable_review = any(row.status != "reviewing" for row in due_items)
        if not actionable_review:
            for node_id, original, _ in due_items:
                if await choose_followup(db, user, node_id=node_id, original=original, limit=1):
                    actionable_review = True
                    break

    plan_record = await load_plan(db, user)
    pmeta = dict(plan_record.profile_meta or {})

    # Incomplete assessments are kept for review, not treated as a placement.
    has_diagnostic = bool(await db.scalar(
        select(DiagnosticSession.id).where(
            DiagnosticSession.user_id == user.id,
            DiagnosticSession.status == "submitted",
            func.coalesce(DiagnosticSession.report["placement_ready"].as_boolean(), True).is_(True),
        ).limit(1)
    ))
    has_lesson_completion = bool(
        (
            await db.execute(
                select(LessonCompletion.id)
                .where(LessonCompletion.user_id == user.id)
                .limit(1)
            )
        ).scalar_one_or_none()
    )
    needs_onboarding = (
        (not bool(pmeta.get("onboarded")))
        and (not has_diagnostic)
        and not override_nids
        and not due_reviews
        and (not mastery_map)
        and (not has_lesson_completion)
        and ((user.assigned_track_code or "") != "oi_cpp_0")
    )

    if needs_onboarding and not due_reviews:
        primary_cta = {
            "step": "测",
            "title": "开始综合定级测评",
            "subtitle": "先试几道题，看看从哪一课开始。",
            "route": "/student/test",
            "node_id": cur_node["id"] if cur_node else None,
            "lesson_id": cur_node["lesson_id"] if cur_node else None,
            "problem_id": None,
            "exam_id": None,
        }
    elif actionable_review:
        primary_cta = {
            "step": "复刷",
            "title": f"有 {due_reviews} 道题可以复习了",
            "subtitle": "先挑一道，不翻答案，想想上次卡在哪里。",
            "route": "/student/practice?tab=mistakes",
            "node_id": cur_node["id"] if cur_node else None,
            "lesson_id": cur_node["lesson_id"] if cur_node else None,
            "problem_id": None,
            "exam_id": None,
        }
    elif review:
        primary_cta = {
            "step": "练",
            "title": f"再试一次：{review['title']}",
            "subtitle": "上次你自己做对了。今天换道题，动笔前先想想第一步怎么做。",
            "route": "/student/practice",
            "node_id": review["id"], "lesson_id": review["lesson_id"],
            "problem_id": None, "exam_id": None,
        }
    elif cur_node and not cur_node["quick_check_passed"]:
        primary_cta = {
            "step": "学",
            "title": f"继续学习：{cur_node['title']}",
            "subtitle": "先猜猜例子会输出什么，再运行看看。读完可以做几道随堂题。" if cur_node["phase"] <= 1 else "先用小例子推一遍，想好每一步的理由，再做随堂题。",
            "route": "/student/learn",
            "node_id": cur_node["id"],
            "lesson_id": cur_node["lesson_id"],
            "problem_id": None,
            "exam_id": None,
        }
    elif cur_node:
        primary_cta = {
            "step": "练",
            "title": f"自己试试：{cur_node['title']}",
            "subtitle": "随堂题已通过。先独立做一道新题，换一天再做一道，看看还记不记得。",
            "route": "/student/practice",
            "node_id": cur_node["id"],
            "lesson_id": cur_node["lesson_id"],
            "problem_id": None,
            "exam_id": None,
        }
    else:
        primary_cta = {
            "step": "考",
            "title": "试一套模拟卷",
            "subtitle": "选一套适合自己的卷子，看看哪些方法换个题目还能用。",
            "route": "/student/exam",
            "node_id": None,
            "lesson_id": None,
            "problem_id": None,
            "exam_id": None,
        }

    target = review if primary_cta["step"] == "练" and review else cur_node
    if target:
        primary_cta["course_phase"] = target["phase"]
        primary_cta["node_code"] = target["code"]

    # Age / background / goal / class status / exam countdown / weekly non-punitive rhythm
    age_band = str(
        pmeta.get("age_band")
        or ("upper_primary" if user.learning_pace == "primary" else ("senior" if user.learning_pace == "senior" else "junior"))
    )
    entry_background = str(
        pmeta.get("entry_background")
        or ("zero" if (user.assigned_track_code or "") == "oi_cpp_0" else "")
    )
    study_goal_type = str(pmeta.get("study_goal_type") or "")
    weekly_days = int(pmeta.get("weekly_days") or (3 if age_band in ("early_primary", "upper_primary") else 4))

    sh_now = now.astimezone(TZ_SHANGHAI)
    week_start_utc = (
        (sh_now - timedelta(days=sh_now.weekday()))
        .replace(hour=0, minute=0, second=0, microsecond=0)
        .astimezone(timezone.utc)
    )
    active_ts: list[datetime] = []
    for stmt in (
        select(Submission.created_at).where(Submission.user_id == user.id, Submission.created_at >= week_start_utc),
        select(ExampleAttempt.created_at).where(ExampleAttempt.user_id == user.id, ExampleAttempt.created_at >= week_start_utc),
        select(LessonCompletion.completed_at).where(LessonCompletion.user_id == user.id, LessonCompletion.completed_at >= week_start_utc),
        select(LessonPractice.updated_at).where(LessonPractice.user_id == user.id, LessonPractice.updated_at >= week_start_utc),
    ):
        for dt_val in (await db.scalars(stmt)).all():
            if dt_val:
                active_ts.append(dt_val if dt_val.tzinfo else dt_val.replace(tzinfo=timezone.utc))
    active_days_this_week = len({dt_v.astimezone(TZ_SHANGHAI).date() for dt_v in active_ts})

    last_seen_candidates = [
        await db.scalar(select(func.max(Submission.created_at)).where(Submission.user_id == user.id)),
        await db.scalar(select(func.max(LessonCompletion.completed_at)).where(LessonCompletion.user_id == user.id)),
        await db.scalar(select(func.max(ExampleAttempt.created_at)).where(ExampleAttempt.user_id == user.id)),
    ]
    last_seen_utc = max(
        (dt_v if dt_v.tzinfo else dt_v.replace(tzinfo=timezone.utc) for dt_v in last_seen_candidates if dt_v is not None),
        default=None,
    )
    days_since_last_active = (
        max(0, (sh_now.date() - last_seen_utc.astimezone(TZ_SHANGHAI).date()).days)
        if last_seen_utc is not None
        else None
    )

    days_to_exam: int | None = None
    weeks_to_exam: int | None = None
    weekly_target_nodes: int | None = None
    if user.exam_target_date:
        delta_d = (user.exam_target_date - sh_now.date()).days
        if delta_d >= 0:
            days_to_exam = delta_d
            weeks_to_exam = max(1, (delta_d + 6) // 7)
            cur_phase_obj = next(
                (ph for ph in curr["phases"] if ph["phase"] == current_stage["phase"]),
                None,
            )
            rem_nodes = (
                max(1, cur_phase_obj["total_nodes"] - cur_phase_obj["mastered_nodes"])
                if cur_phase_obj
                else 4
            )
            weekly_target_nodes = max(1, min(6, (rem_nodes + weeks_to_exam - 1) // weeks_to_exam))

    # Class enrollment & pending teacher replies (supports 50/50 in-class vs self-study cleanly)
    class_count = int(
        (
            await db.execute(
                select(func.count(ClassMember.id))
                .join(ClassRoom, ClassRoom.id == ClassMember.class_id)
                .where(
                    ClassMember.tenant_id == user.tenant_id,
                    ClassMember.user_id == user.id,
                    ClassRoom.track_code.startswith("oi"),
                )
            )
        ).scalar()
        or 0
    )
    teacher_updates: list[dict[str, Any]] = []
    if class_count > 0:
        cq_rows = (
            await db.execute(
                select(ClassQuestion, ClassRoom.name, KnowledgeNode.title, Problem.title)
                .join(ClassRoom, ClassRoom.id == ClassQuestion.class_id)
                .join(
                    ClassMember,
                    and_(ClassMember.class_id == ClassRoom.id, ClassMember.user_id == ClassQuestion.student_id),
                )
                .outerjoin(KnowledgeNode, KnowledgeNode.id == ClassQuestion.node_id)
                .outerjoin(Problem, Problem.id == ClassQuestion.problem_id)
                .where(
                    ClassQuestion.tenant_id == user.tenant_id,
                    ClassQuestion.student_id == user.id,
                    ClassQuestion.state.in_(["answered", "checking"]),
                )
                .order_by(ClassQuestion.updated_at.desc())
                .limit(3)
            )
        ).all()
        for cq, cname, ntitle, ptitle in cq_rows:
            last_msg = ""
            for m in reversed(cq.messages or []):
                if m.get("role") == "coach" and m.get("text"):
                    last_msg = str(m["text"])[:80]
                    break
            teacher_updates.append({
                "id": cq.id,
                "class_name": cname,
                "topic": ptitle or ntitle or "你的提问",
                "state": cq.state,
                "node_id": cq.node_id,
                "check_problem_id": cq.check_id,
                "reply_preview": last_msg,
                "updated_at": cq.updated_at.isoformat() if cq.updated_at else None,
            })

    # Keyboard warm-up status for young / Phase 0 zero-basis beginners
    kb_passed_count = int(
        (
            await db.execute(
                select(func.count(KeyboardProgress.id)).where(
                    KeyboardProgress.tenant_id == user.tenant_id,
                    KeyboardProgress.user_id == user.id,
                    KeyboardProgress.passed.is_(True),
                )
            )
        ).scalar()
        or 0
    )
    keyboard_ready = {
        "completed_count": kb_passed_count,
        "total_stages": len(KEYBOARD_STAGES),
        "all_passed": kb_passed_count >= len(KEYBOARD_STAGES),
        "suggest_warmup": (
            (age_band in ("early_primary", "upper_primary") or entry_background == "zero")
            and current_stage["phase"] == 0
            and curr["mastered_count"] == 0
            and kb_passed_count < len(KEYBOARD_STAGES)
        ),
    }

    # Stepping-stone mini list of current phase lessons (for early_primary & calm focus)
    active_phase_num = int((target["phase"] if target else current_stage["phase"]) or 0)
    active_phase_obj = next((ph for ph in curr["phases"] if ph["phase"] == active_phase_num), None)
    current_phase_nodes: list[dict[str, Any]] = []
    if active_phase_obj:
        pnodes = active_phase_obj["nodes"]
        focus_idx = next(
            (i for i, nd in enumerate(pnodes) if nd["id"] == (target["id"] if target else curr["current_node_id"])),
            0,
        )
        start_i = max(0, focus_idx - 1)
        for nd in pnodes[start_i : start_i + 4]:
            current_phase_nodes.append({
                "id": nd["id"],
                "code": nd["code"],
                "title": nd["title"],
                "status": nd["status"],
                "unlocked": nd["unlocked"],
                "exempt": nd.get("exempt", False),
                "is_current": nd["id"] == (target["id"] if target else curr["current_node_id"]),
            })

    study_plan = None
    if user.role == "student" and "oi" in normalize_enabled_competitions(user.enabled_competitions):
        study_plan, primary_cta = await today(
            db,
            user,
            all_nodes_flat,
            primary_cta,
            now,
            needs_onboarding,
            days_since_last_active=days_since_last_active,
            weeks_to_exam=weeks_to_exam,
        )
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
            "stage_label": current_stage["title"],
            "assigned_track_code": user.assigned_track_code or user.target_track_code or "oi_csp_j",
            "enabled_competitions": normalize_enabled_competitions(user.enabled_competitions),
            "campus_name": campus_name,
            "expires_at": format_expiry_shanghai(user.expires_at),
            "days_until_expiry": compute_days_until_expiry(user.expires_at),
        },
        "profile": {
            "age_band": age_band,
            "entry_background": entry_background,
            "study_goal_type": study_goal_type,
            "weekly_days": weekly_days,
            "exam_target_date": user.exam_target_date.isoformat() if user.exam_target_date else None,
            "days_to_exam": days_to_exam,
            "weeks_to_exam": weeks_to_exam,
            "weekly_target_nodes": weekly_target_nodes,
            "has_class": class_count > 0,
            "class_count": class_count,
        },
        "weekly_activity": {
            "active_days_this_week": active_days_this_week,
            "weekly_goal_days": weekly_days,
            "days_since_last_active": days_since_last_active,
        },
        "teacher_updates": teacher_updates,
        "keyboard_ready": keyboard_ready,
        "current_phase_nodes": current_phase_nodes,
        "last_quick_placement": pmeta.get("last_quick_placement"),
        "applied_prescription": pmeta.get("prescription"),
        "current_stage": current_stage,
        "radar_5dim": build_5dim_radar(user),
        "today_progress": {
            "solved_today": solved_today,
            "target_daily": {"primary": 1, "senior": 3}.get(user.learning_pace, 2),
            "open_mistakes": open_mistakes,
            "due_reviews": due_reviews,
            "mastered_nodes": curr["mastered_count"],
            "total_nodes": curr["total_nodes"],
        },
        "primary_cta": primary_cta,
        "study_plan": study_plan,
        "needs_onboarding": needs_onboarding,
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


def _apply_student_profile_fields(
    user: User,
    plan: Any,
    *,
    age_band: str | None = None,
    entry_background: str | None = None,
    study_goal_type: str | None = None,
    exam_target_date: date | None = None,
    update_exam_date: bool = False,
    weekly_days: int | None = None,
    reading_mode: str | None = None,
    goal: str | None = None,
    minutes: int | None = None,
    mark_onboarded: bool = False,
) -> None:
    pmeta = dict(plan.profile_meta or {})
    if mark_onboarded:
        pmeta["onboarded"] = True
    if age_band is not None:
        pmeta["age_band"] = age_band
        pace_map = {
            "early_primary": "primary",
            "upper_primary": "primary",
            "junior": "junior",
            "senior": "senior",
        }
        user.learning_pace = pace_map[age_band]
        if reading_mode is None:
            plan.reading_mode = {
                "early_primary": "early",
                "upper_primary": "guided",
                "junior": "standard",
                "senior": "contest" if study_goal_type in ("csp_s", "noip") else "standard",
            }[age_band]
        if minutes is None:
            plan.minutes = 10 if age_band == "early_primary" else (20 if age_band in ("upper_primary", "junior") else 40)
    if entry_background is not None:
        pmeta["entry_background"] = entry_background
    if study_goal_type is not None:
        pmeta["study_goal_type"] = study_goal_type
        goal_track_map = {
            "gesp": "oi_gesp",
            "csp_j": "oi_csp_j",
            "csp_s": "oi_csp_s",
            "noip": "oi_noip",
        }
        if study_goal_type in goal_track_map and (user.assigned_track_code or "") != "oi_cpp_0":
            user.target_track_code = goal_track_map[study_goal_type]
        if goal is None:
            plan.goal = "exam" if study_goal_type in ("gesp", "csp_j", "csp_s", "noip") else "learn"
    if update_exam_date:
        user.exam_target_date = exam_target_date
    if weekly_days is not None:
        pmeta["weekly_days"] = weekly_days
    if reading_mode is not None:
        plan.reading_mode = reading_mode
    if goal is not None:
        plan.goal = goal
    if minutes is not None:
        plan.minutes = minutes
    plan.profile_meta = pmeta


@router.post("/onboarding")
async def complete_student_onboarding(
    payload: StudentOnboardingRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """V6/V8 Onboarding entry: saves age/background/goal profile and routes cleanly."""
    first_node_row = (
        await db.execute(
            select(KnowledgeNode)
            .join(Track, Track.id == KnowledgeNode.track_id)
            .where(
                KnowledgeNode.tenant_id == user.tenant_id,
                KnowledgeNode.is_canonical.is_(True),
                Track.competition == "oi",
            )
            .order_by(KnowledgeNode.phase.asc(), KnowledgeNode.sort_order.asc())
            .limit(1)
        )
    ).scalar_one_or_none()
    first_lesson_id: str | None = None
    if first_node_row is not None:
        first_lesson_id = (
            await db.execute(
                select(Lesson.id)
                .where(Lesson.node_id == first_node_row.id)
                .order_by(Lesson.sort_order.asc())
                .limit(1)
            )
        ).scalar_one_or_none()

    plan = await load_plan(db, user)
    has_rich_profile = any(
        x is not None
        for x in (
            payload.age_band,
            payload.entry_background,
            payload.study_goal_type,
            payload.exam_target_date,
            payload.weekly_days,
            payload.minutes,
        )
    )

    if payload.mode == "zero_basis":
        # The starting-point choice must not erase earlier work on a second click.
        previous_work = await db.scalar(select(UserMastery.node_id).where(
            UserMastery.user_id == user.id, UserMastery.tenant_id == user.tenant_id,
        ).limit(1))
        if previous_work or await db.scalar(select(UserNodeOverride.id).where(
            UserNodeOverride.user_id == user.id
        ).limit(1)):
            if has_rich_profile:
                _apply_student_profile_fields(
                    user,
                    plan,
                    age_band=payload.age_band,
                    entry_background=payload.entry_background or "zero",
                    study_goal_type=payload.study_goal_type,
                    exam_target_date=payload.exam_target_date,
                    update_exam_date="exam_target_date" in payload.model_fields_set,
                    weekly_days=payload.weekly_days,
                    minutes=payload.minutes,
                    mark_onboarded=True,
                )
                db.add(plan)
                await db.commit()
            return {
                "ok": True, "mode": payload.mode, "assigned_track_code": user.assigned_track_code,
                "oi_rating": user.oi_rating, "recommended_route": "/student/learn", "first_node": None,
            }
        user.assigned_track_code = "oi_cpp_0"
        user.target_track_code = "oi_cpp_0"
        user.oi_rating = 600
        user.impl_rating = 600
        user.model_rating = 600
        user.thinking_rating = 600
        user.opt_rating = 600
        user.theory_rating = 600
        if has_rich_profile:
            _apply_student_profile_fields(
                user,
                plan,
                age_band=payload.age_band,
                entry_background=payload.entry_background or "zero",
                study_goal_type=payload.study_goal_type,
                exam_target_date=payload.exam_target_date,
                update_exam_date="exam_target_date" in payload.model_fields_set,
                weekly_days=payload.weekly_days,
                minutes=payload.minutes,
                mark_onboarded=True,
            )
            db.add(plan)
        await db.commit()
        recommended_route = "/student/learn"
    else:
        if has_rich_profile:
            _apply_student_profile_fields(
                user,
                plan,
                age_band=payload.age_band,
                entry_background=payload.entry_background or "cpp_basic",
                study_goal_type=payload.study_goal_type,
                exam_target_date=payload.exam_target_date,
                update_exam_date="exam_target_date" in payload.model_fields_set,
                weekly_days=payload.weekly_days,
                minutes=payload.minutes,
                mark_onboarded=True,
            )
            db.add(plan)
            await db.commit()
        recommended_route = "/student/test?quick=1" if has_rich_profile else "/student/test"

    return {
        "ok": True,
        "mode": payload.mode,
        "assigned_track_code": user.assigned_track_code or user.target_track_code or "oi_csp_j",
        "oi_rating": int(user.oi_rating or 800),
        "recommended_route": recommended_route,
        "first_node": (
            {
                "id": first_node_row.id,
                "code": first_node_row.code,
                "title": first_node_row.title,
                "lesson_id": first_lesson_id,
            }
            if first_node_row is not None
            else None
        ),
    }


@router.patch("/profile")
async def update_student_profile(
    payload: StudentProfileUpdateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Student-owned age band, goal, exam target date, and reading preference sync."""
    plan = await load_plan(db, user)
    _apply_student_profile_fields(
        user,
        plan,
        age_band=payload.age_band,
        entry_background=payload.entry_background,
        study_goal_type=payload.study_goal_type,
        exam_target_date=payload.exam_target_date,
        update_exam_date="exam_target_date" in payload.model_fields_set,
        weekly_days=payload.weekly_days,
        reading_mode=payload.reading_mode,
        goal=payload.goal,
        minutes=payload.minutes,
        mark_onboarded=True,
    )
    db.add(plan)
    await db.commit()
    pmeta = dict(plan.profile_meta or {})
    return {
        "ok": True,
        "age_band": pmeta.get("age_band"),
        "entry_background": pmeta.get("entry_background"),
        "study_goal_type": pmeta.get("study_goal_type"),
        "weekly_days": pmeta.get("weekly_days", 3),
        "exam_target_date": user.exam_target_date.isoformat() if user.exam_target_date else None,
        "learning_pace": user.learning_pace,
        "reading_mode": plan.reading_mode,
        "goal": plan.goal,
        "minutes": plan.minutes,
    }


@router.get("/practice/topics")
async def list_student_practice_topics(
    phase: int | None = Query(default=None, ge=0, le=5),
    node_id: str | None = Query(default=None),
    min_rating: int | None = Query(default=None, ge=0, le=4000),
    max_rating: int | None = Query(default=None, ge=0, le=4000),
    solved: str | None = Query(default=None, max_length=16),
    q: str | None = Query(default=None, max_length=120),
    chinese_only: bool | None = Query(default=None),
    source_series: str | None = Query(default=None, max_length=64),
    quality_tier: str | None = Query(default=None, max_length=8),
    cognitive_level: str | None = Query(default=None, max_length=8),
    multi_solution_only: bool | None = Query(default=None),
    audit_status: str | None = Query(default=None, max_length=24),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """V6/V7 Student Topic Practice Browser: clean non-exam_reserved OI problems with fast indexed filtering."""
    # Compute user's solved problem IDs across BOTH Submission and ExampleAttempt (2 indexed queries)
    sub_agg = (
        await db.execute(
            select(
                Submission.problem_id,
                func.count(Submission.id),
                func.max(Submission.score),
                func.max(Submission.max_score),
            )
            .where(Submission.user_id == user.id, judged_attempt())
            .group_by(Submission.problem_id)
        )
    ).all()
    sub_stats: dict[str, tuple[int, int, int]] = {
        pid: (int(cnt or 0), int(bs or 0), int(ms or 100))
        for pid, cnt, bs, ms in sub_agg
    }
    solved_ids: set[str] = {
        pid for pid, (_, bs, ms) in sub_stats.items() if ms > 0 and bs >= ms
    }

    ex_agg = (
        await db.execute(
            select(
                ExampleAttempt.problem_id,
                func.count(ExampleAttempt.id),
                func.max(ExampleAttempt.score),
                func.max(ExampleAttempt.max_score),
            )
            .where(ExampleAttempt.user_id == user.id, judged_attempt(ExampleAttempt))
            .group_by(ExampleAttempt.problem_id)
        )
    ).all()
    for pid, cnt, bs, ms in ex_agg:
        cur_cnt, cur_bs, cur_ms = sub_stats.get(pid, (0, 0, int(ms or 100)))
        sub_stats[pid] = (cur_cnt + int(cnt or 0), max(cur_bs, int(bs or 0)), max(cur_ms, int(ms or 100)))
        if ms and (bs or 0) >= ms:
            solved_ids.add(pid)

    filters = [Problem.tenant_id == user.tenant_id, *student_practice_filters()]

    if phase is not None:
        filters.append(KnowledgeNode.phase == phase)

    if node_id and node_id.strip():
        raw_nid = node_id.strip()
        resolved_nid = (
            await db.execute(
                select(KnowledgeNode.id).where(
                    KnowledgeNode.tenant_id == user.tenant_id,
                    or_(KnowledgeNode.id == raw_nid, KnowledgeNode.code == raw_nid),
                )
            )
        ).scalar_one_or_none()
        if resolved_nid is None:
            return {"items": [], "total": 0, "limit": limit, "offset": offset}
        pkn_pids = (
            await db.execute(
                select(ProblemKnowledgeNode.problem_id).where(
                    ProblemKnowledgeNode.tenant_id == user.tenant_id,
                    ProblemKnowledgeNode.node_id == resolved_nid,
                )
            )
        ).scalars().all()
        if pkn_pids:
            filters.append(or_(Problem.node_id == resolved_nid, Problem.id.in_(pkn_pids)))
        else:
            filters.append(Problem.node_id == resolved_nid)

    if min_rating is not None:
        filters.append(Problem.difficulty_rating >= min_rating)
    if max_rating is not None:
        filters.append(Problem.difficulty_rating <= max_rating)

    solved_norm = (solved or "").strip().lower()
    if solved_norm in ("solved", "true", "1", "yes"):
        if not solved_ids:
            return {"items": [], "total": 0, "limit": limit, "offset": offset}
        filters.append(Problem.id.in_(list(solved_ids)))
    elif solved_norm in ("unsolved", "false", "0", "no"):
        if solved_ids:
            filters.append(~Problem.id.in_(list(solved_ids)))

    if q and q.strip():
        like = f"%{q.strip()}%"
        filters.append(or_(Problem.title.ilike(like), Problem.pid.ilike(like), Problem.slug.ilike(like)))

    if source_series and source_series.strip():
        filters.append(func.lower(Problem.source_series) == source_series.strip().lower())
    if quality_tier and quality_tier.strip():
        filters.append(func.upper(Problem.quality_tier) == quality_tier.strip().upper())
    if cognitive_level and cognitive_level.strip():
        filters.append(func.upper(Problem.cognitive_level) == cognitive_level.strip().upper())
    if audit_status and audit_status.strip():
        filters.append(Problem.audit_status == audit_status.strip().lower())
    if multi_solution_only:
        multi_sol_subq = (
            select(ProblemSolution.problem_id)
            .where(ProblemSolution.tenant_id == user.tenant_id)
            .group_by(ProblemSolution.problem_id)
            .having(func.count(ProblemSolution.id) >= 2)
        )
        filters.append(Problem.id.in_(multi_sol_subq))
    if chinese_only:
        dialect_name = db.bind.dialect.name if db.bind is not None else ""
        if dialect_name == "postgresql":
            filters.append(
                or_(
                    Problem.title.op("~")("[\u4e00-\u9fff]"),
                    Problem.content_md.op("~")("[\u4e00-\u9fff]"),
                )
            )
        else:
            cjk_re = re.compile(r"[\u4e00-\u9fff]")
            cjk_rows = (
                await db.execute(
                    select(Problem.id, Problem.title, Problem.content_md).where(
                        Problem.tenant_id == user.tenant_id,
                        Problem.competition == "oi",
                        Problem.is_archived.is_(False),
                    )
                )
            ).all()
            cjk_ids = [
                pid for pid, ttl, md in cjk_rows if cjk_re.search(f"{ttl or ''} {md or ''}")
            ]
            if not cjk_ids:
                return {"items": [], "total": 0, "limit": limit, "offset": offset}
            filters.append(Problem.id.in_(cjk_ids))

    total = int(
        (
            await db.execute(
                select(func.count(Problem.id))
                .join(KnowledgeNode, KnowledgeNode.id == Problem.node_id)
                .where(*filters)
            )
        ).scalar()
        or 0
    )

    rows = (
        await db.execute(
            select(
                Problem.id,
                Problem.slug,
                Problem.pid,
                Problem.title,
                Problem.kind,
                Problem.difficulty,
                Problem.difficulty_rating,
                Problem.cognitive_level,
                Problem.quality_tier,
                Problem.source_series,
                Problem.audit_status,
                Problem.tags,
                Problem.node_id,
                KnowledgeNode.phase,
                KnowledgeNode.code.label("node_code"),
                KnowledgeNode.title.label("node_title"),
            )
            .join(KnowledgeNode, KnowledgeNode.id == Problem.node_id)
            .where(*filters)
            .order_by(
                KnowledgeNode.phase.asc(),
                quality_tier_sort_expr(),
                source_series_sort_expr(),
                Problem.difficulty_rating.asc(),
                Problem.pid.asc(),
            )
            .offset(offset)
            .limit(limit)
        )
    ).all()

    page_pids = [r.id for r in rows]
    sol_counts: dict[str, int] = {}
    if page_pids:
        sc_rows = (
            await db.execute(
                select(ProblemSolution.problem_id, func.count(ProblemSolution.id))
                .where(ProblemSolution.problem_id.in_(page_pids))
                .group_by(ProblemSolution.problem_id)
            )
        ).all()
        sol_counts = {pid: int(cnt or 0) for pid, cnt in sc_rows}

    return {
        "items": [
            {
                "id": r.id,
                "slug": r.slug,
                "pid": r.pid,
                "title": r.title,
                "kind": r.kind,
                "difficulty": int(r.difficulty or 2),
                "difficulty_rating": int(r.difficulty_rating or 1000),
                "cognitive_level": r.cognitive_level or "T2",
                "quality_tier": r.quality_tier or "A",
                "source_series": r.source_series or "original",
                "audit_status": r.audit_status or "unreviewed",
                "solution_count": sol_counts.get(r.id, 0),
                "phase": int(r.phase or 0),
                "node_id": r.node_id,
                "node_code": r.node_code,
                "node_title": r.node_title,
                "tags": r.tags or [],
                "solved": r.id in solved_ids,
                "best_score": sub_stats[r.id][1] if r.id in sub_stats else 0,
                "attempts": sub_stats[r.id][0] if r.id in sub_stats else 0,
            }
            for r in rows
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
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
