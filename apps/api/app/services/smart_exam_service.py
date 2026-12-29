from __future__ import annotations

import random
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import String, case, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.models.entities import (
    BootcampMember,
    ClassMember,
    ClassRoom,
    Exam,
    ExamAttempt,
    KnowledgeNode,
    Problem,
    ProblemSolution,
    Submission,
    Track,
    User,
    UserMastery,
)
from app.services.hydro_parser import needs_legacy_html_cleanup, normalize_legacy_html_md
from app.services.problem_sources import BLOCKED_AUDIT_STATUSES, VERIFIED_AUDIT_STATUSES
from app.services.v3_helpers import quality_tier_sort_expr, source_series_sort_expr

# Official 14 exam presets covering GESP 1-8, CSP-J/S prelim & final, NOIP, Provincial
OFFICIAL_EXAM_PRESETS: list[dict[str, Any]] = [
    {
        "exam_level": "gesp_1",
        "name": "GESP 1 级认证模拟",
        "category": "GESP",
        "track_code": "oi_gesp",
        "duration_minutes": 120,
        "total_score": 100,
        "pass_line": 60,
        "award_line": 80,
        "target_phases": [0],
        "gesp_level": 1,
        "structure_summary": "客观题(50分) + 2道C++编程(50分)",
        "slots": [
            {"slot_label": "客观题区（单选/判断）", "kind": "oi_objective", "score": 50, "target_rating_min": 600, "target_rating_max": 850},
            {"slot_label": "编程 T1（顺序/分支）", "kind": "oi_code", "score": 25, "target_rating_min": 600, "target_rating_max": 800},
            {"slot_label": "编程 T2（单层循环）", "kind": "oi_code", "score": 25, "target_rating_min": 680, "target_rating_max": 880},
        ],
    },
    {
        "exam_level": "gesp_2",
        "name": "GESP 2 级认证模拟",
        "category": "GESP",
        "track_code": "oi_gesp",
        "duration_minutes": 120,
        "total_score": 100,
        "pass_line": 60,
        "award_line": 80,
        "target_phases": [0],
        "gesp_level": 2,
        "structure_summary": "客观题(50分) + 2道C++编程(50分)",
        "slots": [
            {"slot_label": "客观题区（单选/判断）", "kind": "oi_objective", "score": 50, "target_rating_min": 650, "target_rating_max": 920},
            {"slot_label": "编程 T1（多层循环）", "kind": "oi_code", "score": 25, "target_rating_min": 700, "target_rating_max": 900},
            {"slot_label": "编程 T2（数学/数位）", "kind": "oi_code", "score": 25, "target_rating_min": 760, "target_rating_max": 960},
        ],
    },
    {
        "exam_level": "gesp_3",
        "name": "GESP 3 级认证模拟",
        "category": "GESP",
        "track_code": "oi_gesp",
        "duration_minutes": 120,
        "total_score": 100,
        "pass_line": 60,
        "award_line": 80,
        "target_phases": [0, 1],
        "gesp_level": 3,
        "structure_summary": "客观题(50分) + 2道C++编程(50分)",
        "slots": [
            {"slot_label": "客观题区（进制/位运算/数组）", "kind": "oi_objective", "score": 50, "target_rating_min": 750, "target_rating_max": 1050},
            {"slot_label": "编程 T1（数组与字符串）", "kind": "oi_code", "score": 25, "target_rating_min": 800, "target_rating_max": 1000},
            {"slot_label": "编程 T2（枚举与模拟）", "kind": "oi_code", "score": 25, "target_rating_min": 880, "target_rating_max": 1080},
        ],
    },
    {
        "exam_level": "gesp_4",
        "name": "GESP 4 级认证模拟",
        "category": "GESP",
        "track_code": "oi_gesp",
        "duration_minutes": 120,
        "total_score": 100,
        "pass_line": 60,
        "award_line": 80,
        "target_phases": [1],
        "gesp_level": 4,
        "structure_summary": "客观题(50分) + 2道C++编程(50分)",
        "slots": [
            {"slot_label": "客观题区（函数/排序/二维数组）", "kind": "oi_objective", "score": 50, "target_rating_min": 850, "target_rating_max": 1150},
            {"slot_label": "编程 T1（二维数组/函数）", "kind": "oi_code", "score": 25, "target_rating_min": 900, "target_rating_max": 1100},
            {"slot_label": "编程 T2（排序/递推模拟）", "kind": "oi_code", "score": 25, "target_rating_min": 980, "target_rating_max": 1180},
        ],
    },
    {
        "exam_level": "gesp_5",
        "name": "GESP 5 级认证模拟",
        "category": "GESP",
        "track_code": "oi_gesp",
        "duration_minutes": 180,
        "total_score": 100,
        "pass_line": 60,
        "award_line": 80,
        "target_phases": [1, 2],
        "gesp_level": 5,
        "structure_summary": "客观题(50分) + 2道C++编程(50分)",
        "slots": [
            {"slot_label": "客观题区（数论/二分/贪心）", "kind": "oi_objective", "score": 50, "target_rating_min": 1000, "target_rating_max": 1320},
            {"slot_label": "编程 T1（贪心/初等数论）", "kind": "oi_code", "score": 25, "target_rating_min": 1050, "target_rating_max": 1250},
            {"slot_label": "编程 T2（二分答案/分治）", "kind": "oi_code", "score": 25, "target_rating_min": 1150, "target_rating_max": 1350},
        ],
    },
    {
        "exam_level": "gesp_6",
        "name": "GESP 6 级认证模拟",
        "category": "GESP",
        "track_code": "oi_gesp",
        "duration_minutes": 180,
        "total_score": 100,
        "pass_line": 60,
        "award_line": 80,
        "target_phases": [2],
        "gesp_level": 6,
        "structure_summary": "客观题(50分) + 2道C++编程(50分)",
        "slots": [
            {"slot_label": "客观题区（树/搜索/基础DP）", "kind": "oi_objective", "score": 50, "target_rating_min": 1150, "target_rating_max": 1480},
            {"slot_label": "编程 T1（DFS/BFS/树遍历）", "kind": "oi_code", "score": 25, "target_rating_min": 1200, "target_rating_max": 1400},
            {"slot_label": "编程 T2（线性/背包 DP）", "kind": "oi_code", "score": 25, "target_rating_min": 1300, "target_rating_max": 1520},
        ],
    },
    {
        "exam_level": "gesp_7",
        "name": "GESP 7 级认证模拟",
        "category": "GESP",
        "track_code": "oi_gesp",
        "duration_minutes": 180,
        "total_score": 100,
        "pass_line": 60,
        "award_line": 80,
        "target_phases": [2, 3],
        "gesp_level": 7,
        "structure_summary": "客观题(50分) + 2道C++编程(50分)",
        "slots": [
            {"slot_label": "客观题区（图论/哈希/区间DP）", "kind": "oi_objective", "score": 50, "target_rating_min": 1350, "target_rating_max": 1680},
            {"slot_label": "编程 T1（图论/并查集/最短路）", "kind": "oi_code", "score": 25, "target_rating_min": 1400, "target_rating_max": 1620},
            {"slot_label": "编程 T2（进阶 DP/数据结构）", "kind": "oi_code", "score": 25, "target_rating_min": 1520, "target_rating_max": 1750},
        ],
    },
    {
        "exam_level": "gesp_8",
        "name": "GESP 8 级认证模拟",
        "category": "GESP",
        "track_code": "oi_gesp",
        "duration_minutes": 180,
        "total_score": 100,
        "pass_line": 60,
        "award_line": 80,
        "target_phases": [3],
        "gesp_level": 8,
        "structure_summary": "客观题(50分) + 2道C++编程(50分)",
        "slots": [
            {"slot_label": "客观题区（组合数学/树图/复杂度）", "kind": "oi_objective", "score": 50, "target_rating_min": 1500, "target_rating_max": 1850},
            {"slot_label": "编程 T1（树上算法/组合计数）", "kind": "oi_code", "score": 25, "target_rating_min": 1580, "target_rating_max": 1800},
            {"slot_label": "编程 T2（高阶图论/线段树）", "kind": "oi_code", "score": 25, "target_rating_min": 1700, "target_rating_max": 1950},
        ],
    },
    {
        "exam_level": "csp_j_prelim",
        "name": "CSP-J 初赛仿真模拟",
        "category": "CSP-J",
        "track_code": "oi_csp_j",
        "duration_minutes": 120,
        "total_score": 100,
        "pass_line": 65,
        "award_line": 80,
        "target_phases": [0, 1, 2],
        "gesp_level": None,
        "structure_summary": "初赛理论客观 + 阅读程序 + 完善程序(100分)",
        "slots": [
            {"slot_label": "初赛综合卷（选择/阅读/完善）", "kind": "oi_objective", "score": 100, "target_rating_min": 850, "target_rating_max": 1450},
        ],
    },
    {
        "exam_level": "csp_j_final",
        "name": "CSP-J 复赛全真模拟",
        "category": "CSP-J",
        "track_code": "oi_csp_j",
        "duration_minutes": 210,
        "total_score": 400,
        "pass_line": 180,
        "award_line": 260,
        "target_phases": [1, 2],
        "gesp_level": None,
        "structure_summary": "4道C++复赛题 T1[800-1050] → T4[1400-1650]",
        "slots": [
            {"slot_label": "T1（签到模拟）", "kind": "oi_code", "score": 100, "target_rating_min": 800, "target_rating_max": 1050},
            {"slot_label": "T2（排序/贪心/二分）", "kind": "oi_code", "score": 100, "target_rating_min": 1050, "target_rating_max": 1250},
            {"slot_label": "T3（搜索/基础 DP）", "kind": "oi_code", "score": 100, "target_rating_min": 1250, "target_rating_max": 1450},
            {"slot_label": "T4（综合图论/进阶 DP）", "kind": "oi_code", "score": 100, "target_rating_min": 1400, "target_rating_max": 1650},
        ],
    },
    {
        "exam_level": "csp_s_prelim",
        "name": "CSP-S 初赛仿真模拟",
        "category": "CSP-S",
        "track_code": "oi_csp_s",
        "duration_minutes": 120,
        "total_score": 100,
        "pass_line": 60,
        "award_line": 75,
        "target_phases": [2, 3],
        "gesp_level": None,
        "structure_summary": "提高组初赛理论 + 复杂阅读/完善程序(100分)",
        "slots": [
            {"slot_label": "提高组初赛综合卷", "kind": "oi_objective", "score": 100, "target_rating_min": 1250, "target_rating_max": 1850},
        ],
    },
    {
        "exam_level": "csp_s_final",
        "name": "CSP-S 复赛全真模拟",
        "category": "CSP-S",
        "track_code": "oi_csp_s",
        "duration_minutes": 240,
        "total_score": 400,
        "pass_line": 140,
        "award_line": 220,
        "target_phases": [2, 3],
        "gesp_level": None,
        "structure_summary": "4道C++提高题 T1[1300-1550] → T4[1900-2200]",
        "slots": [
            {"slot_label": "T1（提高签到/贪心）", "kind": "oi_code", "score": 100, "target_rating_min": 1300, "target_rating_max": 1550},
            {"slot_label": "T2（数据结构/图论）", "kind": "oi_code", "score": 100, "target_rating_min": 1550, "target_rating_max": 1750},
            {"slot_label": "T3（状态压缩/树形 DP）", "kind": "oi_code", "score": 100, "target_rating_min": 1750, "target_rating_max": 1950},
            {"slot_label": "T4（综合压轴）", "kind": "oi_code", "score": 100, "target_rating_min": 1900, "target_rating_max": 2200},
        ],
    },
    {
        "exam_level": "noip",
        "name": "NOIP 联赛全真模拟",
        "category": "NOIP",
        "track_code": "oi_noip",
        "duration_minutes": 270,
        "total_score": 400,
        "pass_line": 160,
        "award_line": 250,
        "target_phases": [3, 4],
        "gesp_level": None,
        "structure_summary": "4道NOIP复赛题 T1[1450-1700] → T4[2100-2400]",
        "slots": [
            {"slot_label": "T1（思维/贪心）", "kind": "oi_code", "score": 100, "target_rating_min": 1450, "target_rating_max": 1700},
            {"slot_label": "T2（图论/数据结构）", "kind": "oi_code", "score": 100, "target_rating_min": 1700, "target_rating_max": 1950},
            {"slot_label": "T3（高阶 DP/树链）", "kind": "oi_code", "score": 100, "target_rating_min": 1950, "target_rating_max": 2150},
            {"slot_label": "T4（联赛压轴）", "kind": "oi_code", "score": 100, "target_rating_min": 2100, "target_rating_max": 2400},
        ],
    },
    {
        "exam_level": "provincial",
        "name": "省选高阶仿真模拟",
        "category": "省选",
        "track_code": "oi_provincial",
        "duration_minutes": 270,
        "total_score": 300,
        "pass_line": 120,
        "award_line": 200,
        "target_phases": [4, 5],
        "gesp_level": None,
        "structure_summary": "3道省选专题题 T1[2050-2250] → T3[2350-2600]",
        "slots": [
            {"slot_label": "T1（数据结构/网络流）", "kind": "oi_code", "score": 100, "target_rating_min": 2050, "target_rating_max": 2250},
            {"slot_label": "T2（DP优化/字符串）", "kind": "oi_code", "score": 100, "target_rating_min": 2200, "target_rating_max": 2400},
            {"slot_label": "T3（综合压轴）", "kind": "oi_code", "score": 100, "target_rating_min": 2350, "target_rating_max": 2600},
        ],
    },
]

