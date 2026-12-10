from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache
from app.core.config import get_settings
from app.models.entities import (
    AIProvider,
    Assignment,
    ClassMember,
    ExamAttempt,
    KnowledgeEdge,
    KnowledgeNode,
    Lesson,
    LessonCompletion,
    MistakeBook,
    Problem,
    Submission,
    Track,
    User,
    UserMastery,
)

EBBINGHAUS_DAYS = [1, 3, 7, 15, 30]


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
) -> tuple[int, bool]:
    """Update UserMastery for problem.node_id and record/advance MistakeBook."""
    now = _utcnow()
    ratio = (score / max_score) if max_score > 0 else 0.0
    is_passed = verdict in ("AC", "PASS") or ratio >= 0.8

    stmt = select(UserMastery).where(
        UserMastery.user_id == user.id,
        UserMastery.node_id == problem.node_id,
    )
    mastery = (await db.execute(stmt)).scalar_one_or_none()
    if mastery is None:
        mastery = UserMastery(
            tenant_id=user.tenant_id,
            user_id=user.id,
            node_id=problem.node_id,
            mastery_score=0.0,
            confidence=0.0,
            attempts_count=0,
            correct_count=0,
        )
        db.add(mastery)

    old_score = float(mastery.mastery_score)
    mastery.attempts_count += 1
    if is_passed:
        mastery.correct_count += 1

    # Smooth difficulty-weighted mastery update
    diff_bonus = min(10.0, (problem.difficulty - 1) * 2.5)
    target = min(100.0, ratio * 100.0 + (diff_bonus if is_passed else 0.0))
    if mastery.attempts_count == 1:
        new_score = max(15.0 if ratio > 0 else 10.0, round(target * 0.85, 1))
        if is_passed and new_score < 78.0:
            new_score = 80.0
    elif is_passed:
        gain = max(8.0, (100.0 - old_score) * 0.45)
        new_score = min(100.0, round(max(old_score + gain, target), 1))
    else:
        blended = old_score * 0.72 + target * 0.28
        new_score = max(10.0, min(old_score, round(blended, 1)))

    mastery.mastery_score = new_score
    mastery.confidence = round(min(1.0, mastery.attempts_count / 5.0), 2)
    mastery.next_review_at = now + (timedelta(days=7) if is_passed else timedelta(days=1))
    mastery.updated_at = now

    # Mistake Book synchronization
    added_to_mistakes = False
    m_stmt = select(MistakeBook).where(
        MistakeBook.user_id == user.id,
        MistakeBook.problem_id == problem.id,
    )
    mistake = (await db.execute(m_stmt)).scalar_one_or_none()

    if not is_passed:
        added_to_mistakes = True
        error_tag = verdict
        if problem.kind in ("oi_objective", "llm_objective"):
            error_tag = "OBJECTIVE_WRONG"
        elif problem.kind == "llm_prompt":
            error_tag = "RUBRIC_LOW"

        wrong_summary = details.get("summary") or details.get("overall_feedback") or f"评测结果: {verdict} ({score}/{max_score})"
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
                next_review_at=now + timedelta(days=1),
            )
            db.add(mistake)
        else:
            mistake.last_submission_id = submission_id
            mistake.error_tag = error_tag
            mistake.last_score = score
            mistake.wrong_detail = wrong_payload
            mistake.status = "open"
            mistake.next_review_at = now + timedelta(days=1)
            mistake.updated_at = now
    elif mistake is not None and mistake.status != "resolved":
        mistake.last_submission_id = submission_id
        mistake.last_score = score
        mistake.review_count += 1
        mistake.status = "resolved" if mistake.review_count >= 2 else "reviewing"
        mistake.next_review_at = now + next_ebbinghaus_interval(mistake.review_count)
        mistake.updated_at = now

    return int(round(new_score - old_score)), added_to_mistakes


async def get_cached_track_static_graph(db: AsyncSession, tenant_id: str, track: Track) -> dict[str, Any]:
    """Cache track's static DAG structure (nodes, edges, lesson/problem counts) in Redis."""
    cache_key = f"graph_static:{tenant_id}:{track.id}"
    cached = await cache.get_json(cache_key)
    if cached is not None:
        return cached

    nodes = (
        await db.execute(
            select(KnowledgeNode)
            .where(KnowledgeNode.tenant_id == tenant_id, KnowledgeNode.track_id == track.id)
            .order_by(KnowledgeNode.sort_order, KnowledgeNode.code)
        )
    ).scalars().all()
    edges = (
        await db.execute(
            select(KnowledgeEdge).where(
                KnowledgeEdge.tenant_id == tenant_id,
                KnowledgeEdge.track_id == track.id,
            )
        )
    ).scalars().all()

    node_ids = [n.id for n in nodes]
    lesson_counts: dict[str, int] = {}
    problem_counts: dict[str, int] = {}
    if node_ids:
        l_rows = (
            await db.execute(
                select(Lesson.node_id, func.count(Lesson.id))
                .where(Lesson.node_id.in_(node_ids))
                .group_by(Lesson.node_id)
            )
        ).all()
        lesson_counts = {nid: int(cnt) for nid, cnt in l_rows}

        p_rows = (
            await db.execute(
                select(Problem.node_id, func.count(Problem.id))
                .where(Problem.node_id.in_(node_ids))
                .group_by(Problem.node_id)
            )
        ).all()
        problem_counts = {nid: int(cnt) for nid, cnt in p_rows}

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
                "category": n.category,
                "difficulty": n.difficulty,
                "exam_weight": n.exam_weight,
                "position_x": n.position_x,
                "position_y": n.position_y,
                "summary": n.summary,
                "sort_order": n.sort_order,
                "lesson_count": lesson_counts.get(n.id, 0),
                "problem_count": problem_counts.get(n.id, 0),
            }
            for n in nodes
        ],
        "edges": [
            {
                "id": e.id,
                "source_node_id": e.source_node_id,
                "target_node_id": e.target_node_id,
                "relation": e.relation,
            }
            for e in edges
        ],
    }
    await cache.set_json(cache_key, payload, ttl=300)
    return payload


