from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import String, case, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.entities import (
    Bootcamp,
    BootcampDailyPlan,
    BootcampMember,
    ExamAttempt,
    KnowledgeNode,
    Lesson,
    Problem,
    ProblemSolution,
    Submission,
    Track,
    User,
)
from app.services.normalizers import normalize_target_award
from app.services.problem_sources import BLOCKED_AUDIT_STATUSES, VERIFIED_AUDIT_STATUSES

# Award Benchmark Matrix aligned with v2_oi_closed_loop_plan.md & node_catalog.json
AWARD_BENCHMARKS: dict[str, dict[str, Any]] = {
    "gesp_1": {"name": "GESP 1级过级", "phases": [0], "gesp_max": 1, "rating": 720, "green": 0.80, "mock_pass": 65, "max_mock": 100, "track": "oi_gesp"},
    "gesp_2": {"name": "GESP 2级过级", "phases": [0], "gesp_max": 2, "rating": 820, "green": 0.80, "mock_pass": 65, "max_mock": 100, "track": "oi_gesp"},
    "gesp_3": {"name": "GESP 3级过级", "phases": [0, 1], "gesp_max": 3, "rating": 950, "green": 0.80, "mock_pass": 65, "max_mock": 100, "track": "oi_gesp"},
    "gesp_4": {"name": "GESP 4级过级", "phases": [0, 1], "gesp_max": 4, "rating": 1080, "green": 0.80, "mock_pass": 65, "max_mock": 100, "track": "oi_gesp"},
    "gesp_5": {"name": "GESP 5级过级", "phases": [1, 2], "gesp_max": 5, "rating": 1220, "green": 0.80, "mock_pass": 65, "max_mock": 100, "track": "oi_gesp"},
    "gesp_6": {"name": "GESP 6级过级", "phases": [2], "gesp_max": 6, "rating": 1350, "green": 0.80, "mock_pass": 65, "max_mock": 100, "track": "oi_gesp"},
    "gesp_7": {"name": "GESP 7级过级", "phases": [2, 3], "gesp_max": 7, "rating": 1520, "green": 0.80, "mock_pass": 65, "max_mock": 100, "track": "oi_gesp"},
    "gesp_8": {"name": "GESP 8级过级", "phases": [3], "gesp_max": 8, "rating": 1720, "green": 0.80, "mock_pass": 65, "max_mock": 100, "track": "oi_gesp"},
    "csp_j_2": {"name": "CSP-J 二等奖", "phases": [0, 1, 2], "gesp_max": None, "rating": 1150, "green": 0.70, "mock_pass": 185, "max_mock": 400, "track": "oi_csp_j"},
    "csp_j_1": {"name": "CSP-J 一等奖", "phases": [0, 1, 2], "gesp_max": None, "rating": 1380, "green": 0.85, "mock_pass": 265, "max_mock": 400, "track": "oi_csp_j"},
    "csp_s_2": {"name": "CSP-S 二等奖", "phases": [2, 3], "gesp_max": None, "rating": 1500, "green": 0.65, "mock_pass": 145, "max_mock": 400, "track": "oi_csp_s"},
    "csp_s_1": {"name": "CSP-S 一等奖", "phases": [2, 3], "gesp_max": None, "rating": 1780, "green": 0.80, "mock_pass": 240, "max_mock": 400, "track": "oi_csp_s"},
    "noip_2": {"name": "NOIP 二等奖", "phases": [3, 4], "gesp_max": None, "rating": 1750, "green": 0.65, "mock_pass": 170, "max_mock": 400, "track": "oi_noip"},
    "noip_1": {"name": "NOIP 一等奖", "phases": [3, 4], "gesp_max": None, "rating": 1980, "green": 0.70, "mock_pass": 265, "max_mock": 400, "track": "oi_noip"},
    "provincial": {"name": "省选进队冲刺", "phases": [4, 5], "gesp_max": None, "rating": 2250, "green": 0.75, "mock_pass": 320, "max_mock": 600, "track": "oi_provincial"},
}

PROVINCE_RATING_DELTA = {"strong": 100, "normal": 0, "light": -80}
PROVINCE_MOCK_DELTA = {"strong": 25, "normal": 0, "light": -20}


