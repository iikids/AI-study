"""Codeforces Official Public API enrichment, 68-node auto-tagger, copyright & anti-leakage guard,
and 68-Node Coverage Report generator.
"""
from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parents[2]
CATALOG_PATH = ROOT / "packages" / "shared-specs" / "v2" / "node_catalog.json"
CF_API_URL = "https://codeforces.com/api/problemset.problems"

CF_PID_RE = re.compile(r"\bCF0*(\d{1,5})([A-Z]\d?)\b", re.IGNORECASE)
CF_RATING_TAG_RE = re.compile(r"(?:CF-|\*)(\d{3,4})", re.IGNORECASE)
GESP_LEVEL_REGEXES: list[tuple[re.Pattern[str], int]] = [
    (re.compile(r"(?:八级|8级|GESP\s*8(?!\d))", re.I), 8),
    (re.compile(r"(?:七级|7级|GESP\s*7(?!\d))", re.I), 7),
    (re.compile(r"(?:六级|6级|GESP\s*6(?!\d))", re.I), 6),
    (re.compile(r"(?:五级|5级|GESP\s*5(?!\d))", re.I), 5),
    (re.compile(r"(?:四级|4级|GESP\s*4(?!\d))", re.I), 4),
    (re.compile(r"(?:三级|3级|GESP\s*3(?!\d))", re.I), 3),
    (re.compile(r"(?:二级|2级|GESP\s*2(?!\d))", re.I), 2),
    (re.compile(r"(?:一级|1级|GESP\s*1(?!\d))", re.I), 1),
]

