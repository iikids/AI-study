from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import String, case, cast, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import get_current_user
from app.models.entities import (
    GoalTrackNode,
    KnowledgeEdge,
    KnowledgeNode,
    Lesson,
    Problem,
    ProblemKnowledgeNode,
    Submission,
    Track,
    User,
    UserMastery,
    UserNodeOverride,
)
from app.routers.problems import (
    execute_problem_submission,
    serialize_problem_detail,
    serialize_problems_detail_batch,
)
from app.schemas.api import (
    DiagnosticSubmitRequest,
    JumpTestRequest,
    SubmitProblemRequest,
)
from app.services.adaptive_engine import (
    build_adaptive_dashboard,
    build_closed_loop_home,
    mastery_status,
    recommend_next_problem,
)
from app.services.hydro_parser import grade_objective, public_objective_schema
from app.services.problem_sources import BLOCKED_AUDIT_STATUSES, VERIFIED_AUDIT_STATUSES
from app.services.v3_helpers import quality_tier_sort_expr

router = APIRouter(tags=["adaptive"])


async def _resolve_user_track(
    db: AsyncSession, user: User, track_code: str | None, competition: str | None
) -> Track:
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
    return track


@router.get("/adaptive/closed-loop")
async def get_closed_loop_home(
    track_code: str | None = Query(default=None),
    competition: str | None = Query(default=None, pattern="^(oi|llm)$"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    track = await _resolve_user_track(db, user, track_code, competition)
    return await build_closed_loop_home(db, user, track)


@router.get("/adaptive/next-problem")
async def get_next_problem(
    node_id: str | None = Query(default=None),
    track_code: str | None = Query(default=None),
    study_mode: str | None = Query(default=None, pattern="^(foundation|sprint)$"),
    sprint_tier: str | None = Query(default=None, pattern="^(T1_T2|T3_T4|ALL)$"),
    exclude_ids: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    excl = {x.strip() for x in (exclude_ids or "").split(",") if x.strip()}
    best_p, meta, alts = await recommend_next_problem(
        db,
        user=user,
        node_id=node_id,
        track_code=track_code,
        study_mode=study_mode,
        sprint_tier=sprint_tier,
        exclude_ids=excl,
    )
    prob_detail = await serialize_problem_detail(db, user, best_p) if best_p else None
    alt_items = [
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
            "source_series": p.source_series,
            "quality_tier": p.quality_tier,
            "node_id": p.node_id,
            "node_title": p.node.title if p.node else "",
            "tags": p.tags or [],
        }
        for p in alts
    ]
    # V3 transparent unlock progress bar for Student `练`
    target_nid = node_id or (best_p.node_id if best_p else None)
    node_progress = None
    if target_nid:
        t_node = (
            await db.execute(select(KnowledgeNode).where(KnowledgeNode.id == target_nid))
        ).scalar_one_or_none()
        m_val = (
            await db.execute(
                select(UserMastery.mastery_score).where(
                    UserMastery.user_id == user.id, UserMastery.node_id == target_nid
                )
            )
        ).scalar_one_or_none()
        m_score = round(float(m_val or 0.0), 1)
        rem_ac = 0 if m_score >= 80.0 else max(1, math.ceil((80.0 - m_score) / 22.0))
        recent_verdicts = (
            await db.execute(
                select(Submission.verdict)
                .where(Submission.user_id == user.id, Submission.tenant_id == user.tenant_id)
                .order_by(Submission.created_at.desc())
                .limit(15)
            )
        ).scalars().all()
        ac_streak = 0
        for v in recent_verdicts:
            if v in ("AC", "PASS"):
                ac_streak += 1
            else:
                break
        next_nd_obj = None
        if t_node is not None:
            nxt_nd = (
                await db.execute(
                    select(KnowledgeNode)
                    .join(Track, Track.id == KnowledgeNode.track_id)
                    .where(
                        KnowledgeNode.tenant_id == user.tenant_id,
                        KnowledgeNode.is_canonical.is_(True),
                        Track.competition == "oi",
                        or_(
                            KnowledgeNode.phase > t_node.phase,
                            (KnowledgeNode.phase == t_node.phase)
                            & (KnowledgeNode.sort_order > t_node.sort_order),
                        ),
                    )
                    .order_by(KnowledgeNode.phase.asc(), KnowledgeNode.sort_order.asc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if nxt_nd is not None:
                nxt_lid = (
                    await db.execute(
                        select(Lesson.id)
                        .where(Lesson.node_id == nxt_nd.id)
                        .order_by(Lesson.sort_order.asc())
                        .limit(1)
                    )
                ).scalar_one_or_none()
                next_nd_obj = {
                    "id": nxt_nd.id,
                    "code": nxt_nd.code,
                    "title": nxt_nd.title,
                    "lesson_id": nxt_lid,
                }
        node_progress = {
            "node_id": target_nid,
            "node_title": t_node.title if t_node else "",
            "mastery_score": m_score,
            "unlock_threshold": 80,
            "is_mastered": m_score >= 80.0,
            "remaining_ac_to_green": rem_ac,
            "ac_streak": ac_streak,
            "hint_text": (
                "本节已点亮绿灯，可进入下一节学习！"
                if m_score >= 80.0
                else f"再独立 AC {rem_ac} 题点亮绿灯解锁下一节"
            ),
            "next_node": next_nd_obj,
        }

    return {
        "problem": prob_detail,
        "recommendation": meta,
        "node_progress": node_progress,
        "alternatives": alt_items,
    }


@router.post("/adaptive/nodes/{node_id}/jump-test")
async def node_jump_test(
    node_id: str,
    payload: JumpTestRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    node = (
        await db.execute(
            select(KnowledgeNode).where(
                KnowledgeNode.tenant_id == user.tenant_id,
                or_(KnowledgeNode.id == node_id, KnowledgeNode.code == node_id),
            )
        )
    ).scalar_one_or_none()
    if node is None:
        raise AppError(404, "未找到该知识点", "NOT_FOUND")

    # Select 2-3 clean verified representative problems on this node (prefer verified + S/A coding)
    pkn_pids = (
        await db.execute(
            select(ProblemKnowledgeNode.problem_id).where(ProblemKnowledgeNode.node_id == node.id)
        )
    ).scalars().all()
    p_cond = (Problem.node_id == node.id) | (Problem.id.in_(pkn_pids)) if pkn_pids else (Problem.node_id == node.id)
    verified_first = case((Problem.audit_status.in_(VERIFIED_AUDIT_STATUSES), 0), else_=1)
    candidates = (
        await db.execute(
            select(Problem)
            .options(joinedload(Problem.track), joinedload(Problem.node))
            .where(
                Problem.tenant_id == user.tenant_id,
                p_cond,
                Problem.is_archived.is_(False),
                Problem.copyright_status == "clean",
                ~Problem.audit_status.in_(BLOCKED_AUDIT_STATUSES),
                ~cast(Problem.usage_pools, String).ilike('%"exam_reserved"%'),
            )
            .order_by(verified_first, quality_tier_sort_expr(), Problem.difficulty_rating.asc())
            .limit(10)
        )
    ).scalars().all()
    candidates = [p for p in candidates if "exam_reserved" not in (p.usage_pools or [])][:3]

    if not candidates:
        # Fallback to same-phase clean verified objective problem
        candidates = (
            await db.execute(
                select(Problem)
                .options(joinedload(Problem.track), joinedload(Problem.node))
                .where(
                    Problem.tenant_id == user.tenant_id,
                    Problem.kind.in_(["oi_objective", "llm_objective"]),
                    Problem.is_archived.is_(False),
                    Problem.copyright_status == "clean",
                    ~Problem.audit_status.in_(BLOCKED_AUDIT_STATUSES),
                    ~cast(Problem.usage_pools, String).ilike('%"exam_reserved"%'),
                )
                .order_by(verified_first)
                .limit(2)
            )
        ).scalars().all()

    if payload.action == "start":
        serialized = await serialize_problems_detail_batch(db, user, list(candidates))
        return {
            "node_id": node.id,
            "node_title": node.title,
            "pass_threshold": 80,
            "questions": serialized,
        }

    # Submit action
    prob_by_id = {p.id: p for p in candidates}
    for pid in payload.answers.keys():
        if pid not in prob_by_id:
            extra = (
                await db.execute(
                    select(Problem).where(Problem.id == pid, Problem.tenant_id == user.tenant_id)
                )
            ).scalar_one_or_none()
            if extra is not None:
                prob_by_id[extra.id] = extra

    total_score = 0
    total_max = 0
    for pid, raw_ans in payload.answers.items():
        prob = prob_by_id.get(pid)
        if prob is None:
            continue
        if prob.kind in ("oi_objective", "llm_objective"):
            ans_dict = raw_ans.get("answers", raw_ans) if isinstance(raw_ans, dict) else {}
            graded = grade_objective(prob.eval_spec or {}, ans_dict)
            total_score += int(graded["score"])
            total_max += int(graded["max_score"])
        else:
            sub_req = SubmitProblemRequest(**(raw_ans if isinstance(raw_ans, dict) else {}))
            sub, *_ = await execute_problem_submission(db, user=user, problem=prob, payload=sub_req)
            total_score += int(sub.score)
            total_max += int(sub.max_score)

    accuracy = round((total_score / total_max) * 100.0, 1) if total_max > 0 else 0.0
    passed = accuracy >= 80.0
    now = datetime.now(timezone.utc)
    unlocked_node_ids: list[str] = []

    mastery = (
        await db.execute(
            select(UserMastery).where(UserMastery.user_id == user.id, UserMastery.node_id == node.id)
        )
    ).scalar_one_or_none()

    if passed:
        if mastery is None:
            mastery = UserMastery(
                tenant_id=user.tenant_id,
                user_id=user.id,
                node_id=node.id,
                mastery_score=85.0,
                confidence=0.8,
                attempts_count=1,
                correct_count=1,
                next_review_at=now + timedelta(days=14),
                updated_at=now,
            )
            db.add(mastery)
        else:
            mastery.mastery_score = max(85.0, float(mastery.mastery_score))
            mastery.attempts_count += 1
            mastery.correct_count += 1
            mastery.updated_at = now

        ov = (
            await db.execute(
                select(UserNodeOverride).where(
                    UserNodeOverride.user_id == user.id, UserNodeOverride.node_id == node.id
                )
            )
        ).scalar_one_or_none()
        if ov is None:
            db.add(
                UserNodeOverride(
                    tenant_id=user.tenant_id,
                    user_id=user.id,
                    node_id=node.id,
                    override_type="jump_test",
                    reason=f"跳级挑战测通过 ({accuracy}%)",
                )
            )
        unlocked_node_ids = [node.id]
        # Downstream nodes now unlock naturally because node mastery >= 85!
        down_ids = (
            await db.execute(
                select(KnowledgeEdge.target_node_id).where(KnowledgeEdge.source_node_id == node.id)
            )
        ).scalars().all()
        unlocked_node_ids.extend(down_ids)

    await db.commit()
    return {
        "passed": passed,
        "score": total_score,
        "max_score": total_max or 100,
        "accuracy": accuracy,
        "mastery_score": round(float(mastery.mastery_score), 1) if mastery else 0.0,
        "unlocked_node_ids": list(dict.fromkeys(unlocked_node_ids)),
    }


@router.get("/adaptive/dashboard")
async def get_adaptive_dashboard(
    track_code: str | None = Query(default=None),
    competition: str | None = Query(default=None, pattern="^(oi|llm)$"),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    track = await _resolve_user_track(db, user, track_code, competition)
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

    gtn_nids = (
        await db.execute(select(GoalTrackNode.node_id).where(GoalTrackNode.track_id == track.id))
    ).scalars().all()

    base_stmt = (
        select(Problem)
        .options(joinedload(Problem.node))
        .where(
            Problem.tenant_id == user.tenant_id,
            Problem.kind.in_(["oi_objective", "llm_objective"]),
            Problem.is_archived.is_(False),
            Problem.copyright_status == "clean",
        )
    )
    if gtn_nids:
        problems = (
            await db.execute(
                base_stmt.where(
                    or_(Problem.track_id == track.id, Problem.node_id.in_(gtn_nids))
                )
                .order_by(
                    (Problem.track_id == track.id).desc(),
                    Problem.is_diagnostic.desc(),
                    Problem.difficulty,
                    Problem.pid,
                )
                .limit(6)
            )
        ).scalars().all()
    else:
        problems = (
            await db.execute(
                base_stmt.where(Problem.track_id == track.id)
                .order_by(Problem.is_diagnostic.desc(), Problem.difficulty, Problem.pid)
                .limit(6)
            )
        ).scalars().all()

    if not problems:
        problems = (
            await db.execute(
                base_stmt.where(Problem.competition == track.competition)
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

    gtn_nodes = (
        await db.execute(
            select(KnowledgeNode)
            .join(GoalTrackNode, GoalTrackNode.node_id == KnowledgeNode.id)
            .where(GoalTrackNode.track_id == track.id)
            .order_by(GoalTrackNode.sort_order)
        )
    ).scalars().all()
    track_nodes = (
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

    # Calibrate initial theory_rating & oi_rating from diagnostic accuracy
    if track.competition == "oi" and total_max > 0:
        diag_rating = int(700 + (avg_diag / 100.0) * 650)
        user.theory_rating = max(600, min(2600, int(round(user.theory_rating * 0.5 + diag_rating * 0.5))))
        user.oi_rating = max(600, min(2600, int(round(user.oi_rating * 0.6 + diag_rating * 0.4))))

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
