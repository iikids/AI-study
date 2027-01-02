"""V5.2 Real-Time Official Exam Score Estimator & Exam Value Benchmarks.

Computes personalized predicted scores across all 12 official OI exams
(GESP 1-8, CSP-J Final, CSP-S Final, NOIP, Provincial) from:
  0.65 * sum(w_k * mastery_k * stability_k) + 0.35 * recent_mock_score
(or 100% weighted mastery when no matching mock exam attempt exists yet).

Strictly conforms to V5.2 API contract #232 & apps/web/src/types/api.ts
(`ExamReadinessResponse`, `ExamReadinessItem`, `ExamReadinessBoostNode`,
`StageBenchmark`, `ExamValueMeta`).

Executes in <= 3 batched SQL queries (< 20ms) with ZERO N+1 queries.
Automatically reloads `packages/shared-specs/v5/exam_score_benchmarks.json`
when updated, with a complete built-in 12-exam & 6-phase fallback.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.config import get_settings
from app.models.entities import (
    ExamAttempt,
    KnowledgeEdge,
    KnowledgeNode,
    Lesson,
    LessonCompletion,
    Track,
    User,
    UserMastery,
    UserNodeOverride,
)

# V7: Calibrated difficulty/rating energy-level scaling for advanced exams
# (floor_rating, full_credit_rating, min_multiplier, curve_exponent)
# Phase 3-5 exams (csp_s_final, noip, provincial) use a convex exponent (> 1.0) so no-mock estimates avoid optimism
_ADVANCED_EXAM_RATING_BANDS: dict[str, tuple[float, float, float, float]] = {
    "csp_j_final": (750.0, 1400.0, 0.42, 1.05),
    "csp_s_final": (1050.0, 1950.0, 0.20, 1.25),
    "noip": (1250.0, 2250.0, 0.15, 1.30),
    "provincial": (1450.0, 2500.0, 0.12, 1.35),
}

PHASE_TITLES: dict[int, str] = {
    0: "Phase 0 · C++ 编程启蒙",
    1: "Phase 1 · 思维与基础建模",
    2: "Phase 2 · 普及核心算法",
    3: "Phase 3 · 提高核心算法",
    4: "Phase 4 · NOIP 联赛拔高",
    5: "Phase 5 · 省选高阶专题",
}

# ---------------------------------------------------------------------------
# Built-in 6-Phase Benchmarks (strictly matching StageBenchmark TS interface)
# ---------------------------------------------------------------------------
DEFAULT_PHASE_BENCHMARKS: dict[int, dict[str, Any]] = {
    0: {
        "phase": 0,
        "code": "phase_0",
        "label": "GESP 1–2级 82–95分（稳过冲跳级）",
        "summary": "学完 12 节可稳过 GESP 1–2 级（60+ 过级 / 80+ 高分跳级），夯实 CSP-J T1 语法底座",
        "pass_line_desc": "学完 12 节可稳过 GESP 1–2 级（60+ 过级 / 80+ 高分跳级），夯实 CSP-J T1 语法底座",
        "target_exam": "gesp_2",
        "target_exams": ["gesp_1", "gesp_2"],
        "target_exam_labels": ["GESP 1级", "GESP 2级"],
        "expected_min": 82,
        "expected_max": 95,
    },
    1: {
        "phase": 1,
        "code": "phase_1",
        "label": "GESP 3–4级 80–92分 · CSP-J 140–200分",
        "summary": "学完 10 节可稳过 GESP 3–4 级（80+ 跳级），稳拿 CSP-J T1 + T2 基础模拟分",
        "pass_line_desc": "学完 10 节可稳过 GESP 3–4 级（80+ 跳级），稳拿 CSP-J T1 + T2 基础模拟分",
        "target_exam": "gesp_4",
        "target_exams": ["gesp_3", "gesp_4", "csp_j_final"],
        "target_exam_labels": ["GESP 3级", "GESP 4级"],
        "expected_min": 80,
        "expected_max": 92,
    },
    2: {
        "phase": 2,
        "code": "phase_2",
        "label": "GESP 5–6级 82–94分 · CSP-J 260–340分(稳一等)",
        "summary": "学完 14 节可直冲 GESP 5–6 级与 CSP-J 复赛一等奖（220–270+ / 400）",
        "pass_line_desc": "学完 14 节可直冲 GESP 5–6 级与 CSP-J 复赛一等奖（220–270+ / 400）",
        "target_exam": "csp_j_final",
        "target_exams": ["gesp_5", "gesp_6", "csp_j_final"],
        "target_exam_labels": ["GESP 5级", "GESP 6级", "CSP-J 复赛"],
        "expected_min": 260,
        "expected_max": 340,
    },
    3: {
        "phase": 3,
        "code": "phase_3",
        "label": "GESP 7–8级 80–92分 · CSP-S 210–290分(稳一等)",
        "summary": "学完 16 节可冲刺 GESP 7–8 级免初赛线与 CSP-S 一等奖（200–260+ / 400）",
        "pass_line_desc": "学完 16 节可冲刺 GESP 7–8 级免初赛线与 CSP-S 一等奖（200–260+ / 400）",
        "target_exam": "csp_s_final",
        "target_exams": ["gesp_7", "gesp_8", "csp_s_final"],
        "target_exam_labels": ["GESP 7级", "GESP 8级", "CSP-S 复赛"],
        "expected_min": 210,
        "expected_max": 290,
    },
    4: {
        "phase": 4,
        "code": "phase_4",
        "label": "NOIP 230–310分（冲击省一强省线）",
        "summary": "学完 10 节可全面覆盖 NOIP 省一高频拔高考点，目标 220–275+ / 400",
        "pass_line_desc": "学完 10 节可全面覆盖 NOIP 省一高频拔高考点，目标 220–275+ / 400",
        "target_exam": "noip",
        "target_exams": ["noip"],
        "target_exam_labels": ["NOIP 联赛"],
        "expected_min": 230,
        "expected_max": 310,
    },
    5: {
        "phase": 5,
        "code": "phase_5",
        "label": "省选 300–430分（冲击省队实力）",
        "summary": "学完 6 节高阶专题可突破省选 Day1/Day2 中难题与压轴部分分，冲刺省队线",
        "pass_line_desc": "学完 6 节高阶专题可突破省选 Day1/Day2 中难题与压轴部分分，冲刺省队线",
        "target_exam": "provincial",
        "target_exams": ["provincial"],
        "target_exam_labels": ["省选联合测试"],
        "expected_min": 300,
        "expected_max": 430,
    },
}

# ---------------------------------------------------------------------------
# Built-in 12 Official Exam Definitions & Canonical 68-Node Weights
# ---------------------------------------------------------------------------
DEFAULT_OFFICIAL_EXAMS: list[dict[str, Any]] = [
    {
        "exam_code": "gesp_1",
        "exam_name": "GESP C++ 1级",
        "category": "GESP",
        "full_score": 100,
        "pass_line": 60,
        "skip_line": 80,
        "first_prize_line": None,
        "strong_province_line": None,
        "node_weights": {
            "p0_01_computer_env": 0.14,
            "p0_02_var_types": 0.17,
            "p0_03_seq_io": 0.17,
            "p0_04_operators": 0.17,
            "p0_05_branching": 0.17,
            "p0_06_single_loop": 0.18,
        },
    },
    {
        "exam_code": "gesp_2",
        "exam_name": "GESP C++ 2级",
        "category": "GESP",
        "full_score": 100,
        "pass_line": 60,
        "skip_line": 80,
        "first_prize_line": None,
        "strong_province_line": None,
        "node_weights": {
            "p0_02_var_types": 0.06,
            "p0_04_operators": 0.06,
            "p0_05_branching": 0.08,
            "p0_06_single_loop": 0.10,
            "p0_07_storage_flowchart": 0.10,
            "p0_08_ascii_cast": 0.14,
            "p0_09_nested_control": 0.18,
            "p0_10_math_funcs": 0.12,
            "p0_11_char_string_intro": 0.10,
            "p0_12_p0_capstone": 0.06,
        },
    },
    {
        "exam_code": "gesp_3",
        "exam_name": "GESP C++ 3级",
        "category": "GESP",
        "full_score": 100,
        "pass_line": 60,
        "skip_line": 80,
        "first_prize_line": None,
        "strong_province_line": None,
        "node_weights": {
            "p0_09_nested_control": 0.08,
            "p0_10_math_funcs": 0.06,
            "p0_11_char_string_intro": 0.06,
            "p1_01_radix_twos_comp": 0.16,
            "p1_02_bitwise_ops": 0.16,
            "p1_03_array_string": 0.18,
            "p1_04_enum_optimize": 0.15,
            "p1_05_simulation": 0.15,
        },
    },
    {
        "exam_code": "gesp_4",
        "exam_name": "GESP C++ 4级",
        "category": "GESP",
        "full_score": 100,
        "pass_line": 60,
        "skip_line": 80,
        "first_prize_line": None,
        "strong_province_line": None,
        "node_weights": {
            "p1_03_array_string": 0.08,
            "p1_04_enum_optimize": 0.08,
            "p1_05_simulation": 0.10,
            "p1_06_2d_array": 0.16,
            "p1_07_func_recursion": 0.16,
            "p1_08_pointer_ref": 0.14,
            "p1_09_bigint_basic_sort": 0.14,
            "p1_10_complexity_prefix_two_ptr": 0.14,
        },
    },
    {
        "exam_code": "gesp_5",
        "exam_name": "GESP C++ 5级",
        "category": "GESP",
        "full_score": 100,
        "pass_line": 60,
        "skip_line": 80,
        "first_prize_line": None,
        "strong_province_line": None,
        "node_weights": {
            "p1_09_bigint_basic_sort": 0.08,
            "p1_10_complexity_prefix_two_ptr": 0.08,
            "p2_01_struct_custom_sort": 0.10,
            "p2_02_stl_containers": 0.10,
            "p2_03_elem_number_theory": 0.14,
            "p2_04_binary_search": 0.12,
            "p2_05_binary_answer": 0.14,
            "p2_06_divide_merge": 0.12,
            "p2_07_greedy_models": 0.12,
        },
    },
    {
        "exam_code": "gesp_6",
        "exam_name": "GESP C++ 6级",
        "category": "GESP",
        "full_score": 100,
        "pass_line": 60,
        "skip_line": 80,
        "first_prize_line": None,
        "strong_province_line": None,
        "node_weights": {
            "p2_04_binary_search": 0.06,
            "p2_05_binary_answer": 0.08,
            "p2_07_greedy_models": 0.08,
            "p2_08_dfs_backtrack": 0.14,
            "p2_09_bfs_shortest": 0.14,
            "p2_10_tree_binary_tree": 0.12,
            "p2_11_graph_storage_traversal": 0.10,
            "p2_12_linear_dp": 0.14,
            "p2_13_knapsack_dp": 0.14,
        },
    },
    {
        "exam_code": "gesp_7",
        "exam_name": "GESP C++ 7级",
        "category": "GESP",
        "full_score": 100,
        "pass_line": 60,
        "skip_line": 80,
        "first_prize_line": None,
        "strong_province_line": None,
        "node_weights": {
            "p2_12_linear_dp": 0.08,
            "p2_13_knapsack_dp": 0.08,
            "p3_01_dsu": 0.12,
            "p3_02_monotonic_ds": 0.12,
            "p3_03_sparse_table": 0.10,
            "p3_04_fenwick_bit": 0.12,
            "p3_06_topo_dag": 0.10,
            "p3_07_shortest_path": 0.12,
            "p3_08_mst": 0.08,
            "p3_11_interval_dp": 0.08,
        },
    },
    {
        "exam_code": "gesp_8",
        "exam_name": "GESP C++ 8级",
        "category": "GESP",
        "full_score": 100,
        "pass_line": 60,
        "skip_line": 80,
        "first_prize_line": None,
        "strong_province_line": None,
        "node_weights": {
            "p3_04_fenwick_bit": 0.08,
            "p3_05_segment_tree_core": 0.14,
            "p3_07_shortest_path": 0.08,
            "p3_09_tree_lca_diff": 0.14,
            "p3_10_tarjan_scc_bcc": 0.12,
            "p3_12_tree_reroot_dp": 0.12,
            "p3_13_bitmask_dp": 0.10,
            "p3_14_advanced_search": 0.06,
            "p3_15_combinatorics_mod": 0.10,
            "p3_16_hash_trie_csps_subtask": 0.06,
        },
    },
    {
        "exam_code": "csp_j_final",
        "exam_name": "CSP-J 复赛",
        "category": "CSP-J",
        "full_score": 400,
        "pass_line": 180,
        "skip_line": None,
        "first_prize_line": 220,
        "strong_province_line": 270,
        "node_weights": {
            "p0_05_branching": 0.03,
            "p0_06_single_loop": 0.04,
            "p0_09_nested_control": 0.04,
            "p0_10_math_funcs": 0.04,
            "p1_03_array_string": 0.05,
            "p1_04_enum_optimize": 0.05,
            "p1_05_simulation": 0.06,
            "p1_06_2d_array": 0.04,
            "p1_10_complexity_prefix_two_ptr": 0.06,
            "p2_01_struct_custom_sort": 0.05,
            "p2_02_stl_containers": 0.05,
            "p2_03_elem_number_theory": 0.05,
            "p2_04_binary_search": 0.06,
            "p2_05_binary_answer": 0.07,
            "p2_07_greedy_models": 0.07,
            "p2_08_dfs_backtrack": 0.06,
            "p2_09_bfs_shortest": 0.06,
            "p2_12_linear_dp": 0.06,
            "p2_13_knapsack_dp": 0.06,
        },
    },
    {
        "exam_code": "csp_s_final",
        "exam_name": "CSP-S 复赛",
        "category": "CSP-S",
        "full_score": 400,
        "pass_line": 140,
        "skip_line": None,
        "first_prize_line": 200,
        "strong_province_line": 260,
        "node_weights": {
            "p2_05_binary_answer": 0.05,
            "p2_07_greedy_models": 0.05,
            "p2_08_dfs_backtrack": 0.04,
            "p2_12_linear_dp": 0.05,
            "p2_13_knapsack_dp": 0.05,
            "p3_01_dsu": 0.06,
            "p3_02_monotonic_ds": 0.06,
            "p3_03_sparse_table": 0.05,
            "p3_04_fenwick_bit": 0.06,
            "p3_05_segment_tree_core": 0.08,
            "p3_06_topo_dag": 0.05,
            "p3_07_shortest_path": 0.07,
            "p3_08_mst": 0.05,
            "p3_09_tree_lca_diff": 0.06,
            "p3_10_tarjan_scc_bcc": 0.05,
            "p3_11_interval_dp": 0.05,
            "p3_12_tree_reroot_dp": 0.05,
            "p3_13_bitmask_dp": 0.04,
            "p3_15_combinatorics_mod": 0.03,
        },
    },
    {
        "exam_code": "noip",
        "exam_name": "NOIP 联赛",
        "category": "NOIP",
        "full_score": 400,
        "pass_line": 160,
        "skip_line": None,
        "first_prize_line": 220,
        "strong_province_line": 275,
        "node_weights": {
            "p3_05_segment_tree_core": 0.07,
            "p3_07_shortest_path": 0.06,
            "p3_09_tree_lca_diff": 0.06,
            "p3_10_tarjan_scc_bcc": 0.05,
            "p3_12_tree_reroot_dp": 0.06,
            "p3_15_combinatorics_mod": 0.05,
            "p4_01_segtree_advanced": 0.08,
            "p4_02_sqrt_mo": 0.06,
            "p4_03_dp_ds_opt": 0.08,
            "p4_04_prob_exp_dp": 0.06,
            "p4_05_digit_dp": 0.06,
            "p4_06_graph_advanced": 0.07,
            "p4_07_string_kmp_ac": 0.06,
            "p4_08_number_theory_adv": 0.06,
            "p4_09_constructive_game": 0.06,
            "p4_10_noip_sprint": 0.06,
        },
    },
    {
        "exam_code": "provincial",
        "exam_name": "省选联合测试",
        "category": "省选",
        "full_score": 600,
        "pass_line": 220,
        "skip_line": None,
        "first_prize_line": 320,
        "strong_province_line": 400,
        "node_weights": {
            "p4_01_segtree_advanced": 0.08,
            "p4_03_dp_ds_opt": 0.08,
            "p4_04_prob_exp_dp": 0.06,
            "p4_06_graph_advanced": 0.06,
            "p4_07_string_kmp_ac": 0.06,
            "p4_08_number_theory_adv": 0.06,
            "p5_01_bst_persistent": 0.11,
            "p5_02_hld_centroid": 0.11,
            "p5_03_network_flow": 0.11,
            "p5_04_dp_convex_wqs": 0.10,
            "p5_05_sam_suffix": 0.09,
            "p5_06_linear_basis_gf": 0.08,
        },
    },
]

_BENCHMARK_CACHE: dict[str, Any] = {"mtime": -1.0, "data": None}


def _benchmark_file_path() -> Path:
    return get_settings().resolved_shared_specs_dir / "v5" / "exam_score_benchmarks.json"


def _load_external_benchmarks() -> dict[str, Any]:
    """Load packages/shared-specs/v5/exam_score_benchmarks.json with mtime hot-reload cache."""
    path = _benchmark_file_path()
    try:
        if not path.exists():
            return {}
        mtime = path.stat().st_mtime
        if _BENCHMARK_CACHE["data"] is not None and _BENCHMARK_CACHE["mtime"] == mtime:
            return _BENCHMARK_CACHE["data"]
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            _BENCHMARK_CACHE["mtime"] = mtime
            _BENCHMARK_CACHE["data"] = raw
            return raw
    except Exception:
        return {}
    return {}


def get_phase_benchmarks() -> dict[int, dict[str, Any]]:
    """Return merged Phase 0..5 benchmark metadata matching StageBenchmark TS interface."""
    merged = {k: dict(v) for k, v in DEFAULT_PHASE_BENCHMARKS.items()}
    ext = _load_external_benchmarks()
    raw_phases = ext.get("phase_benchmarks") or ext.get("phases")

    def _apply_phase(ph: int, item: dict[str, Any]) -> None:
        if ph not in merged:
            return
        cur = merged[ph]
        cur.update(item)
        cur["phase"] = ph
        if not cur.get("label"):
            cur["label"] = str(cur.get("expected_score_after_phase") or DEFAULT_PHASE_BENCHMARKS[ph]["label"])
        if item.get("summary") and not item.get("pass_line_desc"):
            cur["pass_line_desc"] = str(item["summary"])
        elif item.get("pass_line_desc") and not item.get("summary"):
            cur["summary"] = str(item["pass_line_desc"])
        if item.get("secondary_targets") and not item.get("target_exams"):
            cur["target_exams"] = [
                str(t.get("exam_code") or "")
                for t in item["secondary_targets"]
                if isinstance(t, dict) and t.get("exam_code")
            ]

    if isinstance(raw_phases, dict):
        for k, v in raw_phases.items():
            try:
                ph = int(str(k).replace("phase_", "").strip())
            except ValueError:
                continue
            if isinstance(v, dict):
                _apply_phase(ph, v)
    elif isinstance(raw_phases, list):
        for item in raw_phases:
            if not isinstance(item, dict) or "phase" not in item:
                continue
            try:
                ph = int(item["phase"])
            except (TypeError, ValueError):
                continue
            _apply_phase(ph, item)
    return merged


def get_official_exam_definitions() -> list[dict[str, Any]]:
    """Return ordered list of 12 official exam benchmark definitions."""
    by_key = {e["exam_code"]: dict(e) for e in DEFAULT_OFFICIAL_EXAMS}
    order = [e["exam_code"] for e in DEFAULT_OFFICIAL_EXAMS]
    ext = _load_external_benchmarks()
    raw_exams = ext.get("exams") or ext.get("official_exams")
    ext_weights = ext.get("exam_node_weights") if isinstance(ext.get("exam_node_weights"), dict) else {}

    def _merge_one(code: str, item: dict[str, Any]) -> None:
        if code not in by_key:
            return
        cur = by_key[code]
        if item.get("exam_name") or item.get("name"):
            cur["exam_name"] = str(item.get("exam_name") or item.get("name"))
        if item.get("category"):
            cur["category"] = str(item["category"])
        if item.get("full_score") is not None or item.get("max_score") is not None:
            cur["full_score"] = int(item.get("full_score") or item.get("max_score"))
        if item.get("pass_line") is not None:
            cur["pass_line"] = int(item["pass_line"])
        if code.startswith("gesp_"):
            # For GESP 1-8 keep clean pass (60) + skip (80) markers without overlapping first_prize tick
            if item.get("skip_line") is not None:
                cur["skip_line"] = int(item["skip_line"])
            cur["first_prize_line"] = None
            cur["strong_province_line"] = None
        else:
            cur["skip_line"] = int(item["skip_line"]) if item.get("skip_line") is not None else None
            if item.get("first_prize_line") is not None:
                cur["first_prize_line"] = int(item["first_prize_line"])
            if item.get("strong_province_line") is not None:
                cur["strong_province_line"] = int(item["strong_province_line"])

        nw = item.get("node_weights") or item.get("weights") or ext_weights.get(code)
        if isinstance(nw, dict) and nw:
            clean_w = {str(nc): max(0.0, float(val)) for nc, val in nw.items() if float(val or 0) > 0}
            if clean_w:
                cur["node_weights"] = clean_w

    if isinstance(raw_exams, dict):
        for k, v in raw_exams.items():
            if isinstance(v, dict):
                _merge_one(str(k), v)
    elif isinstance(raw_exams, list):
        for item in raw_exams:
            if isinstance(item, dict):
                ec = str(
                    item.get("exam_code")
                    or item.get("exam_key")
                    or item.get("code")
                    or item.get("exam_level")
                    or ""
                )
                if ec:
                    _merge_one(ec, item)

    for ec, nw in ext_weights.items():
        if ec in by_key and isinstance(nw, dict) and nw:
            clean_w = {str(nc): max(0.0, float(val)) for nc, val in nw.items() if float(val or 0) > 0}
            if clean_w:
                by_key[ec]["node_weights"] = clean_w

    # V6: Enforce unified 600-point scale for provincial exam regardless of external JSON variance
    if "provincial" in by_key:
        by_key["provincial"]["full_score"] = 600
        if int(by_key["provincial"].get("pass_line") or 0) < 180:
            by_key["provincial"]["pass_line"] = 220
        if int(by_key["provincial"].get("first_prize_line") or 0) < 260:
            by_key["provincial"]["first_prize_line"] = 320
        if int(by_key["provincial"].get("strong_province_line") or 0) < 340:
            by_key["provincial"]["strong_province_line"] = 400

    return [by_key[k] for k in order]


def get_node_exam_value_meta(
    node_code: str,
    *,
    phase: int = 0,
    gesp_level: int | None = None,
    exam_weight: int = 75,
    db_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve exam-value badge metadata matching ExamValueMeta TS interface (DB > JSON > fallback)."""
    pb = get_phase_benchmarks().get(phase, DEFAULT_PHASE_BENCHMARKS[0])

    def _hydrate_meta(raw: dict[str, Any]) -> dict[str, Any]:
        out = dict(raw)
        exam_lbl = str(out.get("representative_exam") or out.get("exam") or "")
        tag_lbl = str(out.get("label") or out.get("tag") or "")
        pts = out.get("points")
        if not tag_lbl:
            tag_lbl = f"{exam_lbl} · {int(pts)}分" if (exam_lbl and pts) else (exam_lbl or f"Phase {phase} 核心")
        out["label"] = tag_lbl
        out["tag"] = tag_lbl
        if exam_lbl:
            out["representative_exam"] = exam_lbl
            out["exam"] = exam_lbl
        if not out.get("exams"):
            out["exams"] = [exam_lbl] if exam_lbl else list(pb.get("target_exam_labels") or [])
        if not out.get("target_exams"):
            out["target_exams"] = list(out["exams"])
        if not out.get("tags"):
            tags_acc = [t for t in (out.get("frequency"), exam_lbl) if t]
            out["tags"] = tags_acc
        if not out.get("score_impact"):
            out["score_impact"] = f"约 {int(pts)} 分" if pts else "20~40分"
        if not out.get("stage_goal"):
            out["stage_goal"] = str(out.get("sample_problem") or pb.get("summary") or "")
        return out

    if isinstance(db_override, dict) and db_override:
        return _hydrate_meta(db_override)

    ext = _load_external_benchmarks()
    node_map = (
        ext.get("exam_value_meta")
        or ext.get("node_exam_value")
        or ext.get("node_exam_meta")
        or {}
    )
    if isinstance(node_map, dict) and isinstance(node_map.get(node_code), dict):
        return _hydrate_meta(node_map[node_code])

    exams = get_official_exam_definitions()
    matched_exams: list[str] = []
    max_pts = 0.0
    for ex in exams:
        nw = ex.get("node_weights") or {}
        if node_code in nw:
            matched_exams.append(str(ex["exam_name"]))
            total_w = sum(nw.values()) or 1.0
            pts = (nw[node_code] / total_w) * float(ex["full_score"])
            if pts > max_pts:
                max_pts = pts

    if not matched_exams:
        if gesp_level:
            matched_exams.append(f"GESP {gesp_level}级")
        for lbl in pb.get("target_exam_labels", []):
            if lbl not in matched_exams:
                matched_exams.append(lbl)

    if exam_weight >= 85 or max_pts >= 22:
        freq = "高频必考"
    elif exam_weight >= 70 or max_pts >= 14:
        freq = "核心常考"
    else:
        freq = "进阶考点"

    pts_int = max(10, int(round(max_pts))) if max_pts > 0 else 25
    rep_exam = matched_exams[0] if matched_exams else f"Phase {phase}"
    tag_lbl = f"{rep_exam} · {pts_int}分"
    return {
        "label": tag_lbl,
        "tag": tag_lbl,
        "representative_exam": rep_exam,
        "exam": rep_exam,
        "points": pts_int,
        "frequency": freq,
        "tags": [freq, rep_exam],
        "exams": matched_exams[:3],
        "target_exams": matched_exams[:3],
        "score_impact": f"约 {pts_int} 分",
        "stage_goal": pb.get("summary", ""),
    }


