from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import String, cast, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import get_current_user
from app.models.entities import (
    DiagnosticSession,
    KnowledgeNode,
    Lesson,
    Problem,
    Submission,
    Track,
    User,
    UserMastery,
    UserNodeOverride,
)
from app.routers.problems import (
    DEFAULT_CPP_STARTER,
    DEFAULT_PY_STARTER,
    execute_problem_submission,
)
from app.schemas.api import (
    DiagnosticFinishRequest,
    DiagnosticRunCodeRequest,
    DiagnosticStartRequest,
    DiagnosticSubmitCodeRequest,
    QuickPlacementRequest,
    SubmitProblemRequest,
)
from app.services.adaptive_engine import (
    build_5dim_radar,
    mastery_status,
    stage_label_for_rating,
)
from app.services.cpp_error_translator import translate_cpp_error
from app.services.hydro_parser import (
    extract_samples_from_md,
    needs_legacy_html_cleanup,
    normalize_legacy_html_md,
    public_objective_schema,
)
from app.services.judge_client import judge_client
from app.services.normalizers import normalize_dimension_weights
from app.services.v3_helpers import as_utc, quality_tier_sort_expr, source_series_sort_expr

router = APIRouter(prefix="/diagnostic", tags=["diagnostic-v3"])

DIAGNOSTIC_PRESETS: dict[str, dict[str, Any]] = {
    "beginner_45": {
        "code": "beginner_45",
        "name": "入门语法综合测",
        "duration_minutes": 45,
        "objective_count": 8,
        "coding_count": 2,
        "objective_max_score": 40,
        "coding_max_score": 60,
        "coding_weights": [30, 30],
        "rating_targets": [680, 840],
        "target_phases": [0, 1],
        "rating_band": (650, 1000),
        "audience": "新生入班 / GESP 1–2 级定级",
        "description": "8 道语法/读程客观题（40分）+ 2 道 C++ 编程题（60分：分支循环 + 数组字符串）",
    },
    "csp_j_90": {
        "code": "csp_j_90",
        "name": "普及组综合定级测",
        "duration_minutes": 90,
        "objective_count": 10,
        "coding_count": 3,
        "objective_max_score": 40,
        "coding_max_score": 60,
        "coding_weights": [20, 20, 20],
        "rating_targets": [880, 1120, 1340],
        "target_phases": [0, 1, 2],
        "rating_band": (800, 1450),
        "audience": "GESP 3–6 级 / CSP-J 摸底定级",
        "description": "10 道初赛高频客观题（40分）+ 3 道阶梯 C++ 编程题（60分：模拟 + 贪心/二分 + 搜索/基础DP）",
    },
    "csp_s_120": {
        "code": "csp_s_120",
        "name": "提高组综合定级测",
        "duration_minutes": 120,
        "objective_count": 6,
        "coding_count": 3,
        "objective_max_score": 30,
        "coding_max_score": 70,
        "coding_weights": [20, 25, 25],
        "rating_targets": [1450, 1680, 1900],
        "target_phases": [2, 3, 4],
        "rating_band": (1200, 2050),
        "audience": "GESP 7–8 级 / CSP-S / NOIP 定级",
        "description": "6 道数据结构/图论/复杂度客观题（30分）+ 3 道提高 C++ 编程题（70分：数据结构 + 图论 + 进阶DP）",
    },
    "noip_150": {
        "code": "noip_150",
        "name": "NOIP 联赛综合定级测",
        "duration_minutes": 150,
        "objective_count": 4,
        "coding_count": 3,
        "objective_max_score": 20,
        "coding_max_score": 80,
        "coding_weights": [25, 25, 30],
        "rating_targets": [1680, 1920, 2120],
        "target_phases": [3, 4],
        "rating_band": (1500, 2250),
        "audience": "NOIP 省一冲刺 / Phase 3–4 联赛级选手",
        "description": "4 道高阶数据结构/复杂度客观题（20分）+ 3 道 NOIP 级 C++ 编程题（80分：进阶图论 + 线段树/树形DP + 综合优化）",
    },
    "provincial_180": {
        "code": "provincial_180",
        "name": "省选高阶定级测",
        "duration_minutes": 180,
        "objective_count": 2,
        "coding_count": 3,
        "objective_max_score": 10,
        "coding_max_score": 90,
        "coding_weights": [30, 30, 30],
        "rating_targets": [2050, 2250, 2450],
        "target_phases": [4, 5],
        "rating_band": (1850, 2550),
        "audience": "省选冲队 / Phase 4–5 顶尖选手",
        "description": "2 道省选数论/算法客观题（10分）+ 3 道省选级 C++ 压轴编程题（90分：高阶数据结构 + 网络流/图论 + 字符串/凸包优化）",
    },
    "unit_30": {
        "code": "unit_30",
        "name": "阶段查漏快测",
        "duration_minutes": 30,
        "objective_count": 4,
        "coding_count": 1,
        "objective_max_score": 40,
        "coding_max_score": 60,
        "coding_weights": [60],
        "rating_targets": [1000],
        "target_phases": [1, 2],
        "rating_band": (750, 1550),
        "audience": "每学完 3–4 节后的快速检验",
        "description": "4 道本阶段核心概念客观题（40分）+ 1 道核心 C++ 实战编程题（60分）",
    },
}

PRESET_EXEMPT_POLICY: dict[str, tuple[list[int], str]] = {
    "csp_j_90": ([0, 1], "oi_csp_j"),
    "csp_s_120": ([0, 1, 2], "oi_csp_s"),
    "noip_150": ([0, 1, 2, 3], "oi_noip"),
    "provincial_180": ([0, 1, 2, 3, 4], "oi_provincial"),
}

BEGINNER_45_EXEMPT_NODE_CODES: tuple[str, ...] = (
    "p0_01_computer_env",
    "p0_02_var_types",
    "p0_03_seq_io",
    "p0_04_operators",
    "p0_05_branching",
    "p0_06_single_loop",
)