# Canonical keyword -> (node_code, weight) rules aligned strictly to the 68 canonical nodes
KEYWORD_NODE_RULES: list[tuple[re.Pattern[str], str, float]] = [
    # Phase 5 (省选)
    (re.compile(r"(网络流|最大流|最小割|费用流|dinic|flows|max flow|min cut)", re.I), "p5_03_network_flow", 1.0),
    (re.compile(r"(后缀自动机|\bsam\b|后缀数组|suffix array|suffix automaton)", re.I), "p5_05_sam_suffix", 1.0),
    (re.compile(r"(平衡树|fhq|treap|splay|主席树|可持久化|persistent)", re.I), "p5_01_bst_persistent", 1.0),
    (re.compile(r"(树链剖分|重链剖分|点分治|centroid|heavy-light|\bhld\b)", re.I), "p5_02_hld_centroid", 1.0),
    (re.compile(r"(斜率优化|凸壳|李超|决策单调|wqs|convex hull trick)", re.I), "p5_04_dp_convex_wqs", 1.0),
    (re.compile(r"(线性基|多项式|生成函数|\bfft\b|\bntt\b|linear basis|generating function)", re.I), "p5_06_linear_basis_gf", 1.0),
    # Phase 4 (NOIP)
    (re.compile(r"(动态开点|线段树合并|扫描线|scanline)", re.I), "p4_01_segtree_advanced", 1.0),
    (re.compile(r"(分块|莫队|sqrt decomposition|mo's algorithm)", re.I), "p4_02_sqrt_mo", 1.0),
    (re.compile(r"(单调队列优化|数据结构优化dp|dp优化)", re.I), "p4_03_dp_ds_opt", 0.95),
    (re.compile(r"(期望dp|概率dp|probabilities|expected value|高斯消元|gaussian)", re.I), "p4_04_prob_exp_dp", 1.0),
    (re.compile(r"(数位dp|digit dp)", re.I), "p4_05_digit_dp", 1.0),
    (re.compile(r"(差分约束|欧拉路|欧拉回路|2-sat|2sat|eulerian)", re.I), "p4_06_graph_advanced", 1.0),
    (re.compile(r"(\bkmp\b|manacher|ac自动机|前缀函数|z-function|aho-corasick|string suffix structures)", re.I), "p4_07_string_kmp_ac", 1.0),
    (re.compile(r"(扩展欧几里得|扩欧|中国剩余|\bcrt\b|欧拉函数|莫比乌斯|反演|chinese remainder)", re.I), "p4_08_number_theory_adv", 1.0),
    (re.compile(r"(博弈|nim|sg函数|games|constructive algorithms|构造)", re.I), "p4_09_constructive_game", 0.85),
    (re.compile(r"(noip.*真题|noip20\d\d|noip提高)", re.I), "p4_10_noip_sprint", 0.70),
    # Phase 3 (提高 / GESP 7-8 / CSP-S)
    (re.compile(r"(并查集|dsu|disjoint set)", re.I), "p3_01_dsu", 1.0),
    (re.compile(r"(单调栈|单调队列|滑动窗口|monotonic)", re.I), "p3_02_monotonic_ds", 1.0),
    (re.compile(r"(st表|rmq|sparse table)", re.I), "p3_03_sparse_table", 1.0),
    (re.compile(r"(树状数组|fenwick|\bbit\b|binary indexed)", re.I), "p3_04_fenwick_bit", 1.0),
    (re.compile(r"(线段树|segment tree|懒标记|lazy)", re.I), "p3_05_segment_tree_core", 1.0),
    (re.compile(r"(拓扑排序|dag|topological)", re.I), "p3_06_topo_dag", 1.0),
    (re.compile(r"(最短路|dijkstra|floyd|spfa|分层图|shortest paths)", re.I), "p3_07_shortest_path", 1.0),
    (re.compile(r"(最小生成树|kruskal|prim|\bmst\b|spanning tree)", re.I), "p3_08_mst", 1.0),
    (re.compile(r"(最近公共祖先|\blca\b|树的直径|树的重心|树上差分|倍增)", re.I), "p3_09_tree_lca_diff", 1.0),
    (re.compile(r"(tarjan|强连通|缩点|割点|割边|双连通|\bscc\b|bridges)", re.I), "p3_10_tarjan_scc_bcc", 1.0),
    (re.compile(r"(区间dp|石子合并|环形dp|interval dp)", re.I), "p3_11_interval_dp", 1.0),
    (re.compile(r"(树形dp|换根dp|树上背包|tree dp)", re.I), "p3_12_tree_reroot_dp", 1.0),
    (re.compile(r"(状压dp|状态压缩|bitmask dp)", re.I), "p3_13_bitmask_dp", 1.0),
    (re.compile(r"(折半搜索|meet-in-the-middle|双向bfs|ida\*|迭代加深)", re.I), "p3_14_advanced_search", 1.0),
    (re.compile(r"(组合数学|排列组合|逆元|容斥|卡特兰|combinatorics|catalan|inclusion)", re.I), "p3_15_combinatorics_mod", 0.95),
    (re.compile(r"(字符串哈希|字典树|\btrie\b|hashing|csp-s|提高组)", re.I), "p3_16_hash_trie_csps_subtask", 0.85),
    # Phase 2 (普及 / GESP 5-6 / CSP-J)
    (re.compile(r"(结构体|自定义排序|离散化)", re.I), "p2_01_struct_custom_sort", 0.95),
    (re.compile(r"(stl|优先队列|堆|栈|队列|map|set|散列表|哈希表|data structures)", re.I), "p2_02_stl_containers", 0.80),
    (re.compile(r"(数论|质数|素数|筛法|质因数|gcd|lcm|快速幂|number theory)", re.I), "p2_03_elem_number_theory", 0.90),
    (re.compile(r"(二分答案|最大化最小|最小化最大)", re.I), "p2_05_binary_answer", 1.0),
    (re.compile(r"(二分查找|二分|binary search)", re.I), "p2_04_binary_search", 0.90),
    (re.compile(r"(分治|归并排序|逆序对|divide and conquer)", re.I), "p2_06_divide_merge", 0.95),
    (re.compile(r"(贪心|反悔贪心|区间调度|greedy)", re.I), "p2_07_greedy_models", 0.85),
    (re.compile(r"(dfs|深搜|回溯|剪枝|搜索与剪枝|全排列|八皇后|dfs and similar)", re.I), "p2_08_dfs_backtrack", 0.90),
    (re.compile(r"(bfs|广搜|广度优先|迷宫|0-1 bfs|flood)", re.I), "p2_09_bfs_shortest", 0.90),
    (re.compile(r"(二叉树|哈夫曼|遍历|trees)", re.I), "p2_10_tree_binary_tree", 0.85),
    (re.compile(r"(图论|图结构|邻接表|二分图|连通分量|graphs)", re.I), "p2_11_graph_storage_traversal", 0.85),
    (re.compile(r"(背包|01背包|0-1背包|完全背包|多重背包|knapsack)", re.I), "p2_13_knapsack_dp", 1.0),
    (re.compile(r"(动态规划|线性dp|lis|lcs|最大子段和|\bdp\b)", re.I), "p2_12_linear_dp", 0.85),
    (re.compile(r"(初赛|阅读程序|完善程序|csp-j初赛|csp-s初赛|选择题|客观题)", re.I), "p2_14_cspj_prelim_exam_craft", 1.0),
    # Phase 1 (思维与基础建模 / GESP 3-4)
    (re.compile(r"(进制|原码|反码|补码|二进制)", re.I), "p1_01_radix_twos_comp", 0.95),
    (re.compile(r"(位运算|异或|bitmasks|bitwise)", re.I), "p1_02_bitwise_ops", 0.90),
    (re.compile(r"(前缀和|差分|双指针|two pointers|滑动窗口入门)", re.I), "p1_10_complexity_prefix_two_ptr", 0.95),
    (re.compile(r"(高精度|大整数|冒泡排序|选择排序|插入排序|sortings|排序)", re.I), "p1_09_bigint_basic_sort", 0.80),
    (re.compile(r"(指针|引用|内存地址)", re.I), "p1_08_pointer_ref", 1.0),
    (re.compile(r"(函数|递归|递推|汉诺塔|斐波那契)", re.I), "p1_07_func_recursion", 0.85),
    (re.compile(r"(二维数组|矩阵|棋盘|扫雷|方向数组|matrices)", re.I), "p1_06_2d_array", 0.90),
    (re.compile(r"(枚举|暴力|brute force)", re.I), "p1_04_enum_optimize", 0.80),
    (re.compile(r"(模拟|implementation)", re.I), "p1_05_simulation", 0.70),
    (re.compile(r"(一维数组|桶|数组|字符串|strings)", re.I), "p1_03_array_string", 0.70),
    # Phase 0 (C++ 编程启蒙 / GESP 1-2)
    (re.compile(r"(ascii|类型转换|大小写|凯撒)", re.I), "p0_08_ascii_cast", 0.90),
    (re.compile(r"(流程图|存储|网络|计算机基础|硬件)", re.I), "p0_07_storage_flowchart", 0.90),
    (re.compile(r"(数学函数|数位|水仙花|回文数|完全平方|math)", re.I), "p0_10_math_funcs", 0.65),
    (re.compile(r"(循环嵌套|多重循环|图形打印)", re.I), "p0_09_nested_control", 0.90),
    (re.compile(r"(单层循环|for循环|while循环|循环)", re.I), "p0_06_single_loop", 0.80),
    (re.compile(r"(分支|if|switch|选择结构|闰年)", re.I), "p0_05_branching", 0.85),
    (re.compile(r"(算术|逻辑运算|取模|运算符)", re.I), "p0_04_operators", 0.85),
    (re.compile(r"(顺序结构|输入输出|格式化|保留小数)", re.I), "p0_03_seq_io", 0.85),
    (re.compile(r"(变量|数据类型|常量)", re.I), "p0_02_var_types", 0.85),
    (re.compile(r"(认识c\+\+|环境|hello)", re.I), "p0_01_computer_env", 0.85),
]