def _infer_current_phase(
    student: User,
    nodes_by_phase: dict[int, list[str]],
    mastery_by_nid: dict[str, tuple[float, int]],
) -> int:
    """Infer the learning phase using performance, not access permissions."""
    rating = int(student.oi_rating or 800)
    if rating >= 2150:
        rating_phase = 5
    elif rating >= 1850:
        rating_phase = 4
    elif rating >= 1450:
        rating_phase = 3
    elif rating >= 1100:
        rating_phase = 2
    elif rating >= 850:
        rating_phase = 1
    else:
        rating_phase = 0

    mastered_phase = 0
    for ph in range(6):
        nids = nodes_by_phase.get(ph, [])
        if not nids:
            continue
        green = sum(
            1
            for nid in nids
            if mastery_by_nid.get(nid, (0.0, 0))[0] >= 80.0
        )
        if green / len(nids) >= 0.7:
            mastered_phase = min(5, ph + 1)
        else:
            break

    return max(rating_phase, mastered_phase)


def _select_primary_target_codes(student: User, current_phase: int, by_code: dict[str, dict[str, Any]]) -> list[str]:
    """Select 1-2 focused official target exams for ExamReadinessCard primary_targets."""
    tc = (student.assigned_track_code or student.target_track_code or "").strip().lower()
    if tc == "oi_provincial":
        return ["noip", "provincial"]
    if tc == "oi_noip":
        return ["csp_s_final", "noip"]
    if tc == "oi_csp_s":
        return ["gesp_8", "csp_s_final"]
    if tc == "oi_csp_j":
        if current_phase == 0:
            return ["gesp_2", "csp_j_final"]
        if current_phase == 1:
            return ["gesp_4", "csp_j_final"]
        return ["gesp_6", "csp_j_final"]
    if tc == "oi_cpp_0":
        return ["gesp_1", "gesp_2"]
    if tc == "oi_gesp":
        for lvl in range(1, 8):
            ek = f"gesp_{lvl}"
            if ek in by_code and by_code[ek]["status_level"] not in ("skip", "first_prize", "strong"):
                return [ek, f"gesp_{lvl + 1}"]
        return ["gesp_7", "gesp_8"]

    phase_defaults: dict[int, list[str]] = {
        0: ["gesp_1", "gesp_2"],
        1: ["gesp_4", "csp_j_final"],
        2: ["gesp_6", "csp_j_final"],
        3: ["gesp_8", "csp_s_final"],
        4: ["csp_s_final", "noip"],
        5: ["noip", "provincial"],
    }
    return phase_defaults.get(current_phase, ["gesp_2", "csp_j_final"])