async def invalidate_track_cache(tenant_id: str) -> None:
    await cache.delete_prefix(f"tracks:{tenant_id}:")
    await cache.delete_prefix(f"graph_static:{tenant_id}:")


async def build_track_graph_for_user(db: AsyncSession, user: User, track: Track) -> dict[str, Any]:
    static = await get_cached_track_static_graph(db, user.tenant_id, track)
    node_ids = [n["id"] for n in static["nodes"]]
    mastery_map: dict[str, UserMastery] = {}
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

    prereqs_by_target: dict[str, list[str]] = defaultdict(list)
    for e in static["edges"]:
        prereqs_by_target[e["target_node_id"]].append(e["source_node_id"])

    enriched_nodes = []
    for n in static["nodes"]:
        m = mastery_map.get(n["id"])
        score = round(float(m.mastery_score), 1) if m else 0.0
        attempts = int(m.attempts_count) if m else 0
        prereqs = prereqs_by_target.get(n["id"], [])
        unlocked = True
        if prereqs:
            unlocked = all(
                (mastery_map.get(pid) is not None and mastery_map[pid].mastery_score >= 50.0)
                for pid in prereqs
            )
        enriched_nodes.append(
            {
                **n,
                "mastery_score": score,
                "status": mastery_status(score, attempts),
                "unlocked": unlocked,
                "next_review_at": m.next_review_at.isoformat() if m and m.next_review_at else None,
            }
        )

    return {
        "track": static["track"],
        "nodes": enriched_nodes,
        "edges": static["edges"],
    }


async def build_adaptive_dashboard(db: AsyncSession, user: User, track: Track) -> dict[str, Any]:
    graph = await build_track_graph_for_user(db, user, track)
    nodes = graph["nodes"]
    node_ids = [n["id"] for n in nodes]
    node_map = {n["id"]: n for n in nodes}

    # Radar grouped by category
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
        {
            "dimension": cat,
            "score": round(sum(vals) / len(vals), 1),
            "full_mark": 100,
        }
        for cat, vals in cat_scores.items()
    ]

    # Batched queries (ZERO N+1) for lessons, completions, problems, solved, due mistakes, assignments
    lessons = (
        await db.execute(
            select(Lesson)
            .where(Lesson.node_id.in_(node_ids))
            .order_by(Lesson.sort_order)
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
            .where(Problem.node_id.in_(node_ids))
            .order_by(Problem.difficulty, Problem.pid)
        )
    ).scalars().all() if node_ids else []
    problems_by_node: dict[str, list[Problem]] = defaultdict(list)
    for p in problems:
        problems_by_node[p.node_id].append(p)

    # Best score per problem for this user (single SQL aggregation)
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
    solved_problem_ids: set[str] = set()
    for pid, best_s, max_s in sub_agg_rows:
        if max_s and best_s >= int(max_s * 0.8):
            solved_problem_ids.add(pid)

    now = _utcnow()
    mistakes = (
        await db.execute(
            select(MistakeBook)
            .where(
                MistakeBook.user_id == user.id,
                MistakeBook.status != "resolved",
            )
            .order_by(MistakeBook.next_review_at)
        )
    ).scalars().all()
    due_mistakes = [m for m in mistakes if _as_utc(m.next_review_at) <= now]
    track_mistakes = [m for m in mistakes if m.node_id in node_map]

    # Active class assignments count
    class_ids = (
        await db.execute(select(ClassMember.class_id).where(ClassMember.user_id == user.id))
    ).scalars().all()
    active_assignments_count = 0
    if class_ids:
        active_assignments_count = int(
            (
                await db.execute(
                    select(func.count(Assignment.id)).where(Assignment.class_id.in_(class_ids))
                )
            ).scalar()
            or 0
        )

    # Assemble adaptive today_tasks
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

    # Priority 1: due / open mistakes in this track (up to 2)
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

    # Priority 2: unlocked weak/unstarted nodes sorted by lowest mastery + highest exam_weight
    candidate_nodes = sorted(
        [n for n in nodes if n["unlocked"] and n["mastery_score"] < 80],
        key=lambda n: (n["mastery_score"], -n["exam_weight"], n["sort_order"]),
    )
    if not candidate_nodes:
        candidate_nodes = sorted(nodes, key=lambda n: (n["mastery_score"], n["sort_order"]))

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

    # Priority 3: tiered practice problems (up to 3)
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

    # Active exam lock state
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

    # AI quota limit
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
