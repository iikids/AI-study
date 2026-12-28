"""68-Node Cumulative Syntax & Algorithm Prerequisite Alignment Auditor for 智竞学堂 V5.2.

Detects ANY syntax or algorithm leak where a problem (or lesson demo) uses constructs
that are NOT yet unlocked at its assigned canonical node, and computes the exact earliest
legal target node (`remap_to`) so zero students ever hit out-of-scope problems!

Importable by `apps/api/app/seed_v5_learn.py`:
    from scripts.audit_prerequisite_alignment import (
        NODE_ORDER_MAP,
        detect_min_required_node,
        is_problem_legal_for_node,
        audit_problem_record,
    )

CLI Usage:
    python scripts/audit_prerequisite_alignment.py [--db-export path/to/db_links.json]
    Writes: packages/shared-specs/v5/prerequisite_audit_report.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = ROOT / "packages" / "shared-specs" / "v2" / "node_catalog.json"
REPORT_OUT = ROOT / "packages" / "shared-specs" / "v5" / "prerequisite_audit_report.json"

# Canonical 1..68 ordering loaded from node_catalog.json
def _load_node_order() -> tuple[dict[str, int], dict[int, str]]:
    cat = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    by_code: dict[str, int] = {}
    by_order: dict[int, str] = {}
    for n in cat["nodes"]:
        code = n["code"]
        order = int(n["sort_order"])
        by_code[code] = order
        by_order[order] = code
    return by_code, by_order


NODE_ORDER_MAP, ORDER_TO_NODE = _load_node_order()


def _strip_comments_and_strings(code: str) -> str:
    """Remove C++ comments and string/char literals so syntax regexes only inspect real code."""
    s = re.sub(r"//[^\n]*", "", code)
    s = re.sub(r"/\*.*?\*/", "", s, flags=re.S)
    s = re.sub(r'"(?:\\.|[^"\\])*"', '""', s)
    s = re.sub(r"'(?:\\.|[^'\\])*'", "''", s)
    return s


def _has_nested_loop(clean_code: str) -> bool:
    """Roughly detect nested for/while loops by tracking brace depth around loop headers."""
    tokens = re.finditer(r"\b(?:for|while)\s*\([^)]*\)|[{}]", clean_code)
    depth = 0
    loop_depths: list[int] = []
    pending_loop = False
    for m in tokens:
        tok = m.group(0)
        if tok == "{":
            depth += 1
            if pending_loop:
                if loop_depths:
                    return True
                loop_depths.append(depth)
                pending_loop = False
        elif tok == "}":
            while loop_depths and loop_depths[-1] >= depth:
                loop_depths.pop()
            depth = max(0, depth - 1)
            pending_loop = False
        else:
            # Loop header encountered while already inside a loop (either braced or inline single-stmt)
            if loop_depths or pending_loop:
                return True
            pending_loop = True
    return False


def _has_2d_array(clean_code: str) -> bool:
    if re.search(r"\b(?:int|long\s+long|double|char|bool)\s+[A-Za-z_]\w*\s*\[[^\]]+\]\s*\[[^\]]+\]", clean_code):
        return True
    if re.search(r"\bvector\s*<\s*vector\s*<", clean_code):
        return True
    return False


def _has_1d_numeric_array(clean_code: str) -> bool:
    if re.search(r"\b(?:int|long\s+long|double|float|bool|unsigned)\s+[A-Za-z_]\w*\s*\[[^\]]*\]", clean_code):
        return True
    if re.search(r"\bvector\s*<", clean_code):
        return True
    return False


def _has_user_function(clean_code: str) -> bool:
    # Any top-level function definition other than main()
    for m in re.finditer(
        r"\b(?:void|int|long\s+long|double|bool|char|string|auto)\s+([A-Za-z_]\w*)\s*\([^;]*\)\s*\{",
        clean_code,
    ):
        if m.group(1) != "main":
            return True
    return False


def _has_variable_decl(clean_code: str) -> bool:
    # Variable declaration of primitive types (excluding `int main(`)
    if re.search(r"\b(?:long\s+long|double|float|char|bool|string|short|unsigned)\s+[A-Za-z_]\w*", clean_code):
        return True
    if re.search(r"\bint\s+(?!main\s*\()[A-Za-z_]\w*", clean_code):
        return True
    if re.search(r"\bconst\s+(?:int|long|double|char|bool)", clean_code):
        return True
    return False


def detect_min_required_node(
    std_code: str = "",
    content_md: str = "",
    sample_inputs: list[str] | None = None,
    tags: list[str] | None = None,
) -> tuple[str, list[str]]:
    """Return `(earliest_legal_node_code, reasons[])` required by a problem's code, I/O, and statement."""
    min_order = 1
    reasons: list[str] = []

    def bump(node_code: str, reason: str) -> None:
        nonlocal min_order
        ord_val = NODE_ORDER_MAP[node_code]
        if ord_val > min_order:
            min_order = ord_val
        reasons.append(f"{node_code}({ord_val}): {reason}")

    clean = _strip_comments_and_strings(std_code or "")
    has_nonempty_stdin = any(bool((s or "").strip()) for s in (sample_inputs or []))
    text_blob = f"{content_md or ''}\n{' '.join(tags or [])}"

    # --- Phase 0-1 Cumulative Syntax Whitelist ---
    # Order 2 (p0_02_var_types): variable/constant declarations, sizeof
    if _has_variable_decl(clean) or re.search(r"\bsizeof\s*\(", clean):
        bump("p0_02_var_types", "uses variable/const declaration or sizeof")

    # Order 3 (p0_03_seq_io): cin / scanf / getline / printf / non-empty stdin
    if (
        has_nonempty_stdin
        or re.search(r"\b(?:cin|scanf|getline|getchar|printf|fixed|setprecision)\b", clean)
    ):
        bump("p0_03_seq_io", "uses keyboard input (cin/scanf/stdin) or formatted I/O")

    # Order 4 (p0_04_operators): modulo, relational/logical operators (outside simple cout literal math)
    if re.search(r"&&|\|\||!=|==|<=|>=|%", clean):
        bump("p0_04_operators", "uses modulo/relational/logical operator")

    # Order 5 (p0_05_branching): if / else / switch / ternary ?:
    if re.search(r"\b(?:if|else|switch|case)\b", clean) or re.search(r"\?[^:?]+:", clean):
        bump("p0_05_branching", "uses branching (if/else/switch/ternary)")

    # Order 6 (p0_06_single_loop): for / while / do
    if re.search(r"\b(?:for|while|do)\b", clean):
        bump("p0_06_single_loop", "uses loop (for/while)")

    # Order 8 (p0_08_ascii_cast): explicit type cast or char arithmetic (never match sizeof(int)!)
    no_sizeof = re.sub(r"\bsizeof\s*\([^)]*\)", "", clean)
    if re.search(r"\bstatic_cast\s*<|\(\s*(?:int|char|double|long\s+long)\s*\)\s*[A-Za-z0-9_(']", no_sizeof):
        bump("p0_08_ascii_cast", "uses explicit type cast / ASCII conversion")

    # Order 9 (p0_09_nested_control): nested loops
    if _has_nested_loop(clean):
        bump("p0_09_nested_control", "uses nested loops")

    # Order 10 (p0_10_math_funcs): cmath functions
    if re.search(r"\b(?:sqrt|pow|fabs|ceil|floor|round)\s*\(", clean) or "#include <cmath>" in (std_code or ""):
        bump("p0_10_math_funcs", "uses cmath math functions")

    # Order 11 (p0_11_char_string_intro): std::string
    if re.search(r"\bstring\b", clean) or "#include <string>" in (std_code or ""):
        bump("p0_11_char_string_intro", "uses std::string")

    # Order 14 (p1_02_bitwise_ops): bitwise shifts/xor/and/or (strip cin/cout/cerr stream statements first!)
    non_io_lines = [
        ln for ln in clean.splitlines()
        if not re.search(r"\b(?:cout|cerr|cin)\b", ln)
    ]
    non_io_code = "\n".join(non_io_lines)
    if re.search(r"\b__builtin_|\^=|&=|\|=|\b(?:lowbit)\b|(?<!&)&(?!&)|(?<!\|)\|(?!\|)|\^|1LL\s*<<|1\s*<<|>>\s*\d+", non_io_code):
        # Ignore reference declarations like `int &x` or `const string& s` or `scanf("%d", &x)`
        no_refs = re.sub(r"\b(?:int|long\s+long|double|char|bool|string|auto|vector<[^>]+>)\s*&|\bscanf\s*\([^)]*\)", "", non_io_code)
        if re.search(r"\b__builtin_|\^=|&=|\|=|\b(?:lowbit)\b|\^|1LL\s*<<|1\s*<<|>>\s*\d+|\b[A-Za-z_]\w*\s*(?:<<|>>)\s*[A-Za-z0-9_]", no_refs):
            bump("p1_02_bitwise_ops", "uses bitwise operator")

    # Order 15 (p1_03_array_string): 1D numeric array / vector
    if _has_1d_numeric_array(clean):
        bump("p1_03_array_string", "uses 1D numeric array or vector")

    # Order 18 (p1_06_2d_array): 2D array / matrix
    if _has_2d_array(clean):
        bump("p1_06_2d_array", "uses 2D array / matrix")

    # Order 19 (p1_07_func_recursion): custom functions / recursion
    if _has_user_function(clean):
        bump("p1_07_func_recursion", "defines custom function / recursion")

    # Order 20 (p1_08_pointer_ref): pointers (excluding nullptr in cin.tie)
    no_tie = clean.replace("cin.tie(nullptr)", "")
    if re.search(r"\b(?:new|delete)\b|\b(?:int|char|double|Node)\s*\*", no_tie):
        bump("p1_08_pointer_ref", "uses pointers / dynamic allocation")

    # Order 23 (p2_01_struct_custom_sort): struct / class / std::sort
    if re.search(r"\b(?:struct|class)\s+[A-Za-z_]\w*|\bsort\s*\(", clean):
        bump("p2_01_struct_custom_sort", "uses struct/class or std::sort")

    # Order 24 (p2_02_stl_containers): STL containers (stack/queue/deque/set/map/priority_queue/list)
    if re.search(r"\b(?:stack|queue|deque|priority_queue|set|multiset|map|unordered_map|unordered_set|list)\s*<", clean):
        bump("p2_02_stl_containers", "uses STL container")

    # Order 26 (p2_04_binary_search): lower_bound / upper_bound
    if re.search(r"\b(?:lower_bound|upper_bound|binary_search)\s*\(", clean):
        bump("p2_04_binary_search", "uses STL binary search")

    # --- Phase 3-5 High-Level Algorithm Leak Guards (tags + std_code only, avoiding prose mentions) ---
    tag_blob = " ".join(tags or [])
    algo_guards: list[tuple[str, str, str]] = [
        ("p3_01_dsu", r"并查集|\bDSU\b|\bfind_set\b", "DSU / union-find"),
        ("p3_04_fenwick_bit", r"树状数组|\bFenwick\b|x\s*&\s*-x", "Fenwick Tree / BIT"),
        ("p3_05_segment_tree_core", r"线段树|\bpushdown\b|\bpushup\b|\bSegTree\b", "Segment Tree"),
        ("p3_07_shortest_path", r"\bDijkstra\b|\bSPFA\b|\bFloyd\b|分层图|带权最短路", "Weighted Shortest Path (Dijkstra/Floyd)"),
        ("p3_08_mst", r"\bKruskal\b|\bPrim\b|最小生成树", "MST"),
        ("p3_09_tree_lca_diff", r"\bLCA\b|最近公共祖先|树上差分", "Tree LCA / Tree Diff"),
        ("p3_10_tarjan_scc_bcc", r"\bTarjan\b|强连通分量|割点|割边", "Tarjan SCC/BCC"),
        ("p3_13_bitmask_dp", r"状压\s*DP|状态压缩", "Bitmask DP"),
        ("p4_02_sqrt_mo", r"莫队|分块算法", "Sqrt / Mo's algorithm"),
        ("p4_05_digit_dp", r"数位\s*DP", "Digit DP"),
        ("p4_06_graph_advanced", r"\b2-SAT\b|差分约束|欧拉路径", "2-SAT / Diff Constraints / Euler Path"),
        ("p4_07_string_kmp_ac", r"AC\s*自动机|\bManacher\b|\bKMP\b", "KMP / Manacher / AC Automaton"),
        ("p5_01_bst_persistent", r"FHQ[-\s]?Treap|主席树|可持久化线段树", "FHQ-Treap / Persistent SegTree"),
        ("p5_02_hld_centroid", r"树链剖分|重链剖分|点分治", "HLD / Centroid Decomp"),
        ("p5_03_network_flow", r"\bDinic\b|最大流|最小割|费用流", "Network Flow"),
        ("p5_04_dp_convex_wqs", r"斜率优化|WQS\s*二分|李超线段树", "CHT / WQS / Li Chao"),
        ("p5_05_sam_suffix", r"后缀自动机|\bSAM\b|后缀数组", "SAM / Suffix Array"),
        ("p5_06_linear_basis_gf", r"线性基|\bNTT\b|\bFFT\b|生成函数", "Linear Basis / NTT / GF"),
    ]
    for target_node, pat, label in algo_guards:
        if re.search(pat, tag_blob, re.I) or re.search(pat, clean, re.I):
            bump(target_node, f"requires {label}")

    return ORDER_TO_NODE[min_order], reasons