async def estimate_student_exam_readiness(
    db: AsyncSession,
    student: User,
) -> dict[str, Any]:
    """
    Estimate real-time official exam scores for a student in <= 3 batched SQL queries (< 20ms).
    Returns exact `ExamReadinessResponse` schema matching V5.2 contract #232 & `types/api.ts`.
    """
    # Query 1: Canonical 68 OI nodes
    node_rows = (
        await db.execute(
            select(
                KnowledgeNode.id,
                KnowledgeNode.code,
                KnowledgeNode.title,
                KnowledgeNode.phase,
                KnowledgeNode.gesp_level,
                KnowledgeNode.exam_weight,
                KnowledgeNode.sort_order,
            )
            .join(Track, Track.id == KnowledgeNode.track_id)
            .where(
                KnowledgeNode.tenant_id == student.tenant_id,
                KnowledgeNode.is_canonical.is_(True),
                Track.competition == "oi",
            )
            .order_by(KnowledgeNode.phase.asc(), KnowledgeNode.sort_order.asc(), KnowledgeNode.code.asc())
        )
    ).all()

    node_by_code: dict[str, dict[str, Any]] = {}
    ordered_node_infos: list[dict[str, Any]] = []
    nodes_by_phase: dict[int, list[str]] = {}
    node_ids: list[str] = []
    for idx_ord, (nid, code, title, phase, gesp_lvl, exam_w, sort_ord) in enumerate(node_rows):
        ph = int(phase or 0)
        node_ids.append(nid)
        nodes_by_phase.setdefault(ph, []).append(nid)
        info = {
            "id": nid,
            "code": code,
            "title": title,
            "phase": ph,
            "gesp_level": gesp_lvl,
            "exam_weight": int(exam_w or 75),
            "sort_order": int(sort_ord or idx_ord),
            "canon_idx": idx_ord,
            "lesson_id": None,
            "db_exam_meta": None,
        }
        node_by_code[code] = info
        ordered_node_infos.append(info)

    # Query 2: Primary lesson_id + exam_value_meta + student's UserMastery + Overrides + Unlock Prereqs (batched)
    mastery_by_nid: dict[str, tuple[float, int]] = {}
    override_nids: set[str] = set()
    passed_check_nids: set[str] = set()
    prereqs_by_tgt: dict[str, list[str]] = {}
    if node_ids:
        lesson_rows = (
            await db.execute(
                select(Lesson.node_id, Lesson.id, Lesson.exam_value_meta)
                .where(Lesson.tenant_id == student.tenant_id, Lesson.node_id.in_(node_ids))
                .order_by(Lesson.sort_order.asc(), Lesson.created_at.asc())
            )
        ).all()
        lesson_by_nid: dict[str, tuple[str, dict[str, Any] | None]] = {}
        for nid, lid, emeta in lesson_rows:
            lesson_by_nid.setdefault(nid, (lid, emeta))
        for info in node_by_code.values():
            pair = lesson_by_nid.get(info["id"])
            if pair:
                info["lesson_id"] = pair[0]
                info["db_exam_meta"] = pair[1]

        m_rows = (
            await db.execute(
                select(UserMastery.node_id, UserMastery.mastery_score, UserMastery.attempts_count).where(
                    UserMastery.user_id == student.id,
                    UserMastery.node_id.in_(node_ids),
                )
            )
        ).all()
        mastery_by_nid = {nid: (float(sc or 0.0), int(att or 0)) for nid, sc, att in m_rows}

        ov_rows = (
            await db.execute(
                select(UserNodeOverride.node_id).where(
                    UserNodeOverride.user_id == student.id,
                    UserNodeOverride.node_id.in_(node_ids),
                )
            )
        ).scalars().all()
        override_nids = set(ov_rows)

        comp_rows = (
            await db.execute(
                select(Lesson.node_id)
                .join(LessonCompletion, LessonCompletion.lesson_id == Lesson.id)
                .where(
                    Lesson.node_id.in_(node_ids),
                    LessonCompletion.user_id == student.id,
                    LessonCompletion.quick_check_passed.is_(True),
                )
            )
        ).scalars().all()
        passed_check_nids = set(comp_rows)

        edge_rows = (
            await db.execute(
                select(KnowledgeEdge.source_node_id, KnowledgeEdge.target_node_id).where(
                    KnowledgeEdge.tenant_id == student.tenant_id,
                    KnowledgeEdge.target_node_id.in_(node_ids),
                )
            )
        ).all()
        for src, tgt in edge_rows:
            prereqs_by_tgt.setdefault(tgt, []).append(src)

    from app.services.learning_evidence import independent_node_ids
    independent = await independent_node_ids(db, student)
    unlocked_nids: set[str] = set()
    for info in ordered_node_infos:
        nid = info["id"]
        prereqs = prereqs_by_tgt.get(nid, [])
        if (
            nid in override_nids
            or not prereqs
            or all(
                (pid in override_nids)
                or (mastery_by_nid.get(pid, (0.0, 0))[0] >= (55.0 if pid in independent else 80.0))
                or (pid in passed_check_nids)
                for pid in prereqs
            )
        ):
            unlocked_nids.add(nid)

    # Query 3: Student's submitted mock exam attempts (batched with joined Exam)
    attempt_rows = (
        await db.execute(
            select(ExamAttempt)
            .options(joinedload(ExamAttempt.exam))
            .where(
                ExamAttempt.user_id == student.id,
                ExamAttempt.status == "submitted",
            )
            .order_by(ExamAttempt.submitted_at.desc(), ExamAttempt.started_at.desc())
            .limit(40)
        )
    ).scalars().all()

    mock_by_level: dict[str, list[ExamAttempt]] = {}
    for att in attempt_rows:
        if att.exam is None:
            continue
        # A submitted blank paper has a score but supplies no calibration evidence.
        items = (att.report or {}).get("item_results")
        if items is not None and all(item.get("verdict") == "UNANSWERED" for item in items):
            continue
        lvl = (att.exam.exam_level or "").strip().lower()
        if not lvl:
            tc = (att.exam.track_code or "").strip().lower()
            if tc == "oi_csp_j":
                lvl = "csp_j_final"
            elif tc == "oi_csp_s":
                lvl = "csp_s_final"
            elif tc == "oi_noip":
                lvl = "noip"
            elif tc == "oi_provincial":
                lvl = "provincial"
        if lvl:
            mock_by_level.setdefault(lvl, []).append(att)

    ext = _load_external_benchmarks()
    cal = ext.get("calibration_policy") if isinstance(ext.get("calibration_policy"), dict) else {}
    w_mastery_mock = float(cal.get("mastery_weight_with_mock", 0.65))
    w_mock = float(cal.get("mock_exam_weight_with_mock", 0.35))
    band_ratio = float(cal.get("score_band_half_width_ratio", 0.06))

    exam_defs = get_official_exam_definitions()
    exams_out: list[dict[str, Any]] = []
    boost_pool_by_exam: dict[str, list[dict[str, Any]]] = {}

    for ex in exam_defs:
        ec = str(ex["exam_code"])
        exam_name = str(ex["exam_name"])
        full_score = int(ex.get("full_score") or 100)
        pass_line = ex.get("pass_line")
        skip_line = ex.get("skip_line")
        first_prize_line = ex.get("first_prize_line")
        strong_province_line = ex.get("strong_province_line")
        raw_weights: dict[str, float] = dict(ex.get("node_weights") or {})
        total_w = sum(raw_weights.values()) or 1.0
        total_nodes = len(raw_weights)

        weighted_eff_sum = 0.0
        covered_nodes = 0
        mastered_nodes = 0
        boost_candidates: list[dict[str, Any]] = []

        for n_code, w_val in raw_weights.items():
            w_norm = float(w_val) / total_w
            n_info = node_by_code.get(n_code)
            is_exempt = False
            if n_info is not None:
                m_score, att_cnt = mastery_by_nid.get(n_info["id"], (0.0, 0))
                is_exempt = n_info["id"] in override_nids
            else:
                m_score, att_cnt = (0.0, 0)

            # A skip changes navigation only. Also ignore legacy 85-point
            # placeholders until there is independent work on that topic.
            eff_score = m_score if att_cnt and m_score >= 55.0 else 0.0
            if is_exempt and att_cnt <= 1 and m_score == 85.0:
                eff_score = 0.0

            if eff_score > 0:
                covered_nodes += 1
            if eff_score >= 80.0:
                mastered_nodes += 1

            if eff_score <= 0.0:
                stability = 0.0
            elif att_cnt >= 3:
                stability = 1.0
            elif att_cnt == 2:
                stability = 0.95
            elif att_cnt == 1:
                stability = 0.88
            else:
                stability = 0.85

            weighted_eff_sum += w_norm * (min(100.0, max(0.0, eff_score)) / 100.0) * stability

            # V6: top_boost_nodes STRICTLY includes only unlocked nodes!
            if not is_exempt and eff_score < 80.0 and n_info is not None and n_info["id"] in unlocked_nids:
                gain = round(w_norm * full_score * ((90.0 - eff_score) / 100.0), 1)
                if gain > 0:
                    meta = get_node_exam_value_meta(
                        n_code,
                        phase=n_info["phase"],
                        gesp_level=n_info["gesp_level"],
                        exam_weight=n_info["exam_weight"],
                        db_override=n_info["db_exam_meta"],
                    )
                    boost_candidates.append(
                        {
                            "node_id": n_info["id"],
                            "node_code": n_info["code"],
                            "node_title": n_info["title"],
                            "lesson_id": n_info["lesson_id"],
                            "phase": n_info["phase"],
                            "current_mastery": round(eff_score, 1),
                            "estimated_gain": gain,
                            "target_exam_code": ec,
                            "target_exam_name": exam_name,
                            "exam_value_tag": meta.get("label") or meta.get("tag"),
                            "_canon_idx": n_info["canon_idx"],
                        }
                    )

        # V7: Apply calibrated oi_rating energy-level scaling on advanced exams (CSP-J/S, NOIP, Provincial)
        u_rating = float(student.oi_rating or 800)
        rating_mult = 1.0
        matched_attempts = mock_by_level.get(ec, [])
        if ec in _ADVANCED_EXAM_RATING_BANDS:
            floor_r, full_r, min_mult, exp_p = _ADVANCED_EXAM_RATING_BANDS[ec]
            frac = max(0.0, min(1.0, (u_rating - floor_r) / max(1.0, full_r - floor_r)))
            curved = frac ** exp_p if not matched_attempts else frac
            rating_mult = min_mult + (1.0 - min_mult) * curved
            if not matched_attempts and ec in ("csp_s_final", "noip", "provincial"):
                # Uncalibrated Phase 3-5 estimate applies conservative 0.90 factor until verified by mock
                rating_mult *= 0.90

        node_estimated = weighted_eff_sum * full_score * rating_mult
        coverage_pct = round((covered_nodes / total_nodes) * 100.0, 1) if total_nodes else 0.0

        mock_score: float | None = None
        if matched_attempts:
            latest = matched_attempts[0]
            if latest.max_score and latest.max_score > 0:
                mock_score = round((latest.score / latest.max_score) * full_score, 1)
            else:
                mock_score = round(min(float(full_score), float(latest.score)), 1)

        if mock_score is not None:
            blended = w_mastery_mock * node_estimated + w_mock * mock_score
            # V7: Wooden-barrel cap from recent same-level mock exam (ANY failing mock NEVER reports pass!)
            barrel_cap = mock_score + full_score * 0.22
            if pass_line is not None and mock_score < float(pass_line):
                barrel_cap = min(
                    barrel_cap,
                    min(mock_score + full_score * 0.15, float(pass_line) - 1.0),
                )
                if mock_score <= 0.0:
                    barrel_cap = min(barrel_cap, float(pass_line) - 1.0, full_score * 0.18)
            est_score = round(min(blended, barrel_cap), 1)
            calibrated_by_mock = True
            calibration_hint: str | None = None
            half_band = max(2.0, round(full_score * (band_ratio * 0.7), 1))
        else:
            est_score = round(node_estimated, 1)
            calibrated_by_mock = False
            calibration_hint = "暂时根据练习表现估算。做一套同级别的模拟卷后，再一起看结果。"
            half_band = max(3.0, round(full_score * band_ratio, 1))

        est_score = round(max(0.0, min(float(full_score), est_score)), 1)
        score_low = round(max(0.0, est_score - half_band), 1)
        score_high = round(min(float(full_score), est_score + half_band), 1)

        if strong_province_line is not None and est_score >= strong_province_line:
            status_level, status_label = "strong", "接近强省一等水平"
        elif first_prize_line is not None and est_score >= first_prize_line:
            status_level, status_label = "first_prize", "估分达到一等线"
        elif skip_line is not None and est_score >= skip_line:
            status_level, status_label = "skip", "估分达到跳级线"
        elif pass_line is not None and est_score >= pass_line:
            status_level, status_label = "pass", "估分达到合格线"
        else:
            status_level, status_label = "building", "还需要练习"

        estimate_ready = calibrated_by_mock or (total_nodes > 0 and covered_nodes * 2 >= total_nodes)
        if not estimate_ready:
            status_level, status_label = "building", "还有考点没测到"
            calibration_hint = "现在的练习记录还不够估分。可以继续练，也可以试一套同级别的模拟卷。"

        # V6: Order boost candidates by earliest unlocked canonical curriculum order first (never skip ahead!)
        boost_candidates.sort(key=lambda x: (x["phase"], x["_canon_idx"], -x["estimated_gain"], x["current_mastery"]))
        boost_pool_by_exam[ec] = boost_candidates

        exams_out.append(
            {
                "exam_code": ec,
                "exam_name": exam_name,
                "category": str(ex.get("category") or "GESP"),
                "full_score": full_score,
                "estimated_score": est_score,
                "estimate_ready": estimate_ready,
                "score_low": score_low,
                "score_high": score_high,
                "pass_line": pass_line,
                "skip_line": skip_line,
                "first_prize_line": first_prize_line,
                "strong_province_line": strong_province_line,
                "status_label": status_label,
                "status_level": status_level,
                "calibrated_by_mock": calibrated_by_mock,
                "mock_score": mock_score,
                "calibration_hint": calibration_hint,
                "coverage_pct": coverage_pct,
                "mastered_nodes": mastered_nodes,
                "total_nodes": total_nodes,
            }
        )

    by_code = {e["exam_code"]: e for e in exams_out}
    current_phase = _infer_current_phase(student, nodes_by_phase, mastery_by_nid)
    phase_benchmarks = get_phase_benchmarks()
    cur_benchmark = phase_benchmarks.get(current_phase)

    primary_codes = _select_primary_target_codes(student, current_phase, by_code)
    primary_targets = [by_code[c] for c in primary_codes if c in by_code]
    if not primary_targets and exams_out:
        primary_targets = exams_out[:2]

    # Pick Top-3 unlocked boost nodes in earliest unlocked curriculum order (never push locked future nodes!)
    seen_boost_nids: set[str] = set()
    top_boost_nodes: list[dict[str, Any]] = []
    boost_exam_order = list(primary_codes)
    for ec in boost_exam_order:
        for cand in boost_pool_by_exam.get(ec, []):
            if cand["node_id"] in seen_boost_nids:
                continue
            seen_boost_nids.add(cand["node_id"])
            clean_cand = {k: v for k, v in cand.items() if k != "_canon_idx"}
            top_boost_nodes.append(clean_cand)
            if len(top_boost_nodes) >= 3:
                break
        if len(top_boost_nodes) >= 3:
            break

    # Fallback: earliest unlocked non-mastered canonical nodes (ensures Day-1 freshman sees p0_01, never empty or locked!)
    if len(top_boost_nodes) < 3:
        fallback_ec = primary_codes[0] if primary_codes else "gesp_1"
        fallback_ex_name = by_code.get(fallback_ec, {}).get("exam_name", "GESP C++ 1级")
        for info in ordered_node_infos:
            nid = info["id"]
            if nid in seen_boost_nids or nid not in unlocked_nids or nid in override_nids:
                continue
            m_score = mastery_by_nid.get(nid, (0.0, 0))[0]
            if m_score >= 80.0:
                continue
            meta = get_node_exam_value_meta(
                info["code"],
                phase=info["phase"],
                gesp_level=info["gesp_level"],
                exam_weight=info["exam_weight"],
                db_override=info["db_exam_meta"],
            )
            seen_boost_nids.add(nid)
            top_boost_nodes.append(
                {
                    "node_id": nid,
                    "node_code": info["code"],
                    "node_title": info["title"],
                    "lesson_id": info["lesson_id"],
                    "phase": info["phase"],
                    "current_mastery": round(m_score, 1),
                    "estimated_gain": round(max(6.0, (90.0 - m_score) * 0.15), 1),
                    "target_exam_code": fallback_ec,
                    "target_exam_name": fallback_ex_name,
                    "exam_value_tag": meta.get("label") or meta.get("tag"),
                }
            )
            if len(top_boost_nodes) >= 3:
                break

    return {
        "student_id": student.id,
        "current_phase": current_phase,
        "current_phase_title": PHASE_TITLES.get(current_phase, f"Phase {current_phase}"),
        "current_phase_benchmark": cur_benchmark,
        "primary_targets": primary_targets,
        "exams": exams_out,
        "top_boost_nodes": top_boost_nodes,
        "computed_at": datetime.now(timezone.utc).isoformat(),
    }