PRESET_BY_LEVEL: dict[str, dict[str, Any]] = {p["exam_level"]: p for p in OFFICIAL_EXAM_PRESETS}


def list_public_presets() -> list[dict[str, Any]]:
    return [
        {
            "exam_level": p["exam_level"],
            "name": p["name"],
            "category": p["category"],
            "track_code": p["track_code"],
            "duration_minutes": p["duration_minutes"],
            "total_score": p["total_score"],
            "pass_line": p["pass_line"],
            "award_line": p["award_line"],
            "structure_summary": p["structure_summary"],
            "slot_count": len(p["slots"]),
        }
        for p in OFFICIAL_EXAM_PRESETS
    ]


def recommend_exam_level_for_student(user: User) -> str:
    rating = int(user.oi_rating or 800)
    track = (user.assigned_track_code or user.target_track_code or "").lower()
    # V6: Default new accounts / oi_cpp_0 recommend gesp_1 (instead of jumping straight to gesp_2)
    if track == "oi_cpp_0" or rating <= 820:
        return "gesp_1"
    if rating < 900:
        return "gesp_2"
    if rating < 1000:
        return "gesp_3"
    if rating < 1130:
        return "gesp_4"
    if rating < 1400:
        return "gesp_5" if track == "oi_gesp" else "csp_j_final"
    if rating < 1700:
        return "gesp_7" if track == "oi_gesp" else "csp_s_final"
    if rating < 2050:
        return "noip"
    return "provincial"