def get_benchmark(target_award: str, province_tier: str = "normal") -> dict[str, Any]:
    norm = normalize_target_award(target_award)
    base = AWARD_BENCHMARKS.get(norm, AWARD_BENCHMARKS["csp_j_1"])
    r_delta = PROVINCE_RATING_DELTA.get(province_tier, 0)
    m_delta = PROVINCE_MOCK_DELTA.get(province_tier, 0) if base["max_mock"] >= 400 else 0
    return {
        "code": norm,
        "name": base["name"],
        "track_code": base["track"],
        "required_phases": list(base["phases"]),
        "gesp_max": base["gesp_max"],
        "target_rating": base["rating"] + r_delta,
        "target_green_rate": base["green"],
        "target_mock_score": max(50, base["mock_pass"] + m_delta),
        "max_mock_score": base["max_mock"],
    }


async def compute_award_readiness(
    db: AsyncSession,
    *,
    user: User,
    bootcamp: Bootcamp,
    target_nodes: list[KnowledgeNode],
    mastery_map: dict[str, float],
) -> tuple[float, dict[str, float], float]:
    """
    Live 3-in-1 Award Readiness Formula:
      40% core green-node rate + 30% rating ratio + 30% recent 2 mock exams ratio.
    Also returns gap_hours required to finish unmastered target nodes.
    """
    bench = get_benchmark(bootcamp.target_award, bootcamp.province_tier)
    green_cnt = sum(1 for n in target_nodes if mastery_map.get(n.id, 0.0) >= 80.0)
    core_green_pct = (green_cnt / len(target_nodes) * 100.0) if target_nodes else 0.0
    green_ratio = min(1.0, (core_green_pct / 100.0) / max(0.1, bench["target_green_rate"]))

    # Compute gap hours for unmastered nodes
    gap_hours = 0.0
    for n in target_nodes:
        sc = mastery_map.get(n.id, 0.0)
        if sc < 80.0:
            rem_frac = max(0.25, (80.0 - sc) / 80.0)
            gap_hours += float(n.estimated_hours or 2.5) * rem_frac

    u_rating = int(user.oi_rating or 800)
    rating_ratio = min(1.0, max(0.0, (u_rating - 500) / max(200, bench["target_rating"] - 500)))

    # Recent 2 submitted mock exams
    recent_exams = (
        await db.execute(
            select(ExamAttempt.score, ExamAttempt.max_score)
            .where(ExamAttempt.user_id == user.id, ExamAttempt.status == "submitted")
            .order_by(ExamAttempt.submitted_at.desc())
            .limit(2)
        )
    ).all()
    if recent_exams:
        avg_exam_pct = sum((s / m) if m > 0 else 0.0 for s, m in recent_exams) / len(recent_exams)
        target_exam_pct = bench["target_mock_score"] / max(1, bench["max_mock_score"])
        mock_ratio = min(1.0, avg_exam_pct / max(0.2, target_exam_pct))
    else:
        mock_ratio = min(1.0, rating_ratio * 0.75)

    readiness = round((0.40 * green_ratio + 0.30 * rating_ratio + 0.30 * mock_ratio) * 100.0, 1)
    breakdown = {
        "core_green_rate": round(core_green_pct, 1),
        "rating_rate": round(rating_ratio * 100.0, 1),
        "mock_rate": round(mock_ratio * 100.0, 1),
    }
    return readiness, breakdown, round(gap_hours, 1)


