from __future__ import annotations

import asyncio
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.core.cache import cache
from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import get_current_user
from app.models.entities import (
    ExampleAttempt,
    GoalTrackNode,
    KnowledgeEdge,
    KnowledgeNode,
    Lesson,
    LessonCompletion,
    Problem,
    ProblemKnowledgeNode,
    Submission,
    Track,
    User,
    UserMastery,
    UserNodeOverride,
)
from app.routers.problems import DEFAULT_CPP_STARTER, DEFAULT_PY_STARTER
from app.schemas.api import (
    ExampleHintRequest,
    ExampleRunRequest,
    ExampleSubmitRequest,
    QuickCheckSubmitRequest,
    RunCodeRequest,
)
from app.services.adaptive_engine import build_track_graph_for_user, mastery_status
from app.services.ai_gateway import is_user_exam_locked
from app.services.cpp_error_translator import (
    generate_targeted_example_hint,
    translate_cpp_error,
)
from app.services.exam_score_estimator import get_node_exam_value_meta
from app.services.hydro_parser import (
    extract_samples_from_md,
    needs_legacy_html_cleanup,
    normalize_legacy_html_md,
)
from app.services.judge_client import judge_client
from app.services.oi_lessons import demonstrations, student_title
from app.services.normalizers import (
    DRILL_TIER_LABELS,
    grade_quick_checks,
    normalize_six_part_analysis,
    public_quick_checks,
    quick_check_pass_required,
)
from app.services.lesson_practice import PracticeAnswer, check_exam, practice, record_quiz
from app.services.learning_evidence import independent_node_ids
from app.services.practice_rules import NON_ATTEMPT_VERDICTS, judged_attempt, student_practice_filters
from app.services.pptx_generator import generate_pptx_from_slides
from app.services.v3_helpers import build_curriculum_68, quality_tier_sort_expr
from app.services.v53_reference_service import (
    load_chapter_summaries,
    load_template_cheatsheet,
)

router = APIRouter(tags=["tracks"])