def evaluate_exam_award_line(exam_level: str | None, score: int, max_score: int) -> dict[str, Any]:
    preset = PRESET_BY_LEVEL.get(exam_level or "")
    if preset is None:
        pct = (score / max_score * 100.0) if max_score else 0.0
        pass_line = int(round(max_score * 0.6))
        award_line = int(round(max_score * 0.8))
        level_label = "全真仿真模拟"
    else:
        pass_line = int(preset["pass_line"])
        award_line = int(preset["award_line"])
        level_label = str(preset["name"])
        pct = (score / max_score * 100.0) if max_score else 0.0

    if score >= award_line:
        badge = "已达一等 / 优秀线"
        summary = f"总分 {score}/{max_score}，超过目标奖线（{award_line} 分），继续保持做题稳健度！"
    elif score >= pass_line:
        badge = "已达过级 / 合格线"
        summary = f"总分 {score}/{max_score}，已过合格线（{pass_line} 分），距奖线（{award_line} 分）还差 {award_line - score} 分，建议优先攻克薄弱知识点。"
    else:
        badge = "仍需冲刺补弱"
        summary = f"总分 {score}/{max_score}（得分率 {pct:.1f}%），暂未达合格线（{pass_line} 分），失分考点已自动回流到「学」与「练」。"

    return {
        "exam_level": exam_level,
        "exam_level_label": level_label,
        "pass_line": pass_line,
        "award_line": award_line,
        "evaluation_badge": badge,
        "evaluation_summary": summary,
    }