def classify_feasibility_and_tier(
    *,
    gap_hours: float,
    total_hours: float,
    placement_score: int,
    readiness: float,
    bench: dict[str, Any],
) -> tuple[str, str, str]:
    """
    Feasibility boundary guard:
      <= 1.1x total_hours -> reachable (🟢)
      1.1x .. 1.6x        -> borderline (🟡)
      > 1.6x              -> foundation (🟠 pragmatic sub-goal!)
    """
    ratio = gap_hours / max(1.0, total_hours)
    if ratio <= 1.1:
        feasibility = "reachable"
        sub_goal = f"全速冲刺 {bench['name']}（核心绿灯 + 仿真达标线 {bench['target_mock_score']} 分）"
    elif ratio <= 1.6:
        feasibility = "borderline"
        sub_goal = f"功利提分冲刺 {bench['name']}：优先高频核心点 + 稳拿 T1/T2 + 暴力部分分"
    else:
        feasibility = "foundation"
        min_ph = min(bench["required_phases"]) if bench["required_phases"] else 0
        sub_goal = f"跨阶夯基目标：本营优先打通 Phase {min_ph} 基础底座，稳拿 T1 保底分并衔接下期冲奖"

    if readiness >= 68.0 or (placement_score >= 78 and feasibility == "reachable"):
        tier = "A"
    elif readiness >= 40.0 or (placement_score >= 45 and feasibility != "foundation"):
        tier = "B"
    else:
        tier = "C"

    return feasibility, sub_goal, tier


async def get_target_nodes_for_bootcamp(
    db: AsyncSession, tenant_id: str, bootcamp: Bootcamp
) -> list[KnowledgeNode]:
    bench = get_benchmark(bootcamp.target_award, bootcamp.province_tier)
    stmt = (
        select(KnowledgeNode)
        .join(Track, Track.id == KnowledgeNode.track_id)
        .where(
            KnowledgeNode.tenant_id == tenant_id,
            Track.competition == "oi",
            KnowledgeNode.is_canonical.is_(True),
            KnowledgeNode.phase.in_(bench["required_phases"]),
        )
        .order_by(KnowledgeNode.phase, KnowledgeNode.sort_order)
    )
    nodes = (await db.execute(stmt)).scalars().all()
    if bench["gesp_max"] is not None:
        filtered = [n for n in nodes if n.gesp_level is not None and n.gesp_level <= bench["gesp_max"]]
        if filtered:
            return filtered
    if nodes:
        return list(nodes)
    # Fallback to all OI nodes
    return list(
        (
            await db.execute(
                select(KnowledgeNode)
                .join(Track, Track.id == KnowledgeNode.track_id)
                .where(KnowledgeNode.tenant_id == tenant_id, Track.competition == "oi")
                .order_by(KnowledgeNode.phase, KnowledgeNode.sort_order)
            )
        ).scalars().all()
    )


