"""V5.3 Ultra-Fast Read-Only Reference Loaders (Chapter Summaries & 68-Node Template Cheatsheet).

Serves:
- `GET /api/v1/curriculum/chapter-summaries` from `packages/shared-specs/v5/chapter_summaries_6.json`
- `GET /api/v1/curriculum/templates` from `packages/shared-specs/v5/template_cheatsheet_68.json`

Uses mtime-invalidated in-memory caching (< 2ms response, ZERO DB queries, read-only)
and falls back cleanly before curator finishes generating the JSON files.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.services.exam_score_estimator import get_phase_benchmarks

_CHAPTER_CACHE: dict[str, Any] = {"mtime": -1.0, "path": "", "data": None}
_TEMPLATE_CACHE: dict[str, Any] = {"mtime": -1.0, "path": "", "data": None}

DEFAULT_CHAPTER_SUMMARIES: list[dict[str, Any]] = [
    {
        "phase": 0,
        "title": "Phase 0 · C++ 编程启蒙",
        "subtitle": "GESP 1–2 级",
        "node_count": 12,
        "exam_anchor": "GESP 1–2级 82–95分（稳过冲跳级）",
        "core_takeaway": "零基础建立顺序、分支、单/多层循环、字符与数位拆解的严谨代码表达力，做到英文标点零失误。",
        "decision_table": [
            {"signal": "按条件分情况输出不同结果", "tool": "if / else if / switch 分支", "node_code": "p0_05_branching", "complexity": "O(1)"},
            {"signal": "重复累加、计数、求最值 N 次", "tool": "单层 for / while 循环", "node_code": "p0_06_single_loop", "complexity": "O(N)"},
            {"signal": "打印图形或枚举数对 (i, j)", "tool": "双重循环嵌套", "node_code": "p0_09_nested_control", "complexity": "O(N²)"},
            {"signal": "提取整数各位数字或判回文数", "tool": "while(n) 取模 %10 与整除 /10", "node_code": "p0_10_math_funcs", "complexity": "O(log10 N)"},
        ],
        "top_pitfalls": [
            {"title": "中文标点编译报错", "mistake": "句尾误输中文分号「；」或全角引号", "fix": "敲代码前切英文输入法，认准 ; 和 <<"},
            {"title": "整数除法丢小数", "mistake": "5 / 2 直接得到 2 导致平均值出错", "fix": "需要小数时写 5.0 / 2 或 (double)a / b"},
            {"title": "赋值号与相等号混淆", "mistake": "if (a = 5) 永远为真且改写变量", "fix": "判断相等必须写双等号 =="},
            {"title": "32 位整型溢出", "mistake": "两数乘积超 2e9 仍用 int 存储", "fix": "涉及较大乘积或累加一律用 long long"},
        ],
        "study_playbook": [
            "每学完一节语法，合上讲义自己敲一遍最小可运行程序，再做随堂找茬与填空。",
            "养成读题先看数据上限的习惯，超过 2×10^9 立刻反射性开 long long。",
            "遇到编译报错先看中文报错翻译，自己修通再看参考答案。",
        ],
    },
    {
        "phase": 1,
        "title": "Phase 1 · 思维与基础建模",
        "subtitle": "GESP 3–4 级 / CSP-J 基础",
        "node_count": 10,
        "exam_anchor": "GESP 3–4级 80–92分 · CSP-J 140–200分",
        "core_takeaway": "熟练驾驭数组、字符串、进制位运算、递归函数、基础排序与前缀和/差分/双指针，稳拿 CSP-J 前两题基础分。",
        "decision_table": [
            {"signal": "N ≤ 10^5 多次区间和查询", "tool": "一维前缀和 pre[r]-pre[l-1]", "node_code": "p1_10_complexity_prefix_two_ptr", "complexity": "O(N + Q)"},
            {"signal": "网格地图上下左右移动/连通模拟", "tool": "二维数组 + 方向数组 dx/dy", "node_code": "p1_06_2d_array", "complexity": "O(NM)"},
            {"signal": "整数超 10^18 的加减乘除", "tool": "数组逆序存储高精度运算", "node_code": "p1_09_bigint_basic_sort", "complexity": "O(L) / O(L²)"},
            {"signal": "需要二进制状态判断或奇偶/幂次运算", "tool": "位运算 & / | / ^ / << / >>", "node_code": "p1_02_bitwise_ops", "complexity": "O(1)"},
        ],
        "top_pitfalls": [
            {"title": "数组越界 RE/WA", "mistake": "开 a[1000] 却访问 a[1000] 或负数下标", "fix": "数组大小统一多开 +10，网格先判界再访问"},
            {"title": "忘记文件读写 freopen", "mistake": "正式赛只写 cin/cout 忘记 freopen 导致爆零", "fix": "CSP/NOIP 考场提交前核对文件名与 freopen 拼写"},
            {"title": "多组数据未清空", "mistake": "全局数组残留上一组测试数据", "fix": "每组数据按实际 n 显式清零或使用局部 vector"},
            {"title": "递归缺少边界栈溢出", "mistake": "递归出口漏判或深度过深触发 RE", "fix": "先写终止条件再写递归调用，估算递归栈深度"},
        ],
        "study_playbook": [
            "做模拟题前先在草稿纸画清状态变量表，避免边写边改逻辑打结。",
            "所有区间统计题先想能否用前缀和、差分或双指针把 O(N²) 压到 O(N)。",
            "GESP 4 级与 CSP-J 务必熟记 freopen 文件读写与样例自测流程。",
        ],
    },
    {
        "phase": 2,
        "title": "Phase 2 · 普及核心算法",
        "subtitle": "GESP 5–6 级 / CSP-J 一等核心",
        "node_count": 14,
        "exam_anchor": "GESP 5–6级 82–94分 · CSP-J 260–340分(稳一等)",
        "core_takeaway": "全面打通二分答案、贪心、DFS/BFS 搜索、树与图基础遍历、线性与背包 DP，具备稳定冲击 CSP-J 全国一等奖实力。",
        "decision_table": [
            {"signal": "求「最大值最小」或「最小值最大」且答案单调", "tool": "二分答案 + O(N) check()", "node_code": "p2_05_binary_answer", "complexity": "O(N log V)"},
            {"signal": "求无权网格/图最短步数", "tool": "BFS 队列逐层扩展", "node_code": "p2_09_bfs_shortest", "complexity": "O(N + M)"},
            {"signal": "容量 V 内挑物品求最大价值/方案数", "tool": "0-1 / 完全 / 多重背包 DP", "node_code": "p2_13_knapsack_dp", "complexity": "O(NV)"},
            {"signal": "区间重叠调度或局部最优可交换证明", "tool": "结构体自定义排序 + 贪心", "node_code": "p2_07_greedy_models", "complexity": "O(N log N)"},
            {"signal": "N ≤ 20 枚举所有组合/排列方案", "tool": "DFS 回溯 + 可行性/最优性剪枝", "node_code": "p2_08_dfs_backtrack", "complexity": "O(指数级剪枝)"},
        ],
        "top_pitfalls": [
            {"title": "二分死循环", "mistake": "写 l = mid 却向下取整 mid = (l+r)/2", "fix": "口诀：l = mid 配 (l+r+1)/2；r = mid 配 (l+r)/2"},
            {"title": "0-1 背包遍历方向写反", "mistake": "滚动一维数组容量正序循环变完全背包", "fix": "0-1 背包容量必须倒序，完全背包正序"},
            {"title": "BFS 重复入队 MLE/TLE", "mistake": "出队时才标记 vis 导致同一点多次入队", "fix": "入队瞬间立即标记 vis[nx][ny] = true"},
            {"title": "直接输出 dp[n-1]", "mistake": "LIS 等「以 i 结尾」状态漏取全局最大", "fix": "按状态定义确认最终答案是 dp[n] 还是 max(dp[i])"},
        ],
        "study_playbook": [
            "每道算法题强制走「审题看范围 -> 暴力瓶颈 -> 手算小样例 -> 写代码 -> 查边界」五步。",
            "贪心题动笔前务必举一个反例自证，拿不准就立刻转 DP。",
            "考前熟练掌握随机数据生成器与暴力对拍脚本，确保 T1/T2 零失误。",
        ],
    },
    {
        "phase": 3,
        "title": "Phase 3 · 提高核心算法",
        "subtitle": "GESP 7–8 级 / CSP-S 一等核心",
        "node_count": 16,
        "exam_anchor": "GESP 7–8级 80–92分 · CSP-S 210–290分(稳一等)",
        "core_takeaway": "系统掌握并查集、单调栈队列、树状数组/线段树、最短路/MST/LCA/Tarjan 与区间/树形/状压 DP，冲击 GESP 8 级免初赛与 CSP-S 一等。",
        "decision_table": [
            {"signal": "动态维护集合合并与连通性查询", "tool": "并查集（路径压缩 + 按秩合并）", "node_code": "p3_01_dsu", "complexity": "O(α(N))"},
            {"signal": "单点改/区间改 + 区间和/最值查询 (N ≤ 2e5)", "tool": "树状数组 (BIT) / 懒标记线段树", "node_code": "p3_05_segment_tree_core", "complexity": "O(log N)"},
            {"signal": "非负权图单源最短路 (N, M ≤ 2e5)", "tool": "小根堆优化 Dijkstra", "node_code": "p3_07_shortest_path", "complexity": "O((N+M) log N)"},
            {"signal": "树上两点路径距离或批量路径覆盖", "tool": "倍增 LCA + 树上差分", "node_code": "p3_09_tree_lca_diff", "complexity": "O((N+Q) log N)"},
            {"signal": "N ≤ 20 集合/棋盘压缩状态转移", "tool": "状态压缩 DP + 子集枚举", "node_code": "p3_13_bitmask_dp", "complexity": "O(N·2^N) / O(3^N)"},
        ],
        "top_pitfalls": [
            {"title": "Dijkstra 忘用小根堆或漏跳过旧记录", "mistake": "用默认大根堆或漏写 if (d > dist[u]) continue", "fix": "固定写 priority_queue<pair<long long,int>, vector<...>, greater<>> 并判过期"},
            {"title": "线段树空间开小或忘 pushdown", "mistake": "数组只开 2N 或区间查询漏下传懒标记", "fix": "线段树固定开 4*N，任何下探子节点前先 pushdown"},
            {"title": "图论距离用 int 溢出", "mistake": "边权和达 1e14 仍用 int 和 0x3f3f3f3f", "fix": "最短路距离统一用 long long 与 const long long INF = 4e18"},
            {"title": "组合取模漏转 long long 或负模", "mistake": "a*b % MOD 溢出或减法出现负数", "fix": "乘法写 1LL*a*b%MOD，减法写 (a-b+MOD)%MOD"},
        ],
        "study_playbook": [
            "数据结构与图论模板要求 5 分钟内无误默写，把考场脑力留给建模转化。",
            "遇到困难题先拆 Subtask：先写稳健暴力 + 特殊性质拿 40–60 分再冲正解。",
            "每学完一类 DP（区间/树形/换根/状压），整理状态维度与转移顺序对照卡。",
        ],
    },
    {
        "phase": 4,
        "title": "Phase 4 · NOIP 联赛拔高",
        "subtitle": "NOIP 一等核心",
        "node_count": 10,
        "exam_anchor": "NOIP 230–310分（冲击省一强省线）",
        "core_takeaway": "攻克高级线段树、离线分块莫队、数据结构优化 DP、期望/数位 DP、2-SAT/差分约束、KMP/AC 自动机与进阶数论，具备强省 NOIP 一等竞争力。",
        "decision_table": [
            {"signal": "离线区间颜色/频次查询 (N, Q ≤ 1e5)", "tool": "奇偶排序普通莫队 / 数列分块", "node_code": "p4_02_sqrt_mo", "complexity": "O(N√Q)"},
            {"signal": "DP 转移在定长滑窗或区间最值上", "tool": "单调队列 / BIT / 线段树优化 DP", "node_code": "p4_03_dp_ds_opt", "complexity": "O(N log N) / O(N)"},
            {"signal": "统计 [L, R] 内满足数位约束的整数个数", "tool": "记忆化限位搜索数位 DP", "node_code": "p4_05_digit_dp", "complexity": "O(位数 × 状态)"},
            {"signal": "多模式串文本匹配与词频汇总", "tool": "AC 自动机 + Fail 树拓扑汇总", "node_code": "p4_07_string_kmp_ac", "complexity": "O(∑|S| + |T|)"},
            {"signal": "形如 x_u - x_v ≤ w 或布尔二选一约束", "tool": "差分约束最短路 / 2-SAT Tarjan", "node_code": "p4_06_graph_advanced", "complexity": "O(N + M)"},
        ],
        "top_pitfalls": [
            {"title": "莫队指针伸缩顺序写错", "mistake": "先 del 再 add 导致计数瞬时变负", "fix": "铁律：先扩大区间（add），再缩小区间（del）"},
            {"title": "数位 DP 记忆化条件遗漏", "mistake": "紧贴上界 limit=true 时直接存入共享 memo", "fix": "仅在 !limit && !lead 时读写记忆化表"},
            {"title": "扩欧/exCRT 乘法爆 long long", "mistake": "大模数两数相乘超 9e18 溢出", "fix": "使用 __int128 中间运算再取模转回 long long"},
            {"title": "扫描线离散化去重漏索引", "mistake": "线段树区间长度与离散化坐标差 1 错位", "fix": "叶子代表闭开区间 [xs[l], xs[l+1]]，根节点范围 [0, m-2]"},
        ],
        "study_playbook": [
            "限时 4.5 小时全真模拟近 5 年 NOIP 真题，严格训练 T1 40 分钟稳切 + T2 过关节奏。",
            "每次做完 T3/T4 即使看题解也要独立二刷，提炼「数据结构如何服务转移」的套路。",
            "考场任何复杂算法都写 20 行小数据暴力对拍器，把挂分率压到零。",
        ],
    },
    {
        "phase": 5,
        "title": "Phase 5 · 省选高阶专题",
        "subtitle": "省选拔高",
        "node_count": 6,
        "exam_anchor": "省选 300–430分（冲击省队实力）",
        "core_takeaway": "系统掌握 FHQ-Treap/主席树、树链剖分/点分治、网络流最小割、斜率/WQS 二分优化、后缀自动机与线性基/NTT，向省选进队冲刺。",
        "decision_table": [
            {"signal": "区间翻转/分裂合并或静态区间第 K 小", "tool": "FHQ-Treap / 可持久化主席树", "node_code": "p5_01_bst_persistent", "complexity": "O(log N)"},
            {"signal": "树上路径修改查询或定长路径点对统计", "tool": "重链剖分 + 线段树 / 点分治", "node_code": "p5_02_hld_centroid", "complexity": "O(log² N) / O(N log N)"},
            {"signal": "二分图匹配、闭合子图收益或带费用调度", "tool": "Dinic 最大流最小割 / SSP 费用流", "node_code": "p5_03_network_flow", "complexity": "O(E√V) / O(FE log V)"},
            {"signal": "决策单调/一次函数最值或恰好选 K 个凸函数", "tool": "斜率优化 / 李超树 / WQS 二分", "node_code": "p5_04_dp_convex_wqs", "complexity": "O(N log V)"},
            {"signal": "子串去重计数、多串 LCS 或最大异或子集", "tool": "后缀自动机 SAM / 异或线性基 + NTT", "node_code": "p5_05_sam_suffix", "complexity": "O(N) / O(N log N)"},
        ],
        "top_pitfalls": [
            {"title": "Dinic 忘加当前弧优化退化 TLE", "mistake": "每次 DFS 从 head[u] 重扫满流边", "fix": "维护 cur[u] 数组并在每轮 BFS 后拷贝 head"},
            {"title": "SAM 节点数开不够或漏拓扑传 endpos", "mistake": "SAM 只开 N 个点触发越界", "fix": "SAM 数组固定开 2*N + 5，按 len 桶排倒序汇总 endpos"},
            {"title": "斜率优化除法精度误差", "mistake": "用 double 比较斜率遇到零除或精度丢失", "fix": "一律转 __int128 交叉相乘判凸包方向"},
            {"title": "WQS 二分共线点漏处理", "mistake": "多点共切时无法恰好取到 K 个", "fix": "DP 相等时固定取物品数最少/最多，还原答案用 dp - K*mid"},
        ],
        "study_playbook": [
            "省选两天 6 题重在部分分与稳健切题，优先确保每个专题的标准黑盒模板零 Bug。",
            "多总结网络流建图与 DP 凸性证明套路，看清题目本质归约。",
            "每次写高阶数据结构先用 N ≤ 500 暴力验证 2000 组随机数据。",
        ],
    },
]


def _chapter_summaries_path() -> Path:
    return get_settings().resolved_shared_specs_dir / "v5" / "chapter_summaries_6.json"


def _template_cheatsheet_path() -> Path:
    return get_settings().resolved_shared_specs_dir / "v5" / "template_cheatsheet_68.json"


def _normalize_chapter(raw: dict[str, Any], phase_benchmarks: dict[int, dict[str, Any]]) -> dict[str, Any]:
    ph = int(raw.get("phase") or 0)
    pb = phase_benchmarks.get(ph, {})
    raw_anchor = raw.get("exam_anchor")
    if isinstance(raw_anchor, dict):
        exam_anchor = str(raw_anchor.get("label") or raw_anchor.get("summary") or pb.get("label") or "")
    else:
        exam_anchor = str(raw_anchor or pb.get("label") or "")
    return {
        "phase": ph,
        "title": str(raw.get("title") or f"Phase {ph}"),
        "subtitle": str(raw.get("subtitle") or ""),
        "node_count": int(raw.get("node_count") or 0),
        "exam_anchor": exam_anchor,
        "core_takeaway": str(raw.get("core_takeaway") or ""),
        "decision_table": [
            {
                "signal": str(d.get("signal") or ""),
                "tool": str(d.get("tool") or ""),
                "node_code": str(d.get("node_code") or ""),
                "complexity": str(d.get("complexity") or ""),
            }
            for d in (raw.get("decision_table") or [])
            if isinstance(d, dict)
        ],
        "top_pitfalls": [
            {
                "title": str(p.get("title") or ""),
                "mistake": str(p.get("mistake") or ""),
                "fix": str(p.get("fix") or ""),
            }
            for p in (raw.get("top_pitfalls") or [])
            if isinstance(p, dict)
        ],
        "study_playbook": [str(x) for x in (raw.get("study_playbook") or []) if str(x).strip()],
    }


def load_chapter_summaries(*, phase: int | None = None) -> dict[str, Any]:
    """Return 6-chapter authoritative summaries with mtime hot-reload cache (< 2ms)."""
    path = _chapter_summaries_path()
    path_str = str(path)
    chapters_all: list[dict[str, Any]] | None = None
    version = "5.3.0"

    try:
        if path.exists() and path.is_file():
            mtime = path.stat().st_mtime
            if (
                _CHAPTER_CACHE["data"] is not None
                and _CHAPTER_CACHE["path"] == path_str
                and _CHAPTER_CACHE["mtime"] == mtime
            ):
                cached = _CHAPTER_CACHE["data"]
                version = cached["version"]
                chapters_all = cached["chapters"]
            else:
                raw = json.loads(path.read_text(encoding="utf-8"))
                pb = get_phase_benchmarks()
                raw_list: list[Any] = []
                if isinstance(raw, dict):
                    version = str(raw.get("version") or "5.3.0")
                    if isinstance(raw.get("chapters"), list):
                        raw_list = raw["chapters"]
                    elif isinstance(raw.get("summaries"), list):
                        raw_list = raw["summaries"]
                    elif isinstance(raw.get("chapters"), dict):
                        raw_list = list(raw["chapters"].values())
                elif isinstance(raw, list):
                    raw_list = raw

                normalized = [
                    _normalize_chapter(c, pb) for c in raw_list if isinstance(c, dict)
                ]
                normalized.sort(key=lambda x: x["phase"])
                if normalized:
                    chapters_all = normalized
                    _CHAPTER_CACHE["mtime"] = mtime
                    _CHAPTER_CACHE["path"] = path_str
                    _CHAPTER_CACHE["data"] = {"version": version, "chapters": normalized}
    except Exception:
        chapters_all = None

    if not chapters_all:
        pb = get_phase_benchmarks()
        chapters_all = [_normalize_chapter(c, pb) for c in DEFAULT_CHAPTER_SUMMARIES]

    filtered = [c for c in chapters_all if phase is None or c["phase"] == phase]
    return {
        "version": version,
        "total_chapters": len(chapters_all),
        "chapters": filtered,
    }


def _normalize_template_item(raw: dict[str, Any]) -> dict[str, Any]:
    keywords = raw.get("keywords") or []
    if isinstance(keywords, str):
        keywords = [k.strip() for k in keywords.split(",") if k.strip()]
    return {
        "node_code": str(raw.get("node_code") or raw.get("code") or ""),
        "title": str(raw.get("title") or ""),
        "phase": int(raw.get("phase") or 0),
        "category": str(raw.get("category") or "核心算法"),
        "keywords": [str(k) for k in keywords if str(k).strip()],
        "when_to_use": str(raw.get("when_to_use") or ""),
        "time_complexity": str(raw.get("time_complexity") or ""),
        "space_complexity": str(raw.get("space_complexity") or ""),
        "pitfall_one_liner": str(raw.get("pitfall_one_liner") or ""),
        "code": str(raw.get("code") or ""),
    }


def _load_all_templates() -> tuple[str, list[dict[str, Any]], list[str]]:
    path = _template_cheatsheet_path()
    path_str = str(path)
    try:
        if path.exists() and path.is_file():
            mtime = path.stat().st_mtime
            if (
                _TEMPLATE_CACHE["data"] is not None
                and _TEMPLATE_CACHE["path"] == path_str
                and _TEMPLATE_CACHE["mtime"] == mtime
            ):
                c = _TEMPLATE_CACHE["data"]
                return c["version"], c["items"], c["categories"]

            raw = json.loads(path.read_text(encoding="utf-8"))
            version = "5.3.0"
            raw_list: list[Any] = []
            if isinstance(raw, dict):
                version = str(raw.get("version") or "5.3.0")
                for key in ("templates", "items", "nodes"):
                    if isinstance(raw.get(key), list):
                        raw_list = raw[key]
                        break
                    if isinstance(raw.get(key), dict):
                        raw_list = list(raw[key].values())
                        break
            elif isinstance(raw, list):
                raw_list = raw

            items = [_normalize_template_item(x) for x in raw_list if isinstance(x, dict) and (x.get("node_code") or x.get("code"))]
            # Precompute lowercase search blob on cached dicts internally? Keep clean public items!
            categories = list(dict.fromkeys(it["category"] for it in items if it["category"]))
            _TEMPLATE_CACHE["mtime"] = mtime
            _TEMPLATE_CACHE["path"] = path_str
            _TEMPLATE_CACHE["data"] = {
                "version": version,
                "items": items,
                "categories": categories,
            }
            return version, items, categories
    except Exception:
        pass
    return "5.3.0", [], []


def load_template_cheatsheet(
    *,
    phase: int | None = None,
    category: str | None = None,
    q: str | None = None,
) -> dict[str, Any]:
    """Return 68-node C++17 template cheatsheet with instant phase/category/keyword filtering (< 5ms)."""
    version, items, categories = _load_all_templates()
    filtered = items

    if phase is not None:
        filtered = [it for it in filtered if it["phase"] == phase]

    if category and category.strip():
        cat_norm = category.strip().lower()
        filtered = [it for it in filtered if cat_norm in it["category"].lower()]

    if q and q.strip():
        tokens = [t.strip().lower() for t in q.strip().split() if t.strip()]
        if tokens:
            matched: list[dict[str, Any]] = []
            for it in filtered:
                haystack = " ".join(
                    [
                        it["node_code"],
                        it["title"],
                        it["category"],
                        " ".join(it["keywords"]),
                        it["when_to_use"],
                        it["pitfall_one_liner"],
                        it["code"],
                    ]
                ).lower()
                if all(tok in haystack for tok in tokens):
                    matched.append(it)
            filtered = matched

    return {
        "version": version,
        "total": len(items),
        "filtered_total": len(filtered),
        "categories": categories,
        "items": filtered,
    }