async def _get_student_ac_problem_ids(db: AsyncSession, user_id: str) -> set[str]:
    rows = (
        await db.execute(
            select(Submission.problem_id)
            .where(
                Submission.user_id == user_id,
                Submission.verdict.in_(["AC", "PASS"]),
            )
            .distinct()
        )
    ).scalars().all()
    return set(rows)


async def _get_student_weak_node_ids(db: AsyncSession, user_id: str) -> set[str]:
    rows = (
        await db.execute(
            select(UserMastery.node_id)
            .where(UserMastery.user_id == user_id, UserMastery.mastery_score < 70.0)
            .order_by(UserMastery.mastery_score.asc())
            .limit(12)
        )
    ).scalars().all()
    return set(rows)


async def _get_class_weak_node_ids(db: AsyncSession, class_id: str) -> set[str]:
    student_ids = (
        await db.execute(select(ClassMember.user_id).where(ClassMember.class_id == class_id))
    ).scalars().all()
    if not student_ids:
        return set()
    rows = (
        await db.execute(
            select(UserMastery.node_id, func.avg(UserMastery.mastery_score))
            .where(UserMastery.user_id.in_(student_ids))
            .group_by(UserMastery.node_id)
            .having(func.avg(UserMastery.mastery_score) < 70.0)
            .order_by(func.avg(UserMastery.mastery_score).asc())
            .limit(12)
        )
    ).all()
    return {nid for nid, _ in rows}


async def _get_preset_core_node_ids(
    db: AsyncSession, tenant_id: str, preset: dict[str, Any]
) -> set[str]:
    stmt = (
        select(KnowledgeNode.id)
        .join(Track, Track.id == KnowledgeNode.track_id)
        .where(
            KnowledgeNode.tenant_id == tenant_id,
            KnowledgeNode.is_canonical.is_(True),
            Track.competition == "oi",
        )
    )
    if preset.get("gesp_level") is not None:
        gl = int(preset["gesp_level"])
        stmt = stmt.where(KnowledgeNode.gesp_level.in_([max(1, gl - 1), gl]))
    else:
        stmt = stmt.where(KnowledgeNode.phase.in_(preset["target_phases"]))
    rows = (await db.execute(stmt)).scalars().all()
    return set(rows)


