from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import and_, case, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import get_current_user
from app.models.entities import (
    DiagnosticSession,
    KnowledgeNode,
    MistakeBook,
    Problem,
    StudentPlan,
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
    DiagnosticApplyPlanRequest,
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
    compute_stage_from_profile_and_mastery,
)
from app.services.cpp_error_translator import translate_cpp_error
from app.services.diagnostic_bank import EXPANDED_QUICK_PLACEMENT_ITEMS
from app.services.hydro_parser import (
    extract_samples_from_md,
    needs_legacy_html_cleanup,
    normalize_legacy_html_md,
    public_objective_schema,
)
from app.services.judge_client import judge_client
from app.services.normalizers import normalize_dimension_weights
from app.services.practice_rules import student_practice_filters, unseen_practice_filters
from app.services.study_plan import load_plan
from app.services.v3_helpers import as_utc, build_curriculum_68, quality_tier_sort_expr, source_series_sort_expr

router = APIRouter(prefix="/diagnostic", tags=["diagnostic-v3"])

BEGINNER_FRIENDLY_CPP_STARTER = """#include <iostream>
using namespace std;

int main() {
    // 在这里写你的代码

    return 0;
}
"""

DIAGNOSTIC_PRESETS: dict[str, dict[str, Any]] = {
    "sprout_25": {
        "code": "sprout_25",
        "name": "启蒙读码轻测",
        "duration_minutes": 25,
        "objective_count": 6,
        "coding_count": 1,
        "objective_max_score": 60,
        "coding_max_score": 40,
        "coding_weights": [40],
        "rating_targets": [660],
        "target_phases": [0],
        "rating_band": (600, 820),
        "audience": "8–11 岁或刚开始学 C++，不想一上来写太多代码",
        "description": "先看几段短代码猜结果，再自己写一道最基础的小程序。",
    },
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
        "audience": "学过一些 C++，想看看 GESP 1–2 级稳不稳",
        "description": "先读几段程序猜输出，再亲手写两道分支和循环题。",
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
        "audience": "能自己写小程序，准备 GESP 3–6 级或 CSP-J",
        "description": "从模拟起步，看看贪心、二分、搜索这些方法用得顺不顺手。",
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
        "audience": "准备 GESP 7–8 级或 CSP-S，想摸清算法薄弱点",
        "description": "查一查数据结构、图论和动态规划，看看哪块容易丢分。",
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
        "audience": "准备 NOIP，想摸清综合实战和拿分节奏",
        "description": "先把稳拿的部分分攥在手里，再看高分做法差在哪一步。",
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
        "audience": "准备省选，想检验高阶建模和优化功底",
        "description": "面对复杂题面挑出合适的模型，看看哪一块专题还要补强。",
    },
    "unit_30": {
        "code": "unit_30",
        "name": "刚学完的小体检",
        "duration_minutes": 30,
        "objective_count": 4,
        "coding_count": 1,
        "objective_max_score": 40,
        "coding_max_score": 60,
        "coding_weights": [60],
        "rating_targets": [1000],
        "target_phases": [0, 1, 2],
        "rating_band": (650, 1900),
        "audience": "每学完 3–4 节，或选一个专题单独照照漏洞",
        "description": "挑你刚学过的内容出几道短题和 1 道编程题，哪块没稳一眼看清。",
    },
    "weakness_15": {
        "code": "weakness_15",
        "name": "错题康复复测",
        "duration_minutes": 15,
        "objective_count": 4,
        "coding_count": 1,
        "objective_max_score": 40,
        "coding_max_score": 60,
        "coding_weights": [60],
        "rating_targets": [950],
        "target_phases": [0, 1, 2, 3, 4, 5],
        "rating_band": (600, 2200),
        "audience": "隔几天换一批新题，检验之前错过的点是不是真好了",
        "description": "专挑你错题本里的薄弱考点出新题，独立做对才算彻底过关。",
    },
}

NON_PLACEMENT_PRESETS = frozenset({"unit_30", "sprout_25", "weakness_15"})

PRESET_EXEMPT_POLICY: dict[str, tuple[list[int], str]] = {
    "csp_j_90": ([0, 1], "oi_csp_j"),
    "csp_s_120": ([0, 1, 2], "oi_csp_s"),
    "noip_150": ([0, 1, 2, 3], "oi_noip"),
    "provincial_180": ([0, 1, 2, 3, 4], "oi_provincial"),
}

NON_FINAL_VERDICTS = frozenset({"SE", "SYSTEM_ERROR", "PENDING", "JUDGING", "CANCELLED"})


def _placement_possible(preset: str, eligible_points: list[int], total: int) -> bool:
    """Only independent work may justify skipping a class."""
    threshold = 85 if preset == "beginner_45" else 70
    return (
        preset not in NON_PLACEMENT_PRESETS
        and len(eligible_points) >= 2
        and total > 0
        and 100 * sum(eligible_points) >= threshold * total
    )


BEGINNER_45_EXEMPT_NODE_CODES: tuple[str, ...] = (
    "p0_01_computer_env",
    "p0_02_var_types",
    "p0_03_seq_io",
    "p0_04_operators",
    "p0_05_branching",
    "p0_06_single_loop",
)