# V7 5-Tier Adaptive Quick Placement Bank (2 distinct questions per tier so any 5-step path has zero repeats)
QUICK_PLACEMENT_BANK: list[dict[str, Any]] = [
    {
        "id": "qp_t1_1",
        "tier": 1,
        "phase_hint": "Phase 0 · C++ 语法启蒙",
        "prompt_md": "在 C++ 中执行以下代码后，输出的结果是多少？\n```cpp\nint a = 7, b = 2;\ncout << a / b << \" \" << a % b;\n```",
        "options": [
            {"key": "A", "text": "3.5 1"},
            {"key": "B", "text": "3 1"},
            {"key": "C", "text": "3 0"},
            {"key": "D", "text": "4 1"},
        ],
        "answer": "B",
        "explanation": "C++ 中两个 int 相除执行整数除法（向零截断），7 / 2 = 3，7 % 2 = 1。",
    },
    {
        "id": "qp_t1_2",
        "tier": 1,
        "phase_hint": "Phase 0 · 循环基础",
        "prompt_md": "以下 C++ 代码执行完毕后，变量 `s` 的值是多少？\n```cpp\nint s = 0;\nfor (int i = 1; i <= 5; i += 2) s += i;\n```",
        "options": [
            {"key": "A", "text": "6"},
            {"key": "B", "text": "9"},
            {"key": "C", "text": "15"},
            {"key": "D", "text": "10"},
        ],
        "answer": "B",
        "explanation": "i 依次取 1、3、5，累加和 s = 1 + 3 + 5 = 9。",
    },
    {
        "id": "qp_t2_1",
        "tier": 2,
        "phase_hint": "Phase 1 · 思维与数组排序",
        "prompt_md": "对长度为 $N = 10^5$ 的整数数组进行升序排序，若时限为 1 秒，下列哪种做法最稳妥且时间复杂度为 $O(N \\log N)$？",
        "options": [
            {"key": "A", "text": "冒泡排序（Bubble Sort）"},
            {"key": "B", "text": "选择排序（Selection Sort）"},
            {"key": "C", "text": "STL 的 std::sort"},
            {"key": "D", "text": "直接插入排序（最坏情况）"},
        ],
        "answer": "C",
        "explanation": "冒泡/选择/插入最坏复杂度均为 O(N^2) ≈ 10^10 会超时；std::sort 为 O(N log N) 可在 20ms 内完成。",
    },
    {
        "id": "qp_t2_2",
        "tier": 2,
        "phase_hint": "Phase 1 · 前缀和与模拟",
        "prompt_md": "已知数组 $a[1..n]$ 的前缀和为 $S[i] = \\sum_{k=1}^{i} a[k]$（$S[0]=0$），则闭区间 $[L, R]$ 的元素和可在 $O(1)$ 内表示为？",
        "options": [
            {"key": "A", "text": "S[R] - S[L]"},
            {"key": "B", "text": "S[R] - S[L - 1]"},
            {"key": "C", "text": "S[R + 1] - S[L]"},
            {"key": "D", "text": "S[R - 1] - S[L]"},
        ],
        "answer": "B",
        "explanation": "a[L] + ... + a[R] = S[R] - S[L - 1]，注意不要漏掉左端点 a[L]。",
    },
    {
        "id": "qp_t3_1",
        "tier": 3,
        "phase_hint": "Phase 2 · 普及核心（二分/DP/BFS）",
        "prompt_md": "在 0-1 背包问题中，若将空间优化为一维数组 `dp[j]`，内层循环枚举容量 `j` 必须采用哪种顺序？为什么？",
        "options": [
            {"key": "A", "text": "从小到大枚举，保证每个物品可重复选取"},
            {"key": "B", "text": "从大到小枚举，保证每个物品最多被转移一次"},
            {"key": "C", "text": "任意顺序均可，结果不变"},
            {"key": "D", "text": "先偶数后奇数枚举以减少缓存未命中"},
        ],
        "answer": "B",
        "explanation": "0-1 背包一维滚动数组必须倒序枚举容量 j（从 V 到 w[i]），防止同一物品在当前层被重复累加（正序是完全背包）。",
    },
    {
        "id": "qp_t3_2",
        "tier": 3,
        "phase_hint": "Phase 2 · 图论基础",
        "prompt_md": "在边权全部为 $1$ 的无权图中，求单源最短路的最优标准算法及其时间复杂度是？",
        "options": [
            {"key": "A", "text": "DFS，O(V + E)"},
            {"key": "B", "text": "BFS，O(V + E)"},
            {"key": "C", "text": "Floyd，O(V^3)"},
            {"key": "D", "text": "Bellman-Ford，O(VE)"},
        ],
        "answer": "B",
        "explanation": "边权全为 1 时，BFS 按层扩展第一次访问到某顶点即为其最短路径，复杂度严格 O(V + E)。",
    },
    {
        "id": "qp_t4_1",
        "tier": 4,
        "phase_hint": "Phase 3 · 提高核心（数据结构/图论）",
        "prompt_md": "使用带惰性标记（Lazy Tag）的线段树维护区间加法与区间求和，单次区间修改和单次区间查询的时间复杂度分别是？",
        "options": [
            {"key": "A", "text": "O(N) 与 O(log N)"},
            {"key": "B", "text": "O(log N) 与 O(log N)"},
            {"key": "C", "text": "O(sqrt(N)) 与 O(1)"},
            {"key": "D", "text": "O(log^2 N) 与 O(log N)"},
        ],
        "answer": "B",
        "explanation": "借助 pushdown 懒标记，线段树的区间加与区间查询每次最多访问 O(log N) 个节点。",
    },
    {
        "id": "qp_t4_2",
        "tier": 4,
        "phase_hint": "Phase 3 · 提高图论",
        "prompt_md": "使用二叉堆优化的 Dijkstra 算法求单源最短路，下列哪种前提条件**必须**满足算法才保证正确？",
        "options": [
            {"key": "A", "text": "图必须是有向无环图（DAG）"},
            {"key": "B", "text": "图中所有边权均非负（w >= 0）"},
            {"key": "C", "text": "图必须是连通图且无重边"},
            {"key": "D", "text": "图必须是稠密图（E = O(V^2)）"},
        ],
        "answer": "B",
        "explanation": "Dijkstra 基于贪心确定已出队最小距离不再被松弛，因此要求所有边权非负；含负权边需用 SPFA / Bellman-Ford。",
    },
    {
        "id": "qp_t5_1",
        "tier": 5,
        "phase_hint": "Phase 4–5 · NOIP/省选高阶",
        "prompt_md": "关于 Dinic 算法求解最大流，若采用当前弧优化（Current Arc Optimization），在一般容量网络与二分图单位容量网络中的最坏时间复杂度上界分别是？",
        "options": [
            {"key": "A", "text": "O(V^2 E) 与 O(E sqrt(V))"},
            {"key": "B", "text": "O(V E^2) 与 O(V E)"},
            {"key": "C", "text": "O(V^3) 与 O(V log E)"},
            {"key": "D", "text": "O(E log V) 与 O(V + E)"},
        ],
        "answer": "A",
        "explanation": "Dinic 每次分层增广至少使汇点层次 +1（最多 V 次），一般网络最坏 O(V^2 E)；二分图匹配等单位容量网络严格为 O(E sqrt(V))。",
    },
    {
        "id": "qp_t5_2",
        "tier": 5,
        "phase_hint": "Phase 4–5 · 高阶 DP 与字符串",
        "prompt_md": "在斜率优化 DP 中，若状态转移方程可化为 $y(j) = k(i) \\cdot x(j) + b(i)$ 且横坐标 $x(j)$ 单调递增，但查询斜率 $k(i)$ **不单调**，为了高效维护下凸壳并查询最优决策点，通常应采用？",
        "options": [
            {"key": "A", "text": "单调队列队头弹点，均摊 O(1) 查询"},
            {"key": "B", "text": "保留单调栈/队列维护整个凸壳并在凸壳上二分（或使用李超线段树）"},
            {"key": "C", "text": "普通优先队列维护最大 y(j)"},
            {"key": "D", "text": "直接改用前缀和数组"},
        ],
        "answer": "B",
        "explanation": "当 x(j) 单调而 k(i) 不单调时，不能弹出队头历史决策点，需保留凸壳并在凸壳上二分切点（或用李超线段树支持任意插入与查询）。",
    },
]
QUICK_PLACEMENT_BY_ID: dict[str, dict[str, Any]] = {q["id"]: q for q in QUICK_PLACEMENT_BANK}


def _recommended_preset_for_user(user: User) -> str:
    track = (user.assigned_track_code or user.target_track_code or "").lower()
    rating = int(user.oi_rating or 800)
    if track == "oi_provincial" or rating >= 2050:
        return "provincial_180"
    if track == "oi_noip" or rating >= 1750:
        return "noip_150"
    if track == "oi_csp_s" or rating >= 1400:
        return "csp_s_120"
    if track == "oi_cpp_0" or rating < 850:
        return "beginner_45"
    return "csp_j_90"