async def select_problem_for_slot(
    db: AsyncSession,
    *,
    tenant_id: str,
    slot_kind: str,
    target_rating_min: int,
    target_rating_max: int,
    exclude_ids: set[str],
    preferred_node_ids: set[str],
    core_node_ids: set[str],
    avoid_node_ids: set[str] | None = None,
    randomize_top_k: int = 3,
) -> Problem | None:
    """Pick ONE clean, non-archived, non-duplicate problem best matching the slot's kind, rating band & node focus."""
    base_filters = [
        Problem.tenant_id == tenant_id,
        Problem.competition == "oi",
        Problem.kind == slot_kind,
        Problem.is_archived.is_(False),
        Problem.copyright_status == "clean",
        ~Problem.audit_status.in_(BLOCKED_AUDIT_STATUSES),
    ]
    if exclude_ids:
        base_filters.append(~Problem.id.in_(list(exclude_ids)))

    mid = (target_rating_min + target_rating_max) // 2
    # V7.1: SQL-level strict verified gate + exam_reserved priority (exam_reserved & verified > public & verified)
    exam_reserved_first = case(
        (cast(Problem.usage_pools, String).ilike('%"exam_reserved"%'), 0),
        else_=1,
    )
    order_clause = (
        exam_reserved_first,
        (Problem.testdata_path.isnot(None)).desc(),
        func.abs(func.coalesce(Problem.difficulty_rating, 1000) - mid),
        quality_tier_sort_expr(),
        source_series_sort_expr(),
        Problem.difficulty_rating.asc(),
    )

    # Stage 1: strictly verified problems only
    candidates = (
        await db.execute(
            select(Problem)
            .options(joinedload(Problem.node), selectinload(Problem.node_links))
            .where(*base_filters, Problem.audit_status.in_(VERIFIED_AUDIT_STATUSES))
            .order_by(*order_clause)
            .limit(400)
        )
    ).scalars().unique().all()

    # Stage 2: cold-stage fallback ONLY when zero verified problems exist for this kind/tenant
    if not candidates:
        if slot_kind == "oi_code":
            sol_subq = select(ProblemSolution.problem_id).where(ProblemSolution.tenant_id == tenant_id)
            candidates = (
                await db.execute(
                    select(Problem)
                    .options(joinedload(Problem.node), selectinload(Problem.node_links))
                    .where(*base_filters, Problem.id.in_(sol_subq))
                    .order_by(*order_clause)
                    .limit(400)
                )
            ).scalars().unique().all()
        if not candidates:
            # Final fallback still strictly excludes needs_fix/rejected & requires usable testdata for coding
            fallback_filters = list(base_filters)
            if slot_kind == "oi_code":
                fallback_filters.append(Problem.testdata_path.isnot(None))
            candidates = (
                await db.execute(
                    select(Problem)
                    .options(joinedload(Problem.node), selectinload(Problem.node_links))
                    .where(*fallback_filters)
                    .order_by(*order_clause)
                    .limit(400)
                )
            ).scalars().unique().all()

    if not candidates:
        return None

    avoid_nids = avoid_node_ids or set()
    scored: list[tuple[tuple[int, int, int, int, int, int, int, int], Problem]] = []

    for p in candidates:
        p_node_ids = {p.node_id, *(lnk.node_id for lnk in (p.node_links or []))}
        r = int(p.difficulty_rating or 1000)
        in_band = target_rating_min <= r <= target_rating_max
        band_dist = 0 if in_band else min(abs(r - target_rating_min), abs(r - target_rating_max))

        has_data = 0 if (slot_kind != "oi_code" or p.testdata_path or (p.eval_spec or {}).get("testcases")) else 1
        dup_node = 1 if (avoid_nids and p.node_id in avoid_nids) else 0
        hits_weak = 0 if (preferred_node_ids and (p_node_ids & preferred_node_ids)) else 1
        hits_core = 0 if (core_node_ids and (p_node_ids & core_node_ids)) else 1
        is_exam_pool = 0 if "exam_reserved" in (p.usage_pools or []) else 1
        tier_rank = {"S": 0, "A": 1, "B": 2}.get(p.quality_tier or "B", 2)

        key = (
            has_data,
            dup_node,
            0 if in_band else 1,
            is_exam_pool,
            hits_weak if preferred_node_ids else hits_core,
            band_dist // 60,
            tier_rank,
            abs(r - mid),
        )
        scored.append((key, p))

    scored.sort(key=lambda x: x[0])
    top_pool = [p for _, p in scored[: max(1, min(randomize_top_k, len(scored)))]]
    return random.choice(top_pool)