# Keep enough starter questions for a learner who skips all five.
QUICK_PLACEMENT_BANK: list[dict[str, Any]] = [
    {
        "id": "qp_start_output",
        "tier": 1,
        "phase_hint": "输出",
        "prompt_md": '双引号里的内容会原样显示。你觉得 `cout << "2 + 3";` 会显示什么？',
        "options": [
            {"key": "A", "text": "5"},
            {"key": "B", "text": "23"},
            {"key": "C", "text": "2 + 3"},
            {"key": "D", "text": "什么也不显示"},
        ],
        "answer": "C",
        "explanation": '双引号把 2 + 3 圈成了一段文字。去掉双引号，才会算出 5。',
    },
    {
        "id": "qp_start_count",
        "tier": 1,
        "phase_hint": "计数",
        "prompt_md": "小明从第 1 格走到第 6 格。每到一个偶数格就拍一次手。他一共拍了几次？",
        "options": [
            {"key": "A", "text": "3 次"},
            {"key": "B", "text": "2 次"},
            {"key": "C", "text": "5 次"},
            {"key": "D", "text": "6 次"},
        ],
        "answer": "A",
        "explanation": "在第 2、4、6 格各拍一次。走过 6 格，只拍了 3 次。",
    },
    {
        "id": "qp_start_variable",
        "tier": 1,
        "phase_hint": "变量",
        "prompt_md": "分数一开始是 5。加 3 分，再扣 2 分。最后是多少分？",
        "options": [
            {"key": "A", "text": "10 分"},
            {"key": "B", "text": "3 分"},
            {"key": "C", "text": "8 分"},
            {"key": "D", "text": "6 分"},
        ],
        "answer": "D",
        "explanation": "先把分数从 5 改成 8，再从 8 里减去 2，得到 6。",
    },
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
            {"key": "B", "text": "10"},
            {"key": "C", "text": "15"},
            {"key": "D", "text": "9"},
        ],
        "answer": "D",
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
        "explanation": "冒泡、选择和插入排序在最坏情况下的操作次数与 N² 同阶。std::sort 的比较次数是 O(N log N)，处理这个规模更合适。",
    },
    {
        "id": "qp_t2_2",
        "tier": 2,
        "phase_hint": "Phase 1 · 前缀和与模拟",
        "prompt_md": "已知数组 $a[1..n]$ 的前缀和为 $S[i] = \\sum_{k=1}^{i} a[k]$（$S[0]=0$），则闭区间 $[L, R]$ 的元素和可在 $O(1)$ 内表示为？",
        "options": [
            {"key": "A", "text": "S[R] - S[L - 1]"},
            {"key": "B", "text": "S[R] - S[L]"},
            {"key": "C", "text": "S[R + 1] - S[L]"},
            {"key": "D", "text": "S[R - 1] - S[L]"},
        ],
        "answer": "A",
        "explanation": "a[L] + ... + a[R] = S[R] - S[L - 1]，注意不要漏掉左端点 a[L]。",
    },
    {
        "id": "qp_t3_1",
        "tier": 3,
        "phase_hint": "Phase 2 · 普及核心（二分/DP/BFS）",
        "prompt_md": "在 0-1 背包问题中，若将空间优化为一维数组 `dp[j]`，内层循环枚举容量 `j` 必须采用哪种顺序？为什么？",
        "options": [
            {"key": "A", "text": "从大到小枚举，保证每个物品最多被转移一次"},
            {"key": "B", "text": "从小到大枚举，保证每个物品可重复选取"},
            {"key": "C", "text": "任意顺序均可，结果不变"},
            {"key": "D", "text": "先偶数后奇数枚举以减少缓存未命中"},
        ],
        "answer": "A",
        "explanation": "0-1 背包一维滚动数组必须倒序枚举容量 j（从 V 到 w[i]），防止同一物品在当前层被重复累加（正序是完全背包）。",
    },
    {
        "id": "qp_t3_2",
        "tier": 3,
        "phase_hint": "Phase 2 · 图论基础",
        "prompt_md": "每条边都表示走一步。用邻接表存图时，要从同一个起点算出到其他各点的最少步数，哪种算法能在线性时间内完成？",
        "options": [
            {"key": "A", "text": "DFS，O(V + E)"},
            {"key": "B", "text": "Floyd，O(V^3)"},
            {"key": "C", "text": "BFS，O(V + E)"},
            {"key": "D", "text": "Bellman-Ford，O(VE)"},
        ],
        "answer": "C",
        "explanation": "边权全为 1 时，BFS 按层扩展第一次访问到某顶点即为其最短路径，复杂度严格 O(V + E)。",
    },
    {
        "id": "qp_t4_1",
        "tier": 4,
        "phase_hint": "Phase 3 · 提高核心（数据结构/图论）",
        "prompt_md": "用带懒标记的线段树做区间加法和区间求和。两种操作的单次最坏时间复杂度分别是多少？",
        "options": [
            {"key": "A", "text": "O(N) 与 O(log N)"},
            {"key": "B", "text": "O(log^2 N) 与 O(log N)"},
            {"key": "C", "text": "O(sqrt(N)) 与 O(1)"},
            {"key": "D", "text": "O(log N) 与 O(log N)"},
        ],
        "answer": "D",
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
            {"key": "B", "text": "直接改用前缀和数组"},
            {"key": "C", "text": "普通优先队列维护最大 y(j)"},
            {"key": "D", "text": "保留单调栈/队列维护整个凸壳并在凸壳上二分（或使用李超线段树）"},
        ],
        "answer": "D",
        "explanation": "当 x(j) 单调而 k(i) 不单调时，不能弹出队头历史决策点，需保留凸壳并在凸壳上二分切点（或用李超线段树支持任意插入与查询）。",
    },
]
STANDARD_PRESET_CODES: tuple[str, ...] = (
    "beginner_45",
    "csp_j_90",
    "csp_s_120",
    "noip_150",
    "provincial_180",
    "unit_30",
)
CHECKUP_PRESET_CODES: tuple[str, ...] = ("sprout_25", "weakness_15")

LEGACY_QP_META: dict[str, tuple[str, str]] = {
    "qp_start_output": ("文字输出与引号", "p0_03_seq_io"),
    "qp_start_count": ("规律计数", "p0_06_single_loop"),
    "qp_start_variable": ("变量变化", "p0_02_var_types"),
    "qp_t1_1": ("整数除法与取余", "p0_04_operators"),
    "qp_t1_2": ("for 循环累加", "p0_06_single_loop"),
    "qp_t2_1": ("排序与时间复杂度", "p1_09_bigint_basic_sort"),
    "qp_t2_2": ("前缀和区间求和", "p1_10_complexity_prefix_two_ptr"),
    "qp_t3_1": ("0-1 背包滚动数组", "p2_13_knapsack_dp"),
    "qp_t3_2": ("BFS 最短路", "p2_09_bfs_shortest"),
    "qp_t4_1": ("线段树懒标记", "p3_05_segment_tree_core"),
    "qp_t4_2": ("Dijkstra 非负边权", "p3_07_shortest_path"),
    "qp_t5_1": ("Dinic 网络流", "p5_03_network_flow"),
    "qp_t5_2": ("斜率优化 DP", "p5_04_dp_convex_wqs"),
}
for _item in QUICK_PLACEMENT_BANK:
    _lbl, _nc = LEGACY_QP_META.get(_item["id"], (_item.get("phase_hint", ""), "p0_01_computer_env"))
    _item.setdefault("topic_label", _lbl)
    _item.setdefault("node_code", _nc)

ALL_QUICK_PLACEMENT_BANK: list[dict[str, Any]] = [
    *QUICK_PLACEMENT_BANK,
    *EXPANDED_QUICK_PLACEMENT_ITEMS,
]
QUICK_PLACEMENT_BY_ID: dict[str, dict[str, Any]] = {q["id"]: q for q in ALL_QUICK_PLACEMENT_BANK}


def _recommended_preset_for_user(user: User, profile_meta: dict[str, Any] | None = None) -> str:
    meta = profile_meta or {}
    last_qp = meta.get("last_quick_placement") if isinstance(meta, dict) else None
    if isinstance(last_qp, dict):
        qp_preset = str(last_qp.get("recommended_preset") or "")
        if qp_preset in STANDARD_PRESET_CODES:
            return qp_preset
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
        default_cpp = (
            BEGINNER_FRIENDLY_CPP_STARTER
            if session.preset in ("sprout_25", "beginner_45")
            else DEFAULT_CPP_STARTER
        )
        starter.setdefault("cpp17", default_cpp)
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
        "practice_only": session.preset not in NON_PLACEMENT_PRESETS and not _placement_possible(
            session.preset,
            [
                p["session_points"] for p in coding_out
                if sub_state.get(p["id"], {}).get("fresh") and p["difficulty_rating"] >= preset_cfg["rating_band"][0]
            ],
            code_max,
        ),
        "saved_objective_answers": session.objective_answers or {},
        "report": session.report if session.status == "submitted" else None,
    }