def is_problem_legal_for_node(
    assigned_node_code: str,
    std_code: str = "",
    content_md: str = "",
    sample_inputs: list[str] | None = None,
    tags: list[str] | None = None,
) -> tuple[bool, str, list[str]]:
    """Return `(is_legal, suggested_node_code, reasons[])`."""
    assigned_order = NODE_ORDER_MAP.get(assigned_node_code, 999)
    min_code, reasons = detect_min_required_node(std_code, content_md, sample_inputs, tags)
    min_order = NODE_ORDER_MAP[min_code]
    if min_order <= assigned_order:
        return True, assigned_node_code, reasons
    return False, min_code, reasons


def audit_problem_record(problem: dict[str, Any]) -> list[dict[str, Any]]:
    """Audit all node_codes attached to a problem dict; return list of leak findings."""
    sols = problem.get("solutions") or []
    std_code = ""
    if sols and isinstance(sols[0], dict):
        std_code = sols[0].get("std_code") or ""
    elif problem.get("std_code"):
        std_code = problem["std_code"]

    sample_inputs = [
        (s.get("input") or "") for s in (problem.get("samples") or []) if isinstance(s, dict)
    ]
    content_md = problem.get("content_md") or ""
    tags = problem.get("tags") or []

    links = problem.get("node_codes") or []
    if not links and problem.get("primary_node_code"):
        links = [{"code": problem["primary_node_code"], "role": "example", "is_primary": True}]

    findings: list[dict[str, Any]] = []
    for lk in links:
        ncode = lk["code"] if isinstance(lk, dict) else str(lk)
        if ncode not in NODE_ORDER_MAP:
            continue
        ok, min_code, reasons = is_problem_legal_for_node(ncode, std_code, content_md, sample_inputs, tags)
        if not ok:
            findings.append(
                {
                    "pid": problem.get("pid") or problem.get("slug"),
                    "slug": problem.get("slug"),
                    "title": problem.get("title"),
                    "assigned_node": ncode,
                    "assigned_order": NODE_ORDER_MAP[ncode],
                    "remap_to": min_code,
                    "remap_order": NODE_ORDER_MAP[min_code],
                    "role": lk.get("role") if isinstance(lk, dict) else "unknown",
                    "reasons": reasons[-3:],
                }
            )
    return findings