async def build_smart_exam_blueprint(
    db: AsyncSession,
    *,
    tenant_id: str,
    exam_level: str,
    exclude_problem_ids: set[str],
    weak_node_ids: set[str],
) -> tuple[dict[str, Any], list[dict[str, Any]], list[str]]:
    """Build zero-duplicate paper_blueprint (70% core / 30% weak targeting) for any of the 14 official levels."""
    preset = PRESET_BY_LEVEL[exam_level]
    core_nodes = await _get_preset_core_node_ids(db, tenant_id, preset)
    slots = preset["slots"]

    # Designate ~30% of coding/paper slots (at least 1 when weak_node_ids exists) for weak-node targeting
    weak_slot_indices: set[int] = set()
    if weak_node_ids:
        weak_count = max(1, round(len(slots) * 0.3))
        # Prefer targeting middle/late slots so T1 stays welcoming
        for idx in reversed(range(len(slots))):
            if len(weak_slot_indices) >= weak_count:
                break
            weak_slot_indices.add(idx)

    used_ids: set[str] = set(exclude_problem_ids)
    used_coding_node_ids: set[str] = set()
    blueprint: list[dict[str, Any]] = []
    picked_ids: list[str] = []

    for idx, slot in enumerate(slots):
        pref_weak = weak_node_ids if idx in weak_slot_indices else set()
        avoid_nodes = used_coding_node_ids if slot["kind"] == "oi_code" else set()
        prob = await select_problem_for_slot(
            db,
            tenant_id=tenant_id,
            slot_kind=slot["kind"],
            target_rating_min=int(slot["target_rating_min"]),
            target_rating_max=int(slot["target_rating_max"]),
            exclude_ids=used_ids,
            preferred_node_ids=pref_weak,
            core_node_ids=core_nodes,
            avoid_node_ids=avoid_nodes,
        )
        if prob is None and exclude_problem_ids:
            # Relax student-already-AC exclusion ONLY if the entire pool was exhausted (never duplicate within paper!)
            prob = await select_problem_for_slot(
                db,
                tenant_id=tenant_id,
                slot_kind=slot["kind"],
                target_rating_min=int(slot["target_rating_min"]),
                target_rating_max=int(slot["target_rating_max"]),
                exclude_ids=set(picked_ids),
                preferred_node_ids=pref_weak,
                core_node_ids=core_nodes,
                avoid_node_ids=avoid_nodes,
            )
        if prob is None:
            continue

        used_ids.add(prob.id)
        if slot["kind"] == "oi_code" and prob.node_id:
            used_coding_node_ids.add(prob.node_id)
        picked_ids.append(prob.id)
        blueprint.append(
            {
                "slot_index": len(blueprint),
                "slot_label": slot["slot_label"],
                "problem_id": prob.id,
                "kind": prob.kind,
                "score": int(slot["score"]),
                "target_rating_min": int(slot["target_rating_min"]),
                "target_rating_max": int(slot["target_rating_max"]),
                "targeting": "weak_node" if (pref_weak and prob.node_id in pref_weak) else "core",
            }
        )

    return preset, blueprint, picked_ids


async def generate_student_smart_exam(
    db: AsyncSession,
    *,
    user: User,
    exam_level: str | None = None,
) -> Exam:
    level = exam_level or recommend_exam_level_for_student(user)
    preset = PRESET_BY_LEVEL[level]

    track = (
        await db.execute(
            select(Track).where(Track.tenant_id == user.tenant_id, Track.code == preset["track_code"])
        )
    ).scalar_one_or_none()
    if track is None:
        track = (
            await db.execute(
                select(Track)
                .where(Track.tenant_id == user.tenant_id, Track.competition == "oi")
                .order_by(Track.sort_order)
                .limit(1)
            )
        ).scalar_one_or_none()

    ac_ids = await _get_student_ac_problem_ids(db, user.id)
    weak_nodes = await _get_student_weak_node_ids(db, user.id)
    _, blueprint, picked_ids = await build_smart_exam_blueprint(
        db,
        tenant_id=user.tenant_id,
        exam_level=level,
        exclude_problem_ids=ac_ids,
        weak_node_ids=weak_nodes,
    )

    stamp = datetime.now(timezone.utc).strftime("%m/%d %H:%M")
    exam = Exam(
        tenant_id=user.tenant_id,
        track_id=track.id if track else "",
        created_by_id=user.id,
        title=f"{preset['name']}（专属智能卷 · {stamp}）",
        competition="oi",
        track_code=track.code if track else preset["track_code"],
        duration_minutes=int(preset["duration_minutes"]),
        problem_ids=picked_ids,
        strict_fullscreen=True,
        is_active=True,
        source_type="smart_personal",
        exam_level=level,
        status="published",
        owner_student_id=user.id,
        target_student_ids=[user.id],
        paper_blueprint=blueprint,
    )
    db.add(exam)
    await db.flush()
    return exam


async def generate_teacher_smart_draft(
    db: AsyncSession,
    *,
    teacher: User,
    exam_level: str,
    title: str | None = None,
    target_class_id: str | None = None,
    target_bootcamp_id: str | None = None,
    focus_node_ids: list[str] | None = None,
    duration_minutes: int | None = None,
) -> Exam:
    preset = PRESET_BY_LEVEL[exam_level]
    track = (
        await db.execute(
            select(Track).where(Track.tenant_id == teacher.tenant_id, Track.code == preset["track_code"])
        )
    ).scalar_one_or_none()
    if track is None:
        track = (
            await db.execute(
                select(Track)
                .where(Track.tenant_id == teacher.tenant_id, Track.competition == "oi")
                .order_by(Track.sort_order)
                .limit(1)
            )
        ).scalar_one_or_none()

    weak_nodes = set(focus_node_ids or [])
    if target_class_id:
        weak_nodes.update(await _get_class_weak_node_ids(db, target_class_id))

    _, blueprint, picked_ids = await build_smart_exam_blueprint(
        db,
        tenant_id=teacher.tenant_id,
        exam_level=exam_level,
        exclude_problem_ids=set(),
        weak_node_ids=weak_nodes,
    )

    stamp = datetime.now(timezone.utc).strftime("%m/%d %H:%M")
    exam = Exam(
        tenant_id=teacher.tenant_id,
        track_id=track.id if track else "",
        created_by_id=teacher.id,
        title=(title or "").strip() or f"{preset['name']}（教研组卷 · {stamp}）",
        competition="oi",
        track_code=track.code if track else preset["track_code"],
        duration_minutes=int(duration_minutes or preset["duration_minutes"]),
        problem_ids=picked_ids,
        strict_fullscreen=True,
        is_active=True,
        source_type="teacher_assigned",
        exam_level=exam_level,
        status="draft",
        owner_student_id=None,
        target_class_id=target_class_id,
        target_bootcamp_id=target_bootcamp_id,
        target_student_ids=[],
        paper_blueprint=blueprint,
    )
    db.add(exam)
    await db.flush()
    return exam