@router.get("/presets")
async def get_diagnostic_presets(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    plan = await load_plan(db, user)
    pmeta = dict(plan.profile_meta or {})
    age_band = str(
        pmeta.get("age_band")
        or ("upper_primary" if user.learning_pace == "primary" else ("senior" if user.learning_pace == "senior" else "junior"))
    )
    entry_background = str(pmeta.get("entry_background") or ("zero" if user.assigned_track_code == "oi_cpp_0" else ""))
    rec = _recommended_preset_for_user(user, pmeta)

    curr = await build_curriculum_68(db, tenant_id=user.tenant_id, user=user, include_teacher_meta=False)
    all_nodes_flat = [nd for ph in curr["phases"] for nd in ph["nodes"]]
    first_node_dict = all_nodes_flat[0] if all_nodes_flat else None

    # Active/recent 3-4 nodes for dynamic "刚学完的小体检"
    recent_nodes: list[dict[str, Any]] = []
    cur_idx = next((i for i, nd in enumerate(all_nodes_flat) if nd["id"] == curr["current_node_id"]), 0)
    touched = [nd for nd in all_nodes_flat if nd["unlocked"] and (nd["mastery_score"] > 0 or nd["lesson_completed"])]
    if touched:
        recent_nodes = [
            {"id": nd["id"], "code": nd["code"], "title": nd["title"], "phase": nd["phase"]}
            for nd in touched[-4:]
        ]
    elif all_nodes_flat:
        window = all_nodes_flat[max(0, cur_idx - 1) : cur_idx + 3]
        recent_nodes = [
            {"id": nd["id"], "code": nd["code"], "title": nd["title"], "phase": nd["phase"]}
            for nd in window
        ]

    topic_options = [
        {
            "phase": ph["phase"],
            "title": ph["title"].split("·", 1)[-1].strip() if "·" in ph["title"] else ph["title"],
            "subtitle": ph["subtitle"],
            "unlocked_count": sum(1 for nd in ph["nodes"] if nd["unlocked"]),
            "mastered_count": ph["mastered_nodes"],
            "total_nodes": ph["total_nodes"],
            "nodes": [
                {"id": nd["id"], "title": nd["title"], "status": nd["status"]}
                for nd in ph["nodes"]
                if nd["unlocked"]
            ][:8],
        }
        for ph in curr["phases"]
    ]

    weakness_count = int(
        (
            await db.execute(
                select(func.count(MistakeBook.id)).where(
                    MistakeBook.tenant_id == user.tenant_id,
                    MistakeBook.user_id == user.id,
                    MistakeBook.status != "resolved",
                )
            )
        ).scalar()
        or 0
    )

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
            .limit(8)
        )
    ).scalars().all()

    def _serialize_preset(code: str) -> dict[str, Any]:
        cfg = DIAGNOSTIC_PRESETS[code]
        return {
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

    return {
        "recommended_preset": rec,
        "recommended_light_preset": "sprout_25" if age_band == "early_primary" and int(user.oi_rating or 800) < 900 else rec,
        "age_band": age_band,
        "entry_background": entry_background,
        "last_quick_placement": pmeta.get("last_quick_placement"),
        "weakness_count": weakness_count,
        "recent_nodes": recent_nodes,
        "topic_options": topic_options,
        "presets": [_serialize_preset(code) for code in STANDARD_PRESET_CODES],
        "checkup_presets": [_serialize_preset(code) for code in CHECKUP_PRESET_CODES],
        "zero_basis_entry": (
            {
                "node_id": first_node_dict["id"],
                "node_code": first_node_dict["code"],
                "node_title": first_node_dict["title"],
                "lesson_id": first_node_dict["lesson_id"],
                "route": "/student/learn",
            }
            if first_node_dict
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
                "accuracy": round((s.total_score / s.max_score) * 100.0, 1) if s.max_score else 0.0,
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

    # Resolve dynamic target nodes & phases for unit_30 (recently learned / topic) and weakness_15 (mistake recovery)
    target_node_ids: set[str] = set()
    if payload.node_ids:
        matched_nids = (
            await db.execute(
                select(KnowledgeNode.id).where(
                    KnowledgeNode.tenant_id == user.tenant_id,
                    KnowledgeNode.id.in_(payload.node_ids),
                )
            )
        ).scalars().all()
        target_node_ids.update(matched_nids)

    if payload.preset == "weakness_15" and not target_node_ids:
        mistake_nids = (
            await db.execute(
                select(MistakeBook.node_id)
                .where(
                    MistakeBook.tenant_id == user.tenant_id,
                    MistakeBook.user_id == user.id,
                    MistakeBook.status != "resolved",
                )
                .order_by(MistakeBook.updated_at.desc())
                .limit(6)
            )
        ).scalars().all()
        target_node_ids.update(nid for nid in mistake_nids if nid)
        if not target_node_ids:
            weak_nids = (
                await db.execute(
                    select(UserMastery.node_id)
                    .where(
                        UserMastery.tenant_id == user.tenant_id,
                        UserMastery.user_id == user.id,
                        UserMastery.mastery_score > 0,
                        UserMastery.mastery_score < 80,
                    )
                    .order_by(UserMastery.mastery_score.asc())
                    .limit(4)
                )
            ).scalars().all()
            target_node_ids.update(weak_nids)

    if payload.preset == "unit_30" and payload.phase is None and not target_node_ids:
        curr_for_unit = await build_curriculum_68(
            db, tenant_id=user.tenant_id, user=user, include_teacher_meta=False
        )
        flat_nodes = [nd for ph in curr_for_unit["phases"] for nd in ph["nodes"]]
        touched = [
            nd for nd in flat_nodes
            if nd["unlocked"] and (nd["mastery_score"] > 0 or nd["lesson_completed"])
        ]
        if touched:
            recent_slice = touched[-4:]
            target_node_ids.update(nd["id"] for nd in recent_slice)
            target_phases = sorted({int(nd["phase"]) for nd in recent_slice})
        else:
            cur_nd = next((nd for nd in flat_nodes if nd["id"] == curr_for_unit["current_node_id"]), None)
            if cur_nd:
                target_phases = [int(cur_nd["phase"])]
                same_ph = [nd["id"] for nd in flat_nodes if nd["phase"] == cur_nd["phase"]][:4]
                target_node_ids.update(same_ph)
            else:
                target_phases = [0]
    elif payload.phase is not None:
        target_phases = [payload.phase]
    elif target_node_ids:
        ph_rows = (
            await db.execute(
                select(KnowledgeNode.phase).where(KnowledgeNode.id.in_(list(target_node_ids)))
            )
        ).scalars().all()
        target_phases = sorted({int(p or 0) for p in ph_rows}) or list(cfg["target_phases"])
    else:
        target_phases = list(cfg["target_phases"])

    # Collect recently seen diagnostic objective items so retakes rotate fresh questions first
    recent_diag_rows = (
        await db.execute(
            select(DiagnosticSession.objective_items)
            .where(
                DiagnosticSession.tenant_id == user.tenant_id,
                DiagnosticSession.user_id == user.id,
            )
            .order_by(DiagnosticSession.started_at.desc())
            .limit(3)
        )
    ).scalars().all()
    seen_obj_pairs: set[tuple[str, str]] = set()
    for items in recent_diag_rows:
        for it in items or []:
            if isinstance(it, dict) and it.get("problem_id") and it.get("question_id"):
                seen_obj_pairs.add((str(it["problem_id"]), str(it["question_id"])))

    # 1. Pick real clean non-archived, non-exam_reserved objective items
    obj_candidates = (
        await db.execute(
            select(Problem)
            .options(joinedload(Problem.node))
            .where(
                Problem.tenant_id == user.tenant_id,
                *student_practice_filters(),
                Problem.kind == "oi_objective",
            )
            .order_by(
                Problem.node.has(KnowledgeNode.phase.in_(target_phases)).desc(),
                quality_tier_sort_expr(),
                source_series_sort_expr(),
                Problem.difficulty_rating.asc(),
            )
            .limit(60)
        )
    ).scalars().all()

    # Prefer exact target_node_ids first, then target_phases, then others
    in_nodes_obj = [p for p in obj_candidates if p.node_id in target_node_ids] if target_node_ids else []
    in_phase_obj = [
        p for p in obj_candidates
        if p not in in_nodes_obj and p.node and int(p.node.phase or 0) in target_phases
    ]
    other_obj = [p for p in obj_candidates if p not in in_nodes_obj and p not in in_phase_obj]
    ordered_obj_probs = [*in_nodes_obj, *in_phase_obj, *other_obj]

    # Round-robin subquestion sampling across distinct objective problems (unseen questions first!)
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
                    "_seen": (p.id, qid) in seen_obj_pairs,
                }
            )
        if enriched:
            enriched.sort(key=lambda x: x["_seen"])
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

    # Select near each target independently, so a large starter bank cannot
    # crowd out advanced papers. If no fresh items remain, allow practice only.
    rating_targets = list(cfg["rating_targets"])
    if payload.preset in ("unit_30", "weakness_15"):
        rating_targets = [max(650, min(2000, int(user.oi_rating or 850)))]

    chosen_coding: list[Problem] = []
    independent_ids: set[str] = set()
    fresh = and_(*unseen_practice_filters(user.id))
    for target in rating_targets:
        node_priority = (
            case((Problem.node_id.in_(list(target_node_ids)), 0), else_=1)
            if target_node_ids
            else case((Problem.node.has(KnowledgeNode.phase.in_(target_phases)), 0), else_=1)
        )
        row = (await db.execute(
            select(Problem, fresh.label("fresh"))
            .where(
                Problem.tenant_id == user.tenant_id,
                Problem.kind == "oi_code",
                *student_practice_filters(),
                Problem.id.notin_([p.id for p in chosen_coding]),
                Problem.node.has(KnowledgeNode.phase.in_(target_phases)),
            )
            .order_by(
                node_priority,
                case((fresh, 0), else_=1),
                func.abs(Problem.difficulty_rating - target),
                quality_tier_sort_expr(),
                Problem.id,
            )
            .limit(1)
        )).first()
        if row is None and target_phases:
            row = (await db.execute(
                select(Problem, fresh.label("fresh"))
                .where(
                    Problem.tenant_id == user.tenant_id,
                    Problem.kind == "oi_code",
                    *student_practice_filters(),
                    Problem.id.notin_([p.id for p in chosen_coding]),
                )
                .order_by(
                    case((fresh, 0), else_=1),
                    func.abs(Problem.difficulty_rating - target),
                    quality_tier_sort_expr(),
                    Problem.id,
                )
                .limit(1)
            )).first()
        if row is not None:
            chosen_coding.append(row[0])
            if row.fresh:
                independent_ids.add(row[0].id)

    if not chosen_coding and not picked_obj:
        raise AppError(409, "这套练习暂时没有可用的题。可以先选另一套，或回到课程继续学。", "NO_QUESTIONS")

    coding_weights = (
        list(cfg["coding_weights"])
        if len(chosen_coding) == len(cfg["coding_weights"])
        else _distribute_points(int(cfg["coding_max_score"]), len(chosen_coding))
    )
    # Coding is assessed at submission; finishing the paper must not score the same work twice.
    prior_scores = dict((await db.execute(
        select(UserMastery.node_id, UserMastery.mastery_score).where(
            UserMastery.user_id == user.id,
            UserMastery.node_id.in_([p.node_id for p in chosen_coding]),
        )
    )).all())
    coding_state = {
        p.id: {
            "submission_id": None,
            "verdict": None,
            "raw_score": 0,
            "raw_max_score": 100,
            "scaled_score": 0,
            "session_points": coding_weights[i],
            "prior_mastery": float(prior_scores.get(p.node_id, 0)),
            "fresh": p.id in independent_ids,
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

    starter = (problem.starter_code or {}).get(payload.language) or (
        DEFAULT_PY_STARTER if payload.language == "python3" else DEFAULT_CPP_STARTER
    )
    if payload.code.strip() in (starter.strip(), BEGINNER_FRIENDLY_CPP_STARTER.strip()):
        raise AppError(422, "这还是开头给的框架，写完你的做法再交吧。", "VALIDATION_ERROR")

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

    if scaled > int(prev.get("scaled_score", 0)) or not prev.get("submission_id") or prev.get("verdict") == "SE":
        state[problem.id] = {
            **prev,
            "independent": bool(prev.get("fresh") and (sub.details or {}).get("learning", {}).get("independent")),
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
    obj_meta = dict(payload.objective_meta or {})
    session.objective_answers = submitted_obj

    # 1. Grade all objective items (distinguishing skipped/unlearned vs uncertain vs wrong vs solid)
    obj_results: list[dict[str, Any]] = []
    obj_score = 0
    obj_max = 0
    needs_review: set[str] = set()
    answered_points = 0
    diag_solid: dict[str, dict[str, Any]] = {}
    diag_shaky: dict[str, dict[str, Any]] = {}
    diag_weak: dict[str, dict[str, Any]] = {}
    diag_unlearned: dict[str, dict[str, Any]] = {}

    for it in session.objective_items or []:
        pts = int(it.get("points", 5))
        obj_max += pts
        u_ans = submitted_obj.get(it["item_id"])
        meta = obj_meta.get(it["item_id"]) or {}
        is_skipped = bool(meta.get("skipped")) or (isinstance(u_ans, str) and u_ans.strip() == "?")
        is_uncertain = bool(meta.get("uncertain"))
        answered = (not is_skipped) and bool(_normalize_obj_answer(u_ans))
        ok = answered and _grade_single_obj_item(it, u_ans)
        earned = pts if ok else 0
        obj_score += earned
        nid = it["node_id"]
        ntitle = it["node_title"] or it.get("title") or "知识点"
        if is_skipped:
            diag_unlearned.setdefault(nid, {"node_id": nid, "node_title": ntitle, "reason": "你标了还没学过，先留到后面按顺序学"})
        elif answered:
            answered_points += pts
            if not ok:
                needs_review.add(nid)
                diag_weak[nid] = {
                    "node_id": nid,
                    "node_title": ntitle,
                    "problem_id": it["problem_id"],
                    "item_id": it["item_id"],
                    "reason": "客观题做错了，回头补一下例子再换道新题试",
                }
            elif is_uncertain:
                diag_shaky.setdefault(nid, {
                    "node_id": nid,
                    "node_title": ntitle,
                    "reason": "这题答对了，但你标了拿不准，顺手再练一道确认稳了",
                })
            else:
                diag_solid.setdefault(nid, {
                    "node_id": nid,
                    "node_title": ntitle,
                    "reason": "答得挺稳",
                })
        obj_results.append(
            {
                "item_id": it["item_id"],
                "problem_id": it["problem_id"],
                "node_id": nid,
                "node_title": ntitle,
                "prompt_md": it.get("prompt_md", ""),
                "correct": ok,
                "skipped": is_skipped,
                "uncertain": is_uncertain,
                "user_answer": "还没学过（跳过）" if is_skipped else u_ans,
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
    r_lo, r_hi = cfg["rating_band"]
    independent_points: list[int] = []
    passed_ratings: list[int] = []
    observed_nodes: dict[str, float | None] = {}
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
        if p and st.get("submission_id") and st.get("verdict") not in NON_FINAL_VERDICTS:
            pct = (scaled / sp * 100.0) if sp > 0 else 0.0
            observed_nodes[p.node_id] = st.get("prior_mastery")
            ntitle = p.node.title if p.node else p.title
            if st.get("independent") and pct >= 100 and p.difficulty_rating >= r_lo:
                independent_points.append(scaled)
                passed_ratings.append(p.difficulty_rating)
                diag_solid[p.node_id] = {"node_id": p.node_id, "node_title": ntitle, "reason": "自己写程序一次通过，这块很稳"}
            elif pct >= 100:
                diag_solid.setdefault(p.node_id, {"node_id": p.node_id, "node_title": ntitle, "reason": "编程题全对了"})
            elif pct >= 50:
                needs_review.add(p.node_id)
                diag_shaky[p.node_id] = {
                    "node_id": p.node_id,
                    "node_title": ntitle,
                    "problem_id": p.id,
                    "reason": f"拿了 {scaled}/{sp} 分，大思路对了一半，还差边界或细节",
                }
            else:
                needs_review.add(p.node_id)
                verdict_tip = {
                    "CE": "代码有语法报错",
                    "TLE": "跑超时了，得换更快的方法",
                    "RE": "运行出错，多半是数组越界",
                    "WA": "输出结果和样例对不上",
                }.get(str(st.get("verdict") or ""), "这道编程题还没过")
                diag_weak[p.node_id] = {
                    "node_id": p.node_id,
                    "node_title": ntitle,
                    "problem_id": p.id,
                    "reason": f"{verdict_tip}，先回讲义看例子再练一道",
                }
            if st.get("independent") or pct < 80:
                weights = normalize_dimension_weights(p.dimension_weights)
                for dim_k, w in weights.items():
                    if dim_k != "theory" and w > 0:
                        dim_weighted_sum[dim_k] += pct * w
                        dim_weight_total[dim_k] += w
        elif p:
            ntitle = p.node.title if p.node else p.title
            diag_unlearned.setdefault(p.node_id, {
                "node_id": p.node_id,
                "node_title": ntitle,
                "reason": "这道编程题这次没交，之后练到了再来试",
            })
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
    code_pct = (coding_score / coding_max * 100.0) if coding_max else 0
    now = datetime.now(timezone.utc)

    # A hard paper alone is not evidence of advanced skills. Require a representative
    # set of programming successes before recalibrating the student's starting point.
    placement_ready = _placement_possible(session.preset, independent_points, coding_max)
    if any(item["verdict"] in NON_FINAL_VERDICTS for item in coding_results):
        placement_ready = False
        placement_note = "有程序还没有判完。这次保留作答记录，不改变学习起点。"
    elif not observed_nodes:
        placement_note = (
            "客观题已经记分。下次再试试编程题，看看哪些思路能自己写成程序。"
            if answered_points else "这次还没答题，学习进度没变。你可以先学一节课，准备好了再来试。"
        )
    elif session.preset == "unit_30":
        placement_note = "这次是课后小测。先核对自己的做法，再决定要不要多练一题。"
    elif not placement_ready:
        placement_note = (
            "这次保留练习成绩。等你能独立做对更多新题，我们再看看哪些课可以跳过。"
            if code_pct >= 70 else "这次先保留原来的学习路线。看看下面的结果，挑一道没做完的题再试试。"
        )
    else:
        placement_note = "下面这节课适合接着学。要是有不熟悉的地方，随时可以回头补。"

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
    existing_m = (
        await db.execute(
            select(UserMastery).where(
                UserMastery.user_id == user.id,
                UserMastery.node_id.in_([n.id for n in canon_nodes]),
            )
        )
    ).scalars().all()
    m_map = {m.node_id: m for m in existing_m}
    scores = {nid: round(float(m.mastery_score), 1) for nid, m in m_map.items()}
    overrides = set((await db.execute(
        select(UserNodeOverride.node_id).where(UserNodeOverride.user_id == user.id)
    )).scalars().all())

    # An exemption grants access only. Keep failed checks open for follow-up.
    exempted_phases: list[int] = []
    exempt_node_objs: list[KnowledgeNode] = []
    if placement_ready:
        policy = PRESET_EXEMPT_POLICY.get(session.preset)
        if policy:
            phases, track = policy
            exempted_phases = sorted(phases)
            exempt_node_objs = [n for n in canon_nodes if n.phase in phases]
            track_order = ["oi_cpp_0", "oi_gesp", "oi_csp_j", "oi_csp_s", "oi_noip", "oi_provincial"]
            current = user.assigned_track_code or ""
            if current in track_order and track_order.index(current) < track_order.index(track):
                user.assigned_track_code = track
                user.target_track_code = track
        elif session.preset == "beginner_45":
            exempt_node_objs = [n for n in canon_nodes if n.code in BEGINNER_45_EXEMPT_NODE_CODES]
        exempt_node_objs = [n for n in exempt_node_objs if n.id not in needs_review]
        for nd in exempt_node_objs:
            if nd.id in overrides:
                continue
            db.add(UserNodeOverride(
                tenant_id=user.tenant_id,
                user_id=user.id,
                node_id=nd.id,
                override_type="diagnostic_exempt",
                reason=f"{cfg['name']}编程得分 {code_pct:.0f}%，可先跳过，待独立练习验证",
            ))
            overrides.add(nd.id)

        # Missing sections stay unmeasured. The paper cannot promote a student
        # beyond the most difficult programming task they actually solved.
        def level(pct: float) -> int:
            return min(max(passed_ratings), round(r_lo + (r_hi - r_lo) * pct / 100))

        user.oi_rating = max(int(user.oi_rating or 800), level(100 * sum(independent_points) / coding_max))
        if answered_points and obj_score and answered_points == obj_max:
            theory = level(100 * obj_score / answered_points)
            user.theory_rating = max(int(user.theory_rating or 800), min(theory, user.oi_rating))
        for dim, attr in (
            ("impl", "impl_rating"), ("model", "model_rating"),
            ("thinking", "thinking_rating"), ("opt", "opt_rating"),
        ):
            if dim_weight_total[dim] > 0:
                estimate = level(dim_weighted_sum[dim] / dim_weight_total[dim])
                setattr(user, attr, max(int(getattr(user, attr) or 800), estimate))

    stage = compute_stage_from_profile_and_mastery(
        int(user.oi_rating or 800), list(canon_nodes), scores, override_nids=overrides
    )
    updated_nodes = []
    for n in canon_nodes:
        if n.id not in observed_nodes or n.id not in m_map:
            continue
        prior = observed_nodes[n.id]
        updated_nodes.append({
            "node_id": n.id,
            "node_code": n.code,
            "node_title": n.title,
            "phase": int(n.phase or 0),
            "old_mastery": scores[n.id] if prior is None else prior,
            "new_mastery": scores[n.id],
            "status": mastery_status(scores[n.id], m_map[n.id].attempts_count),
        })

    # Continue at the first accessible topic, just as the home page does.
    rec_node = None
    if observed_nodes:
        await db.flush()
        curriculum = await build_curriculum_68(db, tenant_id=user.tenant_id, user=user)
        next_node = next((
            n for ph in curriculum["phases"] for n in ph["nodes"]
            if n["id"] == curriculum["current_node_id"]
        ), None)
        if next_node:
            rec_node = {k: next_node[k] for k in ("id", "code", "title", "mastery_score")}

    # Reconcile 4 diagnosis buckets so each node appears in its most urgent bucket only
    weak_list = list(diag_weak.values())
    weak_ids = set(diag_weak.keys())
    shaky_list = [v for k, v in diag_shaky.items() if k not in weak_ids]
    shaky_ids = weak_ids | {v["node_id"] for v in shaky_list}
    solid_list = [v for k, v in diag_solid.items() if k not in shaky_ids]
    solid_ids = shaky_ids | {v["node_id"] for v in solid_list}
    unlearned_list = [v for k, v in diag_unlearned.items() if k not in solid_ids]

    prescription: list[dict[str, Any]] = []
    for item in weak_list[:2]:
        prescription.append({
            "step_type": "fix",
            "title": f"先补一补「{item['node_title']}」",
            "reason": item["reason"],
            "node_id": item["node_id"],
            "problem_id": item.get("problem_id"),
            "route": f"/student/learn?node={item['node_id']}&tab=lecture",
        })
    if len(prescription) < 3 and shaky_list:
        s0 = shaky_list[0]
        prescription.append({
            "step_type": "consolidate",
            "title": f"巩固一下「{s0['node_title']}」",
            "reason": s0["reason"],
            "node_id": s0["node_id"],
            "problem_id": s0.get("problem_id"),
            "route": f"/student/practice?node={s0['node_id']}",
        })
    if len(prescription) < 3 and rec_node:
        prescription.append({
            "step_type": "next",
            "title": f"顺着学「{rec_node['title']}」",
            "reason": (
                f"前面 {len(exempt_node_objs)} 节已经稳了可以直接跳过，从这儿接着学最省时间。"
                if exempt_node_objs
                else "从这节往下学，一步步把底子打牢。"
            ),
            "node_id": rec_node["id"],
            "problem_id": None,
            "route": f"/student/learn?node={rec_node['id']}&tab=lecture",
        })

    if exempt_node_objs and not weak_list:
        summary_text = f"测得挺稳！前面 {len(exempt_node_objs)} 节课可以直接跳过，顺着新起点往下学就行。"
    elif exempt_node_objs and weak_list:
        summary_text = (
            f"大方向没问题，前面 {len(exempt_node_objs)} 节可以直接跳过；"
            f"先把「{weak_list[0]['node_title']}」这个小洞补牢，再接着往后冲。"
        )
    elif weak_list:
        summary_text = (
            f"这次摸出 {len(weak_list)} 个要补的地方，先从「{weak_list[0]['node_title']}」开始，"
            "看懂例子再自己写一道新题，很快就能补上。"
        )
    elif shaky_list:
        summary_text = f"基本都对上了，就是「{shaky_list[0]['node_title']}」还有点拿不准，顺手再练一道踩实就行。"
    elif solid_list:
        summary_text = "答出来的几块都挺稳，按下面的路线接着往下学吧。"
    else:
        summary_text = placement_note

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
        "stage_label": stage["title"],
        "placement_ready": placement_ready,
        "placement_note": placement_note,
        "summary_text": summary_text,
        "assigned_track_code": user.assigned_track_code or user.target_track_code or "oi_csp_j",
        "exempted_phases": exempted_phases,
        "exempted_nodes_count": len(exempt_node_objs),
        "radar_5dim": build_5dim_radar(user),
        "objective_results": obj_results,
        "coding_results": coding_results,
        "updated_nodes": sorted(updated_nodes, key=lambda x: (x["phase"], x["new_mastery"]))[:24],
        "recommended_start_node": rec_node,
        "diagnosis": {
            "solid": solid_list,
            "shaky": shaky_list,
            "weak": weak_list,
            "unlearned": unlearned_list,
        },
        "prescription": prescription,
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


@router.post("/sessions/{session_id}/apply-plan")
async def apply_diagnostic_plan(
    session_id: str,
    payload: DiagnosticApplyPlanRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Apply a finished diagnostic report's weak-node prescription into Home & MistakeBook."""
    session = (
        await db.execute(
            select(DiagnosticSession).where(
                DiagnosticSession.id == session_id,
                DiagnosticSession.tenant_id == user.tenant_id,
                DiagnosticSession.user_id == user.id,
                DiagnosticSession.status == "submitted",
            )
        )
    ).scalar_one_or_none()
    if session is None or not session.report:
        raise AppError(404, "没找到这份交卷记录，请先交卷再排进首页。", "NOT_FOUND")

    report = dict(session.report)
    now = datetime.now(timezone.utc)
    prescription = list(report.get("prescription") or [])
    diagnosis = report.get("diagnosis") or {}
    weak_items = list(diagnosis.get("weak") or [])

    added_mistakes = 0
    if payload.add_mistakes:
        seen_pids: set[str] = set()
        candidate_wrong: list[tuple[str, str, str]] = []
        for it in report.get("objective_results") or []:
            if not it.get("correct") and not it.get("skipped") and it.get("user_answer"):
                pid = str(it.get("problem_id") or "")
                nid = str(it.get("node_id") or "")
                if pid and nid and pid not in seen_pids:
                    seen_pids.add(pid)
                    candidate_wrong.append((pid, nid, "OBJECTIVE_WRONG"))
        for cr in report.get("coding_results") or []:
            if cr.get("submission_id") and cr.get("verdict") not in ("AC", "PASS", "UNSUBMITTED", *NON_FINAL_VERDICTS):
                pid = str(cr.get("problem_id") or "")
                nid = str(cr.get("node_id") or "")
                if pid and nid and pid not in seen_pids:
                    seen_pids.add(pid)
                    candidate_wrong.append((pid, nid, str(cr.get("verdict") or "WA")))

        for pid, nid, tag in candidate_wrong:
            exists = (
                await db.execute(
                    select(MistakeBook).where(
                        MistakeBook.tenant_id == user.tenant_id,
                        MistakeBook.user_id == user.id,
                        MistakeBook.problem_id == pid,
                    )
                )
            ).scalar_one_or_none()
            if exists is None:
                db.add(
                    MistakeBook(
                        tenant_id=user.tenant_id,
                        user_id=user.id,
                        problem_id=pid,
                        node_id=nid,
                        error_tag=tag,
                        last_score=0,
                        wrong_detail={
                            "source": "diagnostic",
                            "session_id": session.id,
                            "preset_name": report.get("preset_name", ""),
                            "summary": f"来自「{report.get('preset_name', '体检')}」的错题",
                        },
                        status="open",
                        review_count=0,
                        next_review_at=now,
                    )
                )
                added_mistakes += 1
            elif exists.status == "resolved":
                exists.status = "open"
                exists.next_review_at = now
                exists.updated_at = now
                added_mistakes += 1

    plan = await load_plan(db, user)
    pmeta = dict(plan.profile_meta or {})
    pmeta["onboarded"] = True
    pmeta["prescription"] = {
        "session_id": session.id,
        "preset_name": report.get("preset_name", ""),
        "applied_at": now.isoformat(),
        "focus_node_ids": [w["node_id"] for w in weak_items if w.get("node_id")][:4],
        "steps": prescription[:3],
    }
    plan.profile_meta = pmeta

    # Point bookmark to the first unlocked node in prescription if available
    curr = await build_curriculum_68(db, tenant_id=user.tenant_id, user=user, include_teacher_meta=False)
    unlocked_ids = {nd["id"] for ph in curr["phases"] for nd in ph["nodes"] if nd["unlocked"]}
    next_route = "/student"
    for step in prescription:
        nid = step.get("node_id")
        if nid and nid in unlocked_ids:
            plan.node_id = nid
            plan.step = "lecture"
            plan.checkpoint = 0
            next_route = step.get("route") or f"/student/learn?node={nid}&tab=lecture"
            break

    db.add(plan)
    await db.commit()
    return {
        "ok": True,
        "added_mistakes_count": added_mistakes,
        "applied_steps": prescription[:3],
        "next_route": next_route,
    }


@router.post("/quick-placement")
async def diagnostic_quick_placement(
    payload: QuickPlacementRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession | None = Depends(get_db),
) -> dict[str, Any]:
    """Adaptive quick check: preserves 5-step legacy contract and adds 6/8-step adaptive placement."""
    session_db = db if isinstance(db, AsyncSession) else None
    history = [] if payload.action == "start" else list(payload.history or [])
    adaptive_mode = payload.mode == "adaptive_8" or payload.background is not None

    # ------------------------------------------------------------------
    # Legacy 5-step deterministic mode (keeps all existing test invariants)
    # ------------------------------------------------------------------
    if not adaptive_mode:
        beginner = user.assigned_track_code == "oi_cpp_0" or user.oi_rating < 850
        tier = 1 if beginner else 2
        used_ids: set[str] = set()
        evaluated: list[dict[str, Any]] = []
        highest_solved_tier = 0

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
                tier = 1 if beginner and q_tier == 1 and not evaluated else min(5, q_tier + 1)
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
        if len(evaluated) < total_steps:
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
        same_choice = len({e["user_answer"] for e in evaluated}) == 1
        current_preset = _recommended_preset_for_user(user)
        if same_choice or correct_count < 3 or highest_solved_tier < 3:
            rec_preset = "beginner_45"
            summary = (
                "这次可以先从读程序开始。看一行，猜一猜它会输出什么，再运行看看。"
                if not correct_count else "先做几道读程序的题，再试着写一小段代码。不用赶着做难题。"
            )
        elif correct_count >= 4 and current_preset in {"csp_s_120", "noip_150", "provincial_180"}:
            rec_preset = current_preset
            summary = "可以试试与你当前进度相近的编程题。写完再看看，哪一步还需要练习。"
        else:
            rec_preset = "csp_j_90"
            summary = "接下来可以试试写程序。先用一个小例子算出结果，再写代码核对。"
        rec_phase, rec_track = {
            "beginner_45": (0 if correct_count < 2 else 1, "oi_gesp" if correct_count >= 2 else "oi_cpp_0"),
            "csp_j_90": (2, "oi_csp_j"),
            "csp_s_120": (3, "oi_csp_s"),
            "noip_150": (4, "oi_noip"),
            "provincial_180": (5, "oi_provincial"),
        }[rec_preset]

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
            "placement_ready": False,
            "summary": summary,
            "items": [
                {
                    "question_id": e["question_id"],
                    "correct": e["correct"],
                    "expected": e["correct_answer"],
                    "prompt_md": QUICK_PLACEMENT_BY_ID[e["question_id"]]["prompt_md"],
                    "explanation": e["explanation"],
                }
                for e in evaluated
            ],
            "results": evaluated,
        }

    # ------------------------------------------------------------------
    # Upgraded Adaptive 6/8-Step Placement (age-aware, 2-confirm, persisted)
    # ------------------------------------------------------------------
    plan_obj: StudentPlan | None = None
    pmeta: dict[str, Any] = {}
    if session_db is not None and getattr(user, "id", None) and getattr(user, "tenant_id", None):
        plan_obj = await load_plan(session_db, user)
        pmeta = dict(plan_obj.profile_meta or {})

    age_band = payload.age_band or str(pmeta.get("age_band") or ("upper_primary" if getattr(user, "learning_pace", "junior") == "primary" else "junior"))
    background = payload.background or str(pmeta.get("entry_background") or ("zero" if user.assigned_track_code == "oi_cpp_0" else "cpp_basic"))
    total_steps = 6 if (age_band == "early_primary" or background == "zero") else 8

    # Choose sensible starting tier based on self-reported background & rating
    if background == "contest" or int(getattr(user, "oi_rating", 800) or 800) >= 1400:
        tier = 3
    elif background in ("scratch_python", "cpp_basic") and age_band != "early_primary":
        tier = 2
    else:
        tier = 1

    prev_qids = set((pmeta.get("last_quick_placement") or {}).get("question_ids") or [])
    used_ids_ad: set[str] = set()
    evaluated_ad: list[dict[str, Any]] = []
    tier_confident_hits: dict[int, int] = defaultdict(int)
    highest_confident_tier = 0
    highest_any_tier = 0

    for item in history[:total_steps]:
        if isinstance(item, dict):
            qid = str(item.get("question_id") or "").strip()
            raw_ans = item.get("answer")
            uncertain = bool(item.get("uncertain"))
        else:
            qid = str(getattr(item, "question_id", "") or "").strip()
            raw_ans = getattr(item, "answer", "")
            uncertain = bool(getattr(item, "uncertain", False))
        q = QUICK_PLACEMENT_BY_ID.get(qid)
        if q is None or qid in used_ids_ad:
            continue
        used_ids_ad.add(qid)
        u_ans = str(raw_ans or "").strip().upper()[:1]
        skipped = u_ans == "?" or not u_ans
        ok = (not skipped) and u_ans == q["answer"]
        q_tier = int(q["tier"])
        if ok:
            highest_any_tier = max(highest_any_tier, q_tier)
            if not uncertain:
                tier_confident_hits[q_tier] += 1
                highest_confident_tier = max(highest_confident_tier, q_tier)
                # Fast probe on first question or after 2 solid hits at this tier
                if len(evaluated_ad) == 0 or tier_confident_hits[q_tier] >= 2:
                    tier = min(5, q_tier + 1)
                else:
                    tier = q_tier
            else:
                # Uncertain correct answer stays at current tier to double-check
                tier = q_tier
        else:
            tier = max(1, q_tier - 1)
        evaluated_ad.append(
            {
                "question_id": qid,
                "tier": q_tier,
                "phase_hint": q["phase_hint"],
                "topic_label": q.get("topic_label") or q["phase_hint"],
                "node_code": q.get("node_code") or "p0_01_computer_env",
                "correct": ok,
                "skipped": skipped,
                "uncertain": uncertain,
                "user_answer": u_ans or "?",
                "correct_answer": q["answer"],
                "explanation": q["explanation"],
            }
        )

    history_ad_out = [
        {
            "question_id": e["question_id"],
            "answer": e["user_answer"],
            "uncertain": e["uncertain"],
        }
        for e in evaluated_ad
    ]

    if len(evaluated_ad) < total_steps:
        # Rotate unseen questions first across the full 38-question pool
        candidates = [q for q in ALL_QUICK_PLACEMENT_BANK if q["id"] not in used_ids_ad]
        candidates.sort(
            key=lambda q: (
                abs(int(q["tier"]) - tier),
                1 if q["id"] in prev_qids else 0,
                # For early_primary tier-1, keep gentle starter questions first
                0 if (age_band == "early_primary" and q["id"].startswith("qp_start_")) else 1,
            )
        )
        next_q = candidates[0] if candidates else ALL_QUICK_PLACEMENT_BANK[0]
        next_tier = int(next_q["tier"])
        return {
            "status": "in_progress",
            "completed": False,
            "mode": "adaptive_8",
            "question_index": len(evaluated_ad),
            "total_questions": total_steps,
            "step": len(evaluated_ad) + 1,
            "total_steps": total_steps,
            "current_tier": tier,
            "history": history_ad_out,
            "current_question": {
                "id": next_q["id"],
                "difficulty_tier": next_tier,
                "phase": max(0, next_tier - 1),
                "topic_label": next_q.get("topic_label") or next_q["phase_hint"],
                "prompt_md": next_q["prompt_md"],
                "code_snippet": None,
                "options": next_q["options"],
            },
            "question": {
                "question_id": next_q["id"],
                "tier": next_tier,
                "phase_hint": next_q["phase_hint"],
                "topic_label": next_q.get("topic_label") or next_q["phase_hint"],
                "prompt_md": next_q["prompt_md"],
                "options": next_q["options"],
            },
            "last_feedback": evaluated_ad[-1] if evaluated_ad else None,
        }

    # Finalize 4-bucket topic summary & accurate preset recommendation (fixes high-level trap!)
    answered_letters = {e["user_answer"] for e in evaluated_ad if not e["skipped"]}
    same_choice = len(answered_letters) <= 1 and len([e for e in evaluated_ad if not e["skipped"]]) >= 4
    correct_count = sum(1 for e in evaluated_ad if e["correct"])
    confident_correct = sum(1 for e in evaluated_ad if e["correct"] and not e["uncertain"])

    solid_topics = [e["topic_label"] for e in evaluated_ad if e["correct"] and not e["uncertain"]]
    shaky_topics = [e["topic_label"] for e in evaluated_ad if e["correct"] and e["uncertain"]]
    weak_topics = [e["topic_label"] for e in evaluated_ad if (not e["correct"]) and (not e["skipped"])]
    unlearned_topics = [e["topic_label"] for e in evaluated_ad if e["skipped"]]

    if same_choice or confident_correct <= 1:
        rec_preset = "sprout_25" if age_band == "early_primary" else "beginner_45"
        rec_phase = 0
        rec_track = "oi_cpp_0"
        summary = "先不用急着刷难题，咱们从头把读代码和基础写法顺一遍，很快就能上手。"
    elif highest_confident_tier >= 5 and confident_correct >= 5:
        rec_preset = "provincial_180" if tier_confident_hits[5] >= 2 else "noip_150"
        rec_phase = 5 if rec_preset == "provincial_180" else 4
        rec_track = "oi_provincial" if rec_preset == "provincial_180" else "oi_noip"
        summary = "你的高阶算法底子很扎实！建议直接做一套上机定级，把前面已经熟透的课跳过去。"
    elif highest_confident_tier >= 4 and confident_correct >= 4:
        rec_preset = "csp_s_120"
        rec_phase = 3
        rec_track = "oi_csp_s"
        summary = "基础和普及算法基本都稳了，直接用提高组上机测摸一下数据结构、图论和 DP 的薄弱点吧。"
    elif highest_confident_tier >= 3 and confident_correct >= 3:
        rec_preset = "csp_j_90"
        rec_phase = 2
        rec_track = "oi_csp_j"
        summary = "语法和基础模拟都没大问题，接下来可以做一套普及组上机测，看看哪些课可以直接跳过。"
    elif highest_confident_tier >= 2 or confident_correct >= 3:
        rec_preset = "beginner_45"
        rec_phase = 1
        rec_track = "oi_gesp"
        summary = "入门读写和循环挺有感觉了！做一套 45 分钟入门上机测，能把已经会的语法课跳过去。"
    else:
        rec_preset = "sprout_25" if age_band in ("early_primary", "upper_primary") else "beginner_45"
        rec_phase = 0
        rec_track = "oi_cpp_0"
        summary = "从头一步步学最踏实，先看懂例子再自己动手改几行代码，不用赶进度。"

    if weak_topics:
        summary += f" 刚才在「{'、'.join(weak_topics[:2])}」上有点小卡壳，后面学到这里可以多练一道。"

    first_weak_node_code = next(
        (e["node_code"] for e in evaluated_ad if not e["correct"] and not e["skipped"]),
        next((e["node_code"] for e in evaluated_ad if e["skipped"]), "p0_01_computer_env"),
    )

    saved_snapshot = {
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "correct_count": correct_count,
        "confident_correct": confident_correct,
        "total_questions": total_steps,
        "estimated_phase": rec_phase,
        "recommended_preset": rec_preset,
        "recommended_preset_name": DIAGNOSTIC_PRESETS[rec_preset]["name"],
        "recommended_start_node_code": first_weak_node_code,
        "solid_topics": list(dict.fromkeys(solid_topics)),
        "shaky_topics": list(dict.fromkeys(shaky_topics)),
        "weak_topics": list(dict.fromkeys(weak_topics)),
        "unlearned_topics": list(dict.fromkeys(unlearned_topics)),
        "question_ids": [e["question_id"] for e in evaluated_ad],
        "summary": summary,
    }
    if session_db is not None and plan_obj is not None:
        pmeta["last_quick_placement"] = saved_snapshot
        pmeta["onboarded"] = True
        plan_obj.profile_meta = pmeta
        session_db.add(plan_obj)
        await session_db.commit()

    return {
        "status": "completed",
        "completed": True,
        "mode": "adaptive_8",
        "question_index": total_steps,
        "total_questions": total_steps,
        "step": total_steps,
        "total_steps": total_steps,
        "current_question": None,
        "history": history_ad_out,
        "correct_count": correct_count,
        "confident_correct": confident_correct,
        "estimated_phase": rec_phase,
        "recommended_preset": rec_preset,
        "recommended_preset_name": DIAGNOSTIC_PRESETS[rec_preset]["name"],
        "recommended_phase": rec_phase,
        "recommended_track": rec_track,
        "recommended_route": f"/student/learn?phase={rec_phase}",
        "recommended_start_node_code": first_weak_node_code,
        "placement_ready": False,
        "summary": summary,
        "solid_topics": saved_snapshot["solid_topics"],
        "shaky_topics": saved_snapshot["shaky_topics"],
        "weak_topics": saved_snapshot["weak_topics"],
        "unlearned_topics": saved_snapshot["unlearned_topics"],
        "items": [
            {
                "question_id": e["question_id"],
                "topic_label": e["topic_label"],
                "correct": e["correct"],
                "skipped": e["skipped"],
                "uncertain": e["uncertain"],
                "expected": e["correct_answer"],
                "prompt_md": QUICK_PLACEMENT_BY_ID[e["question_id"]]["prompt_md"],
                "explanation": e["explanation"],
            }
            for e in evaluated_ad
        ],
        "results": evaluated_ad,
    }