# Phase-0/1 self-authored qycode 语法基础 pack mapping (ONLY Phase 0/1, NEVER Phase 2-5!)
QYCODE_YFJC_OVERLAY_MAP: dict[str, str] = {
    "YFJCT0101": "p0_01_computer_env",
    "YFJCT0201": "p0_02_var_types",
    "YFJCT0301": "p0_05_branching",
    "YFJCT0401": "p0_04_operators",
    "YFJCT0501": "p0_06_single_loop",
    "YFJCT0601": "p0_09_nested_control",
    "YFJCT0701": "p0_10_math_funcs",
    "YFJCT0801": "p1_03_array_string",
    "YFJCT0901": "p0_06_single_loop",
    "YFJCT1001": "p1_07_func_recursion",
    "YFJCT1101": "p0_08_ascii_cast",
    "YFJCT1201": "p0_11_char_string_intro",
    "YFJCT1401": "p1_06_2d_array",
    "YFJCT1501": "p0_12_p0_capstone",
}


class CanonicalAutoTagger:
    def __init__(self, cf_cache_path: Path | None = None) -> None:
        self.catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
        self.nodes_by_code: dict[str, dict[str, Any]] = {
            n["code"]: n for n in self.catalog["nodes"]
        }
        self.nodes_by_phase: dict[int, list[dict[str, Any]]] = defaultdict(list)
        self.nodes_by_gesp: dict[int, list[dict[str, Any]]] = defaultdict(list)
        for n in self.catalog["nodes"]:
            self.nodes_by_phase[n["phase"]].append(n)
            if n.get("gesp_level"):
                self.nodes_by_gesp[int(n["gesp_level"])].append(n)
        self.cf_index: dict[str, dict[str, Any]] = {}
        self._load_cf_index(cf_cache_path)

    def _load_cf_index(self, cache_path: Path | None) -> None:
        raw_probs: list[dict[str, Any]] = []
        if cache_path and cache_path.exists():
            try:
                raw_probs = json.loads(cache_path.read_text(encoding="utf-8"))
            except Exception:
                raw_probs = []
        if not raw_probs:
            try:
                resp = requests.get(CF_API_URL, timeout=25)
                resp.raise_for_status()
                payload = resp.json()
                if payload.get("status") == "OK":
                    raw_probs = payload["result"]["problems"]
                    if cache_path:
                        cache_path.parent.mkdir(parents=True, exist_ok=True)
                        cache_path.write_text(json.dumps(raw_probs, ensure_ascii=False), encoding="utf-8")
            except Exception:
                raw_probs = []
        for p in raw_probs:
            cid = p.get("contestId")
            idx = p.get("index")
            if cid is not None and idx:
                key = f"{cid}{str(idx).upper()}"
                self.cf_index[key] = {
                    "rating": p.get("rating"),
                    "tags": p.get("tags") or [],
                    "name": p.get("name") or "",
                }

    def lookup_cf_meta(self, pid: str, sort_key: str = "", title: str = "", tags: list[str] | None = None) -> tuple[str | None, dict[str, Any] | None]:
        for candidate in (pid, sort_key, title):
            if not candidate:
                continue
            m = CF_PID_RE.search(str(candidate))
            if m:
                cf_key = f"{int(m.group(1))}{m.group(2).upper()}"
                return cf_key, self.cf_index.get(cf_key)
        return None, None

    def enrich_and_tag(
        self,
        *,
        source_oj: str,
        pid: str,
        title: str,
        tags: list[str],
        content_md: str,
        is_objective: bool,
        is_exam_reserved: bool,
        has_editorial: bool,
        has_std_cpp: bool,
        sort_key: str = "",
        course_titles: list[str] | None = None,
        domain_id: str = "system",
    ) -> dict[str, Any]:
        """Return full V2 metadata for a migrated problem."""
        all_tags = [str(t).strip() for t in (tags or []) if str(t).strip()]
        cf_key, cf_meta = self.lookup_cf_meta(pid, sort_key, title, all_tags)
        if cf_meta:
            for t in cf_meta.get("tags") or []:
                if t not in all_tags:
                    all_tags.append(t)

        joined_text = " ".join(all_tags + [title, pid, domain_id] + (course_titles or []))
        lower_joined = joined_text.lower()

        # 1. Copyright guard (strictly isolate all AcWing-tagged items)
        is_acwing = any("acwing" in t.lower() for t in all_tags) or "acwing" in lower_joined
        copyright_status = "review_required" if is_acwing else "clean"

        # 2. Source series normalization (lowercase matching api-contract-v3.md)
        if cf_key or "codeforces" in lower_joined:
            source_series = "codeforces"
        elif "gesp" in lower_joined or domain_id.lower() == "gesp":
            source_series = "ccf_gesp"
        elif "csp-s" in lower_joined or "csps" in lower_joined or "提高" in joined_text or re.match(r"^ST\d", pid, re.I):
            source_series = "ccf_csp_s"
        elif "csp-j" in lower_joined or "cspj" in lower_joined or "普及" in joined_text or domain_id.lower() == "chusai":
            source_series = "ccf_csp_j"
        elif "noip" in lower_joined:
            source_series = "ccf_noip"
        elif "edpc" in lower_joined:
            source_series = "atcoder_edpc"
        elif "atcoder" in lower_joined or re.search(r"\babc\d{3}\b", lower_joined):
            source_series = "atcoder_abc"
        elif "usaco" in lower_joined:
            source_series = "usaco"
        elif "cses" in lower_joined:
            source_series = "cses"
        elif "joi" in lower_joined:
            source_series = "joi"
        elif is_exam_reserved:
            source_series = "mock_exam"
        else:
            source_series = "classic_original"

        # 3. Determine rating (CF official API > CF tag > GESP level > domain/course heuristic)
        rating: int | None = None
        if cf_meta and cf_meta.get("rating"):
            rating = int(cf_meta["rating"])
        if rating is None:
            for t in all_tags:
                m = CF_RATING_TAG_RE.search(t)
                if m:
                    val = int(m.group(1))
                    if 600 <= val <= 3200:
                        rating = val
                        break
        gesp_lvl: int | None = None
        for pat, lvl in GESP_LEVEL_REGEXES:
            if pat.search(joined_text):
                gesp_lvl = lvl
                break
        if rating is None and gesp_lvl is not None:
            rating = {1: 680, 2: 780, 3: 920, 4: 1040, 5: 1220, 6: 1360, 7: 1580, 8: 1760}[gesp_lvl]
        if rating is None:
            if is_objective:
                rating = 1550 if ("csp-s" in lower_joined or "st" in pid.lower() or "提高" in joined_text) else 1180
            elif domain_id in ("tigaoyijie", "sijie") or "算法提高" in joined_text:
                rating = 1650
            elif domain_id in ("sanjie",) or "算法基础" in joined_text:
                rating = 1320
            elif domain_id in ("siweixunlian", "erjie") or "思维训练" in joined_text:
                rating = 1020
            elif domain_id in ("yfjc", "xinyijie", "ceshi", "xinceshijuan") or pid.startswith("YFJCT"):
                rating = 760
            elif "noip" in lower_joined:
                rating = 1950
            elif "省选" in joined_text:
                rating = 2250
            else:
                rating = 1150
        rating = max(600, min(2600, rating))

        # 4. Score candidate 68 canonical nodes
        scores: dict[str, float] = {}
        # Special explicit prefix mapping for qycode YFJCT
        for prefix, ncode in QYCODE_YFJC_OVERLAY_MAP.items():
            if pid.startswith(prefix[:7]):  # e.g. YFJCT02..
                scores[ncode] = max(scores.get(ncode, 0.0), 1.2)

        for pat, ncode, w in KEYWORD_NODE_RULES:
            if pat.search(joined_text):
                # Adjust weight when rating disagrees strongly with node phase band
                node_meta = self.nodes_by_code[ncode]
                lo, hi = node_meta["rating_band"]
                dist = 0 if lo <= rating <= hi else min(abs(rating - lo), abs(rating - hi))
                penalty = max(0.35, 1.0 - dist / 1400.0)
                scores[ncode] = max(scores.get(ncode, 0.0), w * penalty)

        # Objective papers map directly to exam craft / theory nodes
        if is_objective:
            if "csp-s" in lower_joined or "提高" in joined_text or re.match(r"^ST\d", pid, re.I):
                scores["p3_16_hash_trie_csps_subtask"] = max(scores.get("p3_16_hash_trie_csps_subtask", 0.0), 1.3)
            elif gesp_lvl in (1, 2):
                scores["p0_12_p0_capstone"] = max(scores.get("p0_12_p0_capstone", 0.0), 1.3)
            else:
                scores["p2_14_cspj_prelim_exam_craft"] = max(scores.get("p2_14_cspj_prelim_exam_craft", 0.0), 1.3)

        # If rating is high (>=1850) and only generic CF tags matched (e.g. dp/data structures/math/greedy)
        if rating >= 1850 and all(self.nodes_by_code[c]["phase"] <= 2 for c in scores):
            if re.search(r"(dp|动态规划)", lower_joined):
                scores["p4_03_dp_ds_opt"] = 0.95
            elif re.search(r"(data structures|数据结构)", lower_joined):
                scores["p4_01_segtree_advanced"] = 0.95
            elif re.search(r"(graphs|图|trees|树)", lower_joined):
                scores["p4_06_graph_advanced"] = 0.95
            elif re.search(r"(number theory|math|数论)", lower_joined):
                scores["p4_08_number_theory_adv"] = 0.95
            elif re.search(r"(strings|字符串)", lower_joined):
                scores["p4_07_string_kmp_ac"] = 0.95
            else:
                scores["p4_09_constructive_game"] = 0.90

        if not scores:
            # Fallback by GESP level or rating band
            if gesp_lvl and self.nodes_by_gesp.get(gesp_lvl):
                cands = self.nodes_by_gesp[gesp_lvl]
                chosen = cands[abs(hash(pid + title)) % len(cands)]["code"]
                scores[chosen] = 0.8
            else:
                target_phase = (
                    0 if rating < 850 else
                    1 if rating < 1100 else
                    2 if rating < 1450 else
                    3 if rating < 1850 else
                    4 if rating < 2150 else 5
                )
                cands = self.nodes_by_phase[target_phase]
                chosen = cands[abs(hash(pid + title)) % len(cands)]["code"]
                scores[chosen] = 0.75

        ranked = sorted(scores.items(), key=lambda kv: (-kv[1], self.nodes_by_code[kv[0]]["sort_order"]))
        primary_code = ranked[0][0]
        primary_node = self.nodes_by_code[primary_code]

        node_codes = [
            {
                "code": primary_code,
                "is_primary": True,
                "role": "practice",
                "weight": 1.0,
            }
        ]
        for sec_code, sec_score in ranked[1:3]:
            if sec_score >= 0.45:
                node_codes.append(
                    {
                        "code": sec_code,
                        "is_primary": False,
                        "role": "practice",
                        "weight": round(min(0.85, sec_score), 2),
                    }
                )

        # 5. Difficulty (1-5) & Cognitive Level (T1-T4)
        difficulty = (
            1 if rating < 850 else
            2 if rating < 1150 else
            3 if rating < 1500 else
            4 if rating < 1900 else 5
        )
        lo, hi = primary_node["rating_band"]
        span = max(100, hi - lo)
        rel = (rating - lo) / span
        if "constructive" in lower_joined or "构造" in joined_text or "games" in lower_joined:
            cognitive_level = "T4" if rel >= 0.4 else "T3"
        elif len(node_codes) >= 2 and rel >= 0.65:
            cognitive_level = "T3"
        elif rel <= 0.28:
            cognitive_level = "T1"
        elif rel <= 0.72:
            cognitive_level = "T2"
        elif rel <= 1.05:
            cognitive_level = "T3"
        else:
            cognitive_level = "T4"

        # 6. Quality tier (S reserved for curated_s_tier.json; A for clean verified CCF/GESP/course/editorial; B for reserve/review)
        if copyright_status == "review_required":
            quality_tier = "B"
        elif source_series in ("ccf_gesp", "ccf_csp_j", "ccf_csp_s", "ccf_noip") or (has_editorial and has_std_cpp and not is_acwing):
            quality_tier = "A"
        else:
            quality_tier = "B"

        # 7. Usage pools & Anti-Leakage Guard
        if is_exam_reserved:
            usage_pools = ["exam_reserved"]
        elif copyright_status == "review_required":
            usage_pools = ["reserve_review"]
        else:
            usage_pools = ["practice_pool"]
            if course_titles and any("集训" in ct for ct in course_titles):
                usage_pools.append("bootcamp")

        # 8. 5-Dimension weights derived from primary node + tags
        dims = dict(primary_node["dimension_focus"])
        if is_objective:
            dims = {"impl": 0.05, "model": 0.15, "thinking": 0.20, "opt": 0.05, "theory": 0.55}
        elif "constructive" in lower_joined or "greedy" in lower_joined:
            dims["thinking"] = min(0.65, dims["thinking"] + 0.15)
            total_d = sum(dims.values())
            dims = {k: round(v / total_d, 3) for k, v in dims.items()}
            # fix rounding drift
            drift = round(1.0 - sum(dims.values()), 3)
            dims["thinking"] = round(dims["thinking"] + drift, 3)

        track_code = primary_node["primary_track_code"]
        if track_code == "oi_cpp_0":
            track_code = "oi_gesp"

        return {
            "track_code": track_code,
            "primary_node_code": primary_code,
            "node_codes": node_codes,
            "difficulty": difficulty,
            "difficulty_rating": rating,
            "cognitive_level": cognitive_level,
            "source_series": source_series,
            "quality_tier": quality_tier,
            "usage_pools": usage_pools,
            "copyright_status": copyright_status,
            "dimension_weights": dims,
            "enriched_tags": all_tags[:16],
            "cf_key": cf_key,
            "cf_matched_api": bool(cf_meta),
        }