async def student_can_access_exam(db: AsyncSession, student: User, exam: Exam) -> bool:
    if student.role != "student":
        return True
    if not exam.is_active or exam.status != "published":
        return False
    if exam.source_type == "smart_personal":
        return exam.owner_student_id == student.id
    if exam.source_type == "teacher_assigned":
        t_sids = set(exam.target_student_ids or [])
        if not t_sids and not exam.target_class_id and not exam.target_bootcamp_id:
            return True
        if student.id in t_sids:
            return True
        if exam.target_class_id:
            in_cls = (
                await db.execute(
                    select(ClassMember.id).where(
                        ClassMember.class_id == exam.target_class_id,
                        ClassMember.user_id == student.id,
                    )
                )
            ).scalar_one_or_none()
            if in_cls is not None:
                return True
        if exam.target_bootcamp_id:
            in_camp = (
                await db.execute(
                    select(BootcampMember.id).where(
                        BootcampMember.bootcamp_id == exam.target_bootcamp_id,
                        BootcampMember.user_id == student.id,
                    )
                )
            ).scalar_one_or_none()
            if in_camp is not None:
                return True
        return False
    return True


async def hydrate_teacher_exam(db: AsyncSession, tenant_id: str, exam: Exam) -> dict[str, Any]:
    """Hydrate teacher exam with full slot previews (content_md + std_code) and attempt stats (ZERO N+1)."""
    blueprint = list(exam.paper_blueprint or [])
    p_ids = list(exam.problem_ids or [])
    if not blueprint and p_ids:
        blueprint = [
            {
                "slot_index": i,
                "slot_label": f"第 {i + 1} 题",
                "problem_id": pid,
                "kind": "oi_code",
                "score": 100,
                "target_rating_min": 800,
                "target_rating_max": 1800,
            }
            for i, pid in enumerate(p_ids)
        ]

    all_pids = list({*[s.get("problem_id") for s in blueprint if s.get("problem_id")], *p_ids})
    probs_map: dict[str, Problem] = {}
    if all_pids:
        probs = (
            await db.execute(
                select(Problem)
                .options(joinedload(Problem.node), selectinload(Problem.solutions))
                .where(Problem.tenant_id == tenant_id, Problem.id.in_(all_pids))
            )
        ).scalars().unique().all()
        probs_map = {p.id: p for p in probs}

    slots_out: list[dict[str, Any]] = []
    for idx, sl in enumerate(blueprint):
        pid = sl.get("problem_id")
        p = probs_map.get(pid) if pid else None
        std_code = p.solutions[0].std_code if (p and p.solutions) else ""
        slots_out.append(
            {
                "slot_index": idx,
                "slot_label": sl.get("slot_label") or f"第 {idx + 1} 题",
                "problem_id": pid,
                "pid": p.pid if p else "",
                "slug": p.slug if p else "",
                "title": p.title if p else "（题目已移除）",
                "kind": p.kind if p else sl.get("kind", "oi_code"),
                "score": int(sl.get("score", 100)),
                "difficulty_rating": int(p.difficulty_rating or 1000) if p else 1000,
                "source_series": p.source_series if p else "",
                "quality_tier": p.quality_tier if p else "A",
                "node_id": p.node_id if p else "",
                "node_title": p.node.title if (p and p.node) else "",
                "target_rating_min": int(sl.get("target_rating_min", 800)),
                "target_rating_max": int(sl.get("target_rating_max", 1800)),
                "targeting": sl.get("targeting", "core"),
                "content_md": (
                    normalize_legacy_html_md(p.content_md)
                    if (p and needs_legacy_html_cleanup(p.content_md))
                    else (p.content_md if p else "")
                ),
                "samples": (p.samples or []) if p else [],
                "std_code": std_code,
            }
        )

    att_agg = (
        await db.execute(
            select(func.count(ExamAttempt.id), func.avg(ExamAttempt.score)).where(
                ExamAttempt.exam_id == exam.id, ExamAttempt.status == "submitted"
            )
        )
    ).first()
    att_count = int(att_agg[0] or 0) if att_agg else 0
    avg_score = round(float(att_agg[1] or 0.0), 1) if (att_agg and att_agg[1] is not None) else None

    target_class_name: str | None = None
    if exam.target_class_id:
        target_class_name = (
            await db.execute(select(ClassRoom.name).where(ClassRoom.id == exam.target_class_id))
        ).scalar_one_or_none()

    preset = PRESET_BY_LEVEL.get(exam.exam_level or "")
    total_score = sum(int(s["score"]) for s in slots_out) or (int(preset["total_score"]) if preset else len(p_ids) * 100)

    return {
        "id": exam.id,
        "title": exam.title,
        "competition": exam.competition,
        "track_code": exam.track_code,
        "source_type": exam.source_type or "template",
        "exam_level": exam.exam_level,
        "exam_level_label": preset["name"] if preset else "自定义模考",
        "status": exam.status or "published",
        "duration_minutes": exam.duration_minutes,
        "total_score": total_score,
        "pass_line": int(preset["pass_line"]) if preset else int(round(total_score * 0.6)),
        "award_line": int(preset["award_line"]) if preset else int(round(total_score * 0.8)),
        "problem_count": len(p_ids),
        "strict_fullscreen": exam.strict_fullscreen,
        "target_class_id": exam.target_class_id,
        "target_class_name": target_class_name,
        "target_bootcamp_id": exam.target_bootcamp_id,
        "target_student_ids": list(exam.target_student_ids or []),
        "attempt_count": att_count,
        "avg_score": avg_score,
        "slots": slots_out,
        "created_at": exam.created_at.isoformat(),
    }


