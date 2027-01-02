from __future__ import annotations

import math
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import String, case, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.core.cache import cache
from app.core.config import get_settings
from app.models.entities import (
    AIProvider,
    Assignment,
    Bootcamp,
    BootcampMember,
    ClassMember,
    ExamAttempt,
    ExampleAttempt,
    GoalTrackNode,
    KnowledgeEdge,
    KnowledgeNode,
    Lesson,
    LessonCompletion,
    MistakeBook,
    MistakeReflection,
    Problem,
    ProblemKnowledgeNode,
    Submission,
    Track,
    User,
    UserMastery,
    UserNodeOverride,
)
from app.services.normalizers import DIM_LABELS, normalize_dimension_weights
from app.services.learning_evidence import classify_attempt, independent_node_ids, next_study_day, record_variant_review
from app.services.practice_rules import (
    NON_ATTEMPT_VERDICTS,
    CAUSE_PROMPTS,
    addresses,
    first_accessible_solution,
    past_origins,
    problem_origins,
    trouble_tag,
    judged_attempt,
    student_practice_filters,
    unseen_practice_filters,
)
from app.services.problem_sources import VERIFIED_AUDIT_STATUSES

_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")

EBBINGHAUS_DAYS = [1, 3, 7, 15, 30]

STAGE_LADDER = [
    {"phase": 0, "code": "phase_0", "title": "Phase 0 · C++ 编程启蒙", "target_exam": "GESP 1–2 级", "rating_min": 600, "rating_max": 850, "core_phases": [0], "green_min": 0.75},
    {"phase": 1, "code": "phase_1", "title": "Phase 1 · 思维与基础建模", "target_exam": "GESP 3–4 级", "rating_min": 850, "rating_max": 1100, "core_phases": [0, 1], "green_min": 0.75},
    {"phase": 2, "code": "phase_2", "title": "Phase 2 · 普及核心算法", "target_exam": "GESP 5–6 级 / CSP-J 一等", "rating_min": 1100, "rating_max": 1450, "core_phases": [2], "green_min": 0.75},
    {"phase": 3, "code": "phase_3", "title": "Phase 3 · 提高核心算法", "target_exam": "GESP 7–8 级 / CSP-S 一等", "rating_min": 1450, "rating_max": 1850, "core_phases": [3], "green_min": 0.75},
    {"phase": 4, "code": "phase_4", "title": "Phase 4 · NOIP 联赛拔高", "target_exam": "NOIP 一等", "rating_min": 1850, "rating_max": 2150, "core_phases": [4], "green_min": 0.75},
    {"phase": 5, "code": "phase_5", "title": "Phase 5 · 省选高阶专题", "target_exam": "省选拔高", "rating_min": 2150, "rating_max": 2600, "core_phases": [5], "green_min": 0.75},
]


def mastery_status(score: float, attempts: int) -> str:
    if attempts <= 0 and score <= 0:
        return "unstarted"
    if score >= 80:
        return "mastered"
    if score >= 60:
        return "learning"
    return "weak"


def next_ebbinghaus_interval(review_count: int) -> timedelta:
    idx = min(max(0, review_count), len(EBBINGHAUS_DAYS) - 1)
    return timedelta(days=EBBINGHAUS_DAYS[idx])


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _rating_to_100(rating: int) -> int:
    # Map 600..2600 cleanly to 0..100 for radar visualization
    return max(5, min(100, int(round((rating - 500) / 19.0))))


def build_5dim_radar(user: User) -> list[dict[str, Any]]:
    raw = [
        ("impl", int(user.impl_rating or 800)),
        ("model", int(user.model_rating or 800)),
        ("thinking", int(user.thinking_rating or 800)),
        ("opt", int(user.opt_rating or 800)),
        ("theory", int(user.theory_rating or 800)),
    ]
    return [
        {
            "key": key,
            "dimension": DIM_LABELS[key],
            "rating": r,
            "score": _rating_to_100(r),
            "full_mark": 100,
        }
        for key, r in raw
    ]


def compute_stage_from_profile_and_mastery(
    oi_rating: int,
    canonical_nodes: list[KnowledgeNode],
    mastery_map: dict[str, float],
    override_nids: set[str] | None = None,
) -> dict[str, Any]:
    """Dual-condition Stage Evaluator: OI Rating band AND core stage green-node rate >= 75% (course access alone does not establish mastery)."""
    by_phase: dict[int, list[str]] = defaultdict(list)
    for n in canonical_nodes:
        by_phase[int(n.phase or 0)].append(n.id)

    def _is_green(nid: str) -> bool:
        return mastery_map.get(nid, 0.0) >= 80.0

    achieved_idx = 0
    for idx, st in enumerate(STAGE_LADDER):
        if idx == 0:
            achieved_idx = 0
            continue
        prev = STAGE_LADDER[idx - 1]
        prev_ids = [nid for ph in prev["core_phases"] for nid in by_phase.get(ph, [])]
        prev_green = sum(1 for nid in prev_ids if _is_green(nid))
        prev_rate = (prev_green / len(prev_ids)) if prev_ids else 1.0
        if oi_rating >= st["rating_min"] and prev_rate >= prev["green_min"]:
            achieved_idx = idx
        else:
            break

    cur = STAGE_LADDER[achieved_idx]
    cur_ids = [nid for ph in cur["core_phases"] for nid in by_phase.get(ph, [])]
    cur_green = sum(1 for nid in cur_ids if _is_green(nid))
    cur_rate = round((cur_green / len(cur_ids)) * 100.0, 1) if cur_ids else 0.0
    nxt = STAGE_LADDER[min(achieved_idx + 1, len(STAGE_LADDER) - 1)]
    dual_met = (oi_rating >= cur["rating_max"]) and (cur_rate >= cur["green_min"] * 100.0)

    return {
        "phase": cur["phase"],
        "code": cur["code"],
        "title": cur["title"],
        "target_exam": cur["target_exam"],
        "oi_rating": oi_rating,
        "next_stage_title": nxt["title"] if achieved_idx < len(STAGE_LADDER) - 1 else "省队 / NOI 巅峰",
        "core_green_rate": cur_rate,
        "core_green_count": cur_green,
        "core_total_count": len(cur_ids),
        "rating_target": cur["rating_max"],
        "dual_condition_met": dual_met,
    }


def stage_label_for_rating(oi_rating: int) -> str:
    for st in reversed(STAGE_LADDER):
        if oi_rating >= st["rating_min"]:
            return st["title"]
    return STAGE_LADDER[0]["title"]