def _extract_subquestion_stem(content_md: str, q_id: str, fallback_prompt: str) -> str:
    """Extract clean readable stem for Hydro objective subquestion q_id."""
    if fallback_prompt and len(fallback_prompt.strip()) >= 12:
        return fallback_prompt.strip()
    md = (content_md or "").strip()
    if not md:
        return fallback_prompt or f"第 {q_id} 题"
    # Try locating {{ select(q_id) }} / {{ multiselect(q_id) }} / {{ input(q_id) }}
    pat = re.compile(rf"\{{\{{\s*(?:select|multiselect|input)\(\s*{re.escape(str(q_id))}\s*\)\s*\}}\}}")
    m = pat.search(md)
    if m:
        # Take the preceding paragraph/block up to the previous placeholder or heading
        before = md[: m.start()]
        prev_ph = list(re.finditer(r"\{\{\s*(?:select|multiselect|input)\(\s*\d+\s*\)\s*\}\}", before))
        start_idx = prev_ph[-1].end() if prev_ph else max(0, len(before) - 900)
        snippet = before[start_idx:].strip()
        # Include options right after if present (until next placeholder)
        after = md[m.end() :]
        nxt = re.search(r"\{\{\s*(?:select|multiselect|input)\(", after)
        tail = after[: nxt.start()].strip() if nxt else after[:400].strip()
        combined = f"{snippet}\n\n{tail}".strip() if tail and not snippet.endswith(tail) else snippet
        if combined:
            return combined[:1800]
    return (fallback_prompt or md[:1200]).strip()


def _distribute_points(total_points: int, count: int) -> list[int]:
    if count <= 0:
        return []
    base, rem = divmod(total_points, count)
    return [base + (1 if i < rem else 0) for i in range(count)]


def _normalize_obj_answer(val: Any) -> Any:
    if isinstance(val, list):
        return sorted(str(x).strip().upper() for x in val if str(x).strip())
    if isinstance(val, str):
        return val.strip().upper()
    return str(val).strip().upper() if val is not None else ""


def _grade_single_obj_item(item: dict[str, Any], user_val: Any) -> bool:
    qtype = item.get("type", "single")
    expected = item.get("_answer")
    if expected is None:
        return False
    if qtype == "multi":
        exp_list = expected if isinstance(expected, list) else [str(expected)]
        u_list = user_val if isinstance(user_val, list) else [x for x in re.split(r"[,，\s]+", str(user_val or "")) if x]
        return _normalize_obj_answer(u_list) == _normalize_obj_answer(exp_list)
    if qtype == "blank":
        u_str = str(user_val or "").strip().lower()
        if not u_str:
            return False
        if isinstance(expected, list):
            return any(u_str == str(x).strip().lower() for x in expected)
        return u_str == str(expected).strip().lower()
    # single choice
    exp_s = str(expected[0] if isinstance(expected, list) and expected else expected).strip().upper()
    u_s = str(user_val[0] if isinstance(user_val, list) and user_val else (user_val or "")).strip().upper()
    return bool(u_s) and u_s == exp_s


def _public_objective_items(raw_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "item_id": it["item_id"],
            "problem_id": it["problem_id"],
            "question_id": it["question_id"],
            "node_id": it["node_id"],
            "node_title": it["node_title"],
            "title": it["title"],
            "prompt_md": it["prompt_md"],
            "type": it["type"],
            "options": it.get("options") or [],
            "points": int(it.get("points", 5)),
        }
        for it in raw_items
    ]


async def _serialize_session(
    db: AsyncSession, session: DiagnosticSession
) -> dict[str, Any]:
    preset_cfg = DIAGNOSTIC_PRESETS.get(session.preset, DIAGNOSTIC_PRESETS["csp_j_90"])
    coding_ids = list(session.coding_problem_ids or [])
    probs_map: dict[str, Problem] = {}
    if coding_ids:
        probs = (
            await db.execute(
                select(Problem)
                .options(joinedload(Problem.node))
                .where(Problem.id.in_(coding_ids))
            )
        ).scalars().all()
        probs_map = {p.id: p for p in probs}

    sub_state = session.coding_submission_ids or {}
    coding_weights = _distribute_points(
        int(preset_cfg["coding_max_score"]), len(coding_ids)
    ) if len(coding_ids) != len(preset_cfg["coding_weights"]) else list(preset_cfg["coding_weights"])

    coding_out: list[dict[str, Any]] = []
    for idx, pid in enumerate(coding_ids):
        p = probs_map.get(pid)
        if p is None:
            continue
        sp = coding_weights[idx] if idx < len(coding_weights) else 20
        st = sub_state.get(pid) or {}
        starter = dict(p.starter_code or {})
        starter.setdefault("cpp17", DEFAULT_CPP_STARTER)
        starter.setdefault("python3", DEFAULT_PY_STARTER)
        clean_md = (
            normalize_legacy_html_md(p.content_md)
            if needs_legacy_html_cleanup(p.content_md)
            else (p.content_md or "")
        )
        clean_samples = list(p.samples or [])
        if not clean_samples and clean_md:
            clean_samples = extract_samples_from_md(clean_md)
        coding_out.append(
            {
                "id": p.id,
                "pid": p.pid,
                "slug": p.slug,
                "title": p.title,
                "node_id": p.node_id,
                "node_title": p.node.title if p.node else "",
                "difficulty_rating": int(p.difficulty_rating or 1000),
                "source_series": p.source_series or "original",
                "quality_tier": p.quality_tier or "A",
                "content_md": clean_md,
                "samples": clean_samples,
                "time_limit_ms": p.time_limit_ms,
                "memory_limit_mb": p.memory_limit_mb,
                "languages": ["cpp17", "cpp20", "cpp14", "python3"],
                "starter_code": starter,
                "session_points": int(st.get("session_points", sp)),
                "best_verdict": st.get("verdict"),
                "best_raw_score": int(st.get("raw_score", 0)),
                "best_scaled_score": int(st.get("scaled_score", 0)),
                "last_submission_id": st.get("submission_id"),
            }
        )

    obj_max = sum(int(it.get("points", 0)) for it in (session.objective_items or []))
    code_max = sum(int(c["session_points"]) for c in coding_out)
    return {
        "id": session.id,
        "preset": session.preset,
        "preset_name": preset_cfg["name"],
        "duration_minutes": session.duration_minutes,
        "status": session.status,
        "started_at": session.started_at.isoformat(),
        "ends_at": session.ends_at.isoformat(),
        "submitted_at": session.submitted_at.isoformat() if session.submitted_at else None,
        "objective_max_score": obj_max,
        "coding_max_score": code_max,
        "max_score": session.max_score or (obj_max + code_max) or 100,
        "objective_score": session.objective_score,
        "coding_score": session.coding_score,
        "total_score": session.total_score,
        "objective_items": _public_objective_items(session.objective_items or []),
        "coding_problems": coding_out,
        "saved_objective_answers": session.objective_answers or {},
        "report": session.report if session.status == "submitted" else None,
    }