def serialize_student_exam_card(
    exam: Exam, att: ExamAttempt | None
) -> dict[str, Any]:
    preset = PRESET_BY_LEVEL.get(exam.exam_level or "")
    blueprint = list(exam.paper_blueprint or [])
    total_score = (
        sum(int(s.get("score", 100)) for s in blueprint)
        if blueprint
        else (int(preset["total_score"]) if preset else len(exam.problem_ids or []) * 100)
    )
    return {
        "id": exam.id,
        "title": exam.title,
        "competition": exam.competition,
        "track_code": exam.track_code,
        "source_type": exam.source_type or "template",
        "exam_level": exam.exam_level,
        "exam_level_label": preset["name"] if preset else "专项模考",
        "duration_minutes": exam.duration_minutes,
        "total_score": total_score,
        "pass_line": int(preset["pass_line"]) if preset else int(round(total_score * 0.6)),
        "award_line": int(preset["award_line"]) if preset else int(round(total_score * 0.8)),
        "problem_count": len(exam.problem_ids or []),
        "strict_fullscreen": exam.strict_fullscreen,
        "created_at": exam.created_at.isoformat(),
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
            if att is not None
            else None
        ),
    }


async def get_student_exam_center_payload(db: AsyncSession, student: User) -> dict[str, Any]:
    """Return ONLY teacher-assigned exams targeting this student + this student's own smart exams (NO 40-template dump!)."""
    rec_level = recommend_exam_level_for_student(student)
    rec_preset = PRESET_BY_LEVEL[rec_level]

    # Student's class IDs & bootcamp IDs (2 fast indexed queries)
    my_class_ids = set(
        (await db.execute(select(ClassMember.class_id).where(ClassMember.user_id == student.id))).scalars().all()
    )
    my_camp_ids = set(
        (await db.execute(select(BootcampMember.bootcamp_id).where(BootcampMember.user_id == student.id))).scalars().all()
    )

    # Fetch published teacher_assigned exams + this student's own smart_personal exams
    cand_exams = (
        await db.execute(
            select(Exam)
            .where(
                Exam.tenant_id == student.tenant_id,
                Exam.is_active.is_(True),
                Exam.status == "published",
                Exam.source_type.in_(["teacher_assigned", "smart_personal"]),
            )
            .order_by(Exam.created_at.desc())
            .limit(80)
        )
    ).scalars().all()

    teacher_assigned: list[Exam] = []
    my_smart: list[Exam] = []
    for ex in cand_exams:
        if ex.source_type == "smart_personal":
            if ex.owner_student_id == student.id:
                my_smart.append(ex)
        elif ex.source_type == "teacher_assigned":
            t_sids = set(ex.target_student_ids or [])
            targets_student = (
                (not t_sids and not ex.target_class_id and not ex.target_bootcamp_id)
                or (student.id in t_sids)
                or (ex.target_class_id in my_class_ids)
                or (ex.target_bootcamp_id in my_camp_ids)
            )
            if targets_student:
                teacher_assigned.append(ex)

    all_ids = [e.id for e in [*teacher_assigned, *my_smart]]
    latest_by_exam: dict[str, ExamAttempt] = {}
    if all_ids:
        att_rows = (
            await db.execute(
                select(ExamAttempt)
                .where(ExamAttempt.user_id == student.id, ExamAttempt.exam_id.in_(all_ids))
                .order_by(ExamAttempt.started_at.desc())
            )
        ).scalars().all()
        for a in att_rows:
            latest_by_exam.setdefault(a.exam_id, a)

    return {
        "recommended_level": rec_level,
        "recommended_level_label": rec_preset["name"],
        "presets": list_public_presets(),
        "teacher_assigned": [
            serialize_student_exam_card(e, latest_by_exam.get(e.id)) for e in teacher_assigned
        ],
        "my_smart_exams": [
            serialize_student_exam_card(e, latest_by_exam.get(e.id)) for e in my_smart
        ],
    }