async def update_mastery_on_submission(
    db: AsyncSession,
    *,
    user: User,
    problem: Problem,
    score: int,
    max_score: int,
    verdict: str,
    details: dict[str, Any],
    submission_id: str | None = None,
    review_mistake_id: str | None = None,
) -> tuple[int, bool, int, bool]:
    """
    Update UserMastery across linked canonical nodes, update ELO OI Rating + 5-dim ratings
    only for independent OI passes, and sync MistakeBook.
    Returns: (mastery_delta, added_to_mistakes, rating_delta, needs_reflection).
    """
    now = _utcnow()
    ratio = (score / max_score) if max_score > 0 else 0.0
    is_oi = problem.competition == "oi"
    submission = await db.get(Submission, submission_id) if is_oi and submission_id else None
    if is_oi:
        if submission and (submission.details or {}).get("learning"):
            return 0, False, 0, False
        if verdict in NON_ATTEMPT_VERDICTS or max_score <= 0:
            if submission:
                submission.details = {**details, "learning": {
                    "kind": "unverified", "independent": False, "message": "这次没能完成判题，不影响学习记录。请稍后再试。",
                }}
            return 0, False, 0, False
        # Serialize progress updates for concurrent submissions from the same student.
        await db.execute(select(User.id).where(User.id == user.id).with_for_update(key_share=True))
    is_passed = verdict in ("AC", "PASS") or (not is_oi and ratio >= 0.8)

    # V6: Check historical best score on (user_id, problem_id) to block duplicate AC / same-score farming
    prev_best_stmt = select(
        func.max(Submission.score),
        func.max(Submission.max_score),
    ).where(
        Submission.user_id == user.id,
        Submission.problem_id == problem.id,
    )
    if is_oi:
        prev_best_stmt = prev_best_stmt.where(judged_attempt())
    if submission_id:
        prev_best_stmt = prev_best_stmt.where(Submission.id != submission_id)
    prev_row = (await db.execute(prev_best_stmt)).first()
    prev_best_score = int(prev_row[0]) if (prev_row and prev_row[0] is not None) else None
    prev_best_max = int(prev_row[1]) if (prev_row and prev_row[1] is not None) else 0
    prev_already_passed = (
        prev_best_score is not None
        and prev_best_max > 0
        and prev_best_score >= (prev_best_max if is_oi else int(prev_best_max * 0.8))
    )
    if not prev_already_passed:
        ex_prev_ok = (
            await db.execute(
                select(ExampleAttempt.id)
                .where(
                    ExampleAttempt.user_id == user.id,
                    ExampleAttempt.problem_id == problem.id,
                    ExampleAttempt.verdict.in_(["AC", "PASS"]),
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if ex_prev_ok is not None:
            prev_already_passed = True

    is_repeat_same_or_solved = (
        prev_already_passed
        or (prev_best_score is not None and score <= prev_best_score)
    )

    # Check if user had a previous failed submission / open mistake -> triggers 1-sec reflection card on AC!
    prev_mistake = (
        await db.execute(
            select(MistakeBook).where(
                MistakeBook.user_id == user.id,
                MistakeBook.problem_id == problem.id,
            )
        )
    ).scalar_one_or_none()
    had_prior_fail = prev_mistake is not None and prev_mistake.status != "resolved"
    needs_reflection = is_passed and had_prior_fail

    # Update mastery for primary node (and lighter propagation to secondary linked nodes)
    link_rows = (
        await db.execute(
            select(ProblemKnowledgeNode).where(ProblemKnowledgeNode.problem_id == problem.id)
        )
    ).scalars().all()
    node_weights: list[tuple[str, float]] = (
        [(lnk.node_id, float(lnk.weight or 1.0)) for lnk in link_rows]
        if link_rows
        else [(problem.node_id, 1.0)]
    )
    if all(nid != problem.node_id for nid, _ in node_weights):
        node_weights.insert(0, (problem.node_id, 1.0))

    target_nids = [nid for nid, _ in node_weights]
    existing_masteries = (
        await db.execute(
            select(UserMastery).where(
                UserMastery.user_id == user.id,
                UserMastery.node_id.in_(target_nids),
            )
        )
    ).scalars().all()
    m_map = {m.node_id: m for m in existing_masteries}

    learning = None
    if is_oi:
        learning = await classify_attempt(
            db, user, problem, submission, now=now, passed=is_passed,
            had_attempt=prev_best_score is not None, solved=prev_already_passed,
            example="example" in (problem.usage_pools or []) or any(lnk.role == "example" for lnk in link_rows),
        )
        if review_mistake_id and submission:
            await record_variant_review(
                db, user, problem, submission, mistake_id=review_mistake_id, learning=learning, now=now,
            )
        if submission:
            submission.details = {**details, "learning": learning}

    prior_ac_pids_by_node: dict[str, set[str]] = defaultdict(set)
    if not is_oi and is_passed and not is_repeat_same_or_solved and target_nids:
        for model in (Submission, ExampleAttempt):
            rows = await db.execute(
                select(Problem.node_id, model.problem_id)
                .join(Problem, Problem.id == model.problem_id)
                .where(
                    model.user_id == user.id, model.problem_id != problem.id,
                    model.verdict.in_(["AC", "PASS"]), Problem.node_id.in_(target_nids),
                ).distinct()
            )
            for p_nid, p_pid in rows:
                prior_ac_pids_by_node[p_nid].add(p_pid)

    is_high_diff = (
        (problem.cognitive_level or "").upper() in ("T3", "T4")
        or int(problem.difficulty or 2) >= 4
    )

    primary_delta = 0
    if not (is_passed and is_repeat_same_or_solved):
        for nid, weight in node_weights:
            is_primary = nid == problem.node_id
            mastery = m_map.get(nid)
            if mastery is None:
                mastery = UserMastery(
                    tenant_id=user.tenant_id,
                    user_id=user.id,
                    node_id=nid,
                    mastery_score=0.0,
                    confidence=0.0,
                    attempts_count=0,
                    correct_count=0,
                )
                db.add(mastery)
                m_map[nid] = mastery

            old_score = float(mastery.mastery_score)
            mastery.attempts_count += 1
            if is_passed and (not learning or learning["independent"]):
                mastery.correct_count += 1

            scale = 1.0 if is_primary else max(0.35, min(0.7, weight * 0.6))
            diff_bonus = min(10.0, (problem.difficulty - 1) * 2.5)
            target = min(100.0, ratio * 100.0 + (diff_bonus if is_passed else 0.0))

            if is_passed and learning:
                if is_primary and learning["kind"] == "mastered":
                    new_score = max(old_score, 85.0)
                elif is_primary and learning["kind"] == "same_day":
                    new_score = max(old_score, 75.0)
                elif is_primary and learning["independent"]:
                    new_score = max(old_score, 58.0 if is_high_diff else 55.0)
                else:
                    # Related skills, corrections and scaffolded work give practice credit only.
                    new_score = max(old_score, min(45.0, round(old_score + 12.0 * scale, 1)))
            elif is_passed:
                prior_distinct_ac = len(prior_ac_pids_by_node.get(nid, set()))
                if prior_distinct_ac == 0:
                    # V7: First single-problem AC on ANY node across ALL phases (incl. Phase 3-5 T3/T4)
                    # is capped at 58% — student must AC >= 2 distinct problems to earn 80% green mastery!
                    first_cap = 58.0 if is_high_diff else 55.0
                    if old_score >= 80.0:
                        new_score = min(100.0, round(old_score + 4.0 * scale, 1))
                    elif old_score < first_cap:
                        step_up = max(24.0, first_cap - old_score) * scale if is_primary else 20.0 * scale
                        new_score = min(first_cap, round(old_score + step_up, 1))
                    else:
                        new_score = min(75.0, round(old_score + 5.0 * scale, 1))
                elif is_high_diff:
                    # 2nd+ distinct AC with T3/T4 challenge: smoothly unlocks >= 80% green
                    gain = max(26.0, (100.0 - old_score) * 0.55) * scale
                    base_target = max(80.0, target) if is_primary else old_score + gain
                    new_score = min(100.0, round(max(old_score + gain, base_target), 1))
                else:
                    # 2nd+ distinct AC on this node: smoothly unlocks >= 80% green
                    gain = max(25.0, (100.0 - old_score) * 0.52) * scale
                    base_target = max(80.0, target) if (is_primary and old_score >= 45.0) else (old_score + gain)
                    new_score = min(100.0, round(max(old_score + gain, base_target), 1))
            elif old_score <= 0.0:
                base_new = max(15.0 if ratio > 0 else 10.0, round(target * 0.55, 1))
                new_score = round(base_new * scale, 1)
            else:
                blended = old_score * (1.0 - 0.28 * scale) + target * (0.28 * scale)
                new_score = max(10.0, min(old_score, round(blended, 1)))

            mastery.mastery_score = new_score
            mastery.confidence = round(min(1.0, mastery.attempts_count / 5.0), 2)
            long_interval = is_passed and (not learning or (is_primary and learning["kind"] == "mastered"))
            if is_oi and not long_interval:
                mastery.next_review_at = next_study_day(now)
            else:
                mastery.next_review_at = now + timedelta(days=7 if long_interval else 1)
            mastery.updated_at = now
            if is_primary:
                primary_delta = int(round(new_score - old_score))

    # Assistance gives practice credit without changing the independent rating.
    rating_delta = 0
    if learning and (not is_passed or learning["independent"]):
        p_rating = int(problem.difficulty_rating or (650 + problem.difficulty * 220))
        u_rating = int(user.oi_rating or 800)
        expected = 1.0 / (1.0 + math.pow(10.0, (p_rating - u_rating) / 400.0))

        k_factor = 42.0 if is_passed else 22.0
        actual = 1.0 if is_passed else max(0.0, ratio * 0.5)
        raw_delta = int(round(k_factor * (actual - expected)))
        if is_passed:
            # V6: Cancel +6 floor when problem is > 300 rating below student (prevents trivial farming)
            if u_rating - p_rating > 300:
                raw_delta = max(0, raw_delta)
            elif raw_delta < 6:
                raw_delta = 6
        elif raw_delta > -4:
            raw_delta = -4

        new_oi = max(600, min(2600, u_rating + raw_delta))
        rating_delta = new_oi - u_rating
        user.oi_rating = new_oi

        # Update 5-dim sub-ratings proportionally by problem.dimension_weights & verdict signal
        weights = normalize_dimension_weights(problem.dimension_weights)
        dim_fields = {
            "impl": "impl_rating",
            "model": "model_rating",
            "thinking": "thinking_rating",
            "opt": "opt_rating",
            "theory": "theory_rating",
        }
        verdict_bias = {
            "TLE": "opt",
            "MLE": "opt",
            "CE": "impl",
            "RE": "impl",
            "OBJECTIVE_WRONG": "theory",
        }
        for d_key, attr in dim_fields.items():
            cur_val = int(getattr(user, attr, 800) or 800)
            w = weights.get(d_key, 0.2)
            step = int(round(rating_delta * (0.6 + 1.6 * w)))
            if not is_passed and verdict_bias.get(verdict) == d_key:
                step -= 6
            setattr(user, attr, max(600, min(2600, cur_val + step)))

    # --- Mistake Book synchronization ---
    added_to_mistakes = False
    mistake = prev_mistake
    if not is_passed:
        added_to_mistakes = True
        error_tag = verdict
        if problem.kind in ("oi_objective", "llm_objective"):
            error_tag = "OBJECTIVE_WRONG"
        elif problem.kind == "llm_prompt":
            error_tag = "RUBRIC_LOW"

        wrong_summary = (
            details.get("summary")
            or details.get("overall_feedback")
            or f"评测结果: {verdict} ({score}/{max_score})"
        )
        wrong_payload = {
            "summary": str(wrong_summary)[:300],
            "verdict": verdict,
            "wrong_items": details.get("wrong_items", [])[:10],
            "failed_rules": [
                r["name"] for r in details.get("rule_assertions", []) if not r.get("passed")
            ][:10],
        }
        if mistake is None:
            mistake = MistakeBook(
                tenant_id=user.tenant_id,
                user_id=user.id,
                problem_id=problem.id,
                node_id=problem.node_id,
                last_submission_id=submission_id,
                error_tag=error_tag,
                last_score=score,
                wrong_detail=wrong_payload,
                status="open",
                review_count=0,
                next_review_at=next_study_day(now) if is_oi else now + timedelta(days=1),
            )
            db.add(mistake)
        else:
            mistake.last_submission_id = submission_id
            mistake.error_tag = error_tag
            mistake.last_score = score
            mistake.wrong_detail = wrong_payload
            if is_oi:
                mistake.review_count = 0
            mistake.status = "open"
            mistake.next_review_at = next_study_day(now) if is_oi else now + timedelta(days=1)
            mistake.updated_at = now
    elif is_oi and mistake is not None and mistake.status == "open":
        # Correcting the original is useful practice, not a fresh delayed check.
        mistake.status = "reviewing"
        mistake.next_review_at = next_study_day(now)
        mistake.updated_at = now
    elif not is_oi and mistake is not None and mistake.status != "resolved":
        mistake.last_submission_id = submission_id
        mistake.last_score = score
        last_ts = _as_utc(mistake.updated_at or mistake.created_at)
        same_day_repeat = (
            last_ts is not None
            and (now - last_ts) < timedelta(hours=20)
            and (mistake.review_count > 0 or mistake.status == "reviewing")
        )
        if not same_day_repeat:
            mistake.review_count += 1
            mistake.status = "resolved" if mistake.review_count >= 2 else "reviewing"
            mistake.next_review_at = now + next_ebbinghaus_interval(mistake.review_count)
            mistake.updated_at = now

    await db.flush()
    return primary_delta, added_to_mistakes, rating_delta, needs_reflection


async def get_cached_track_static_graph(
    db: AsyncSession,
    tenant_id: str,
    track: Track,
    gesp_level: int | None = None,
    phase: int | None = None,
) -> dict[str, Any]:
    """
    Cache track's static DAG structure in Redis.
    Supports GoalTrackNode multi-track views sharing canonical 68 nodes AND falls back to track_id directly.
    """
    cache_key = f"graph_static_v2:{tenant_id}:{track.id}:g{gesp_level or 'all'}:p{phase if phase is not None else 'all'}"
    cached = await cache.get_json(cache_key)
    if cached is not None:
        return cached

    gtn_rows = (
        await db.execute(
            select(GoalTrackNode, KnowledgeNode)
            .join(KnowledgeNode, KnowledgeNode.id == GoalTrackNode.node_id)
            .where(GoalTrackNode.tenant_id == tenant_id, GoalTrackNode.track_id == track.id)
            .order_by(GoalTrackNode.sort_order, KnowledgeNode.sort_order)
        )
    ).all()

    if gtn_rows:
        nodes_with_meta = [
            (n, gtn.gesp_level if gtn.gesp_level is not None else n.gesp_level, gtn.sort_order)
            for gtn, n in gtn_rows
        ]
    else:
        direct_nodes = (
            await db.execute(
                select(KnowledgeNode)
                .where(KnowledgeNode.tenant_id == tenant_id, KnowledgeNode.track_id == track.id)
                .order_by(KnowledgeNode.sort_order, KnowledgeNode.code)
            )
        ).scalars().all()
        nodes_with_meta = [(n, n.gesp_level, n.sort_order) for n in direct_nodes]

    if gesp_level is not None:
        nodes_with_meta = [item for item in nodes_with_meta if item[1] == gesp_level]
    if phase is not None:
        nodes_with_meta = [item for item in nodes_with_meta if item[0].phase == phase]

    nodes = [item[0] for item in nodes_with_meta]
    node_ids = [n.id for n in nodes]
    node_id_set = set(node_ids)

    edges = (
        await db.execute(
            select(KnowledgeEdge).where(
                KnowledgeEdge.tenant_id == tenant_id,
                KnowledgeEdge.source_node_id.in_(node_ids),
                KnowledgeEdge.target_node_id.in_(node_ids),
            )
        )
    ).scalars().all() if node_ids else []

    lesson_counts: dict[str, int] = {}
    first_lesson_id: dict[str, str] = {}
    example_counts: dict[str, int] = {}
    practice_counts: dict[str, int] = {}

    if node_ids:
        l_rows = (
            await db.execute(
                select(Lesson.id, Lesson.node_id)
                .where(Lesson.node_id.in_(node_ids))
                .order_by(Lesson.sort_order)
            )
        ).all()
        for lid, nid in l_rows:
            lesson_counts[nid] = lesson_counts.get(nid, 0) + 1
            first_lesson_id.setdefault(nid, lid)

        pkn_rows = (
            await db.execute(
                select(ProblemKnowledgeNode.node_id, ProblemKnowledgeNode.role, func.count(ProblemKnowledgeNode.id))
                .where(ProblemKnowledgeNode.node_id.in_(node_ids))
                .group_by(ProblemKnowledgeNode.node_id, ProblemKnowledgeNode.role)
            )
        ).all()
        for nid, role, cnt in pkn_rows:
            if role == "example":
                example_counts[nid] = int(cnt)
            else:
                practice_counts[nid] = practice_counts.get(nid, 0) + int(cnt)

        # Fallback count from Problem.node_id for nodes without pkn rows
        p_direct = (
            await db.execute(
                select(Problem.node_id, func.count(Problem.id))
                .where(Problem.node_id.in_(node_ids))
                .group_by(Problem.node_id)
            )
        ).all()
        for nid, cnt in p_direct:
            if (example_counts.get(nid, 0) + practice_counts.get(nid, 0)) == 0:
                practice_counts[nid] = int(cnt)

    payload = {
        "track": {
            "id": track.id,
            "code": track.code,
            "name": track.name,
            "competition": track.competition,
            "stage": track.stage,
            "description": track.description,
        },
        "nodes": [
            {
                "id": n.id,
                "code": n.code,
                "title": n.title,
                "phase": int(n.phase or 0),
                "gesp_level": eff_gesp,
                "estimated_hours": float(n.estimated_hours or 2.5),
                "category": n.category,
                "difficulty": n.difficulty,
                "exam_weight": n.exam_weight,
                "position_x": n.position_x,
                "position_y": n.position_y,
                "summary": n.summary,
                "sort_order": eff_order,
                "lesson_count": lesson_counts.get(n.id, 0),
                "lesson_id": first_lesson_id.get(n.id),
                "example_count": example_counts.get(n.id, 0),
                "practice_count": practice_counts.get(n.id, 0),
                "problem_count": example_counts.get(n.id, 0) + practice_counts.get(n.id, 0),
            }
            for n, eff_gesp, eff_order in nodes_with_meta
        ],
        "edges": [
            {
                "id": e.id,
                "source_node_id": e.source_node_id,
                "target_node_id": e.target_node_id,
                "relation": e.relation,
            }
            for e in edges
            if e.source_node_id in node_id_set and e.target_node_id in node_id_set
        ],
    }
    await cache.set_json(cache_key, payload, ttl=300)
    return payload


async def invalidate_track_cache(tenant_id: str) -> None:
    await cache.delete_prefix(f"tracks:{tenant_id}:")
    await cache.delete_prefix(f"graph_static:{tenant_id}:")
    await cache.delete_prefix(f"graph_static_v2:{tenant_id}:")
    await cache.delete_prefix(f"curation_queue:{tenant_id}:")
    await cache.delete(f"curriculum68_static:{tenant_id}")


async def build_track_graph_for_user(
    db: AsyncSession,
    user: User,
    track: Track,
    gesp_level: int | None = None,
    phase: int | None = None,
) -> dict[str, Any]:
    static = await get_cached_track_static_graph(db, user.tenant_id, track, gesp_level=gesp_level, phase=phase)
    node_ids = [n["id"] for n in static["nodes"]]
    mastery_map: dict[str, UserMastery] = {}
    override_map: dict[str, str] = {}
    qc_passed_nodes: set[str] = set()

    if node_ids:
        rows = (
            await db.execute(
                select(UserMastery).where(
                    UserMastery.user_id == user.id,
                    UserMastery.node_id.in_(node_ids),
                )
            )
        ).scalars().all()
        mastery_map = {m.node_id: m for m in rows}

        ov_rows = (
            await db.execute(
                select(UserNodeOverride).where(
                    UserNodeOverride.user_id == user.id,
                    UserNodeOverride.node_id.in_(node_ids),
                )
            )
        ).scalars().all()
        override_map = {o.node_id: o.override_type for o in ov_rows}

        comp_rows = (
            await db.execute(
                select(Lesson.node_id, LessonCompletion.quick_check_passed)
                .join(LessonCompletion, LessonCompletion.lesson_id == Lesson.id)
                .where(
                    Lesson.node_id.in_(node_ids),
                    LessonCompletion.user_id == user.id,
                )
            )
        ).all()
        completed_nodes: set[str] = set()
        for ln_nid, qcp in comp_rows:
            completed_nodes.add(ln_nid)
            if qcp:
                qc_passed_nodes.add(ln_nid)
    else:
        completed_nodes = set()

    prereqs_by_target: dict[str, list[str]] = defaultdict(list)
    for e in static["edges"]:
        prereqs_by_target[e["target_node_id"]].append(e["source_node_id"])

    independent = await independent_node_ids(db, user) if track.competition == "oi" else set()
    enriched_nodes = []
    for n in static["nodes"]:
        nid = n["id"]
        m = mastery_map.get(nid)
        score = round(float(m.mastery_score), 1) if m else 0.0
        attempts = int(m.attempts_count) if m else 0
        prereqs = prereqs_by_target.get(nid, [])
        override_src = override_map.get(nid)

        if override_src is not None:
            unlocked = True
            unlock_source = override_src
        elif not prereqs:
            unlocked = True
            unlock_source = "normal"
        else:
            unlocked = all(
                (
                    (pid in override_map)
                    or (mastery_map.get(pid) is not None and mastery_map[pid].mastery_score >= (80.0 if track.competition == "oi" else 40.0))
                    or (pid in independent and pid in mastery_map and mastery_map[pid].mastery_score >= 55)
                    or (pid in qc_passed_nodes)
                    or (track.competition != "oi" and pid in completed_nodes)
                )
                for pid in prereqs
            )
            unlock_source = "normal" if unlocked else None

        is_mastered = score >= 80.0
        enriched_nodes.append(
            {
                **n,
                "mastery_score": score,
                "status": mastery_status(score, attempts),
                "unlocked": unlocked,
                "unlock_source": unlock_source,
                "auto_skipped": is_mastered,
                "quick_check_passed": (nid in qc_passed_nodes) or is_mastered,
                "next_review_at": m.next_review_at.isoformat() if m and m.next_review_at else None,
            }
        )

    return {
        "track": static["track"],
        "nodes": enriched_nodes,
        "edges": static["edges"],
    }


async def build_closed_loop_home(
    db: AsyncSession,
    user: User,
    track: Track,
) -> dict[str, Any]:
    """V2 One-screen Closed-Loop Home (測 → 学 → 练 → 考) with zero N+1 queries."""
    graph = await build_track_graph_for_user(db, user, track)
    nodes = graph["nodes"]

    # Fetch canonical OI nodes & full user mastery in 2 batched queries for accurate stage calculation
    all_oi_nodes = (
        await db.execute(
            select(KnowledgeNode)
            .join(Track, Track.id == KnowledgeNode.track_id)
            .where(
                KnowledgeNode.tenant_id == user.tenant_id,
                Track.competition == "oi",
                KnowledgeNode.is_canonical.is_(True),
            )
        )
    ).scalars().all()
    all_user_mastery = (
        await db.execute(
            select(UserMastery.node_id, UserMastery.mastery_score).where(
                UserMastery.user_id == user.id
            )
        )
    ).all()
    full_mastery_map = {nid: float(sc) for nid, sc in all_user_mastery}

    all_user_overrides = set(
        (
            await db.execute(
                select(UserNodeOverride.node_id).where(UserNodeOverride.user_id == user.id)
            )
        ).scalars().all()
    )

    stage = compute_stage_from_profile_and_mastery(
        int(user.oi_rating or 800),
        all_oi_nodes,
        full_mastery_map,
        override_nids=all_user_overrides,
    )
    radar_5dim = build_5dim_radar(user)

    # Stats (batched)
    sub_agg_rows = (
        await db.execute(
            select(
                Submission.problem_id,
                func.max(Submission.score),
                func.max(Submission.max_score),
            )
            .where(Submission.user_id == user.id)
            .group_by(Submission.problem_id)
        )
    ).all()
    solved_count = sum(1 for _, bs, ms in sub_agg_rows if ms and (bs or 0) >= int(ms * 0.8))

    now = _utcnow()
    due_reviews_count = int(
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
    pitfalls_count = int(
        (
            await db.execute(
                select(func.count(MistakeReflection.id)).where(
                    MistakeReflection.user_id == user.id
                )
            )
        ).scalar()
        or 0
    )

    # Active bootcamp summary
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
    active_bootcamp = None
    if bm_row:
        bm, camp = bm_row
        day_idx = 1
        if camp.start_date:
            day_idx = max(1, min(camp.days, (date.today() - camp.start_date).days + 1))
        active_bootcamp = {
            "id": camp.id,
            "name": camp.name,
            "tier": bm.tier,
            "feasibility": bm.feasibility,
            "placement_completed": bm.placement_completed,
            "award_readiness": round(float(bm.award_readiness or 0.0), 1),
            "day_index": day_idx,
            "days": camp.days,
            "target_award": camp.target_award,
        }

    # Resolve ONE crisp Primary Action along 「测 → 学 → 练 → 考」
    any_attempt_in_track = any(n["status"] != "unstarted" for n in nodes)
    mastered_nodes = [n for n in nodes if n["mastery_score"] >= 80.0]
    unlocked_pending = sorted(
        [n for n in nodes if n["unlocked"] and n["mastery_score"] < 80.0],
        key=lambda n: (n["phase"], n["sort_order"], n["mastery_score"]),
    )

    if not any_attempt_in_track and nodes:
        primary_action = {
            "step": "diagnose",
            "title": f"入学诊断：{track.name}",
            "subtitle": "15 分钟定级测评，自动生成五维能力与专属起点",
            "node_id": nodes[0]["id"],
            "node_title": nodes[0]["title"],
            "target_id": track.code,
            "route": "/diagnostic",
            "reason": "尚未完成本赛段学情定级",
        }
    elif unlocked_pending:
        focus = unlocked_pending[0]
        if focus.get("lesson_id") and not focus["quick_check_passed"] and focus["mastery_score"] < 55.0:
            primary_action = {
                "step": "learn",
                "title": f"精学：{focus['title']}",
                "subtitle": "讲义 + PPT + 6 段式多解法例题 → 随堂确认解锁闯关",
                "node_id": focus["id"],
                "node_title": focus["title"],
                "target_id": focus["lesson_id"],
                "route": f"/lessons/{focus['lesson_id']}",
                "reason": f"Phase {focus['phase']} 最优先薄弱节点（当前 {int(focus['mastery_score'])}%）",
            }
        else:
            primary_action = {
                "step": "practice",
                "title": f"四维精准闯关：{focus['title']}",
                "subtitle": "按前置门禁 + 认知爬坡 + 短板维度自动推送下一题",
                "node_id": focus["id"],
                "node_title": focus["title"],
                "target_id": focus["id"],
                "route": f"/practice?node_id={focus['id']}",
                "reason": f"提升「{focus['title']}」至绿灯（>=80%）",
            }
    else:
        primary_action = {
            "step": "exam",
            "title": f"进入全真模考：{track.name}",
            "subtitle": "核心节点已全部绿灯，开启防切屏全真模拟检验",
            "node_id": nodes[0]["id"] if nodes else None,
            "node_title": nodes[0]["title"] if nodes else None,
            "target_id": track.code,
            "route": "/exams",
            "reason": "当前目标路径核心考点全部绿灯",
        }

    # Active exam lock & AI quota
    lock = await cache.get_exam_lock(user.id)
    if lock is None:
        active_att = (
            await db.execute(
                select(ExamAttempt)
                .where(ExamAttempt.user_id == user.id, ExamAttempt.status == "in_progress")
                .order_by(ExamAttempt.started_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if active_att and _as_utc(active_att.ends_at) > now:
            lock = {"exam_id": active_att.exam_id, "attempt_id": active_att.id}

    provider_limit = (
        await db.execute(
            select(AIProvider.daily_token_limit_per_student)
            .where(AIProvider.tenant_id == user.tenant_id, AIProvider.is_active.is_(True))
            .order_by(AIProvider.is_default.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    daily_limit = int(provider_limit or get_settings().DEFAULT_DAILY_TOKEN_LIMIT)
    used_today = await cache.get_daily_tokens_used(user.id)

    total_nodes = len(nodes)
    return {
        "stage": stage,
        "profile": {
            "oi_rating": int(user.oi_rating or 800),
            "impl_rating": int(user.impl_rating or 800),
            "model_rating": int(user.model_rating or 800),
            "thinking_rating": int(user.thinking_rating or 800),
            "opt_rating": int(user.opt_rating or 800),
            "theory_rating": int(user.theory_rating or 800),
            "learning_pace": user.learning_pace or "junior",
            "study_mode": user.study_mode or "foundation",
            "sprint_target_tier": user.sprint_target_tier or "T1_T2",
        },
        "radar_5dim": radar_5dim,
        "primary_action": primary_action,
        "track_view": {
            "id": track.id,
            "code": track.code,
            "name": track.name,
            "competition": track.competition,
            "mastered_nodes": len(mastered_nodes),
            "total_nodes": total_nodes,
            "percent": round((len(mastered_nodes) / total_nodes) * 100.0, 1) if total_nodes else 0.0,
            "auto_skipped_count": len(mastered_nodes),
        },
        "roadmap_nodes": [
            {
                "id": n["id"],
                "code": n["code"],
                "title": n["title"],
                "phase": n["phase"],
                "gesp_level": n["gesp_level"],
                "category": n["category"],
                "mastery_score": n["mastery_score"],
                "status": n["status"],
                "unlocked": n["unlocked"],
                "unlock_source": n["unlock_source"],
                "auto_skipped": n["auto_skipped"],
                "quick_check_passed": n["quick_check_passed"],
                "lesson_id": n.get("lesson_id"),
                "problem_count": n["problem_count"],
            }
            for n in nodes
        ],
        "stats": {
            "solved_count": solved_count,
            "due_reviews_count": due_reviews_count,
            "pitfalls_count": pitfalls_count,
            "ai_tokens_used_today": used_today,
            "ai_tokens_limit_today": daily_limit,
        },
        "active_bootcamp": active_bootcamp,
        "active_exam_lock": {
            "locked": lock is not None,
            "attempt_id": lock["attempt_id"] if lock else None,
            "exam_id": lock["exam_id"] if lock else None,
        },
    }


async def recommend_next_problem(
    db: AsyncSession,
    *,
    user: User,
    node_id: str | None = None,
    track_code: str | None = None,
    study_mode: str | None = None,
    sprint_tier: str | None = None,
    exclude_ids: set[str] | None = None,
) -> tuple[Problem | None, dict[str, Any], list[Problem]]:
    """
    4-Dimensional Adaptive Next-Problem Recommender:
      Hard exclusions: NEVER 'exam_reserved' in usage_pools, NEVER copyright_status='review_required'.
      Gate 1: At least one solution has all non-target prerequisites satisfied.
      Gate 2: Cognitive Level Ramp (T1 -> T2 -> T3 -> T4) based on target node mastery & streak.
      Gate 3: 5-Dim Weakest Sub-Skill Matching.
      Gate 4: Difficulty matched to recent performance, with fresh cross-day checks first.
    """
    eff_mode = study_mode or user.study_mode or "foundation"
    eff_sprint = sprint_tier or user.sprint_target_tier or "T1_T2"
    excluded = set(exclude_ids or set())

    independent = await independent_node_ids(db, user)
    # Batched user state queries (ZERO N+1)
    mastery_rows = (
        await db.execute(select(UserMastery).where(UserMastery.user_id == user.id))
    ).scalars().all()
    mastery_map = {m.node_id: float(m.mastery_score) for m in mastery_rows}
    now = _utcnow()

    override_nids = set(
        (
            await db.execute(
                select(UserNodeOverride.node_id).where(UserNodeOverride.user_id == user.id)
            )
        ).scalars().all()
    )

    recent_subs = (
        await db.execute(
            select(Submission.verdict)
            .where(
                Submission.user_id == user.id,
                Submission.kind.in_(("oi_code", "oi_objective")),
                judged_attempt(),
                Submission.details["learning"]["kind"].as_string().in_(
                    ("retry", "first_independent", "mastered", "same_day")
                ),
            )
            .order_by(Submission.created_at.desc())
            .limit(40)
        )
    ).all()

    # V6: True total submission count (fixes SRS 40-sub dead bug where len(recent_subs)==40 froze 40%5==0!)
    total_subs_count = int(
        (
            await db.execute(
                select(func.count(Submission.id)).where(Submission.user_id == user.id, judged_attempt())
            )
        ).scalar()
        or 0
    )

    solved_ids: set[str] = set()
    best_rows = (
        await db.execute(
            select(Submission.problem_id, func.max(Submission.score), func.max(Submission.max_score))
            .where(Submission.user_id == user.id, judged_attempt())
            .group_by(Submission.problem_id)
        )
    ).all()
    for pid, bs, ms in best_rows:
        if ms and (bs or 0) >= ms:
            solved_ids.add(pid)

    # V6: Merge passed lesson ExampleAttempt problem_ids so "练" never re-pushes solved examples
    ex_att_rows = (
        await db.execute(
            select(
                ExampleAttempt.problem_id,
                ExampleAttempt.verdict,
                ExampleAttempt.score,
                ExampleAttempt.max_score,
            ).where(ExampleAttempt.user_id == user.id, judged_attempt(ExampleAttempt))
        )
    ).all()
    for pid, verd, sc, ms in ex_att_rows:
        if verd in ("AC", "PASS") or (ms and (sc or 0) >= int(ms * 0.8)):
            solved_ids.add(pid)

    # V6: Load canonical 68 nodes + unlock states so global "练" (node_id is None) NEVER jumps into locked nodes!
    canon_nodes = (
        await db.execute(
            select(KnowledgeNode)
            .join(Track, Track.id == KnowledgeNode.track_id)
            .where(
                KnowledgeNode.tenant_id == user.tenant_id,
                KnowledgeNode.is_canonical.is_(True),
                Track.competition == "oi",
            )
            .order_by(KnowledgeNode.phase.asc(), KnowledgeNode.sort_order.asc(), KnowledgeNode.code.asc())
        )
    ).scalars().all()
    canon_ids = [n.id for n in canon_nodes]
    node_phase_map: dict[str, int] = {n.id: int(n.phase or 0) for n in canon_nodes}
    unlocked_node_ids: set[str] = set()
    front_node_id: str | None = None

    passed_quizzes: set[str] = set()
    if canon_ids:
        edge_rows = (
            await db.execute(
                select(KnowledgeEdge.source_node_id, KnowledgeEdge.target_node_id).where(
                    KnowledgeEdge.tenant_id == user.tenant_id,
                    KnowledgeEdge.target_node_id.in_(canon_ids),
                )
            )
        ).all()
        prereqs_by_tgt: dict[str, list[str]] = defaultdict(list)
        for src, tgt in edge_rows:
            prereqs_by_tgt[tgt].append(src)

        comp_nids_rows = (
            await db.execute(
                select(Lesson.node_id, LessonCompletion.quick_check_passed)
                .join(LessonCompletion, LessonCompletion.lesson_id == Lesson.id)
                .where(
                    Lesson.node_id.in_(canon_ids),
                    LessonCompletion.user_id == user.id,
                )
            )
        ).all()
        passed_quizzes = {nid for nid, passed in comp_nids_rows if passed}

        for n in canon_nodes:
            prereqs = prereqs_by_tgt.get(n.id, [])
            is_unlk = (
                (n.id in override_nids)
                or (not prereqs)
                or all(
                    (pid in override_nids)
                    or (mastery_map.get(pid, 0.0) >= 80.0)
                    or (pid in passed_quizzes)
                    or (pid in independent and mastery_map.get(pid, 0.0) >= 55.0)
                    for pid in prereqs
                )
            )
            if is_unlk:
                unlocked_node_ids.add(n.id)
                if (
                    front_node_id is None and n.id not in override_nids
                    and mastery_map.get(n.id, 0.0) < (55.0 if n.id in independent else 80.0)
                ):
                    front_node_id = n.id
        if front_node_id is None and unlocked_node_ids:
            # All unlocked nodes mastered -> pick last unlocked node
            for n in reversed(canon_nodes):
                if n.id in unlocked_node_ids:
                    front_node_id = n.id
                    break

    # Calculate clean streak & ZPD target rating
    win_streak = 0
    fail_streak = 0
    for (verd,) in recent_subs:
        ok = verd in ("AC", "PASS")
        if ok:
            if fail_streak > 0:
                break
            win_streak += 1
        else:
            if win_streak > 0:
                break
            fail_streak += 1

    u_rating = int(user.oi_rating or 800)
    # Invert the same Elo model used below; calibrate against actual first attempts separately.
    target_prob = 0.65 if win_streak >= 2 else (0.75 if fail_streak >= 2 else 0.70)
    target_rating = max(600, min(2500, round(u_rating + 400 * math.log10(1 / target_prob - 1))))

    # Determine weakest 5-dim sub-skill (Gate 3)
    dim_ratings = {
        "impl": int(user.impl_rating or 800),
        "model": int(user.model_rating or 800),
        "thinking": int(user.thinking_rating or 800),
        "opt": int(user.opt_rating or 800),
        "theory": int(user.theory_rating or 800),
    }
    weakest_dim = min(dim_ratings.items(), key=lambda kv: kv[1])[0]

    # A due check always uses a fresh problem, even on a direct course link.
    pending_checks = sorted(
        (
            m for m in mastery_rows
            if m.node_id in independent and m.mastery_score >= 55.0
            and m.next_review_at is not None and _as_utc(m.next_review_at) <= now
            and (m.node_id == node_id if node_id else m.node_id in unlocked_node_ids)
        ),
        key=lambda m: _as_utc(m.next_review_at),
    )
    is_review = False
    target_node_id = node_id
    if pending_checks and (node_id or eff_mode == "foundation"):
        target_node_id = pending_checks[0].node_id
        is_review = True
    elif target_node_id is None and eff_mode == "foundation" and total_subs_count % 5 == 4:
        overdue_nodes = [
            m.node_id for m in mastery_rows
            if m.mastery_score >= 80.0 and m.node_id in unlocked_node_ids
            and m.next_review_at is not None and _as_utc(m.next_review_at) <= now
        ]
        if overdue_nodes:
            target_node_id = overdue_nodes[0]
            is_review = True

    # In global practice, start with the first unfinished lesson with satisfied prerequisites.
    fallback_unlocked_pool = False
    if target_node_id is None and not is_review and front_node_id is not None:
        target_node_id = front_node_id
        fallback_unlocked_pool = True

    # Resolve optional track filter node IDs once
    track_allowed_nids: set[str] | None = None
    track_obj: Track | None = None
    if track_code and node_id is None:
        track_obj = (
            await db.execute(
                select(Track).where(Track.tenant_id == user.tenant_id, Track.code == track_code)
            )
        ).scalar_one_or_none()
        if track_obj is not None:
            gtn_nids = (
                await db.execute(
                    select(GoalTrackNode.node_id).where(GoalTrackNode.track_id == track_obj.id)
                )
            ).scalars().all()
            if gtn_nids:
                track_allowed_nids = set(gtn_nids)

    tier_order = case(
        (Problem.quality_tier == "S", 0),
        (Problem.quality_tier == "A", 1),
        (Problem.quality_tier == "B", 2),
        else_=3,
    )

    async def _fetch_candidates_for_nodes(scope_nids: set[str] | None) -> list[Problem]:
        cand_stmt = (
            select(Problem)
            .options(
                joinedload(Problem.track),
                joinedload(Problem.node),
                selectinload(Problem.node_links),
                selectinload(Problem.solutions),
            )
            .where(
                Problem.tenant_id == user.tenant_id,
                *(unseen_practice_filters(user.id) if is_review else student_practice_filters()),
            )
        )
        if excluded or solved_ids:
            cand_stmt = cand_stmt.where(Problem.id.notin_(excluded | solved_ids))
        if scope_nids is not None and not scope_nids:
            return []
        if scope_nids:
            scope_list = list(scope_nids)
            pkn_pids = (
                await db.execute(
                    select(ProblemKnowledgeNode.problem_id).where(
                        ProblemKnowledgeNode.tenant_id == user.tenant_id,
                        ProblemKnowledgeNode.node_id.in_(scope_list),
                    )
                )
            ).scalars().all()
            if pkn_pids and not is_review and node_id:
                cand_stmt = cand_stmt.where(
                    (Problem.node_id.in_(scope_list)) | (Problem.id.in_(pkn_pids))
                )
            else:
                cand_stmt = cand_stmt.where(Problem.node_id.in_(scope_list))
        elif track_obj is not None:
            cand_stmt = cand_stmt.where(Problem.track_id == track_obj.id)

        cand_stmt = cand_stmt.order_by(
            func.abs(Problem.difficulty_rating - target_rating),
            tier_order,
        ).limit(200)
        return list((await db.execute(cand_stmt)).scalars().unique().all())

    known = passed_quizzes | override_nids | {
        nid for nid, score in mastery_map.items() if score >= (55 if nid in independent else 80)
    }
    seen = await past_origins(db, user)
    cause = None
    if target_node_id:
        last_error = (await db.execute(
            select(MistakeBook.problem_id, MistakeBook.error_tag).where(
                MistakeBook.user_id == user.id, MistakeBook.tenant_id == user.tenant_id,
                MistakeBook.status != "resolved", MistakeBook.node_id == target_node_id,
            ).order_by(MistakeBook.updated_at.desc()).limit(1)
        )).first()
        if last_error:
            tag = await db.scalar(select(MistakeReflection.tag).where(
                MistakeReflection.tenant_id == user.tenant_id, MistakeReflection.user_id == user.id,
                MistakeReflection.problem_id == last_error.problem_id,
            ).order_by(MistakeReflection.created_at.desc()).limit(1))
            cause = trouble_tag(tag, last_error.error_tag)

    def _score_candidates(
        raw_cands: list[Problem],
        *,
        active_target_nid: str | None,
        allowed_scope: set[str] | None,
    ) -> tuple[list[tuple[float, Problem, str | None]], list[str]]:
        focus_mastery = mastery_map.get(active_target_nid, 50.0) if active_target_nid else 50.0
        if eff_mode == "sprint":
            des_cogs = (
                ["T1", "T2"] if eff_sprint == "T1_T2" else (["T3", "T4"] if eff_sprint == "T3_T4" else ["T1", "T2", "T3", "T4"])
            )
        elif focus_mastery < 40.0:
            des_cogs = ["T1", "T2"]
        elif focus_mastery < 65.0:
            des_cogs = ["T2", "T1", "T3"]
        elif focus_mastery < 85.0:
            des_cogs = ["T3", "T2", "T4"]
        else:
            des_cogs = ["T4", "T3"]

        non_ex_scored: list[tuple[float, Problem, str | None]] = []
        ex_scored: list[tuple[float, Problem, str | None]] = []

        for p in raw_cands:
            if p.id in excluded:
                continue
            if p.id in solved_ids:
                continue

            # A secondary tag must not bypass the main lesson's prerequisites.
            if not node_id and p.node_id not in unlocked_node_ids:
                continue
            # Strictly prevent locked-node bleed in global mode
            if allowed_scope is not None:
                if p.node_id not in allowed_scope:
                    continue

            cur_target = active_target_nid or p.node_id
            unlocked_via = first_accessible_solution(p, known, cur_target)
            if unlocked_via is None:
                continue
            familiar = bool(problem_origins(p) & seen)
            if familiar and is_review:
                continue

            # Gate 2: Cognitive alignment score
            cog = (p.cognitive_level or "T2").upper()
            if cog == des_cogs[0]:
                cog_score = 35.0
            elif cog in des_cogs:
                cog_score = 22.0
            else:
                cog_score = 5.0

            # Gate 3: 5-Dim weakest sub-skill alignment
            d_weights = normalize_dimension_weights(p.dimension_weights)
            dim_score = d_weights.get(weakest_dim, 0.2) * 40.0

            # Gate 4: ZPD 65-75% pass probability closeness
            p_rating = int(p.difficulty_rating or 1000)
            rating_diff = abs(p_rating - target_rating)
            zpd_score = max(0.0, 40.0 - rating_diff / 15.0)

            # V7.1 Quality Gate & Multi-Solution Boost + Phase 0-1 Chinese title boost
            tier_bonus = 12.0 if p.quality_tier == "S" else (8.0 if p.quality_tier == "A" else 0.0)
            tier_bonus += 10.0
            verified_sol_count = sum(1 for s in (p.solutions or []) if bool(s.is_verified))
            if verified_sol_count >= 3:
                tier_bonus += 15.0
            elif verified_sol_count == 2:
                tier_bonus += 8.0
            if track_allowed_nids and p.node_id in track_allowed_nids:
                tier_bonus += 4.0
            eff_phase = node_phase_map.get(cur_target, int(p.node.phase or 2) if p.node else 2)
            if eff_phase <= 1 and _CJK_CHAR_RE.search(p.title or ""):
                tier_bonus += 18.0

            total_rank = cog_score + dim_score + zpd_score + tier_bonus
            if p.node_id == target_node_id and rating_diff <= 200 and addresses(p, cause):
                total_rank += 25.0
            if familiar:
                total_rank -= 250.0
            # A fixed display can be memorised. Prefer tasks that react to input for delayed recall.
            cases = (p.eval_spec or {}).get("testcases") or []
            if is_review and p.kind == "oi_code" and cases and all(
                isinstance(case, dict) and not str(case.get("input", "")).strip() for case in cases
            ):
                total_rank -= 75.0

            # V6: Distinguish role == 'example' vs practice problems
            links = list(p.node_links or [])
            if active_target_nid:
                node_roles = [lnk.role for lnk in links if lnk.node_id == active_target_nid]
                is_example_role = bool(node_roles) and all(r == "example" for r in node_roles)
            else:
                is_example_role = bool(links) and all(lnk.role == "example" for lnk in links)

            if is_example_role or "example" in (p.usage_pools or []):
                ex_scored.append((total_rank, p, unlocked_via))
            else:
                non_ex_scored.append((total_rank, p, unlocked_via))

        non_ex_scored.sort(key=lambda item: item[0], reverse=True)
        ex_scored.sort(key=lambda item: item[0], reverse=True)
        # V6: Default exclude role=='example'; only fall back to examples when fewer than 2 practice problems exist!
        if len(non_ex_scored) >= 2:
            return non_ex_scored, des_cogs
        return [*non_ex_scored, *ex_scored], des_cogs

    async def _select_scored_in_scope(
        scope_nids: set[str] | None,
        *,
        active_target_nid: str | None,
        allowed_scope: set[str] | None,
    ) -> tuple[list[tuple[float, Problem, str | None]], list[str]]:
        return _score_candidates(
            await _fetch_candidates_for_nodes(scope_nids),
            active_target_nid=active_target_nid,
            allowed_scope=allowed_scope,
        )

    # Primary search scope
    if target_node_id:
        scored, desired_cogs = await _select_scored_in_scope(
            {target_node_id},
            active_target_nid=target_node_id,
            allowed_scope=None,
        )
        # First try the rest of the unlocked pool when a review runs out of fresh problems.
        if not scored and is_review and node_id is None:
            # A due check without a fresh matching item must not block the global queue.
            # Keep the due state, offer a different open lesson and never count it as this review.
            is_review = False
            fallback_unlocked_pool = True
        if not scored and fallback_unlocked_pool and unlocked_node_ids:
            broader_scope = (
                (unlocked_node_ids & track_allowed_nids)
                if (track_allowed_nids and (unlocked_node_ids & track_allowed_nids))
                else unlocked_node_ids
            )
            broader_scope = broader_scope - {target_node_id}
            scored, desired_cogs = await _select_scored_in_scope(
                broader_scope,
                active_target_nid=None,
                allowed_scope=broader_scope,
            )
    else:
        scope = (
            (unlocked_node_ids & track_allowed_nids)
            if (unlocked_node_ids and track_allowed_nids and (unlocked_node_ids & track_allowed_nids))
            else (unlocked_node_ids or track_allowed_nids)
        )
        scored, desired_cogs = await _select_scored_in_scope(
            scope,
            active_target_nid=None,
            allowed_scope=scope,
        )
    if not scored:
        return None, {
            "mode": "ebbinghaus_review" if is_review else eff_mode,
            "gate1_unlocked_via_solution": None,
            "gate2_cognitive_level": desired_cogs[0],
            "gate3_target_dimension": weakest_dim,
            "gate3_target_dimension_label": DIM_LABELS[weakest_dim],
            "gate4_target_rating": target_rating,
            "problem_rating": target_rating,
            "estimated_pass_prob": None,
            "is_review": is_review,
            "reason": "这节课暂时没有合适的新题。可以先回讲义看例子，或换个学过的内容练习。",
        }, []

    _, best_p, best_sol = scored[0]
    p_rating = int(best_p.difficulty_rating or 1000)
    est_prob = round(1.0 / (1.0 + math.pow(10.0, (p_rating - u_rating) / 400.0)), 2)
    alts: list[Problem] = []
    occupied = problem_origins(best_p)
    for _, candidate, _ in scored[1:]:
        keys = problem_origins(candidate)
        if occupied & keys or seen & keys:
            continue
        alts.append(candidate)
        occupied.update(keys)
        if len(alts) == 3:
            break

    if is_review:
        reason = "上次你自己做对过。今天换道题，看看还记不记得。"
    elif "example" in (best_p.usage_pools or []) or any(lnk.role == "example" for lnk in best_p.node_links):
        reason = "这是一道例题，先自己推一遍，再对照讲解找不同。"
    elif problem_origins(best_p) & seen:
        reason = "这道题或它的另一个版本你接触过。这次练订正，做完后再找一道新题试试。"
    elif cause and best_p.node_id == target_node_id and addresses(best_p, cause):
        reason = CAUSE_PROMPTS[cause]
    elif fail_streak >= 2:
        reason = "先用最小的例子走一遍，看看哪一步和预想的不一样。"
    else:
        reason = "先想想输入和输出之间有什么关系，再动手写。"

    meta = {
        "mode": "ebbinghaus_review" if is_review else eff_mode,
        "gate1_unlocked_via_solution": best_sol,
        "gate2_cognitive_level": best_p.cognitive_level,
        "gate3_target_dimension": weakest_dim,
        "gate3_target_dimension_label": DIM_LABELS[weakest_dim],
        "gate4_target_rating": target_rating,
        "problem_rating": p_rating,
        "estimated_pass_prob": est_prob,
        "is_review": is_review,
        "reason": reason,
    }
    return best_p, meta, alts


async def build_adaptive_dashboard(db: AsyncSession, user: User, track: Track) -> dict[str, Any]:
    """V1-compatible adaptive dashboard kept 100% functional alongside V2 /adaptive/closed-loop."""
    graph = await build_track_graph_for_user(db, user, track)
    nodes = graph["nodes"]
    node_ids = [n["id"] for n in nodes]
    node_map = {n["id"]: n for n in nodes}

    cat_scores: dict[str, list[float]] = defaultdict(list)
    mastered_count = 0
    total_score = 0.0
    for n in nodes:
        cat_scores[n["category"]].append(float(n["mastery_score"]))
        total_score += float(n["mastery_score"])
        if n["mastery_score"] >= 80:
            mastered_count += 1

    overall_mastery = round(total_score / len(nodes), 1) if nodes else 0.0
    radar = [
        {"dimension": cat, "score": round(sum(vals) / len(vals), 1), "full_mark": 100}
        for cat, vals in cat_scores.items()
    ]

    lessons = (
        await db.execute(
            select(Lesson).where(Lesson.node_id.in_(node_ids)).order_by(Lesson.sort_order)
        )
    ).scalars().all() if node_ids else []
    lessons_by_node: dict[str, list[Lesson]] = defaultdict(list)
    for ls in lessons:
        lessons_by_node[ls.node_id].append(ls)

    completed_lesson_ids = set(
        (
            await db.execute(
                select(LessonCompletion.lesson_id).where(LessonCompletion.user_id == user.id)
            )
        ).scalars().all()
    )

    problems = (
        await db.execute(
            select(Problem)
            .where(
                Problem.node_id.in_(node_ids),
                Problem.is_archived.is_(False),
                Problem.copyright_status == "clean",
                Problem.audit_status.in_(VERIFIED_AUDIT_STATUSES),
                ~cast(Problem.usage_pools, String).ilike('%"exam_reserved"%'),
            )
            .order_by(Problem.difficulty, Problem.pid)
            .limit(120)
        )
    ).scalars().all() if node_ids else []
    problems_by_node: dict[str, list[Problem]] = defaultdict(list)
    for p in problems:
        if "exam_reserved" not in (p.usage_pools or []):
            problems_by_node[p.node_id].append(p)

    sub_agg_rows = (
        await db.execute(
            select(
                Submission.problem_id,
                func.max(Submission.score).label("best_score"),
                func.max(Submission.max_score).label("max_score"),
            )
            .where(Submission.user_id == user.id)
            .group_by(Submission.problem_id)
        )
    ).all()
    solved_problem_ids = {
        pid for pid, best_s, max_s in sub_agg_rows if max_s and best_s >= int(max_s * 0.8)
    }

    now = _utcnow()
    mistakes = (
        await db.execute(
            select(MistakeBook)
            .where(MistakeBook.user_id == user.id, MistakeBook.status != "resolved")
            .order_by(MistakeBook.next_review_at)
        )
    ).scalars().all()
    due_mistakes = [m for m in mistakes if _as_utc(m.next_review_at) <= now]
    track_mistakes = [m for m in mistakes if m.node_id in node_map]

    class_ids = (
        await db.execute(select(ClassMember.class_id).where(ClassMember.user_id == user.id))
    ).scalars().all()
    active_assignments_count = (
        int(
            (
                await db.execute(
                    select(func.count(Assignment.id)).where(Assignment.class_id.in_(class_ids))
                )
            ).scalar()
            or 0
        )
        if class_ids
        else 0
    )

    today_tasks: list[dict[str, Any]] = []
    any_attempt = any(n["status"] != "unstarted" for n in nodes)

    if not any_attempt and nodes:
        today_tasks.append(
            {
                "id": f"diag-{track.code}",
                "task_type": "diagnostic",
                "title": f"{track.name} 入门学情诊断",
                "subtitle": "15 分钟定级测评，生成个人薄弱图谱",
                "node_id": nodes[0]["id"],
                "node_title": nodes[0]["title"],
                "target_id": track.code,
                "problem_kind": None,
                "difficulty": 1,
                "reason": "尚未完成本赛段学情诊断",
                "completed": False,
            }
        )

    problem_lookup = {p.id: p for p in problems}
    for m in track_mistakes[:2]:
        prob = problem_lookup.get(m.problem_id)
        if not prob:
            continue
        node = node_map.get(m.node_id)
        today_tasks.append(
            {
                "id": f"review-{m.id}",
                "task_type": "review",
                "title": f"错题复刷：{prob.title}",
                "subtitle": f"上次错因 {m.error_tag} · 遗忘曲线巩固",
                "node_id": m.node_id,
                "node_title": node["title"] if node else "",
                "target_id": prob.id,
                "problem_kind": prob.kind,
                "difficulty": prob.difficulty,
                "reason": "艾宾浩斯遗忘曲线到期复刷",
                "completed": False,
            }
        )

    candidate_nodes = sorted(
        [n for n in nodes if n["unlocked"] and n["mastery_score"] < 80],
        key=lambda n: (n["mastery_score"], -n["exam_weight"], n["sort_order"]),
    ) or sorted(nodes, key=lambda n: (n["mastery_score"], n["sort_order"]))

    lesson_added = 0
    for n in candidate_nodes:
        if lesson_added >= 1:
            break
        for ls in lessons_by_node.get(n["id"], []):
            if ls.id not in completed_lesson_ids:
                today_tasks.append(
                    {
                        "id": f"lesson-{ls.id}",
                        "task_type": "lesson",
                        "title": ls.title,
                        "subtitle": f"交互精学 · 约 {ls.estimated_minutes} 分钟",
                        "node_id": n["id"],
                        "node_title": n["title"],
                        "target_id": ls.id,
                        "problem_kind": None,
                        "difficulty": n["difficulty"],
                        "reason": f"当前掌握度 {int(n['mastery_score'])}%，建议先精学核心原理",
                        "completed": False,
                    }
                )
                lesson_added += 1
                break

    practice_added = 0
    for n in candidate_nodes:
        if practice_added >= 3:
            break
        for p in problems_by_node.get(n["id"], []):
            if p.id not in solved_problem_ids:
                today_tasks.append(
                    {
                        "id": f"problem-{p.id}",
                        "task_type": "problem",
                        "title": p.title,
                        "subtitle": f"L{p.difficulty} 靶向闯关 · {p.pid}",
                        "node_id": n["id"],
                        "node_title": n["title"],
                        "target_id": p.id,
                        "problem_kind": p.kind,
                        "difficulty": p.difficulty,
                        "reason": f"提升「{n['title']}」熟练度至 80%+",
                        "completed": False,
                    }
                )
                practice_added += 1
                if practice_added >= 3:
                    break

    lock = await cache.get_exam_lock(user.id)
    if lock is None:
        active_att = (
            await db.execute(
                select(ExamAttempt)
                .where(ExamAttempt.user_id == user.id, ExamAttempt.status == "in_progress")
                .order_by(ExamAttempt.started_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if active_att and _as_utc(active_att.ends_at) > now:
            lock = {"exam_id": active_att.exam_id, "attempt_id": active_att.id}

    provider_limit = (
        await db.execute(
            select(AIProvider.daily_token_limit_per_student)
            .where(AIProvider.tenant_id == user.tenant_id, AIProvider.is_active.is_(True))
            .order_by(AIProvider.is_default.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    daily_limit = int(provider_limit or get_settings().DEFAULT_DAILY_TOKEN_LIMIT)
    used_today = await cache.get_daily_tokens_used(user.id)

    countdown_days: int | None = None
    if user.exam_target_date:
        countdown_days = max(0, (user.exam_target_date - date.today()).days)

    total_nodes = len(nodes)
    return {
        "track": graph["track"],
        "exam_countdown_days": countdown_days,
        "overall_mastery": overall_mastery,
        "stage_progress": {
            "mastered_nodes": mastered_count,
            "total_nodes": total_nodes,
            "percent": round((mastered_count / total_nodes) * 100.0, 1) if total_nodes else 0.0,
        },
        "radar": radar,
        "today_tasks": today_tasks,
        "stats": {
            "solved_count": len(solved_problem_ids),
            "due_reviews_count": len(due_mistakes),
            "active_assignments_count": active_assignments_count,
            "ai_tokens_used_today": used_today,
            "ai_tokens_limit_today": daily_limit,
        },
        "active_exam_lock": {
            "locked": lock is not None,
            "attempt_id": lock["attempt_id"] if lock else None,
            "exam_id": lock["exam_id"] if lock else None,
        },
    }
