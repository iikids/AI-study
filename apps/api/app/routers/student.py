from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.entities import (
    Bootcamp,
    BootcampDailyPlan,
    BootcampMember,
    Campus,
    DiagnosticSession,
    ExampleAttempt,
    KeyboardProgress,
    KnowledgeNode,
    Lesson,
    LessonCompletion,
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
from app.schemas.api import KeyboardProgressRequest, StudentOnboardingRequest
from app.services.adaptive_engine import (
    build_5dim_radar,
    compute_stage_from_profile_and_mastery,
    stage_label_for_rating,
)
from app.services.bootcamp_service import get_benchmark
from app.services.exam_score_estimator import estimate_student_exam_readiness
from app.services.problem_sources import VERIFIED_AUDIT_STATUSES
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
        f"本阶段已绿 {current_stage['core_green_count']}/{current_stage['core_total_count']} 节，"
        f"达 75% + 过阶段考即晋级下一阶段"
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
        (not has_diagnostic)
        and (not mastery_map)
        and (not has_lesson_completion)
        and ((user.assigned_track_code or "") != "oi_cpp_0")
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
    elif due_reviews > 0:
        primary_cta = {
            "step": "复刷",
            "title": f"先清 {due_reviews} 道到期错题",
            "subtitle": "按艾宾浩斯遗忘曲线已到最佳复习窗口，先攻克错题再推新课效果翻倍",
            "route": "/student/practice?tab=mistakes",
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


@router.post("/onboarding")
async def complete_student_onboarding(
    payload: StudentOnboardingRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """V6 Onboarding entry: zero_basis -> oi_cpp_0 (rating 600) + Lesson 1; experienced -> diagnostic test."""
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

    if payload.mode == "zero_basis":
        user.assigned_track_code = "oi_cpp_0"
        user.target_track_code = "oi_cpp_0"
        user.oi_rating = 600
        user.impl_rating = 600
        user.model_rating = 600
        user.thinking_rating = 600
        user.opt_rating = 600
        user.theory_rating = 600
        await db.commit()
        recommended_route = "/student/learn"
    else:
        recommended_route = "/student/test"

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
            .where(Submission.user_id == user.id)
            .group_by(Submission.problem_id)
        )
    ).all()
    sub_stats: dict[str, tuple[int, int, int]] = {
        pid: (int(cnt or 0), int(bs or 0), int(ms or 100))
        for pid, cnt, bs, ms in sub_agg
    }
    solved_ids: set[str] = {
        pid for pid, (_, bs, ms) in sub_stats.items() if ms > 0 and bs >= int(ms * 0.8)
    }

    ex_agg = (
        await db.execute(
            select(
                ExampleAttempt.problem_id,
                func.count(ExampleAttempt.id),
                func.max(ExampleAttempt.score),
                func.max(ExampleAttempt.max_score),
            )
            .where(ExampleAttempt.user_id == user.id)
            .group_by(ExampleAttempt.problem_id)
        )
    ).all()
    for pid, cnt, bs, ms in ex_agg:
        cur_cnt, cur_bs, cur_ms = sub_stats.get(pid, (0, 0, int(ms or 100)))
        sub_stats[pid] = (cur_cnt + int(cnt or 0), max(cur_bs, int(bs or 0)), max(cur_ms, int(ms or 100)))
        if ms and (bs or 0) >= int(ms * 0.8):
            solved_ids.add(pid)

    filters = [
        Problem.tenant_id == user.tenant_id,
        Problem.competition == "oi",
        Problem.is_archived.is_(False),
        Problem.copyright_status == "clean",
        Problem.audit_status.in_(VERIFIED_AUDIT_STATUSES),
        ~cast(Problem.usage_pools, String).ilike('%"exam_reserved"%'),
    ]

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