def run_local_audit(db_export_path: Path | None = None) -> dict[str, Any]:
    spec_files = [
        ROOT / "packages/shared-specs/v2/curated_s_tier.json",
        ROOT / "packages/shared-specs/v3/curated_v3_advanced.json",
        ROOT / "packages/shared-specs/v4/curated_v4_p0_examples.json",
        ROOT / "packages/shared-specs/v5/v5_problems_pack.json",
        ROOT / "packages/shared-specs/v5/problem_shards/p0_42.json",
        ROOT / "packages/shared-specs/v5/problem_shards/p34_pack.json",
        ROOT / "packages/shared-specs/v5/problem_shards/p45_pack.json",
    ]
    if db_export_path and db_export_path.exists():
        spec_files.append(db_export_path)

    scanned_sources: list[dict[str, Any]] = []
    all_leaks: list[dict[str, Any]] = []
    total_problems_checked = 0

    for sf in spec_files:
        if not sf.exists():
            continue
        data = json.loads(sf.read_text(encoding="utf-8"))
        probs = data.get("problems") if isinstance(data, dict) else data
        if not isinstance(probs, list):
            continue
        file_leaks: list[dict[str, Any]] = []
        for p in probs:
            if not isinstance(p, dict):
                continue
            total_problems_checked += 1
            file_leaks.extend(audit_problem_record(p))
        scanned_sources.append(
            {
                "file": str(sf.relative_to(ROOT)).replace("\\", "/") if sf.is_relative_to(ROOT) else str(sf),
                "problems": len(probs),
                "leaks": len(file_leaks),
            }
        )
        all_leaks.extend(file_leaks)

    # Also audit slides_68_v5.json (or slides_samples_2.json) runnable code blocks!
    slide_leaks: list[dict[str, Any]] = []
    for sfile in (
        ROOT / "packages/shared-specs/v5/slides_68_v5.json",
        ROOT / "packages/shared-specs/v5/slides_samples_2.json",
    ):
        if not sfile.exists():
            continue
        sdoc = json.loads(sfile.read_text(encoding="utf-8"))
        lessons = sdoc.get("lessons") or {}
        if isinstance(lessons, list):
            lessons = {l["node_code"]: l for l in lessons}
        for ncode, les in lessons.items():
            if ncode not in NODE_ORDER_MAP:
                continue
            for sl in les.get("slides") or []:
                code_obj = sl.get("code")
                if not code_obj:
                    continue
                src = "\n".join(code_obj.get("lines") or [])
                stdin_v = code_obj.get("stdin") or ""
                ok, min_code, reasons = is_problem_legal_for_node(ncode, src, "", [stdin_v], [])
                if not ok:
                    slide_leaks.append(
                        {
                            "file": sfile.name,
                            "node_code": ncode,
                            "slide_id": sl.get("id"),
                            "remap_to": min_code,
                            "reasons": reasons[-2:],
                        }
                    )

    report = {
        "version": "5.2.0",
        "total_nodes": len(NODE_ORDER_MAP),
        "total_problems_checked": total_problems_checked,
        "problem_leaks_count": len(all_leaks),
        "slide_leaks_count": len(slide_leaks),
        "scanned_sources": scanned_sources,
        "remaps": all_leaks,
        "slide_leaks": slide_leaks,
    }
    REPORT_OUT.parent.mkdir(parents=True, exist_ok=True)
    REPORT_OUT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description="Audit 68-node cumulative prerequisite alignment.")
    ap.add_argument("--db-export", type=Path, default=None, help="Optional exported DB problem links JSON")
    ap.add_argument("--strict-v5", action="store_true", help="Exit 1 if any V5 problem or slide has a leak")
    args = ap.parse_args()

    rep = run_local_audit(args.db_export)
    print(
        f"[PREREQ AUDIT] checked={rep['total_problems_checked']} problems | "
        f"problem_leaks={rep['problem_leaks_count']} | slide_leaks={rep['slide_leaks_count']}"
    )
    for src in rep["scanned_sources"]:
        print(f"  - {src['file']}: {src['problems']} problems, {src['leaks']} leaks")
    for r in rep["remaps"][:15]:
        print(f"    REMAP {r['pid']} ({r['assigned_node']} -> {r['remap_to']}): {r['reasons']}")
    for sl in rep["slide_leaks"][:10]:
        print(f"    SLIDE LEAK {sl['file']}:{sl['node_code']}.{sl['slide_id']} -> {sl['remap_to']}: {sl['reasons']}")

    if args.strict_v5:
        v5_leaks = [r for r in rep["remaps"] if str(r.get("pid") or "").startswith("V5")]
        if v5_leaks or rep["slide_leaks_count"] > 0:
            sys.exit(1)


if __name__ == "__main__":
    main()