async def generate_member_schedule(
    db: AsyncSession,
    *,
    bootcamp: Bootcamp,
    member: BootcampMember,
    target_nodes: list[KnowledgeNode],
    mastery_map: dict[str, float],
) -> list[BootcampDailyPlan]:
    """Generate personalized Day 1..N 4-block schedules adapting to tier (A/B/C) & camp length."""
    # Delete existing plans for this member in this camp
    old = (
        await db.execute(
            select(BootcampDailyPlan).where(
                BootcampDailyPlan.bootcamp_id == bootcamp.id,
                BootcampDailyPlan.user_id == member.user_id,
            )
        )
    ).scalars().all()
    for row in old:
        await db.delete(row)
    await db.flush()

    node_ids = [n.id for n in target_nodes]
    lessons = (
        await db.execute(
            select(Lesson).where(Lesson.node_id.in_(node_ids)).order_by(Lesson.sort_order)
        )
    ).scalars().all() if node_ids else []
    lesson_by_node: dict[str, Lesson] = {}
    for ls in lessons:
        lesson_by_node.setdefault(ls.node_id, ls)

    # V7.1 Student Quality Gate: strictly prefer verified problems; boost >= 3 verified multi-solutions
    tier_rank_map = {"S": 0, "A": 1, "B": 2}
    verified_problems = (
        await db.execute(
            select(Problem)
            .options(selectinload(Problem.solutions))
            .where(
                Problem.node_id.in_(node_ids),
                Problem.is_archived.is_(False),
                Problem.copyright_status == "clean",
                Problem.audit_status.in_(VERIFIED_AUDIT_STATUSES),
                ~cast(Problem.usage_pools, String).ilike('%"exam_reserved"%'),
            )
            .order_by(
                case(
                    (Problem.quality_tier == "S", 0),
                    (Problem.quality_tier == "A", 1),
                    (Problem.quality_tier == "B", 2),
                    else_=3,
                ),
                Problem.difficulty_rating.asc(),
            )
            .limit(300)
        )
    ).scalars().unique().all() if node_ids else []
    probs_by_node: dict[str, list[Problem]] = defaultdict(list)
    for p in verified_problems:
        if "exam_reserved" not in (p.usage_pools or []):
            probs_by_node[p.node_id].append(p)
    for nid, plist in probs_by_node.items():
        plist.sort(
            key=lambda pr: (
                0 if sum(1 for s in (pr.solutions or []) if bool(s.is_verified)) >= 3 else 1,
                tier_rank_map.get(pr.quality_tier or "B", 2),
                int(pr.difficulty_rating or 1000),
            )
        )

    # Fallback ONLY for target nodes with ZERO verified problems: never needs_fix or zero-solution unreviewed
    missing_nids = [nid for nid in node_ids if not probs_by_node.get(nid)]
    if missing_nids:
        has_sol_subq = select(ProblemSolution.problem_id).where(
            ProblemSolution.tenant_id == bootcamp.tenant_id
        )
        fallback_problems = (
            await db.execute(
                select(Problem)
                .options(selectinload(Problem.solutions))
                .where(
                    Problem.node_id.in_(missing_nids),
                    Problem.is_archived.is_(False),
                    Problem.copyright_status == "clean",
                    ~Problem.audit_status.in_(BLOCKED_AUDIT_STATUSES),
                    ~cast(Problem.usage_pools, String).ilike('%"exam_reserved"%'),
                    or_(
                        Problem.kind == "oi_objective",
                        Problem.id.in_(has_sol_subq),
                    ),
                )
                .order_by(
                    case(
                        (Problem.quality_tier == "S", 0),
                        (Problem.quality_tier == "A", 1),
                        (Problem.quality_tier == "B", 2),
                        else_=3,
                    ),
                    Problem.difficulty_rating.asc(),
                )
                .limit(120)
            )
        ).scalars().unique().all()
        for p in fallback_problems:
            if "exam_reserved" in (p.usage_pools or []):
                continue
            has_code_sol = p.kind == "oi_objective" or any(
                (s.std_code or "").strip() for s in (p.solutions or [])
            )
            if has_code_sol:
                probs_by_node[p.node_id].append(p)

    # Tier-adapted node ordering:
    # A: focus on higher-phase / high-weight gaps; B: unmastered in phase order; C: start from earliest foundational unmastered
    unmastered = [n for n in target_nodes if mastery_map.get(n.id, 0.0) < 80.0] or list(target_nodes)
    if member.tier == "A":
        ordered_nodes = sorted(unmastered, key=lambda n: (-n.phase, -n.exam_weight, n.sort_order))
    elif member.tier == "C":
        ordered_nodes = sorted(unmastered, key=lambda n: (n.phase, n.difficulty, n.sort_order))
    else:
        ordered_nodes = sorted(unmastered, key=lambda n: (n.phase, n.sort_order))

    # Exam cadence: 12-day -> every 4th day (Day 4, 8, 12); longer camps -> every 5th day + final day
    exam_interval = 3 if member.tier == "A" else (4 if bootcamp.days <= 15 else 5)
    plans: list[BootcampDailyPlan] = []
    node_cursor = 0

    for day in range(1, bootcamp.days + 1):
        is_exam_day = (day % exam_interval == 0) or (day == bootcamp.days)
        focus_node = ordered_nodes[node_cursor % len(ordered_nodes)] if ordered_nodes else None
        if not is_exam_day:
            node_cursor += 1

        ls = lesson_by_node.get(focus_node.id) if focus_node else None
        node_probs = probs_by_node.get(focus_node.id, []) if focus_node else []
        practice_slice = node_probs[: (4 if member.tier == "A" else 3)]

        if is_exam_day:
            day_type = "exam"
            theme = f"阶段仿真模考与赛后补题复盘（第 {(day - 1) // exam_interval + 1} 轮）"
            blocks = [
                {
                    "slot": "morning_review",
                    "title": "早测：赛前避坑清单与易错快检 (20m)",
                    "tasks": [{"type": "pitfalls", "title": "查看个人考前避坑清单", "route": "/mistakes"}],
                },
                {
                    "slot": "morning_learn",
                    "title": "上午：考场时间分配与 Subtask 骗分策略复核 (30m)",
                    "tasks": [
                        {
                            "type": "lesson",
                            "title": ls.title if ls else "考场冲刺策略复核",
                            "target_id": ls.id if ls else None,
                            "route": f"/lessons/{ls.id}" if ls else "/exams",
                        }
                    ],
                },
                {
                    "slot": "afternoon_exam",
                    "title": "下午：全真防切屏模拟赛 (3.5h)",
                    "tasks": [{"type": "exam", "title": "进入本阶段全真仿真模考", "route": "/exams"}],
                },
                {
                    "slot": "evening_upsolve",
                    "title": "晚间：模考错题清零 + 1秒错因复盘",
                    "tasks": [{"type": "upsolve", "title": "完成模考未 AC 题补题与复盘", "route": "/mistakes"}],
                },
            ]
        else:
            day_type = "study"
            theme = f"{focus_node.title}（{member.tier or 'B'}班攻坚）" if focus_node else f"Day {day} 综合强化"
            blocks = [
                {
                    "slot": "morning_review",
                    "title": "早测：昨日错题遗忘曲线快检 (15m)",
                    "tasks": [{"type": "review", "title": "复刷到期错题", "route": "/mistakes"}],
                },
                {
                    "slot": "morning_learn",
                    "title": f"上午精学：{focus_node.title if focus_node else '核心专题'}（PPT + 6段式例题）",
                    "tasks": (
                        [
                            {
                                "type": "lesson",
                                "title": ls.title,
                                "node_id": focus_node.id if focus_node else None,
                                "target_id": ls.id,
                                "route": f"/lessons/{ls.id}",
                            }
                        ]
                        if ls
                        else []
                    ),
                },
                {
                    "slot": "afternoon_practice",
                    "title": f"下午实战：{member.tier or 'B'}班四维精准闯关",
                    "tasks": [
                        {
                            "type": "problem",
                            "title": p.title,
                            "pid": p.pid,
                            "cognitive_level": p.cognitive_level,
                            "difficulty_rating": p.difficulty_rating,
                            "target_id": p.id,
                            "route": f"/problems/{p.id}",
                        }
                        for p in practice_slice
                    ]
                    or [
                        {
                            "type": "practice",
                            "title": f"进入「{focus_node.title}」四维自适应闯关" if focus_node else "进入四维自适应闯关",
                            "node_id": focus_node.id if focus_node else None,
                            "route": f"/practice?node_id={focus_node.id}" if focus_node else "/practice",
                        }
                    ],
                },
                {
                    "slot": "evening_upsolve",
                    "title": "晚间：今日补题清零 + 1秒错因卡",
                    "tasks": [{"type": "upsolve", "title": "清零今日未 AC 题并记录错因", "route": "/mistakes"}],
                },
            ]

        plan = BootcampDailyPlan(
            tenant_id=bootcamp.tenant_id,
            bootcamp_id=bootcamp.id,
            user_id=member.user_id,
            day_index=day,
            day_type=day_type,
            theme=theme,
            blocks=blocks,
        )
        db.add(plan)
        plans.append(plan)

    return plans


async def evaluate_promotion_suggestion(
    db: AsyncSession, member: BootcampMember, user: User, bench: dict[str, Any]
) -> str | None:
    """Every 4 days (or on strong readiness jump), recommend tier promotion if warranted."""
    if not member.placement_completed or member.tier == "A":
        return None
    recent_ac = int(
        (
            await db.execute(
                select(func.count(Submission.id)).where(
                    Submission.user_id == user.id,
                    Submission.verdict.in_(["AC", "PASS"]),
                    Submission.created_at >= datetime.now(timezone.utc) - timedelta(days=4),
                )
            )
        ).scalar()
        or 0
    )
    if member.tier == "C" and (member.award_readiness >= 48.0 or recent_ac >= 8):
        return "建议升入 B 班（近期过关效率达标，基础底座已稳固）"
    if member.tier == "B" and (member.award_readiness >= 72.0 or user.oi_rating >= bench["target_rating"] - 60):
        return "建议升入 A 班（拿奖达成度突破 72%，可切入 T3/T4 拔高冲奖）"
    return None