def generate_coverage_report(
    problems: list[dict[str, Any]],
    s_tier_problems: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Generate the 68-Node Coverage & Invariant Audit Report."""
    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    per_node: dict[str, dict[str, Any]] = {}
    for n in catalog["nodes"]:
        per_node[n["code"]] = {
            "code": n["code"],
            "title": n["title"],
            "phase": n["phase"],
            "gesp_level": n["gesp_level"],
            "s_count": 0,
            "a_count": 0,
            "b_count": 0,
            "example_count": 0,
            "practice_count": 0,
            "exam_reserved_count": 0,
            "review_required_count": 0,
            "total_linked": 0,
        }

    all_items = list(problems) + list(s_tier_problems or [])
    summary = {
        "total_problems": len(all_items),
        "migrated_count": len(problems),
        "s_tier_curated_count": len(s_tier_problems or []),
        "s_count": 0,
        "a_count": 0,
        "b_count": 0,
        "review_required_count": 0,
        "exam_reserved_count": 0,
        "cf_api_enriched_count": 0,
        "objective_count": 0,
        "with_solutions_count": 0,
    }

    for p in all_items:
        tier = str(p.get("quality_tier", "B")).upper()
        if tier == "S":
            summary["s_count"] += 1
        elif tier == "A":
            summary["a_count"] += 1
        else:
            summary["b_count"] += 1
        if p.get("copyright_status") == "review_required":
            summary["review_required_count"] += 1
        pools = p.get("usage_pools") or []
        if "exam_reserved" in pools:
            summary["exam_reserved_count"] += 1
        if p.get("_cf_matched_api"):
            summary["cf_api_enriched_count"] += 1
        if p.get("kind") == "oi_objective":
            summary["objective_count"] += 1
        if p.get("solutions") or p.get("problem_solutions"):
            summary["with_solutions_count"] += 1

        links = p.get("node_codes") or p.get("knowledge_nodes") or []
        seen_codes: set[str] = set()
        for lk in links:
            code = lk.get("code") or lk.get("node_code")
            if code in per_node and code not in seen_codes:
                seen_codes.add(code)
                row = per_node[code]
                row["total_linked"] += 1
                if tier == "S":
                    row["s_count"] += 1
                elif tier == "A":
                    row["a_count"] += 1
                else:
                    row["b_count"] += 1
                if "example" in pools or lk.get("role") == "example":
                    row["example_count"] += 1
                if "practice_pool" in pools and p.get("copyright_status") != "review_required":
                    row["practice_count"] += 1
                if "exam_reserved" in pools:
                    row["exam_reserved_count"] += 1
                if p.get("copyright_status") == "review_required":
                    row["review_required_count"] += 1

    node_rows = list(per_node.values())
    covered_nodes = sum(1 for r in node_rows if r["total_linked"] > 0)
    under_covered = [r["code"] for r in node_rows if r["practice_count"] < 3]
    summary["covered_nodes"] = covered_nodes
    summary["total_nodes"] = len(node_rows)
    summary["under_covered_nodes"] = under_covered
    return {"summary": summary, "nodes": node_rows}