@router.get("/curriculum/68-nodes")
async def get_curriculum_68_alias(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Unified 68-node curriculum tree with V5.2 stage benchmarks & exam-value badges."""
    return await build_curriculum_68(
        db,
        tenant_id=user.tenant_id,
        user=user,
        include_teacher_meta=(user.role in ("coach", "content_author", "super_admin")),
    )


@router.get("/curriculum/chapter-summaries")
async def get_curriculum_chapter_summaries(
    phase: int | None = Query(default=None, ge=0, le=5),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """V5.3 read-only 6-chapter authoritative summaries (blocked for students during active mock exams)."""
    if user.role == "student":
        locked, _ = await is_user_exam_locked(db, user)
        if locked:
            raise AppError(403, "考试进行中，模板速查与章节总结已锁定禁用", "EXAM_LOCKED")
    return load_chapter_summaries(phase=phase)


@router.get("/curriculum/templates")
async def get_curriculum_templates(
    phase: int | None = Query(default=None, ge=0, le=5),
    category: str | None = Query(default=None, max_length=64),
    q: str | None = Query(default=None, max_length=120),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """V5.3 read-only 68-node C++17 template cheatsheet (blocked for students during active mock exams)."""
    if user.role == "student":
        locked, _ = await is_user_exam_locked(db, user)
        if locked:
            raise AppError(403, "考试进行中，模板速查与章节总结已锁定禁用", "EXAM_LOCKED")
    return load_template_cheatsheet(phase=phase, category=category, q=q)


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

        gtn_counts: dict[str, int] = {}
        direct_counts: dict[str, int] = {}
        if track_ids:
            g_rows = (
                await db.execute(
                    select(GoalTrackNode.track_id, func.count(GoalTrackNode.id))
                    .where(GoalTrackNode.track_id.in_(track_ids))
                    .group_by(GoalTrackNode.track_id)
                )
            ).all()
            gtn_counts = {tid: int(cnt) for tid, cnt in g_rows}

            d_rows = (
                await db.execute(
                    select(KnowledgeNode.track_id, func.count(KnowledgeNode.id))
                    .where(KnowledgeNode.track_id.in_(track_ids))
                    .group_by(KnowledgeNode.track_id)
                )
            ).all()
            direct_counts = {tid: int(cnt) for tid, cnt in d_rows}

        static_tracks = [
            {
                "id": t.id,
                "code": t.code,
                "name": t.name,
                "competition": t.competition,
                "stage": t.stage,
                "description": t.description,
                "sort_order": t.sort_order,
                "uses_goal_view": gtn_counts.get(t.id, 0) > 0,
                "node_count": gtn_counts.get(t.id, 0) or direct_counts.get(t.id, 0),
            }
            for t in tracks
        ]
        await cache.set_json(cache_key, static_tracks, ttl=300)

    # Single batched aggregation per track sharing canonical UserMastery (ZERO N+1)
    gtn_track_ids = [t["id"] for t in static_tracks if t.get("uses_goal_view")]
    direct_track_ids = [t["id"] for t in static_tracks if not t.get("uses_goal_view")]
    mastery_sums: dict[str, float] = {}

    if gtn_track_ids:
        m_rows = (
            await db.execute(
                select(GoalTrackNode.track_id, func.sum(UserMastery.mastery_score))
                .join(UserMastery, UserMastery.node_id == GoalTrackNode.node_id)
                .where(GoalTrackNode.track_id.in_(gtn_track_ids), UserMastery.user_id == user.id)
                .group_by(GoalTrackNode.track_id)
            )
        ).all()
        for tid, total in m_rows:
            mastery_sums[tid] = float(total or 0.0)

    if direct_track_ids:
        m_rows = (
            await db.execute(
                select(KnowledgeNode.track_id, func.sum(UserMastery.mastery_score))
                .join(UserMastery, UserMastery.node_id == KnowledgeNode.id)
                .where(KnowledgeNode.track_id.in_(direct_track_ids), UserMastery.user_id == user.id)
                .group_by(KnowledgeNode.track_id)
            )
        ).all()
        for tid, total in m_rows:
            mastery_sums[tid] = float(total or 0.0)

    result = []
    for t in static_tracks:
        nc = int(t["node_count"])
        avg = round(mastery_sums.get(t["id"], 0.0) / nc, 1) if nc > 0 else 0.0
        item = {k: v for k, v in t.items() if k != "uses_goal_view"}
        item["mastery_avg"] = avg
        result.append(item)
    return result


@router.get("/tracks/{track_code}/graph")
async def get_track_graph(
    track_code: str,
    gesp_level: int | None = Query(default=None, ge=1, le=8),
    phase: int | None = Query(default=None, ge=0, le=5),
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
    return await build_track_graph_for_user(db, user, track, gesp_level=gesp_level, phase=phase)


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
            .where(
                KnowledgeNode.tenant_id == user.tenant_id,
                or_(KnowledgeNode.id == node_id, KnowledgeNode.code == node_id),
            )
        )
    ).scalar_one_or_none()
    if node is None:
        raise AppError(404, "未找到该知识点", "NOT_FOUND")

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

    override_rows = (
        await db.execute(
            select(UserNodeOverride).where(
                UserNodeOverride.user_id == user.id,
                UserNodeOverride.node_id.in_(all_node_ids),
            )
        )
    ).scalars().all()
    override_map = {o.node_id: o.override_type for o in override_rows}

    lessons = (
        await db.execute(
            select(Lesson).where(Lesson.node_id == node.id).order_by(Lesson.sort_order)
        )
    ).scalars().all()
    comp_rows = (
        await db.execute(
            select(LessonCompletion).where(
                LessonCompletion.user_id == user.id,
                LessonCompletion.lesson_id.in_([ls.id for ls in lessons]),
            )
        )
    ).scalars().all() if lessons else []
    comp_map = {c.lesson_id: c for c in comp_rows}

    student_oi = user.role == "student" and node.track.competition == "oi"
    # Include problems linked via M2M ProblemKnowledgeNode OR direct Problem.node_id
    pkn_rows = (
        await db.execute(
            select(ProblemKnowledgeNode.problem_id, ProblemKnowledgeNode.role).where(
                ProblemKnowledgeNode.node_id == node.id
            )
        )
    ).all()
    pkn_role_map = {pid: role for pid, role in pkn_rows}
    p_cond = (Problem.node_id == node.id) | (Problem.id.in_(list(pkn_role_map.keys()))) if pkn_role_map else (Problem.node_id == node.id)
    problems = (
        await db.execute(
            select(Problem)
            .where(
                Problem.tenant_id == user.tenant_id,
                p_cond,
                Problem.is_archived.is_(False),
                Problem.copyright_status == "clean",
                *(student_practice_filters() if student_oi else []),
            )
            .order_by(quality_tier_sort_expr(), Problem.difficulty_rating.asc(), Problem.pid)
            .limit(40)
        )
    ).scalars().all()
    problems = [p for p in problems if "exam_reserved" not in (p.usage_pools or [])]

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

    prereq_completed_nids: set[str] = set()
    if prereq_ids:
        p_comp_rows = (
            await db.execute(
                select(Lesson.node_id)
                .join(LessonCompletion, LessonCompletion.lesson_id == Lesson.id)
                .where(
                    Lesson.node_id.in_(prereq_ids),
                    LessonCompletion.user_id == user.id,
                    *([LessonCompletion.quick_check_passed.is_(True)] if node.track.competition == "oi" else []),
                )
            )
        ).scalars().all()
        prereq_completed_nids = set(p_comp_rows)

    cur_m = mastery_map.get(node.id)
    cur_score = round(float(cur_m.mastery_score), 1) if cur_m else 0.0
    cur_attempts = int(cur_m.attempts_count) if cur_m else 0
    independent = await independent_node_ids(db, user) if node.is_canonical else set()
    unlocked = (node.id in override_map) or all(
        (pid in override_map)
        or (mastery_map.get(pid) is not None and mastery_map[pid].mastery_score >= (55.0 if pid in independent else 80.0 if node.track.competition == "oi" else 40.0))
        or (pid in prereq_completed_nids)
        for pid in prereq_ids
    )

    return {
        "node": {
            "id": node.id,
            "code": node.code,
            "title": node.title,
            "phase": int(node.phase or 0),
            "gesp_level": node.gesp_level,
            "estimated_hours": float(node.estimated_hours or 2.5),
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
            "unlock_source": override_map.get(node.id) or ("normal" if unlocked else None),
            "auto_skipped": cur_score >= 80.0,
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
                "has_slides": bool(ls.slides_md),
                "completed": ls.id in comp_map,
                "quick_check_passed": bool(comp_map[ls.id].quick_check_passed) if ls.id in comp_map else False,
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
                "role": pkn_role_map.get(p.id, "practice"),
                "difficulty": p.difficulty,
                "difficulty_rating": int(p.difficulty_rating or 1000),
                "cognitive_level": p.cognitive_level,
                "quality_tier": p.quality_tier,
                "source_series": p.source_series,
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
            select(LessonCompletion).where(
                LessonCompletion.user_id == user.id,
                LessonCompletion.lesson_id == lesson.id,
            )
        )
    ).scalar_one_or_none()

    student_oi = user.role == "student" and lesson.node.track.competition == "oi"
    # Load golden S/A examples linked to this node (ordered by V5.2 sort_order, quality_tier, rating; never exam_reserved!)
    ex_pkn_rows = (
        await db.execute(
            select(
                ProblemKnowledgeNode.problem_id,
                ProblemKnowledgeNode.drill_tier,
                ProblemKnowledgeNode.sort_order,
            )
            .where(
                ProblemKnowledgeNode.node_id == lesson.node_id,
                ProblemKnowledgeNode.role == "example",
            )
            .order_by(ProblemKnowledgeNode.sort_order.asc())
        )
    ).all()
    ex_pids = [pid for pid, _, _ in ex_pkn_rows]
    ex_tier_map: dict[str, str | None] = {pid: tier for pid, tier, _ in ex_pkn_rows}
    ex_sort_map: dict[str, int] = {pid: int(so or 0) for pid, _, so in ex_pkn_rows}

    example_problems = (
        await db.execute(
            select(Problem)
            .options(selectinload(Problem.solutions))
            .where(
                Problem.tenant_id == user.tenant_id,
                Problem.is_archived.is_(False),
                Problem.copyright_status == "clean",
                *(student_practice_filters() if student_oi else []),
                *([Problem.kind == "oi_code"] if student_oi else []),
                or_(Problem.id.in_(ex_pids), (Problem.node_id == lesson.node_id)
                    & cast(Problem.usage_pools, String).ilike('%"example"%')),
            )
            .order_by(quality_tier_sort_expr(), Problem.difficulty_rating.asc())
            .limit(10)
        )
    ).scalars().unique().all()
    tier_rank = {"S": 0, "A": 1, "B": 2}
    example_problems = [p for p in example_problems if "exam_reserved" not in (p.usage_pools or [])]
    example_problems.sort(
        key=lambda p: (
            (0, ex_sort_map[p.id])
            if (p.id in ex_sort_map and ex_sort_map[p.id] > 0)
            else ((1, 0) if p.id in ex_sort_map else (2, 0)),
            tier_rank.get(p.quality_tier, 3),
            int(p.difficulty_rating or 1000),
            p.pid,
        )
    )
    example_problems = example_problems[:6]

    linked_pids = (
        await db.execute(
            select(ProblemKnowledgeNode.problem_id).where(
                ProblemKnowledgeNode.node_id == lesson.node_id
            )
        )
    ).scalars().all()
    p_cond = (Problem.node_id == lesson.node_id) | (Problem.id.in_(linked_pids)) if linked_pids else (Problem.node_id == lesson.node_id)
    problems = (
        await db.execute(
            select(Problem)
            .where(
                Problem.tenant_id == user.tenant_id,
                p_cond,
                Problem.is_archived.is_(False),
                Problem.copyright_status == "clean",
                *(student_practice_filters() if student_oi else []),
            )
            .order_by(Problem.difficulty_rating.asc(), Problem.pid)
            .limit(12)
        )
    ).scalars().all()
    problems = [p for p in problems if "exam_reserved" not in (p.usage_pools or [])]

    # Batch-fetch student's ExampleAttempt records for this lesson (ZERO N+1!)
    ex_ids = [ex.id for ex in example_problems]
    attempts_by_prob: dict[str, list[ExampleAttempt]] = defaultdict(list)
    if ex_ids:
        att_rows = (
            await db.execute(
                select(ExampleAttempt)
                .where(
                    ExampleAttempt.user_id == user.id,
                    ExampleAttempt.lesson_id == lesson.id,
                    ExampleAttempt.problem_id.in_(ex_ids),
                    judged_attempt(ExampleAttempt),
                )
                .order_by(ExampleAttempt.created_at.desc())
            )
        ).scalars().all()
        for a in att_rows:
            attempts_by_prob[a.problem_id].append(a)

    # Also check prior AC submissions on example problems
    all_check_pids = list({*[p.id for p in problems], *ex_ids})
    solved_map: set[str] = set()
    if all_check_pids:
        sub_rows = (
            await db.execute(
                select(Submission.problem_id, func.max(Submission.score), func.max(Submission.max_score))
                .where(
                    Submission.user_id == user.id,
                    Submission.problem_id.in_(all_check_pids),
                    judged_attempt(),
                )
                .group_by(Submission.problem_id)
            )
        ).all()
        for pid, bs, ms in sub_rows:
            if ms and (bs or 0) >= (ms if student_oi else int(ms * 0.8)):
                solved_map.add(pid)

    is_staff = user.role in ("coach", "content_author", "super_admin")

    def _serialize_example_solutions(ex: Problem, *, unlocked: bool) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for sol in ex.solutions or []:
            if student_oi and not sol.is_verified:
                continue
            item: dict[str, Any] = {
                "id": sol.id,
                "approach_name": sol.approach_name,
                "time_complexity": sol.time_complexity,
                "space_complexity": sol.space_complexity,
                "target_stage": sol.target_stage,
                "required_node_ids": sol.required_node_ids or [],
                "is_verified": sol.is_verified,
            }
            if unlocked:
                item["six_part_analysis"] = normalize_six_part_analysis(sol.six_part_analysis)
                item["std_code"] = sol.std_code
            out.append(item)
        return out

    examples_out: list[dict[str, Any]] = []
    for ex_idx, ex in enumerate(example_problems):
        atts = attempts_by_prob.get(ex.id, [])
        att_cnt = len(atts)
        ex_passed = (ex.id in solved_map) or any(
            a.verdict in ("AC", "PASS") and a.score >= a.max_score
            for a in atts
        )
        unlocked = is_staff or att_cnt >= 1 or ex_passed
        latest_att = atts[0] if atts else None
        starter = dict(ex.starter_code or {})
        starter.setdefault("cpp17", DEFAULT_CPP_STARTER)
        starter.setdefault("python3", DEFAULT_PY_STARTER)
        d_tier = ex_tier_map.get(ex.id)
        ex_content = (
            normalize_legacy_html_md(ex.content_md)
            if needs_legacy_html_cleanup(ex.content_md)
            else (ex.content_md or "")
        )
        ex_samples = list(ex.samples or [])
        if not ex_samples and ex_content:
            ex_samples = extract_samples_from_md(ex_content)
        examples_out.append(
            {
                "id": ex.id,
                "pid": ex.pid,
                "slug": ex.slug,
                "title": ex.title,
                "difficulty_rating": int(ex.difficulty_rating or 1000),
                "cognitive_level": ex.cognitive_level,
                "source_series": ex.source_series,
                "quality_tier": ex.quality_tier,
                "drill_tier": d_tier,
                "drill_tier_label": DRILL_TIER_LABELS.get(d_tier, "核心实战") if d_tier else None,
                "sort_order": int(ex_sort_map.get(ex.id) or (ex_idx + 1)),
                "content_md": ex_content,
                "samples": ex_samples,
                "time_limit_ms": ex.time_limit_ms,
                "memory_limit_mb": ex.memory_limit_mb,
                "starter_code": starter,
                "attempts_count": att_cnt,
                "passed": ex_passed,
                "solution_unlocked": unlocked,
                "latest_attempt": (
                    {
                        "id": latest_att.id,
                        "language": latest_att.language,
                        "code": latest_att.code,
                        "verdict": latest_att.verdict,
                        "score": latest_att.score,
                        "max_score": latest_att.max_score,
                        "friendly_error": latest_att.friendly_error,
                        "ai_error_hint": latest_att.ai_error_hint,
                        "created_at": latest_att.created_at.isoformat(),
                    }
                    if latest_att is not None
                    else None
                ),
                "solutions": _serialize_example_solutions(ex, unlocked=unlocked),
            }
        )

    upload_root = Path(get_settings().UPLOAD_ROOT).resolve()
    node_code = lesson.node.code if lesson.node else ""
    code_pptx_exists = bool(node_code and (upload_root / "pptx" / f"{node_code}.pptx").exists())
    has_rich_slides = bool(isinstance(lesson.slides_json, dict) and lesson.slides_json.get("slides"))
    has_vibe_video = bool(isinstance(lesson.vibe_script_json, dict) and lesson.vibe_script_json.get("scenes"))
    has_pptx = (
        code_pptx_exists
        or bool(lesson.pptx_path and Path(lesson.pptx_path).exists())
        or has_rich_slides
        or bool(lesson.slides_md)
    )
    exam_value_meta = get_node_exam_value_meta(
        node_code,
        phase=int(lesson.node.phase or 0) if lesson.node else 0,
        gesp_level=lesson.node.gesp_level if lesson.node else None,
        exam_weight=int(lesson.node.exam_weight or 75) if lesson.node else 75,
        db_override=lesson.exam_value_meta,
    )
    knowledge_md = lesson.knowledge_md or lesson.content_md
    pub_qcs = public_quick_checks(lesson.quick_checks)
    qc_total = len(pub_qcs)
    qc_pass_required = quick_check_pass_required(qc_total)
    return {
        "id": lesson.id,
        "node_id": lesson.node_id,
        "node_code": node_code,
        "node_title": student_title(lesson.node.title) if lesson.node else "",
        "phase": int(lesson.node.phase or 0) if lesson.node else 0,
        "track_code": lesson.node.track.code if lesson.node and lesson.node.track else "",
        "competition": lesson.node.track.competition if lesson.node and lesson.node.track else "oi",
        "title": student_title(lesson.title) if student_oi else lesson.title,
        "content_md": lesson.content_md or knowledge_md,
        "story_md": lesson.story_md or "",
        "knowledge_md": knowledge_md,
        "walkthrough": demonstrations(get_settings().resolved_shared_specs_dir).get(node_code)
        if lesson.node.track.competition == "oi" else None,
        "slides_md": lesson.slides_md or "",
        "slides_json": lesson.slides_json,
        "vibe_script_json": lesson.vibe_script_json,
        "vibe_audio_url": lesson.vibe_audio_url,
        "vibe_duration_ms": int(lesson.vibe_duration_ms or 0),
        "exam_value_meta": exam_value_meta,
        "has_vibe_video": has_vibe_video,
        "has_rich_slides": has_rich_slides,
        "has_pptx": has_pptx,
        "pptx_download_url": f"/api/v1/lessons/{lesson.id}/pptx" if has_pptx else None,
        "quick_checks": pub_qcs,
        "quick_check_total": qc_total,
        "quick_check_pass_required": qc_pass_required,
        "quick_check_passed": bool(comp.quick_check_passed) if comp else False,
        "interactive_blocks": lesson.interactive_blocks or [],
        "video_url": lesson.video_url,
        "estimated_minutes": lesson.estimated_minutes,
        "completed": comp is not None,
        "examples": examples_out,
        "linked_problems": [
            {
                "id": p.id,
                "pid": p.pid,
                "title": p.title,
                "kind": p.kind,
                "difficulty": p.difficulty,
                "difficulty_rating": int(p.difficulty_rating or 1000),
                "cognitive_level": p.cognitive_level,
                "quality_tier": p.quality_tier,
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
                quick_check_passed=not bool(lesson.quick_checks),
            )
        )

    # Reading a lesson does not prove a skill. Keep the bookmark separate from mastery.
    score = await db.scalar(select(UserMastery.mastery_score).where(
        UserMastery.user_id == user.id, UserMastery.node_id == lesson.node_id
    ))
    await db.commit()
    return {
        "ok": True,
        "node_id": lesson.node_id,
        "mastery_score": round(float(score or 0), 1),
    }


@router.post("/lessons/{lesson_id}/quick-check")
async def submit_lesson_quick_check(
    lesson_id: str,
    payload: QuickCheckSubmitRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    lesson = (
        await db.execute(
            select(Lesson).options(joinedload(Lesson.node).joinedload(KnowledgeNode.track))
            .where(Lesson.id == lesson_id, Lesson.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if lesson is None:
        raise AppError(404, "未找到该精学课件", "NOT_FOUND")

    graded = grade_quick_checks(lesson.quick_checks, payload.answers)
    if user.role == "student" and lesson.node.track.competition == "oi":
        await check_exam(db, user)
        await record_quiz(db, user, lesson, graded)
    mastery = await db.scalar(select(UserMastery).where(
        UserMastery.user_id == user.id, UserMastery.node_id == lesson.node_id
    ))
    if graded["passed"]:
        comp = await db.scalar(select(LessonCompletion).where(
            LessonCompletion.user_id == user.id, LessonCompletion.lesson_id == lesson.id
        ))
        if comp is None:
            comp = LessonCompletion(tenant_id=user.tenant_id, user_id=user.id, lesson_id=lesson.id)
            db.add(comp)
        comp.quick_check_score = max(comp.quick_check_score or 0, graded["score"])
        comp.quick_check_passed = True
        if mastery is None:
            mastery = UserMastery(
                tenant_id=user.tenant_id, user_id=user.id, node_id=lesson.node_id,
                mastery_score=45.0, confidence=0.3, attempts_count=1, correct_count=1,
                updated_at=datetime.now(timezone.utc),
            )
            db.add(mastery)
        elif mastery.mastery_score < 45.0:
            mastery.mastery_score = 45.0
            mastery.updated_at = datetime.now(timezone.utc)
    await db.commit()
    return {
        **graded,
        "unlocked_practice": graded["passed"],
        "mastery_score": round(float(mastery.mastery_score), 1) if mastery else 0.0,
    }



@router.get("/lessons/{lesson_id}/practice")
async def lesson_practice_status(
    lesson_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await practice(db, user, lesson_id)


@router.post("/lessons/{lesson_id}/practice/start")
async def start_lesson_practice(
    lesson_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await practice(db, user, lesson_id, start=True)


@router.post("/lessons/{lesson_id}/practice/answer")
async def answer_lesson_practice(
    lesson_id: str,
    payload: PracticeAnswer,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await practice(db, user, lesson_id, answer=payload)


def _slides_json_to_fallback_md(slides_json: dict[str, Any] | None) -> str:
    if not isinstance(slides_json, dict) or not slides_json.get("slides"):
        return ""
    chunks: list[str] = []
    for sl in slides_json.get("slides") or []:
        if not isinstance(sl, dict):
            continue
        title = str(sl.get("title") or sl.get("heading") or "课堂幻灯片")
        lines = [f"## {title}"]
        if sl.get("subtitle"):
            lines.append(f"- {sl['subtitle']}")
        for b in sl.get("bullets") or sl.get("points") or []:
            lines.append(f"- {b}")
        if sl.get("code"):
            lines.append(f"```cpp\n{sl['code']}\n```")
        chunks.append("\n".join(lines))
    return "\n\n---\n\n".join(chunks)


@router.get("/lessons/{lesson_id}/pptx")
async def download_lesson_pptx(
    lesson_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    lesson = (
        await db.execute(
            select(Lesson)
            .options(joinedload(Lesson.node))
            .where(Lesson.id == lesson_id, Lesson.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if lesson is None:
        raise AppError(404, "未找到该精学课件", "NOT_FOUND")

    upload_root = Path(get_settings().UPLOAD_ROOT).resolve()
    node_code = lesson.node.code if lesson.node else ""
    target_path: Path | None = None

    # 1. Prefer V5.2 PptxGenJS native editable deck synced to /data/uploads/pptx/{node_code}.pptx
    if node_code:
        v5_cand = (upload_root / "pptx" / f"{node_code}.pptx").resolve()
        try:
            v5_cand.relative_to(upload_root)
            if v5_cand.exists() and v5_cand.is_file():
                target_path = v5_cand
        except ValueError:
            target_path = None

    # 2. Next check explicit lesson.pptx_path
    if target_path is None and lesson.pptx_path:
        cand = Path(lesson.pptx_path).resolve()
        try:
            cand.relative_to(upload_root)
            if cand.exists() and cand.is_file():
                target_path = cand
        except ValueError:
            target_path = None

    # 3. Fallback on-demand python-pptx build
    if target_path is None:
        slides_src = (
            lesson.slides_md
            or _slides_json_to_fallback_md(lesson.slides_json)
            or lesson.knowledge_md
            or lesson.content_md
        )
        if not slides_src:
            raise AppError(404, "该课件暂无可导出的 PPT 内容", "NOT_FOUND")
        out_dir = upload_root / "pptx"
        target_path = (out_dir / f"{lesson.id}.pptx").resolve()
        await asyncio.to_thread(generate_pptx_from_slides, slides_src, lesson.title, target_path)
        lesson.pptx_path = str(target_path)
        await db.commit()

    return FileResponse(
        path=str(target_path),
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        filename=f"{node_code or lesson.id}.pptx",
    )


async def _lesson_example(db: AsyncSession, user: User, lesson: Lesson, problem_id: str) -> Problem:
    filters = []
    if user.role == "student":
        filters = [
            *student_practice_filters(),
            Problem.kind == "oi_code",
            or_(
                (Problem.node_id == lesson.node_id) & cast(Problem.usage_pools, String).ilike('%"example"%'),
                Problem.node_links.any(
                    (ProblemKnowledgeNode.node_id == lesson.node_id)
                    & (ProblemKnowledgeNode.role == "example")
                ),
            ),
        ]
    problem = await db.scalar(
        select(Problem)
        .options(selectinload(Problem.solutions))
        .where(
            Problem.tenant_id == user.tenant_id,
            or_(Problem.id == problem_id, Problem.slug == problem_id),
            *filters,
        )
    )
    if problem is None:
        raise AppError(404, "这道例题暂时不能用，请返回本节课换一道。", "NOT_FOUND")
    return problem


@router.post("/lessons/{lesson_id}/examples/{problem_id}/run")
async def run_lesson_example(
    lesson_id: str,
    problem_id: str,
    payload: ExampleRunRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Dry-run student code on an embedded lesson example with plain-Chinese error translation."""
    lesson = (
        await db.execute(
            select(Lesson).where(Lesson.id == lesson_id, Lesson.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if lesson is None:
        raise AppError(404, "未找到该精学课件", "NOT_FOUND")
    problem = await _lesson_example(db, user, lesson, problem_id)

    lang = payload.language or "cpp17"
    res = await judge_client.run_code(
        language=lang,
        code=payload.code,
        stdin=payload.stdin,
        time_limit_ms=problem.time_limit_ms,
        memory_limit_mb=problem.memory_limit_mb,
        debug_asan=bool(payload.debug_asan),
    )
    res["friendly_error"] = translate_cpp_error(
        verdict=str(res.get("status") or ""),
        compile_output=str(res.get("compile_output") or ""),
        stderr=str(res.get("stderr") or ""),
        code=payload.code,
        language=lang,
    )
    return res


@router.post("/lessons/{lesson_id}/examples/{problem_id}/submit")
async def submit_lesson_example(
    lesson_id: str,
    problem_id: str,
    payload: ExampleSubmitRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Judge student attempt via Hydro Judge, record ExampleAttempt, return friendly error + AI hint, and unlock solutions!"""
    lesson = (
        await db.execute(
            select(Lesson).where(Lesson.id == lesson_id, Lesson.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if lesson is None:
        raise AppError(404, "未找到该精学课件", "NOT_FOUND")

    problem = await _lesson_example(db, user, lesson, problem_id)

    lang = payload.language or "cpp17"
    eval_spec = problem.eval_spec or {}
    attempt = ExampleAttempt(
        tenant_id=user.tenant_id,
        user_id=user.id,
        lesson_id=lesson.id,
        problem_id=problem.id,
        language=lang,
        code=payload.code,
        verdict="PENDING",
        score=0,
        max_score=100,
    )
    db.add(attempt)
    await db.flush()

    res = await judge_client.judge_submission(
        submission_id=attempt.id,
        language=lang,
        code=payload.code,
        time_limit_ms=problem.time_limit_ms,
        memory_limit_mb=problem.memory_limit_mb,
        testdata_dir=problem.testdata_path,
        config_yaml=problem.config_yaml,
        testcases=eval_spec.get("testcases") or None,
    )
    verdict = str(res.get("verdict", "SE"))
    score = int(res.get("score", 0))
    max_score = int(res.get("max_score", 100))
    time_ms = int(res.get("time_ms", 0))
    memory_kb = int(res.get("memory_kb", 0))
    compile_out = str(res.get("compile_output", ""))

    if verdict in NON_ATTEMPT_VERDICTS or max_score <= 0:
        raise AppError(503, "这次没能完成判题。代码还在，稍后再交一次就好。", "JUDGE_UNAVAILABLE")

    friendly_err = translate_cpp_error(
        verdict=verdict,
        compile_output=compile_out,
        stderr=str(res.get("stderr") or ""),
        code=payload.code,
        language=lang,
    )
    primary_std = next((s.std_code for s in problem.solutions if s.is_verified), "")
    ai_hint = await generate_targeted_example_hint(
        db,
        user=user,
        problem=problem,
        code=payload.code,
        verdict=verdict,
        compile_output=compile_out,
        friendly_error=friendly_err,
        std_code=primary_std,
    )

    attempt.verdict = verdict
    attempt.score = score
    attempt.max_score = max_score
    attempt.friendly_error = friendly_err
    attempt.ai_error_hint = ai_hint

    passed = verdict in ("AC", "PASS") and score >= max_score

    # Examples can expose the worked solution. Their own attempts track practice;
    # only independent work in the problem workspace may add mastery evidence.
    mastery_delta = 0.0
    mastery_score_out = await db.scalar(select(UserMastery.mastery_score).where(
        UserMastery.user_id == user.id, UserMastery.node_id == lesson.node_id
    ))
    mastery_score_out = round(float(mastery_score_out or 0), 1)

    await db.commit()
    await db.refresh(attempt)

    att_cnt = int(
        (
            await db.execute(
                select(func.count(ExampleAttempt.id)).where(
                    ExampleAttempt.user_id == user.id,
                    ExampleAttempt.lesson_id == lesson.id,
                    ExampleAttempt.problem_id == problem.id,
                    judged_attempt(ExampleAttempt),
                )
            )
        ).scalar()
        or 1
    )

    unlocked_solutions = [
        {
            "id": sol.id,
            "approach_name": sol.approach_name,
            "time_complexity": sol.time_complexity,
            "space_complexity": sol.space_complexity,
            "target_stage": sol.target_stage,
            "required_node_ids": sol.required_node_ids or [],
            "six_part_analysis": normalize_six_part_analysis(sol.six_part_analysis),
            "std_code": sol.std_code,
            "is_verified": sol.is_verified,
        }
        for sol in (problem.solutions or [])
        if user.role != "student" or sol.is_verified
    ]

    return {
        "attempt_id": attempt.id,
        "lesson_id": lesson.id,
        "problem_id": problem.id,
        "verdict": verdict,
        "score": score,
        "max_score": max_score,
        "time_ms": time_ms,
        "memory_kb": memory_kb,
        "compile_output": compile_out,
        "details": {
            "subtasks": res.get("subtasks") or [],
            "cases": res.get("cases") or res.get("testcases") or [],
            "summary": f"{verdict} · {score}/{max_score} 分 ({time_ms}ms)",
        },
        "friendly_error": friendly_err,
        "ai_error_hint": ai_hint,
        "attempts_count": att_cnt,
        "passed": passed,
        "mastery_score": mastery_score_out,
        "mastery_delta": mastery_delta,
        "solution_unlocked": True,
        "solutions": unlocked_solutions,
    }


@router.post("/lessons/{lesson_id}/examples/{problem_id}/hint")
async def get_lesson_example_hint(
    lesson_id: str,
    problem_id: str,
    payload: ExampleHintRequest | None = None,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return ONE concise non-spoiler conceptual clue when a student is stuck before first submit."""
    lesson = (
        await db.execute(
            select(Lesson)
            .options(joinedload(Lesson.node))
            .where(Lesson.id == lesson_id, Lesson.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if lesson is None:
        raise AppError(404, "未找到该精学课件", "NOT_FOUND")
    problem = await _lesson_example(db, user, lesson, problem_id)

    hint = ""
    verified = next((sol for sol in problem.solutions if sol.is_verified), None)
    if verified:
        six = normalize_six_part_analysis(verified.six_part_analysis)
        mantra = str(six.get("pattern_mantra") or "").strip()
        breakdown = str(six.get("problem_breakdown") or "").strip()
        if mantra:
            hint = mantra
        elif breakdown:
            hint = breakdown[:110]
    if not hint:
        hint = "先拿最小的一组输入，在纸上算一遍。程序算到哪一步，和你写下的结果不一样？"

    return {
        "problem_id": problem.id,
        "hint": hint,
    }


@router.post("/run-code")
async def run_standalone_code(
    payload: RunCodeRequest,
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    res = await judge_client.run_code(
        language=payload.language,
        code=payload.code,
        stdin=payload.stdin,
        time_limit_ms=payload.time_limit_ms,
        memory_limit_mb=payload.memory_limit_mb,
        debug_asan=bool(payload.debug_asan),
    )
    res["friendly_error"] = translate_cpp_error(
        verdict=str(res.get("status") or ""),
        compile_output=str(res.get("compile_output") or ""),
        stderr=str(res.get("stderr") or ""),
        code=payload.code,
        language=payload.language,
    )
    return res