@router.get("/presets")
async def get_diagnostic_presets(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    rec = _recommended_preset_for_user(user)

    # First canonical node for "零基础？直接从第 1 节开始学" shortcut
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

    active_sess = (
        await db.execute(
            select(DiagnosticSession)
            .where(
                DiagnosticSession.tenant_id == user.tenant_id,
                DiagnosticSession.user_id == user.id,
                DiagnosticSession.status == "in_progress",
            )
            .order_by(DiagnosticSession.started_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    active_out = None
    if active_sess is not None:
        ends_u = as_utc(active_sess.ends_at)
        if ends_u and ends_u > now:
            active_out = {
                "id": active_sess.id,
                "preset": active_sess.preset,
                "preset_name": DIAGNOSTIC_PRESETS.get(active_sess.preset, {}).get("name", active_sess.preset),
                "duration_minutes": active_sess.duration_minutes,
                "started_at": active_sess.started_at.isoformat(),
                "ends_at": active_sess.ends_at.isoformat(),
            }

    recent = (
        await db.execute(
            select(DiagnosticSession)
            .where(
                DiagnosticSession.tenant_id == user.tenant_id,
                DiagnosticSession.user_id == user.id,
                DiagnosticSession.status == "submitted",
            )
            .order_by(DiagnosticSession.submitted_at.desc())
            .limit(5)
        )
    ).scalars().all()

    return {
        "recommended_preset": rec,
        "presets": [
            {
                "code": cfg["code"],
                "name": cfg["name"],
                "duration_minutes": cfg["duration_minutes"],
                "objective_count": cfg["objective_count"],
                "coding_count": cfg["coding_count"],
                "objective_max_score": cfg["objective_max_score"],
                "coding_max_score": cfg["coding_max_score"],
                "target_phases": cfg["target_phases"],
                "audience": cfg["audience"],
                "description": cfg["description"],
                "is_recommended": cfg["code"] == rec,
            }
            for cfg in DIAGNOSTIC_PRESETS.values()
        ],
        "zero_basis_entry": (
            {
                "node_id": first_node_row.id,
                "node_code": first_node_row.code,
                "node_title": first_node_row.title,
                "lesson_id": first_lesson_id,
                "route": "/student/learn",
            }
            if first_node_row
            else None
        ),
        "active_session": active_out,
        "recent_sessions": [
            {
                "id": s.id,
                "preset": s.preset,
                "preset_name": DIAGNOSTIC_PRESETS.get(s.preset, {}).get("name", s.preset),
                "objective_score": s.objective_score,
                "coding_score": s.coding_score,
                "total_score": s.total_score,
                "max_score": s.max_score,
                "submitted_at": s.submitted_at.isoformat() if s.submitted_at else None,
            }
            for s in recent
        ],
    }


@router.post("/sessions/start", status_code=201)
async def start_diagnostic_session(
    payload: DiagnosticStartRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    cfg = DIAGNOSTIC_PRESETS[payload.preset]

    if payload.resume:
        existing = (
            await db.execute(
                select(DiagnosticSession)
                .where(
                    DiagnosticSession.tenant_id == user.tenant_id,
                    DiagnosticSession.user_id == user.id,
                    DiagnosticSession.preset == payload.preset,
                    DiagnosticSession.status == "in_progress",
                )
                .order_by(DiagnosticSession.started_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if existing is not None:
            ends_u = as_utc(existing.ends_at)
            if ends_u and ends_u > now:
                return await _serialize_session(db, existing)

    target_phases = [payload.phase] if payload.phase is not None else list(cfg["target_phases"])

    # 1. Pick real clean non-archived, non-exam_reserved objective items
    obj_candidates = (
        await db.execute(
            select(Problem)
            .options(joinedload(Problem.node))
            .where(
                Problem.tenant_id == user.tenant_id,
                Problem.competition == "oi",
                Problem.kind == "oi_objective",
                Problem.is_archived.is_(False),
                Problem.copyright_status == "clean",
                ~cast(Problem.usage_pools, String).ilike('%"exam_reserved"%'),
            )
            .order_by(
                quality_tier_sort_expr(),
                source_series_sort_expr(),
                Problem.difficulty_rating.asc(),
            )
            .limit(40)
        )
    ).scalars().all()

    # Prefer objective problems in target_phases first, then others
    in_phase_obj = [p for p in obj_candidates if p.node and int(p.node.phase or 0) in target_phases]
    other_obj = [p for p in obj_candidates if p not in in_phase_obj]
    ordered_obj_probs = [*in_phase_obj, *other_obj]

    # Round-robin subquestion sampling across distinct objective problems for broad topic coverage
    per_prob_qs: list[tuple[Problem, list[dict[str, Any]]]] = []
    for p in ordered_obj_probs:
        eval_spec = p.eval_spec or {}
        raw_qs = list(eval_spec.get("questions") or [])
        pub_qs = public_objective_schema(eval_spec)
        pub_by_id = {str(q.get("id")): q for q in pub_qs if isinstance(q, dict)}
        enriched: list[dict[str, Any]] = []
        for idx_q, rq in enumerate(raw_qs):
            qid = str(rq.get("id") or (idx_q + 1))
            pq = pub_by_id.get(qid, {})
            ans_val = rq.get("expected") if rq.get("expected") is not None else rq.get("answer")
            if ans_val is None or ans_val == "":
                continue
            raw_type = str(pq.get("type") or rq.get("type") or "select").lower()
            norm_type = (
                "multi"
                if raw_type in ("multiselect", "multi")
                else ("blank" if raw_type in ("input", "blank") else "single")
            )
            prompt_md = _extract_subquestion_stem(
                p.content_md, qid, str(rq.get("prompt") or "")
            )
            raw_opts = rq.get("options")
            if isinstance(raw_opts, list) and raw_opts and isinstance(raw_opts[0], dict):
                options = [
                    {"key": str(o.get("key") or o.get("label") or ""), "text": str(o.get("text") or o.get("label") or "")}
                    for o in raw_opts
                ]
            else:
                choices = pq.get("choices") or rq.get("choices") or ([] if norm_type == "blank" else ["A", "B", "C", "D"])
                # Parse inline option descriptions like "- A. xxx" from prompt_md when present
                parsed_desc: dict[str, str] = {}
                for ln in prompt_md.splitlines():
                    m_opt = re.match(r"^\s*[-*]?\s*([A-F])[.、:：)\s]+(.+)$", ln.strip())
                    if m_opt:
                        parsed_desc[m_opt.group(1).upper()] = m_opt.group(2).strip()
                options = [
                    {"key": str(c).strip().upper(), "text": parsed_desc.get(str(c).strip().upper(), str(c).strip())}
                    for c in choices
                ]
            enriched.append(
                {
                    "question_id": qid,
                    "type": norm_type,
                    "options": options,
                    "prompt_md": prompt_md,
                    "_answer": ans_val,
                    "_explanation": str(rq.get("explanation") or ""),
                }
            )
        if enriched:
            per_prob_qs.append((p, enriched))

    picked_obj: list[dict[str, Any]] = []
    need_obj = int(cfg["objective_count"])
    round_idx = 0
    while len(picked_obj) < need_obj and per_prob_qs:
        progressed = False
        for p, qlist in per_prob_qs:
            if round_idx < len(qlist) and len(picked_obj) < need_obj:
                qdata = qlist[round_idx]
                picked_obj.append(
                    {
                        "item_id": f"obj_{len(picked_obj) + 1}",
                        "problem_id": p.id,
                        "question_id": qdata["question_id"],
                        "node_id": p.node_id,
                        "node_title": p.node.title if p.node else "",
                        "title": p.title,
                        "prompt_md": qdata["prompt_md"],
                        "type": qdata["type"],
                        "options": qdata["options"],
                        "_answer": qdata["_answer"],
                        "_explanation": qdata["_explanation"],
                    }
                )
                progressed = True
        if not progressed:
            break
        round_idx += 1

    obj_pts = _distribute_points(int(cfg["objective_max_score"]), len(picked_obj))
    for it, pt in zip(picked_obj, obj_pts):
        it["points"] = pt

    # 2. Pick real C++ coding problems matching tiered rating targets (clean, non-archived, non-exam_reserved)
    code_candidates = (
        await db.execute(
            select(Problem)
            .options(joinedload(Problem.node))
            .where(
                Problem.tenant_id == user.tenant_id,
                Problem.competition == "oi",
                Problem.kind == "oi_code",
                Problem.is_archived.is_(False),
                Problem.copyright_status == "clean",
                ~cast(Problem.usage_pools, String).ilike('%"exam_reserved"%'),
            )
            .order_by(
                (Problem.testdata_path.isnot(None)).desc(),
                quality_tier_sort_expr(),
                source_series_sort_expr(),
                Problem.difficulty_rating.asc(),
            )
            .limit(120)
        )
    ).scalars().all()

    rating_targets = list(cfg["rating_targets"])
    if payload.preset == "unit_30":
        rating_targets = [max(700, min(2000, int(user.oi_rating or 950)))]

    chosen_coding: list[Problem] = []
    chosen_ids: set[str] = set()
    for tgt_r in rating_targets:
        best_p: Problem | None = None
        best_key: tuple[int, int, int, int] | None = None
        for p in code_candidates:
            if p.id in chosen_ids:
                continue
            has_data = 0 if (p.testdata_path or (p.eval_spec or {}).get("testcases")) else 1
            in_ph = 0 if (p.node and int(p.node.phase or 0) in target_phases) else 1
            tier_rank = {"S": 0, "A": 1, "B": 2}.get(p.quality_tier or "B", 2)
            r_diff = abs(int(p.difficulty_rating or 1000) - tgt_r)
            k = (has_data, in_ph, r_diff // 80, tier_rank)
            if best_key is None or k < best_key:
                best_key = k
                best_p = p
        if best_p is not None:
            chosen_coding.append(best_p)
            chosen_ids.add(best_p.id)

    coding_weights = (
        list(cfg["coding_weights"])
        if len(chosen_coding) == len(cfg["coding_weights"])
        else _distribute_points(int(cfg["coding_max_score"]), len(chosen_coding))
    )
    coding_state = {
        p.id: {
            "submission_id": None,
            "verdict": None,
            "raw_score": 0,
            "raw_max_score": 100,
            "scaled_score": 0,
            "session_points": coding_weights[i],
        }
        for i, p in enumerate(chosen_coding)
    }

    max_score = sum(obj_pts) + sum(coding_weights)
    ends_at = now + timedelta(minutes=int(cfg["duration_minutes"]))
    session = DiagnosticSession(
        tenant_id=user.tenant_id,
        user_id=user.id,
        preset=payload.preset,
        duration_minutes=int(cfg["duration_minutes"]),
        status="in_progress",
        objective_items=picked_obj,
        coding_problem_ids=[p.id for p in chosen_coding],
        objective_answers={},
        coding_submission_ids=coding_state,
        objective_score=0,
        coding_score=0,
        total_score=0,
        max_score=max_score or 100,
        started_at=now,
        ends_at=ends_at,
        report={},
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return await _serialize_session(db, session)


@router.get("/sessions/{session_id}")
async def get_diagnostic_session(
    session_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(DiagnosticSession).where(
        DiagnosticSession.id == session_id,
        DiagnosticSession.tenant_id == user.tenant_id,
    )
    if user.role == "student":
        stmt = stmt.where(DiagnosticSession.user_id == user.id)
    session = (await db.execute(stmt)).scalar_one_or_none()
    if session is None:
        raise AppError(404, "未找到该测评记录", "NOT_FOUND")
    return await _serialize_session(db, session)


@router.post("/sessions/{session_id}/run-code")
async def diagnostic_run_code(
    session_id: str,
    payload: DiagnosticRunCodeRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    session = (
        await db.execute(
            select(DiagnosticSession).where(
                DiagnosticSession.id == session_id,
                DiagnosticSession.tenant_id == user.tenant_id,
                DiagnosticSession.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if session is None:
        raise AppError(404, "未找到该测评场次", "NOT_FOUND")
    if payload.problem_id not in (session.coding_problem_ids or []):
        raise AppError(400, "该编程题不属于本次测评", "VALIDATION_ERROR")

    problem = (
        await db.execute(
            select(Problem).where(
                Problem.id == payload.problem_id, Problem.tenant_id == user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if problem is None:
        raise AppError(404, "未找到该题目", "NOT_FOUND")

    res = await judge_client.run_code(
        language=payload.language or "cpp17",
        code=payload.code,
        stdin=payload.stdin,
        time_limit_ms=problem.time_limit_ms,
        memory_limit_mb=problem.memory_limit_mb,
    )
    res["friendly_error"] = translate_cpp_error(
        verdict=str(res.get("status") or ""),
        compile_output=str(res.get("compile_output") or ""),
        stderr=str(res.get("stderr") or ""),
        code=payload.code,
        language=payload.language or "cpp17",
    )
    return res


@router.post("/sessions/{session_id}/submit-code")
async def diagnostic_submit_code(
    session_id: str,
    payload: DiagnosticSubmitCodeRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    session = (
        await db.execute(
            select(DiagnosticSession).where(
                DiagnosticSession.id == session_id,
                DiagnosticSession.tenant_id == user.tenant_id,
                DiagnosticSession.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if session is None:
        raise AppError(404, "未找到该测评场次", "NOT_FOUND")
    if session.status != "in_progress":
        raise AppError(409, "该测评已交卷，无法继续提交代码", "CONFLICT")
    if payload.problem_id not in (session.coding_problem_ids or []):
        raise AppError(400, "该编程题不属于本次测评", "VALIDATION_ERROR")

    problem = (
        await db.execute(
            select(Problem)
            .options(joinedload(Problem.node))
            .where(Problem.id == payload.problem_id, Problem.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if problem is None:
        raise AppError(404, "未找到该题目", "NOT_FOUND")

    sub, *_ = await execute_problem_submission(
        db,
        user=user,
        problem=problem,
        payload=SubmitProblemRequest(language=payload.language or "cpp17", code=payload.code),
    )

    state = dict(session.coding_submission_ids or {})
    prev = dict(state.get(problem.id) or {})
    sp = int(prev.get("session_points", 20))
    raw_max = int(sub.max_score or 100)
    scaled = int(round((sub.score / raw_max) * sp)) if raw_max > 0 else 0

    if scaled >= int(prev.get("scaled_score", 0)) or not prev.get("submission_id"):
        state[problem.id] = {
            "submission_id": sub.id,
            "verdict": sub.verdict,
            "raw_score": int(sub.score),
            "raw_max_score": raw_max,
            "scaled_score": scaled,
            "session_points": sp,
            "time_ms": int(sub.time_ms or 0),
            "memory_kb": int(sub.memory_kb or 0),
        }

    session.coding_submission_ids = state
    session.coding_score = sum(int(v.get("scaled_score", 0)) for v in state.values())
    session.total_score = int(session.objective_score or 0) + int(session.coding_score or 0)
    await db.commit()
    await db.refresh(sub)

    cur_st = state[problem.id]
    coding_max = sum(int(v.get("session_points", 0)) for v in state.values())
    return {
        "submission": {
            "id": sub.id,
            "problem_id": sub.problem_id,
            "verdict": sub.verdict,
            "score": sub.score,
            "max_score": sub.max_score,
            "time_ms": sub.time_ms,
            "memory_kb": sub.memory_kb,
            "compile_output": sub.compile_output,
            "friendly_error": translate_cpp_error(
                verdict=sub.verdict,
                compile_output=sub.compile_output or "",
                stderr="",
                code=payload.code,
                language=payload.language or "cpp17",
            ),
            "details": sub.details or {},
        },
        "session_problem_status": {
            "problem_id": problem.id,
            "best_verdict": cur_st["verdict"],
            "best_raw_score": cur_st["raw_score"],
            "best_scaled_score": cur_st["scaled_score"],
            "session_points": cur_st["session_points"],
            "last_submission_id": cur_st["submission_id"],
        },
        "coding_score": session.coding_score,
        "coding_max_score": coding_max,
    }


@router.post("/sessions/{session_id}/finish")
async def finish_diagnostic_session(
    session_id: str,
    payload: DiagnosticFinishRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    session = (
        await db.execute(
            select(DiagnosticSession).where(
                DiagnosticSession.id == session_id,
                DiagnosticSession.tenant_id == user.tenant_id,
                DiagnosticSession.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if session is None:
        raise AppError(404, "未找到该测评场次", "NOT_FOUND")
    if session.status == "submitted" and session.report:
        return session.report

    cfg = DIAGNOSTIC_PRESETS.get(session.preset, DIAGNOSTIC_PRESETS["csp_j_90"])
    submitted_obj = dict(payload.objective_answers or payload.answers or {})
    session.objective_answers = submitted_obj

    # 1. Grade all objective items
    obj_results: list[dict[str, Any]] = []
    obj_score = 0
    obj_max = 0
    node_scores: dict[str, list[float]] = defaultdict(list)

    for it in session.objective_items or []:
        pts = int(it.get("points", 5))
        obj_max += pts
        u_ans = submitted_obj.get(it["item_id"])
        ok = _grade_single_obj_item(it, u_ans)
        earned = pts if ok else 0
        obj_score += earned
        node_scores[it["node_id"]].append(100.0 if ok else 20.0)
        obj_results.append(
            {
                "item_id": it["item_id"],
                "problem_id": it["problem_id"],
                "node_id": it["node_id"],
                "node_title": it["node_title"],
                "correct": ok,
                "user_answer": u_ans,
                "correct_answer": it.get("_answer"),
                "points": pts,
                "earned": earned,
                "explanation": it.get("_explanation", ""),
            }
        )

    # 2. Aggregate real Hydro coding scores
    coding_ids = list(session.coding_problem_ids or [])
    coding_probs = (
        await db.execute(
            select(Problem)
            .options(joinedload(Problem.node))
            .where(Problem.id.in_(coding_ids))
        )
    ).scalars().all() if coding_ids else []
    cprob_by_id = {p.id: p for p in coding_probs}

    sub_state = session.coding_submission_ids or {}
    coding_results: list[dict[str, Any]] = []
    coding_score = 0
    coding_max = 0
    dim_weighted_sum: dict[str, float] = defaultdict(float)
    dim_weight_total: dict[str, float] = defaultdict(float)

    for pid in coding_ids:
        p = cprob_by_id.get(pid)
        st = sub_state.get(pid) or {}
        sp = int(st.get("session_points", 20))
        scaled = int(st.get("scaled_score", 0))
        raw_s = int(st.get("raw_score", 0))
        coding_score += scaled
        coding_max += sp
        if p is not None:
            pct = (scaled / sp * 100.0) if sp > 0 else 0.0
            node_scores[p.node_id].append(pct)
            weights = normalize_dimension_weights(p.dimension_weights)
            for dim_k, w in weights.items():
                if dim_k != "theory" and w > 0:
                    dim_weighted_sum[dim_k] += pct * w
                    dim_weight_total[dim_k] += w
        coding_results.append(
            {
                "problem_id": pid,
                "pid": p.pid if p else "",
                "title": p.title if p else "",
                "node_id": p.node_id if p else "",
                "node_title": p.node.title if p and p.node else "",
                "verdict": st.get("verdict") or "UNSUBMITTED",
                "raw_score": raw_s,
                "scaled_score": scaled,
                "session_points": sp,
                "submission_id": st.get("submission_id"),
            }
        )

    total_score = obj_score + coding_score
    max_score = (obj_max + coding_max) or 100
    accuracy = round((total_score / max_score) * 100.0, 1)
    obj_pct = (obj_score / obj_max * 100.0) if obj_max > 0 else accuracy
    code_pct = (coding_score / coding_max * 100.0) if coding_max > 0 else accuracy

    # 3. Update 68-node UserMastery (direct hits + gentle target-phase initialization + prior-phase auto-exempt!)
    now = datetime.now(timezone.utc)
    session_start_utc = as_utc(session.started_at) or now
    had_prior_diag = bool(
        (
            await db.execute(
                select(DiagnosticSession.id)
                .where(
                    DiagnosticSession.user_id == user.id,
                    DiagnosticSession.status == "submitted",
                    DiagnosticSession.id != session.id,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
    )
    # V7: Exclude submissions & mastery rows created DURING this diagnostic session when checking is_fresh_account!
    session_sub_ids = [
        str(v.get("submission_id"))
        for v in (session.coding_submission_ids or {}).values()
        if isinstance(v, dict) and v.get("submission_id")
    ]
    prior_sub_stmt = select(Submission.id).where(Submission.user_id == user.id)
    if session_sub_ids:
        prior_sub_stmt = prior_sub_stmt.where(~Submission.id.in_(session_sub_ids))
    if coding_ids:
        prior_sub_stmt = prior_sub_stmt.where(
            ~(Submission.problem_id.in_(coding_ids) & (Submission.created_at >= session.started_at))
        )
    had_prior_sub = bool((await db.execute(prior_sub_stmt.limit(1))).scalar_one_or_none())

    diag_code_nids = {p.node_id for p in coding_probs if p.node_id}
    prior_m_rows = (
        await db.execute(
            select(UserMastery.node_id, UserMastery.updated_at).where(UserMastery.user_id == user.id)
        )
    ).all()
    had_prior_mastery = False
    for m_nid, m_upd in prior_m_rows:
        m_upd_u = as_utc(m_upd)
        if m_nid not in diag_code_nids:
            had_prior_mastery = True
            break
        if m_upd_u is not None and m_upd_u < session_start_utc:
            had_prior_mastery = True
            break

    is_fresh_account = (not had_prior_diag) and (not had_prior_sub) and (not had_prior_mastery)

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
    target_phases = set(cfg["target_phases"])

    # V6/V7: Auto-exempt prior Phases when coding score >= 70% on CSP-J/S / NOIP / Provincial,
    # AND auto-exempt p0_01..p0_06 when beginner_45 coding score >= 85%!
    exempted_phases: list[int] = []
    exempted_nodes_count = 0
    exempt_policy = PRESET_EXEMPT_POLICY.get(session.preset)
    exempt_node_objs: list[KnowledgeNode] = []
    assigned_track_upgrade: str | None = None
    if exempt_policy and coding_max > 0 and code_pct >= 70.0:
        ex_phases, new_track = exempt_policy
        exempted_phases = sorted(ex_phases)
        assigned_track_upgrade = new_track
        exempt_node_objs = [n for n in canon_nodes if int(n.phase or 0) in exempted_phases]
    elif session.preset == "beginner_45" and coding_max > 0 and code_pct >= 85.0:
        exempt_node_objs = [n for n in canon_nodes if n.code in BEGINNER_45_EXEMPT_NODE_CODES]
        if not exempt_node_objs:
            p0_nodes = [n for n in canon_nodes if int(n.phase or 0) == 0]
            exempt_node_objs = p0_nodes[:6]

    touched_ids = (
        set(node_scores.keys())
        | {n.id for n in canon_nodes if int(n.phase or 0) in target_phases}
        | {n.id for n in exempt_node_objs}
    )

    existing_m = (
        await db.execute(
            select(UserMastery).where(
                UserMastery.user_id == user.id,
                UserMastery.node_id.in_(list(touched_ids)),
            )
        )
    ).scalars().all() if touched_ids else []
    m_map = {m.node_id: m for m in existing_m}
    # V7: Snapshot old mastery BEFORE writing exemptions (fixes 85% -> 85% report display bug!)
    old_mastery_map: dict[str, float] = {
        nid: round(float(m_obj.mastery_score or 0.0), 1)
        for nid, m_obj in m_map.items()
    }
    node_by_id = {n.id: n for n in canon_nodes}

    exempt_nids = {n.id for n in exempt_node_objs}
    if exempt_nids:
        existing_ovs = set(
            (
                await db.execute(
                    select(UserNodeOverride.node_id).where(
                        UserNodeOverride.user_id == user.id,
                        UserNodeOverride.node_id.in_(list(exempt_nids)),
                    )
                )
            ).scalars().all()
        )
        for nd in exempt_node_objs:
            if nd.id not in existing_ovs:
                db.add(
                    UserNodeOverride(
                        tenant_id=user.tenant_id,
                        user_id=user.id,
                        node_id=nd.id,
                        override_type="diagnostic_exempt",
                        reason=f"{cfg['name']} 编程得分 {code_pct:.0f}% 自动免修前置节点 {nd.code}",
                    )
                )
            em = m_map.get(nd.id)
            if em is None:
                em = UserMastery(
                    tenant_id=user.tenant_id,
                    user_id=user.id,
                    node_id=nd.id,
                    mastery_score=85.0,
                    confidence=0.75,
                    attempts_count=1,
                    correct_count=1,
                    next_review_at=now + timedelta(days=30),
                    updated_at=now,
                )
                db.add(em)
                m_map[nd.id] = em
            else:
                em.mastery_score = max(float(em.mastery_score or 0.0), 85.0)
                em.confidence = max(float(em.confidence or 0.0), 0.75)
                em.attempts_count = max(int(em.attempts_count or 0), 1)
                em.correct_count = max(int(em.correct_count or 0), 1)
                em.updated_at = now
            exempted_nodes_count += 1

    updated_nodes: list[dict[str, Any]] = []
    for nid in touched_ids:
        nd = node_by_id.get(nid)
        if nd is None:
            continue
        direct = node_scores.get(nid)
        m = m_map.get(nid)
        old_s = old_mastery_map.get(nid, 0.0)

        if nid in exempt_nids and not direct:
            updated_nodes.append(
                {
                    "node_id": nd.id,
                    "node_code": nd.code,
                    "node_title": nd.title,
                    "phase": int(nd.phase or 0),
                    "old_mastery": old_s,
                    "new_mastery": round(float(m.mastery_score), 1) if m else 85.0,
                    "status": "mastered",
                }
            )
            continue

        if direct:
            direct_avg = round(sum(direct) / len(direct), 1)
            new_s = round(max(old_s * 0.4 + direct_avg * 0.6, direct_avg if old_s == 0 else old_s * 0.4 + direct_avg * 0.6), 1)
            if m is None:
                m = UserMastery(
                    tenant_id=user.tenant_id,
                    user_id=user.id,
                    node_id=nid,
                    mastery_score=new_s,
                    confidence=0.65,
                    attempts_count=1,
                    correct_count=1 if direct_avg >= 80 else 0,
                    next_review_at=now + timedelta(days=7 if new_s >= 80 else 2),
                    updated_at=now,
                )
                db.add(m)
                m_map[nid] = m
            else:
                m.mastery_score = max(old_s, new_s) if old_s >= 80 else new_s
                m.attempts_count += 1
                if direct_avg >= 80:
                    m.correct_count += 1
                m.updated_at = now
        elif m is None:
            # Gentle baseline initialization for untested nodes in target phases
            inferred = round(max(15.0, min(72.0, accuracy * (0.85 - max(0, nd.difficulty - 1) * 0.06))), 1)
            m = UserMastery(
                tenant_id=user.tenant_id,
                user_id=user.id,
                node_id=nid,
                mastery_score=inferred,
                confidence=0.2,
                attempts_count=1,
                correct_count=0,
                next_review_at=now + timedelta(days=3),
                updated_at=now,
            )
            db.add(m)
            m_map[nid] = m
        else:
            continue

        updated_nodes.append(
            {
                "node_id": nd.id,
                "node_code": nd.code,
                "node_title": nd.title,
                "phase": int(nd.phase or 0),
                "old_mastery": old_s,
                "new_mastery": round(float(m.mastery_score), 1),
                "status": mastery_status(float(m.mastery_score), m.attempts_count),
            }
        )

    # 4. Calibrate 5-dim ratings & OI Rating (V6: cancel 0.4 * old_rating drag on fresh accounts or upward scores!)
    r_lo, r_hi = cfg["rating_band"]
    est_overall = int(round(r_lo + (accuracy / 100.0) * (r_hi - r_lo)))
    est_theory = int(round(r_lo + (obj_pct / 100.0) * (r_hi - r_lo)))
    est_code = int(round(r_lo + (code_pct / 100.0) * (r_hi - r_lo)))
    target_oi = int(round(est_overall * 0.55 + est_code * 0.45))

    def _calibrate_rating(old_val: int, target_val: int) -> int:
        if is_fresh_account or target_val >= old_val:
            return max(600, min(2600, target_val))
        return max(600, min(2600, int(round(old_val * 0.45 + target_val * 0.55))))

    floor_5dim = r_lo if assigned_track_upgrade else 600
    user.theory_rating = max(floor_5dim, _calibrate_rating(int(user.theory_rating or 800), est_theory))
    for dim_k, attr in (
        ("impl", "impl_rating"),
        ("model", "model_rating"),
        ("thinking", "thinking_rating"),
        ("opt", "opt_rating"),
    ):
        dim_pct = (dim_weighted_sum[dim_k] / dim_weight_total[dim_k]) if dim_weight_total[dim_k] > 0 else code_pct
        dim_est = int(round(r_lo + (dim_pct / 100.0) * (r_hi - r_lo)))
        cur_val = int(getattr(user, attr) or 800)
        setattr(user, attr, max(floor_5dim, _calibrate_rating(cur_val, dim_est)))

    user.oi_rating = max(floor_5dim, _calibrate_rating(int(user.oi_rating or 800), target_oi))
    if assigned_track_upgrade:
        user.assigned_track_code = assigned_track_upgrade
        user.target_track_code = assigned_track_upgrade

    # Pick weakest non-exempt node in target phases as recommended start node
    phase_nodes = [
        n for n in canon_nodes if int(n.phase or 0) in target_phases and n.id not in exempt_nids
    ] or [n for n in canon_nodes if int(n.phase or 0) in target_phases] or list(canon_nodes)
    rec_node = None
    if phase_nodes:
        weakest = sorted(
            phase_nodes,
            key=lambda n: (float(m_map[n.id].mastery_score) if n.id in m_map else 0.0, n.phase, n.sort_order),
        )[0]
        rec_node = {
            "id": weakest.id,
            "code": weakest.code,
            "title": weakest.title,
            "mastery_score": round(float(m_map[weakest.id].mastery_score), 1) if weakest.id in m_map else 0.0,
        }

    report = {
        "session_id": session.id,
        "preset": session.preset,
        "preset_name": cfg["name"],
        "status": "submitted",
        "objective_score": obj_score,
        "objective_max_score": obj_max,
        "coding_score": coding_score,
        "coding_max_score": coding_max,
        "total_score": total_score,
        "max_score": max_score,
        "accuracy": accuracy,
        "oi_rating": int(user.oi_rating),
        "stage_label": stage_label_for_rating(int(user.oi_rating)),
        "assigned_track_code": user.assigned_track_code or user.target_track_code or "oi_csp_j",
        "exempted_phases": exempted_phases,
        "exempted_nodes_count": exempted_nodes_count,
        "radar_5dim": build_5dim_radar(user),
        "objective_results": obj_results,
        "coding_results": coding_results,
        "updated_nodes": sorted(updated_nodes, key=lambda x: (x["phase"], x["new_mastery"]))[:24],
        "recommended_start_node": rec_node,
    }

    session.objective_score = obj_score
    session.coding_score = coding_score
    session.total_score = total_score
    session.max_score = max_score
    session.status = "submitted"
    session.submitted_at = now
    session.report = report

    await db.commit()
    return report


@router.post("/quick-placement")
async def diagnostic_quick_placement(
    payload: QuickPlacementRequest,
    _: User = Depends(get_current_user),
) -> dict[str, Any]:
    """V7 5-question adaptive quick placement (2-minute rapid level triage recommending preset/phase/rating)."""
    history = [] if payload.action == "start" else list(payload.history or [])
    tier = 2
    used_ids: set[str] = set()
    evaluated: list[dict[str, Any]] = []
    highest_solved_tier = 0
    tier5_solved = 0

    for item in history[:5]:
        if isinstance(item, dict):
            qid = str(item.get("question_id") or "").strip()
            raw_ans = item.get("answer")
        else:
            qid = str(getattr(item, "question_id", "") or "").strip()
            raw_ans = getattr(item, "answer", "")
        q = QUICK_PLACEMENT_BY_ID.get(qid)
        if q is None or qid in used_ids:
            continue
        used_ids.add(qid)
        u_ans = str(raw_ans or "").strip().upper()[:1]
        ok = bool(u_ans) and u_ans == q["answer"]
        q_tier = int(q["tier"])
        if ok:
            highest_solved_tier = max(highest_solved_tier, q_tier)
            if q_tier >= 5:
                tier5_solved += 1
            tier = min(5, q_tier + 1)
        else:
            tier = max(1, q_tier - 1)
        evaluated.append(
            {
                "question_id": qid,
                "tier": q_tier,
                "phase_hint": q["phase_hint"],
                "correct": ok,
                "user_answer": u_ans,
                "correct_answer": q["answer"],
                "explanation": q["explanation"],
            }
        )

    total_steps = 5
    history_out = [
        {"question_id": e["question_id"], "answer": e["user_answer"]}
        for e in evaluated
    ]
    if payload.action == "start" or len(evaluated) < total_steps:
        # Pick next unused question at `tier` (fallback to nearest available tier)
        next_q = next(
            (q for q in QUICK_PLACEMENT_BANK if int(q["tier"]) == tier and q["id"] not in used_ids),
            None,
        )
        if next_q is None:
            remaining = [q for q in QUICK_PLACEMENT_BANK if q["id"] not in used_ids]
            remaining.sort(key=lambda q: abs(int(q["tier"]) - tier))
            next_q = remaining[0] if remaining else QUICK_PLACEMENT_BANK[0]
        next_tier = int(next_q["tier"])
        return {
            "status": "in_progress",
            "completed": False,
            "question_index": len(evaluated),
            "total_questions": total_steps,
            "step": len(evaluated) + 1,
            "total_steps": total_steps,
            "current_tier": tier,
            "history": history_out,
            "current_question": {
                "id": next_q["id"],
                "difficulty_tier": next_tier,
                "phase": max(0, next_tier - 1),
                "prompt_md": next_q["prompt_md"],
                "code_snippet": None,
                "options": next_q["options"],
            },
            "question": {
                "question_id": next_q["id"],
                "tier": next_tier,
                "phase_hint": next_q["phase_hint"],
                "prompt_md": next_q["prompt_md"],
                "options": next_q["options"],
            },
            "last_feedback": evaluated[-1] if evaluated else None,
        }

    correct_count = sum(1 for e in evaluated if e["correct"])
    if tier5_solved >= 2 and correct_count == 5:
        rec_preset, rec_phase, rec_track, est_rating = ("provincial_180", 5, "oi_provincial", 2150)
        summary = "5/5 全对且轻松攻克省选级高阶题，建议直接挑战「省选高阶定级测」免修前置 Phase 0–4！"
    elif highest_solved_tier >= 5 and correct_count >= 4:
        rec_preset, rec_phase, rec_track, est_rating = ("noip_150", 4, "oi_noip", 1900)
        summary = f"答对 {correct_count}/5 题并达到联赛拔高档，建议参加「NOIP 联赛综合定级测」精准定位 Phase 3–4。"
    elif highest_solved_tier >= 4 and correct_count >= 3:
        rec_preset, rec_phase, rec_track, est_rating = ("csp_s_120", 3, "oi_csp_s", 1550)
        summary = f"答对 {correct_count}/5 题且掌握线段树/最短路等提高核心，推荐「提高组综合定级测」免修 Phase 0–2。"
    elif highest_solved_tier >= 3 and correct_count >= 2:
        rec_preset, rec_phase, rec_track, est_rating = ("csp_j_90", 2, "oi_csp_j", 1180)
        summary = f"答对 {correct_count}/5 题，具备基础算法建模能力，推荐「普及组综合定级测」直通 Phase 2 冲刺 CSP-J。"
    elif highest_solved_tier >= 2 and correct_count >= 1:
        rec_preset, rec_phase, rec_track, est_rating = ("beginner_45", 1, "oi_gesp", 900)
        summary = f"答对 {correct_count}/5 题，已有一定 C++ 语法基础，推荐「入门语法综合测」（编程 ≥85% 自动跳过前 6 节基础课）。"
    else:
        rec_preset, rec_phase, rec_track, est_rating = ("beginner_45", 0, "oi_cpp_0", 700)
        summary = "当前处于 C++ 编程启蒙起点，推荐直接从 Phase 0 第 1 节开始系统学习，或参加「入门语法综合测」摸底。"

    return {
        "status": "completed",
        "completed": True,
        "question_index": total_steps,
        "total_questions": total_steps,
        "step": total_steps,
        "total_steps": total_steps,
        "current_question": None,
        "history": history_out,
        "correct_count": correct_count,
        "estimated_phase": rec_phase,
        "recommended_preset": rec_preset,
        "recommended_preset_name": DIAGNOSTIC_PRESETS[rec_preset]["name"],
        "recommended_phase": rec_phase,
        "recommended_track": rec_track,
        "recommended_route": "/student/learn",
        "estimated_rating": est_rating,
        "stage_label": stage_label_for_rating(est_rating),
        "summary": summary,
        "items": [
            {
                "question_id": e["question_id"],
                "correct": e["correct"],
                "expected": e["correct_answer"],
                "explanation": e["explanation"],
            }
            for e in evaluated
        ],
        "results": evaluated,
    }
