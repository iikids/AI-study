"""V7.1 DeepSeek-Flash Cloud Unreviewed Problem Reviver (100% Real-Judge + ASan Gated).

Runs directly inside the production `api` container during DeepSeek
off-peak hours (hard deadline default `2026-12-30T08:47:00+08:00`):
  1. Reads DeepSeek `base_url` & `api_key` from live PostgreSQL `ai_providers`
     (`provider_type='deepseek' AND is_active=true`) — ZERO hardcoded secrets!
  2. Hard-locks `model="deepseek-flash"` with native reasoning (`reasoning_content`)
     ENABLED and a single constant `SYSTEM_PROMPT` across all requests to maximize
     DeepSeek prefix-cache hit rate.
  3. Targets `competition='oi' AND kind='oi_code' AND is_archived=false AND
     COALESCE(audit_status,'unreviewed')='unreviewed'` with >= 5 real testcases on disk,
     prioritized P1 (16 weak core nodes) -> P2 (authoritative OI series) -> P3 (rest).
  4. Real-machine judge gate under `nice -n 10` (`--judge-workers 2`):
       - Static bans (`freopen`, `#include <regex>`, `system(`, empty 6-part analysis);
       - `g++ -O2 -std=c++17` on 100% of official testcases (supports default/float/SPJ);
       - `g++ -O2 -std=c++17 -fsanitize=address,undefined` on first 3 + largest 2 cases;
       - Pairwise comment-stripped token similarity dedup (<= 0.88);
       - 1-shot self-healing retry with exact CE/WA/TLE/ASan diagnostics on failure;
       - Atomic per-problem DB upsert into `problem_solutions` + backfill empty `samples`
         + set `audit_status='verified'`, `audited_by='deepseek-flash-asan-v7'`.

Usage:
    PYTHONPATH=/app python /app/scripts/v7_deepseek_revive_unreviewed.py \
        --testdata-dir /data/testdata --api-workers 10 --judge-workers 2 \
        --deadline 2026-12-30T08:47:00+08:00
"""
from __future__ import annotations

import argparse
import asyncio
import difflib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

_SCRIPT_DIR = Path(__file__).resolve().parent
_API_ROOT = _SCRIPT_DIR.parent
for _cand in (_API_ROOT, Path("/app"), _SCRIPT_DIR):
    if str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from v7_audit_existing_problems import (  # noqa: E402
    AuditTestCase,
    _safe_temp_dir,
    check_output_match,
    load_problem_testcases,
    resolve_checker_spec,
    run_spj_checker_bin,
)

from sqlalchemy import delete, or_, select  # noqa: E402
from sqlalchemy.orm import selectinload  # noqa: E402

from app.core.database import ensure_v7_schema_columns, get_session_factory  # noqa: E402
from app.models.entities import (  # noqa: E402
    AIProvider,
    KnowledgeNode,
    Problem,
    ProblemKnowledgeNode,
    ProblemSolution,
)
from app.services.normalizers import normalize_six_part_analysis  # noqa: E402
from app.services.problem_sources import classify_problem_source_key  # noqa: E402

BJ_TZ = timezone(timedelta(hours=8))
LOCKED_MODEL = "deepseek-flash"
AUDITED_BY_TAG = "deepseek-flash-asan-v7"

# Exact 16 weak core nodes (Priority Tier 1)
P1_WEAK_NODES: frozenset[str] = frozenset(
    {
        "p0_01_computer_env",
        "p0_02_var_types",
        "p0_03_seq_io",
        "p0_04_operators",
        "p0_06_single_loop",
        "p0_07_storage_flowchart",
        "p0_08_ascii_cast",
        "p0_09_nested_control",
        "p1_01_radix_twos_comp",
        "p1_07_func_recursion",
        "p2_09_bfs_shortest",
        "p2_10_tree_binary_tree",
        "p2_11_graph_storage_traversal",
        "p2_13_knapsack_dp",
        "p2_14_cspj_prelim_exam_craft",
        "p3_08_mst",
    }
)

# Priority Tier 2 authoritative OI series
P2_AUTHORITATIVE_SERIES: frozenset[str] = frozenset(
    {
        "ccf_gesp",
        "ccf_csp_j",
        "ccf_csp_s",
        "ccf_noip",
        "usaco",
        "cses",
        "joi",
        "mock_exam",
    }
)
P2_CLASSIFY_KEYS: frozenset[str] = frozenset({"ccf_gesp", "usaco_intl", "loj_cses", "oi_mock"})

# Constant SYSTEM_PROMPT shared verbatim by EVERY request for maximum DeepSeek prefix caching
SYSTEM_PROMPT = """你是一位资深的 OI（信息学奥赛，CCF GESP / CSP-J / CSP-S / NOIP / 省选）金牌教练与 C++17 标准标程作者。
你的任务是根据给定的 OI 编程题题面、时空限制、阶段与知识点、以及最小官方测试点 I/O 预览，为该题编写**高质量、多视角、可直接通过真机全测试点与 ASan/UBSan 零越界校验的 C++17 多解法题解**。

### 严格质量与格式要求
1. **解法数量与差异化**：
   - Phase 2–5 题目：必须给出 **3 种 genuinely distinct（算法/数据结构/建模思路真正不同）的 C++17 解法**（至少 1 份最优全 AC 正解，理想为 2 份不同思路的全 AC 正解 + 1 份次优/另类正解或清晰标注 `"expected_verdict": "TLE"` 的教学暴力/部分分解）。
   - Phase 0–1 入门题目：给出 **2–3 种不同思路的 C++17 解法**（如直接模拟 vs 数学公式/数组/STL 写法，至少 1 份最优全 AC 正解）。
   - 严禁通过改变量名/加注释伪造多解！任意两份 AC 代码去注释后的 token 相似度必须 <= 0.88。
2. **C++17 工程铁律（每份代码都会在 Linux g++ -O2 -std=c++17 与 -fsanitize=address,undefined 下实跑！）**：
   - 必须完整可独立编译运行，仅使用标准头文件，推荐 `ios::sync_with_stdio(false); cin.tie(nullptr);`。
   - **严禁**出现 `freopen`、`#include <regex>`、`system(`、`popen(`、VLA 变长数组、未初始化变量、有符号整数溢出（乘积/前缀和可能超 `2e9` 一律开 `long long`）、数组越界、或 Linux LP64 混用 `uint64_t` 与 `unsigned long long` 调用无模板参数的 `min/max`。
   - 严格对齐题目给定的最小官方 `.in`/`.out` 预览格式（空格、换行、大小写、保留小数位数、多组数据读入直到 EOF 或 T 组）。
   - 严禁在 `TLE` 教学暴力解中出现逻辑 WA 错误：它在小测试点上必须输出精确正确答案，仅在大数据点上可能超时。
3. **完整中文六段式教学解析（每份解法 6 项均必须非空、干货精炼）**：
   - `problem_breakdown`（题意拆解）：精准提炼输入、输出与核心数学/逻辑约束；
   - `brute_force_bottleneck`（直观想法与瓶颈）：说明最直观做法的时间/空间瓶颈及优化动机；
   - `core_insight_walkthrough`（核心思路推导）：清晰推导本解法的状态定义/数据结构/正确性证明；
   - `pitfalls`（避坑提醒，字符串数组，至少 2 条）：具体指出本题易错边界、数据类型溢出、特殊输入等；
   - `annotated_code_notes`（参考代码导读）：按模块解释代码关键变量与核心循环；
   - `pattern_mantra`（做题口诀）：一句朗朗上口的 OI 模型记忆口诀（15–40 字）。
4. **样例补全**：若输入提示中原题 `samples` 为空，请从题面或测试点预览提取 1–2 组干净纯文本 `samples`（严禁包含任何 HTML 标签）；若原题已有样例可返回 `[]`。
5. **严格 JSON 输出**：仅输出一个合法的 JSON 对象（可用 ```json ... ``` 包裹），严禁在 JSON 之外夹杂多余正文。JSON 结构如下：
```json
{
  "solutions": [
    {
      "approach_name": "解法一：xxx（最优正解）",
      "expected_verdict": "AC",
      "time_complexity": "O(N log N)",
      "space_complexity": "O(N)",
      "target_stage": "Phase 2",
      "six_part_analysis": {
        "problem_breakdown": "...",
        "brute_force_bottleneck": "...",
        "core_insight_walkthrough": "...",
        "pitfalls": ["...", "..."],
        "annotated_code_notes": "...",
        "pattern_mantra": "..."
      },
      "std_code": "#include <bits/stdc++.h>\nusing namespace std;\nint main() {\n    ...\n    return 0;\n}\n"
    }
  ],
  "samples": [
    {"input": "...", "output": "..."}
  ]
}
```
"""

# Regexes for static sanitation & C++ token similarity
_HTML_TAG_RE = re.compile(
    r"</?(?:p|div|span|br|hr|table|thead|tbody|tr|td|th|ul|ol|li|h[1-6]|pre|code|"
    r"strong|em|b|i|u|a|img|font|center|section|article|blockquote|script|style)\b[^>]*>",
    re.IGNORECASE,
)
_MULTI_BLANK_RE = re.compile(r"\n{3,}")
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")
_CPP_COMMENT_RE = re.compile(r"//[^\n]*|/\*[\s\S]*?\*/")
_CPP_INCLUDE_RE = re.compile(r"^\s*#include\b[^\n]*$", re.MULTILINE)
_CPP_USING_RE = re.compile(r"\busing\s+namespace\s+std\s*;")
_CPP_IO_BOILERPLATE_RE = re.compile(r"\bios::sync_with_stdio\s*\([^)]*\)\s*;|\bcin\.tie\s*\([^)]*\)\s*;")
_CPP_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+|==|!=|<=|>=|<<|>>|&&|\|\||->|[+\-*/%&|^~!<>=?:.,;()\[\]{}]")

_FORBIDDEN_CODE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("freopen", re.compile(r"\bfreopen\s*\(")),
    ("#include <regex>", re.compile(r"#\s*include\s*<\s*regex\s*>")),
    ("system(", re.compile(r"\bsystem\s*\(")),
    ("popen(", re.compile(r"\bpopen\s*\(")),
    ("fork(", re.compile(r"\bfork\s*\(")),
]


def clean_html_statement(text: str | None, max_chars: int = 4500) -> str:
    if not text:
        return ""
    s = str(text).replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.IGNORECASE)
    s = re.sub(r"</(?:p|div|li|tr|h[1-6])>", "\n", s, flags=re.IGNORECASE)
    s = _HTML_TAG_RE.sub("", s)
    s = html.unescape(s).replace("\u00a0", " ")
    lines = [_MULTI_SPACE_RE.sub(" ", ln).rstrip() for ln in s.split("\n")]
    s = _MULTI_BLANK_RE.sub("\n\n", "\n".join(lines)).strip()
    if max_chars > 0 and len(s) > max_chars:
        cut = s[:max_chars].rstrip()
        last_nl = cut.rfind("\n")
        if last_nl > int(max_chars * 0.8):
            cut = cut[:last_nl].rstrip()
        s = cut + "\n...[statement truncated]"
    return s


def compute_cpp_token_similarity(code_a: str, code_b: str) -> float:
    """Comment- & boilerplate-stripped C++ token similarity in [0.0, 1.0]."""
    def _tokenize(src: str) -> list[str]:
        s = _CPP_COMMENT_RE.sub(" ", src or "")
        s = _CPP_INCLUDE_RE.sub(" ", s)
        s = _CPP_USING_RE.sub(" ", s)
        s = _CPP_IO_BOILERPLATE_RE.sub(" ", s)
        return _CPP_TOKEN_RE.findall(s)

    ta, tb = _tokenize(code_a), _tokenize(code_b)
    if not ta and not tb:
        return 1.0
    if not ta or not tb:
        return 0.0
    return round(difflib.SequenceMatcher(None, ta, tb, autojunk=False).ratio(), 4)


def normalize_six_parts_tolerant(raw: dict[str, Any] | None) -> dict[str, Any]:
    """Accept both canonical DB keys and shorthand aliases, returning canonical DB dict."""
    if not isinstance(raw, dict):
        raw = {}
    pitfalls = raw.get("pitfalls") or raw.get("edge_cases") or raw.get("避坑提醒")
    if isinstance(pitfalls, str):
        pitfalls = [ln.strip("- •\t").strip() for ln in pitfalls.splitlines() if ln.strip()]
    elif not isinstance(pitfalls, list):
        pitfalls = []

    mapped = {
        "problem_breakdown": str(
            raw.get("problem_breakdown")
            or raw.get("problem_restate")
            or raw.get("breakdown")
            or raw.get("题意拆解")
            or ""
        ).strip(),
        "brute_force_bottleneck": str(
            raw.get("brute_force_bottleneck")
            or raw.get("naive_idea")
            or raw.get("naive_bottleneck")
            or raw.get("直观想法")
            or ""
        ).strip(),
        "core_insight_walkthrough": str(
            raw.get("core_insight_walkthrough")
            or raw.get("core_insight")
            or raw.get("core_derivation")
            or raw.get("解题思路")
            or ""
        ).strip(),
        "pitfalls": [str(x).strip() for x in pitfalls if str(x).strip()],
        "annotated_code_notes": str(
            raw.get("annotated_code_notes")
            or raw.get("annotated_code")
            or raw.get("code_walkthrough")
            or raw.get("代码注释")
            or ""
        ).strip(),
        "pattern_mantra": str(
            raw.get("pattern_mantra") or raw.get("takeaway") or raw.get("做题口诀") or ""
        ).strip(),
    }
    return normalize_six_part_analysis(mapped)


def check_static_solution_quality(sol: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    name = str(sol.get("approach_name") or "").strip()
    code = str(sol.get("std_code") or "").strip()
    if not name:
        errs.append("missing approach_name")
    if len(code) < 35 or "main" not in code:
        errs.append("empty or invalid std_code")
    for label, pat in _FORBIDDEN_CODE_PATTERNS:
        if pat.search(code):
            errs.append(f"forbidden pattern in std_code: {label}")
    six = normalize_six_parts_tolerant(sol.get("six_part_analysis"))
    for k in (
        "problem_breakdown",
        "brute_force_bottleneck",
        "core_insight_walkthrough",
        "pitfalls",
        "annotated_code_notes",
        "pattern_mantra",
    ):
        val = six.get(k)
        if not val or (isinstance(val, list) and len(val) == 0):
            errs.append(f"missing six_part_analysis.{k}")
    return errs


def extract_json_object(text: str) -> dict[str, Any] | None:
    """Robustly parse a JSON object from LLM text (handles ```json fences & preamble)."""
    if not text:
        return None
    s = text.strip()
    # Try fenced blocks first
    for m in re.finditer(r"```(?:json)?\s*([\s\S]*?)```", s, re.IGNORECASE):
        cand = m.group(1).strip()
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    # Direct parse
    try:
        obj = json.loads(s)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    # Slice outermost braces
    lbrace = s.find("{")
    rbrace = s.rfind("}")
    if lbrace >= 0 and rbrace > lbrace:
        cand = s[lbrace : rbrace + 1]
        try:
            obj = json.loads(cand)
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    return None


def _posix_nice_10() -> None:
    if hasattr(os, "nice"):
        try:
            os.nice(10)
        except OSError:
            pass


def _compile_cpp_nice(
    compiler: str,
    src_path: Path,
    bin_path: Path,
    *,
    asan: bool = False,
    compile_timeout_s: float = 25.0,
) -> tuple[bool, str, str]:
    preexec = _posix_nice_10 if os.name != "nt" else None
    if not asan:
        cmd = [
            compiler,
            "-O2",
            "-std=c++17",
            "-DONLINE_JUDGE",
            "-pipe",
            "-fdiagnostics-color=never",
            "-o",
            str(bin_path),
            str(src_path),
        ]
        try:
            p = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=compile_timeout_s,
                preexec_fn=preexec,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return False, f"compile timed out after {compile_timeout_s}s", "o2"
        if p.returncode != 0:
            return False, (p.stderr or p.stdout or "")[:500], "o2"
        return True, "", "o2"

    # ASan/UBSan with -O2 as requested, fallback to -D_GLIBCXX_DEBUG if libasan unavailable
    attempts = [
        (
            "asan_ubsan",
            [
                "-O2",
                "-g",
                "-fsanitize=address,undefined",
                "-fno-omit-frame-pointer",
            ],
        ),
        ("glibcxx_debug", ["-O1", "-g", "-D_GLIBCXX_DEBUG"]),
    ]
    last_err = ""
    for mode_name, extra in attempts:
        cmd = [
            compiler,
            "-std=c++17",
            *extra,
            "-pipe",
            "-fdiagnostics-color=never",
            "-o",
            str(bin_path),
            str(src_path),
        ]
        try:
            p = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=compile_timeout_s,
                preexec_fn=preexec,
                check=False,
            )
        except subprocess.TimeoutExpired:
            last_err = f"{mode_name} compile timed out"
            continue
        if p.returncode == 0:
            return True, "", mode_name
        last_err = (p.stderr or p.stdout or "")[:500]
        if mode_name == "asan_ubsan" and any(
            tok in last_err.lower() for tok in ("libasan", "cannot find -lasan", "unrecognized", "asan")
        ):
            continue
        return False, last_err, mode_name
    return False, last_err, "asan_failed"


def _select_asan_cases(cases: list[AuditTestCase]) -> list[AuditTestCase]:
    """Select first 3 cases + largest 2 cases (deduplicated) for ASan/UBSan verification."""
    if len(cases) <= 5:
        return list(cases)
    first3 = cases[:3]
    seen_ids = {c.case_id for c in first3}
    by_size = sorted(cases, key=lambda c: len(c.input_text), reverse=True)
    largest2: list[AuditTestCase] = []
    for c in by_size:
        if c.case_id not in seen_ids:
            seen_ids.add(c.case_id)
            largest2.append(c)
            if len(largest2) >= 2:
                break
    return first3 + largest2


@dataclass
class JudgeOutcome:
    ok: bool
    verdict: str  # AC | WA | TLE | RE | CE | ASAN_FAIL
    passed_cases: int
    total_cases: int
    asan_mode: str = "none"
    max_ms: float = 0.0
    reason: str = ""


def judge_single_solution_sync(
    *,
    std_code: str,
    cases: list[AuditTestCase],
    time_limit_ms: int,
    expected_verdict: str,
    checker_type: str,
    checker_code: str | None,
    compiler: str,
) -> JudgeOutcome:
    """Real-machine judge under `nice -n 10`: full -O2 all cases + ASan/UBSan on first 3 + largest 2."""
    exp_low = (expected_verdict or "AC").strip().lower()
    is_partial = exp_low in ("tle", "partial", "brute", "subtask")
    per_timeout = max(2.0, (int(time_limit_ms or 1000) / 1000.0) * 1.5)
    preexec = _posix_nice_10 if os.name != "nt" else None
    exe_suffix = ".exe" if os.name == "nt" else ""

    with _safe_temp_dir(prefix="v7_ds_judge_") as td:
        src_p = td / "main.cpp"
        bin_p = td / f"main{exe_suffix}"
        src_p.write_text(std_code, encoding="utf-8", newline="\n")

        spj_bin: Path | None = None
        if (checker_type or "default").lower() == "testlib" and checker_code and checker_code.strip():
            chk_src = td / "checker.cpp"
            chk_bin = td / f"checker{exe_suffix}"
            chk_src.write_text(checker_code, encoding="utf-8", newline="\n")
            ok_chk, err_chk, _ = _compile_cpp_nice(compiler, chk_src, chk_bin, asan=False)
            if not ok_chk:
                return JudgeOutcome(False, "CE", 0, len(cases), reason=f"SPJ checker CE: {err_chk[:240]}")
            spj_bin = chk_bin

        ok_c, err_c, _ = _compile_cpp_nice(compiler, src_p, bin_p, asan=False)
        if not ok_c:
            return JudgeOutcome(False, "CE", 0, len(cases), reason=f"CE: {err_c[:350]}")

        passed = 0
        max_ms = 0.0
        first_fail_verdict = ""
        first_fail_reason = ""
        saw_wa = False

        for idx, tc in enumerate(cases, start=1):
            t0 = time.perf_counter()
            try:
                proc = subprocess.run(
                    [str(bin_p)],
                    input=tc.input_text,
                    capture_output=True,
                    text=True,
                    timeout=per_timeout,
                    cwd=str(td),
                    preexec_fn=preexec,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                if not first_fail_verdict:
                    first_fail_verdict = "TLE"
                    first_fail_reason = f"TLE on case #{idx} ({tc.input_name}) > {per_timeout:.2f}s"
                if not is_partial:
                    return JudgeOutcome(False, "TLE", passed, len(cases), max_ms=max_ms, reason=first_fail_reason)
                continue
            dt_ms = (time.perf_counter() - t0) * 1000.0
            if dt_ms > max_ms:
                max_ms = dt_ms

            if proc.returncode != 0:
                if not first_fail_verdict:
                    first_fail_verdict = "RE"
                    first_fail_reason = f"RE on case #{idx} ({tc.input_name}, rc={proc.returncode}): {(proc.stderr or '')[:180]}"
                if not is_partial:
                    return JudgeOutcome(False, "RE", passed, len(cases), max_ms=max_ms, reason=first_fail_reason)
                continue

            if spj_bin is not None:
                spj_verdict, spj_msg = run_spj_checker_bin(
                    spj_bin,
                    td,
                    input_text=tc.input_text,
                    actual_output=proc.stdout,
                    expected_output=tc.expected_output,
                )
                if spj_verdict != "AC":
                    saw_wa = True
                    msg = f"SPJ {spj_verdict} on case #{idx} ({tc.input_name}): {spj_msg[:180]}"
                    if not first_fail_verdict:
                        first_fail_verdict = "WA"
                        first_fail_reason = msg
                    if not is_partial:
                        return JudgeOutcome(False, "WA", passed, len(cases), max_ms=max_ms, reason=msg)
                    continue
            else:
                if not check_output_match(proc.stdout, tc.expected_output, checker_type=checker_type):
                    saw_wa = True
                    exp_s = " ".join(tc.expected_output.split())[:120]
                    act_s = " ".join(proc.stdout.split())[:120]
                    msg = f"WA on case #{idx} ({tc.input_name}): expected '{exp_s}', got '{act_s}'"
                    if not first_fail_verdict:
                        first_fail_verdict = "WA"
                        first_fail_reason = msg
                    if not is_partial:
                        return JudgeOutcome(False, "WA", passed, len(cases), max_ms=max_ms, reason=msg)
                    continue
            passed += 1

        if is_partial:
            # Pedagogical TLE/partial solution: must pass >= 1 case and have ZERO WA on finished cases
            ok_p = passed >= 1 and not saw_wa
            ver = "AC" if passed == len(cases) else (first_fail_verdict or "TLE")
            return JudgeOutcome(
                ok=ok_p,
                verdict=ver,
                passed_cases=passed,
                total_cases=len(cases),
                max_ms=max_ms,
                reason="" if ok_p else (first_fail_reason or f"partial passed {passed}/{len(cases)} (wa={saw_wa})"),
            )

        # All official cases passed under -O2 -> now run ASan/UBSan on first 3 + largest 2 cases!
        asan_bin = td / f"main_asan{exe_suffix}"
        ok_a, err_a, asan_mode = _compile_cpp_nice(compiler, src_p, asan_bin, asan=True)
        if not ok_a:
            return JudgeOutcome(
                False,
                "ASAN_FAIL",
                passed,
                len(cases),
                asan_mode=asan_mode,
                max_ms=max_ms,
                reason=f"ASan compile failed ({asan_mode}): {err_a[:260]}",
            )

        asan_cases = _select_asan_cases(cases)
        asan_env = dict(os.environ)
        asan_env["ASAN_OPTIONS"] = "detect_leaks=0:halt_on_error=1:color=never"
        asan_env["UBSAN_OPTIONS"] = "print_stacktrace=1:halt_on_error=1:color=never"
        asan_timeout = max(per_timeout * 2.5, 5.0)

        for tc in asan_cases:
            try:
                proc_a = subprocess.run(
                    [str(asan_bin)],
                    input=tc.input_text,
                    capture_output=True,
                    text=True,
                    timeout=asan_timeout,
                    cwd=str(td),
                    env=asan_env,
                    preexec_fn=preexec,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                return JudgeOutcome(
                    False,
                    "ASAN_FAIL",
                    passed,
                    len(cases),
                    asan_mode=asan_mode,
                    max_ms=max_ms,
                    reason=f"ASan TLE on {tc.input_name} (> {asan_timeout:.1f}s)",
                )
            if proc_a.returncode != 0:
                return JudgeOutcome(
                    False,
                    "ASAN_FAIL",
                    passed,
                    len(cases),
                    asan_mode=asan_mode,
                    max_ms=max_ms,
                    reason=f"ASan/UBSan RE on {tc.input_name} (rc={proc_a.returncode}): {(proc_a.stderr or '')[:260]}",
                )
            if spj_bin is not None:
                spj_verdict, spj_msg = run_spj_checker_bin(
                    spj_bin,
                    td,
                    input_text=tc.input_text,
                    actual_output=proc_a.stdout,
                    expected_output=tc.expected_output,
                )
                if spj_verdict != "AC":
                    return JudgeOutcome(
                        False,
                        "ASAN_FAIL",
                        passed,
                        len(cases),
                        asan_mode=asan_mode,
                        max_ms=max_ms,
                        reason=f"ASan SPJ {spj_verdict} on {tc.input_name}: {spj_msg[:180]}",
                    )
            else:
                if not check_output_match(proc_a.stdout, tc.expected_output, checker_type=checker_type):
                    return JudgeOutcome(
                        False,
                        "ASAN_FAIL",
                        passed,
                        len(cases),
                        asan_mode=asan_mode,
                        max_ms=max_ms,
                        reason=f"ASan output mismatch on {tc.input_name}",
                    )

        return JudgeOutcome(True, "AC", passed, len(cases), asan_mode=asan_mode, max_ms=max_ms)


@dataclass
class TokenStats:
    requests: int = 0
    prompt_tokens: int = 0
    cache_hit_tokens: int = 0
    cache_miss_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    api_errors: int = 0

    def add_usage(self, usage: dict[str, Any]) -> None:
        self.requests += 1
        pt = int(usage.get("prompt_tokens") or 0)
        ct = int(usage.get("completion_tokens") or 0)
        hit = int(
            usage.get("prompt_cache_hit_tokens")
            or (usage.get("prompt_tokens_details") or {}).get("cached_tokens")
            or 0
        )
        miss = int(usage.get("prompt_cache_miss_tokens") or max(0, pt - hit))
        reas = int((usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0)
        self.prompt_tokens += pt
        self.cache_hit_tokens += hit
        self.cache_miss_tokens += miss
        self.completion_tokens += ct
        self.reasoning_tokens += reas

    def to_dict(self) -> dict[str, Any]:
        # DeepSeek off-peak ballpark pricing (RMB per 1M tokens: hit ~0.1, miss ~1.0, out ~2.0 — rough guide)
        est_rmb = (
            self.cache_hit_tokens * 0.1
            + self.cache_miss_tokens * 1.0
            + self.completion_tokens * 2.0
        ) / 1_000_000.0
        return {
            "requests": self.requests,
            "prompt_tokens": self.prompt_tokens,
            "prompt_cache_hit_tokens": self.cache_hit_tokens,
            "prompt_cache_miss_tokens": self.cache_miss_tokens,
            "cache_hit_rate_pct": round(100.0 * self.cache_hit_tokens / max(1, self.prompt_tokens), 2),
            "completion_tokens": self.completion_tokens,
            "reasoning_tokens": self.reasoning_tokens,
            "api_errors": self.api_errors,
            "estimated_cost_rmb_rough": round(est_rmb, 4),
        }


@dataclass
class WorkItem:
    problem_id: str
    tenant_id: str
    pid: str
    slug: str
    title: str
    phase: int
    primary_node_code: str
    primary_node_title: str
    all_node_codes: list[str]
    source_series: str
    difficulty_rating: int
    time_limit_ms: int
    memory_limit_mb: int
    content_md: str
    samples: list[dict[str, str]]
    testdata_path: str | None
    config_yaml: str | None
    eval_spec: dict[str, Any]
    cases: list[AuditTestCase]
    priority_tier: int  # 0=P1 weak core, 1=P2 authoritative, 2=P3 classic_original


def compute_priority_tier(
    all_node_codes: list[str],
    source_series: str,
    pid: str,
) -> int:
    if any(nc in P1_WEAK_NODES for nc in all_node_codes):
        return 0
    ss = (source_series or "").strip().lower()
    if ss in P2_AUTHORITATIVE_SERIES or classify_problem_source_key(ss, pid) in P2_CLASSIFY_KEYS:
        return 1
    return 2


def build_user_prompt(item: WorkItem) -> str:
    cleaned_stmt = clean_html_statement(item.content_md, max_chars=4500)
    # Pick smallest official test case as format preview (<= 600 bytes each)
    smallest = min(item.cases, key=lambda c: len(c.input_text) + len(c.expected_output))
    in_preview = smallest.input_text[:600]
    if len(smallest.input_text) > 600:
        in_preview += "\n...[truncated]"
    out_preview = smallest.expected_output[:600]
    if len(smallest.expected_output) > 600:
        out_preview += "\n...[truncated]"

    target_desc = (
        "2–3 种差异化 C++17 解法（至少 1 份最优全 AC 正解）"
        if item.phase <= 1
        else "3 种差异化 C++17 解法（至少 1 份最优全 AC 正解，推荐 2 份不同思路 AC 正解 + 1 份另类正解或标明 expected_verdict='TLE' 的教学暴力解）"
    )
    need_samples = not any(
        isinstance(s, dict) and str(s.get("input") or "").strip() and str(s.get("output") or "").strip()
        for s in (item.samples or [])
    )
    sample_hint = (
        "原题目前 samples 为空，请务必在输出 JSON 的 `samples` 中提供 1–2 组干净样例（无 HTML 标签）。"
        if need_samples
        else "原题已有样例，`samples` 返回 `[]` 即可。"
    )

    return (
        f"## 题目元信息\n"
        f"- 题号：{item.pid}（slug: `{item.slug}`）\n"
        f"- 标题：{item.title}\n"
        f"- 阶段：Phase {item.phase} | 主知识点：`{item.primary_node_code}` ({item.primary_node_title})\n"
        f"- 时空限制：{item.time_limit_ms} ms / {item.memory_limit_mb} MB | 官方测试点数：{len(item.cases)}\n"
        f"- 解法要求：{target_desc}\n"
        f"- 样例要求：{sample_hint}\n\n"
        f"## 题面（已清理 HTML）\n{cleaned_stmt}\n\n"
        f"## 最小官方测试点 I/O 格式预览（文件 `{smallest.input_name}`，仅用于确认输入输出格式）\n"
        f"### Input Preview\n```\n{in_preview}\n```\n"
        f"### Expected Output Preview\n```\n{out_preview}\n```\n\n"
        f"请直接输出严格 JSON（包含 `solutions` 与 `samples`）。"
    )


def extract_fallback_samples(cases: list[AuditTestCase]) -> list[dict[str, str]]:
    """Extract 1-2 clean compact samples from smallest official cases when problem.samples is empty."""
    sorted_cases = sorted(cases, key=lambda c: len(c.input_text) + len(c.expected_output))
    out: list[dict[str, str]] = []
    for c in sorted_cases:
        inp = (c.input_text or "").strip()
        exp = (c.expected_output or "").strip()
        if inp and exp and len(inp) <= 1024 and len(exp) <= 1024:
            out.append({"input": inp + "\n", "output": exp + "\n"})
            if len(out) >= 2:
                break
    return out


async def call_deepseek_flash(
    client: httpx.AsyncClient,
    *,
    base_url: str,
    api_key: str,
    messages: list[dict[str, str]],
    stats: TokenStats,
    deadline: datetime,
    max_tokens: int = 16384,
    timeout_s: float = 240.0,
) -> tuple[str | None, str]:
    """Call DeepSeek `deepseek-flash` with native thinking enabled and retry on transient errors."""
    url = base_url.rstrip("/")
    if not url.endswith("/chat/completions"):
        url = f"{url}/chat/completions"
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    body: dict[str, Any] = {
        "model": LOCKED_MODEL,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": 0.2,
    }

    last_err = ""
    for attempt in range(3):
        if datetime.now(BJ_TZ) >= deadline:
            return None, "deadline_reached"
        try:
            resp = await client.post(
                url,
                headers=headers,
                json=body,
                timeout=httpx.Timeout(timeout_s, connect=10.0),
            )
            if resp.status_code == 400 and "temperature" in body:
                # Some reasoning endpoints reject temperature; drop and retry immediately
                body.pop("temperature", None)
                resp = await client.post(
                    url,
                    headers=headers,
                    json=body,
                    timeout=httpx.Timeout(timeout_s, connect=10.0),
                )
            if resp.status_code in (429, 500, 502, 503, 504):
                last_err = f"HTTP {resp.status_code}: {resp.text[:200]}"
                stats.api_errors += 1
                await asyncio.sleep(min(2.0 * (2**attempt), 10.0))
                continue
            resp.raise_for_status()
            data = resp.json()
            stats.add_usage(data.get("usage") or {})
            choices = data.get("choices") or []
            msg = (choices[0].get("message") or {}) if choices else {}
            content = str(msg.get("content") or "").strip()
            if not content:
                last_err = f"empty content (finish_reason={choices[0].get('finish_reason') if choices else 'none'})"
                await asyncio.sleep(1.0)
                continue
            return content, ""
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"
            stats.api_errors += 1
            await asyncio.sleep(min(2.0 * (2**attempt), 8.0))
    return None, last_err


def evaluate_candidate_solutions_sync(
    item: WorkItem,
    raw_solutions: list[dict[str, Any]],
    *,
    compiler: str,
    testdata_root: Path,
    max_code_sim: float,
) -> tuple[list[dict[str, Any]], list[str], bool]:
    """Run static gate, full -O2 + ASan/UBSan judge, and similarity dedup on parsed solutions.

    Returns `(kept_verified_solutions, failure_diagnostics, sol0_ac_ok)`.
    """
    checker_type, checker_code = resolve_checker_spec(
        testdata_path=item.testdata_path,
        config_yaml=item.config_yaml,
        testdata_root=testdata_root,
    )

    diagnostics: list[str] = []
    verified_ac: list[dict[str, Any]] = []
    verified_partial: list[dict[str, Any]] = []
    sol0_ac_ok = False

    for idx, sol in enumerate(raw_solutions[:4]):
        if not isinstance(sol, dict):
            diagnostics.append(f"sol[{idx}]: not a JSON object")
            continue
        static_errs = check_static_solution_quality(sol)
        if static_errs:
            diagnostics.append(f"sol[{idx}] static_reject: {'; '.join(static_errs)}")
            continue

        exp_v = str(sol.get("expected_verdict") or "AC").strip().upper()
        is_partial = exp_v in ("TLE", "PARTIAL", "BRUTE", "SUBTASK")
        outcome = judge_single_solution_sync(
            std_code=str(sol["std_code"]),
            cases=item.cases,
            time_limit_ms=item.time_limit_ms,
            expected_verdict=exp_v,
            checker_type=checker_type,
            checker_code=checker_code,
            compiler=compiler,
        )
        if not outcome.ok:
            diagnostics.append(
                f"sol[{idx}] '{sol.get('approach_name')}' ({exp_v}) FAILED [{outcome.verdict}] "
                f"({outcome.passed_cases}/{outcome.total_cases}): {outcome.reason}"
            )
            continue

        clean_sol = {
            "approach_name": str(sol.get("approach_name") or f"解法 {idx + 1}").strip()[:250],
            "time_complexity": str(sol.get("time_complexity") or "").strip()[:250],
            "space_complexity": str(sol.get("space_complexity") or "").strip()[:250],
            "target_stage": str(sol.get("target_stage") or f"Phase {item.phase}").strip()[:32],
            "six_part_analysis": normalize_six_parts_tolerant(sol.get("six_part_analysis")),
            "std_code": str(sol["std_code"]).strip() + "\n",
            "expected_verdict": "TLE" if is_partial else "AC",
            "asan_mode": outcome.asan_mode,
            "max_ms": round(outcome.max_ms, 1),
        }

        if is_partial:
            verified_partial.append(clean_sol)
        else:
            if idx == 0:
                sol0_ac_ok = True
            # Anti-clone token similarity deduplication among verified AC solutions
            is_clone = False
            for kept in verified_ac:
                sim = compute_cpp_token_similarity(kept["std_code"], clean_sol["std_code"])
                if sim > max_code_sim:
                    is_clone = True
                    diagnostics.append(
                        f"sol[{idx}] '{clean_sol['approach_name']}' deduped (sim={sim:.3f} > {max_code_sim:.2f} vs '{kept['approach_name']}')"
                    )
                    break
            if not is_clone:
                verified_ac.append(clean_sol)

    # Ensure unique approach names and deterministic ordering (AC solutions first, then pedagogical TLE)
    kept_all: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    for s in verified_ac + verified_partial:
        nm = s["approach_name"]
        if nm.lower() in seen_names:
            nm = f"{nm} ({len(kept_all) + 1})"[:250]
            s["approach_name"] = nm
        seen_names.add(nm.lower())
        kept_all.append(s)

    if not verified_ac:
        return [], diagnostics, False
    return kept_all, diagnostics, sol0_ac_ok


async def commit_revived_problem(
    session_factory: Any,
    item: WorkItem,
    kept_solutions: list[dict[str, Any]],
    model_samples: list[dict[str, Any]] | None,
) -> None:
    """Atomically replace unverified placeholders with verified solutions and mark problem verified."""
    now_utc = datetime.now(timezone.utc)
    async with session_factory() as db:
        prob = (
            await db.execute(
                select(Problem)
                .where(Problem.id == item.problem_id)
                .options(selectinload(Problem.solutions))
            )
        ).scalar_one_or_none()
        if prob is None:
            return
        if str(prob.audit_status or "").lower() == "verified":
            return

        # Delete stale unverified placeholder rows
        await db.execute(
            delete(ProblemSolution).where(
                ProblemSolution.problem_id == prob.id,
                ProblemSolution.is_verified.is_(False),
            )
        )
        await db.flush()

        existing_verified_names = {
            s.approach_name.strip().lower() for s in (prob.solutions or []) if bool(s.is_verified)
        }
        best_ac_code = ""
        for s_idx, sol in enumerate(kept_solutions):
            if sol["expected_verdict"] == "AC" and not best_ac_code:
                best_ac_code = sol["std_code"]
            if sol["approach_name"].strip().lower() in existing_verified_names:
                continue
            db.add(
                ProblemSolution(
                    tenant_id=prob.tenant_id,
                    problem_id=prob.id,
                    approach_name=sol["approach_name"],
                    time_complexity=sol["time_complexity"],
                    space_complexity=sol["space_complexity"],
                    target_stage=sol["target_stage"],
                    required_node_ids=[prob.node_id] if prob.node_id else [],
                    six_part_analysis=sol["six_part_analysis"],
                    std_code=sol["std_code"],
                    is_verified=True,
                    sort_order=s_idx,
                )
            )

        # Backfill empty samples cleanly
        has_valid_samples = any(
            isinstance(s, dict) and str(s.get("input") or "").strip() and str(s.get("output") or "").strip()
            for s in (prob.samples or [])
        )
        if not has_valid_samples:
            clean_smps: list[dict[str, str]] = []
            for s in (model_samples or []):
                if not isinstance(s, dict):
                    continue
                inp = clean_html_statement(str(s.get("input") or ""), max_chars=1200)
                out = clean_html_statement(str(s.get("output") or ""), max_chars=1200)
                if inp and out:
                    clean_smps.append({"input": inp + "\n", "output": out + "\n"})
                if len(clean_smps) >= 2:
                    break
            if not clean_smps:
                clean_smps = extract_fallback_samples(item.cases)
            if clean_smps:
                prob.samples = clean_smps

        if best_ac_code and isinstance(prob.eval_spec, dict) and "std_code" in prob.eval_spec:
            prob.eval_spec = {**prob.eval_spec, "std_code": best_ac_code}

        prob.audit_status = "verified"
        prob.audited_by = AUDITED_BY_TAG
        prob.audited_at = now_utc
        prob.audit_notes = f"DeepSeek-Flash V7.1 ASan实跑全AC ({len(kept_solutions)}解/{len(item.cases)}点)"
        await db.commit()


async def load_deepseek_provider(session_factory: Any, cli_base_url: str | None) -> tuple[str, str]:
    async with session_factory() as db:
        row = (
            await db.execute(
                select(AIProvider)
                .where(
                    AIProvider.provider_type == "deepseek",
                    AIProvider.is_active.is_(True),
                )
                .order_by(AIProvider.is_default.desc(), AIProvider.updated_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

    base_url = (cli_base_url or (row.base_url if row else "") or os.environ.get("DEEPSEEK_BASE_URL") or "https://api.deepseek.com").strip()
    api_key = ((row.api_key if row else "") or os.environ.get("DEEPSEEK_API_KEY") or "").strip()
    if not api_key:
        raise RuntimeError(
            "No active DeepSeek api_key found in ai_providers (provider_type='deepseek') or DEEPSEEK_API_KEY env var"
        )
    return base_url, api_key


async def build_work_queue(
    session_factory: Any,
    testdata_root: Path,
    min_cases: int,
    limit: int,
) -> tuple[list[WorkItem], dict[str, int]]:
    async with session_factory() as db:
        rows = (
            await db.execute(
                select(Problem)
                .where(
                    Problem.competition == "oi",
                    Problem.kind == "oi_code",
                    Problem.is_archived.is_(False),
                    or_(Problem.audit_status.is_(None), Problem.audit_status == "unreviewed"),
                )
                .options(
                    selectinload(Problem.node),
                    selectinload(Problem.node_links).selectinload(ProblemKnowledgeNode.node),
                )
            )
        ).scalars().all()

    scan_stats = {
        "db_unreviewed_total": len(rows),
        "skipped_no_testdata": 0,
        "skipped_weak_cases_lt_min": 0,
        "eligible_total": 0,
        "eligible_p1_weak_nodes": 0,
        "eligible_p2_authoritative": 0,
        "eligible_p3_other": 0,
    }

    queue: list[WorkItem] = []
    for p in rows:
        cases, ok, _ = load_problem_testcases(
            testdata_path=p.testdata_path,
            config_yaml=p.config_yaml,
            eval_spec=p.eval_spec if isinstance(p.eval_spec, dict) else {},
            testdata_root=testdata_root,
        )
        if not ok or not cases:
            scan_stats["skipped_no_testdata"] += 1
            continue
        if len(cases) < min_cases:
            scan_stats["skipped_weak_cases_lt_min"] += 1
            continue

        node_codes: list[str] = []
        primary_code = p.node.code if p.node else ""
        primary_title = p.node.title if p.node else ""
        phase = int(p.node.phase) if p.node else 2
        if primary_code:
            node_codes.append(primary_code)
        for lk in p.node_links or []:
            if lk.node and lk.node.code and lk.node.code not in node_codes:
                node_codes.append(lk.node.code)

        tier = compute_priority_tier(node_codes, str(p.source_series or ""), str(p.pid or ""))
        if tier == 0:
            scan_stats["eligible_p1_weak_nodes"] += 1
        elif tier == 1:
            scan_stats["eligible_p2_authoritative"] += 1
        else:
            scan_stats["eligible_p3_other"] += 1

        queue.append(
            WorkItem(
                problem_id=str(p.id),
                tenant_id=str(p.tenant_id),
                pid=str(p.pid or ""),
                slug=str(p.slug or ""),
                title=str(p.title or ""),
                phase=phase,
                primary_node_code=primary_code,
                primary_node_title=primary_title,
                all_node_codes=node_codes,
                source_series=str(p.source_series or ""),
                difficulty_rating=int(p.difficulty_rating or 1200),
                time_limit_ms=int(p.time_limit_ms or 1000),
                memory_limit_mb=int(p.memory_limit_mb or 256),
                content_md=str(p.content_md or ""),
                samples=list(p.samples or []),
                testdata_path=p.testdata_path,
                config_yaml=p.config_yaml,
                eval_spec=dict(p.eval_spec or {}) if isinstance(p.eval_spec, dict) else {},
                cases=cases,
                priority_tier=tier,
            )
        )

    queue.sort(key=lambda w: (w.priority_tier, -len(w.cases), w.phase, w.difficulty_rating, w.pid))
    scan_stats["eligible_total"] = len(queue)
    if limit > 0:
        queue = queue[:limit]
    return queue, scan_stats


async def run_revive_pipeline(args: argparse.Namespace) -> dict[str, Any]:
    deadline = datetime.fromisoformat(args.deadline)
    if deadline.tzinfo is None:
        deadline = deadline.replace(tzinfo=BJ_TZ)

    compiler = shutil.which("g++")
    if not compiler:
        raise RuntimeError("g++ compiler not found in PATH")

    testdata_root = Path(args.testdata_dir)
    await ensure_v7_schema_columns()
    session_factory = get_session_factory()
    base_url, api_key = await load_deepseek_provider(session_factory, args.base_url)

    queue, scan_stats = await build_work_queue(
        session_factory, testdata_root, min_cases=args.min_cases, limit=args.limit
    )
    print(
        f"[revive] model={LOCKED_MODEL} deadline={deadline.isoformat()} "
        f"queue={len(queue)} (P1={scan_stats['eligible_p1_weak_nodes']}, "
        f"P2={scan_stats['eligible_p2_authoritative']}, P3={scan_stats['eligible_p3_other']}) "
        f"skipped_weak(<{args.min_cases})={scan_stats['skipped_weak_cases_lt_min']}",
        flush=True,
    )

    stats = TokenStats()
    started_at = time.monotonic()
    summary_lock = asyncio.Lock()
    db_write_lock = asyncio.Lock()
    api_sem = asyncio.Semaphore(max(1, args.api_workers))
    judge_pool = ThreadPoolExecutor(max_workers=max(1, args.judge_workers))
    loop = asyncio.get_running_loop()

    counters: dict[str, Any] = {
        "processed": 0,
        "revived": 0,
        "skipped_failed": 0,
        "skipped_deadline": 0,
        "retry_recovered": 0,
        "multi_solution_3plus": 0,
        "phase_revived": {f"P{i}": 0 for i in range(6)},
        "tier_revived": {"P1_weak": 0, "P2_auth": 0, "P3_other": 0},
        "recent_failures": [],
    }
    tier_names = {0: "P1_weak", 1: "P2_auth", 2: "P3_other"}

    def _snapshot() -> dict[str, Any]:
        return {
            "model": LOCKED_MODEL,
            "audited_by": AUDITED_BY_TAG,
            "deadline": deadline.isoformat(),
            "dry_run": bool(args.dry_run),
            "elapsed_seconds": round(time.monotonic() - started_at, 2),
            "scan_stats": scan_stats,
            "counters": counters,
            "token_stats": stats.to_dict(),
        }

    def _write_summary() -> None:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(_snapshot(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    async with httpx.AsyncClient() as http_client:
        async def _process_one(item: WorkItem) -> None:
            if datetime.now(BJ_TZ) >= deadline:
                async with summary_lock:
                    counters["skipped_deadline"] += 1
                return

            user_prompt = build_user_prompt(item)
            messages = [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt},
            ]

            async with api_sem:
                if datetime.now(BJ_TZ) >= deadline:
                    async with summary_lock:
                        counters["skipped_deadline"] += 1
                    return
                content, api_err = await call_deepseek_flash(
                    http_client,
                    base_url=base_url,
                    api_key=api_key,
                    messages=messages,
                    stats=stats,
                    deadline=deadline,
                )

            if not content:
                async with summary_lock:
                    counters["processed"] += 1
                    counters["skipped_failed"] += 1
                    if len(counters["recent_failures"]) < 30:
                        counters["recent_failures"].append({"pid": item.pid, "reason": f"api_fail: {api_err}"})
                return

            parsed = extract_json_object(content)
            raw_sols = parsed.get("solutions") if isinstance(parsed, dict) else None
            model_samples = parsed.get("samples") if isinstance(parsed, dict) else None

            kept: list[dict[str, Any]] = []
            diags: list[str] = []
            sol0_ok = False
            if isinstance(raw_sols, list) and raw_sols:
                kept, diags, sol0_ok = await loop.run_in_executor(
                    judge_pool,
                    lambda: evaluate_candidate_solutions_sync(
                        item,
                        raw_sols,
                        compiler=compiler,
                        testdata_root=testdata_root,
                        max_code_sim=args.max_code_sim,
                    ),
                )
            else:
                diags = ["invalid JSON or missing solutions[] array"]

            recovered_by_retry = False
            # 1-shot self-healing retry if primary sol[0] failed or 0 AC solutions passed
            if (not kept or not sol0_ok) and datetime.now(BJ_TZ) < deadline:
                diag_text = "\n".join(f"- {d}" for d in diags[:8]) or "- 未产出有效全 AC 解法"
                retry_msgs = [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                    {"role": "assistant", "content": content[:8000]},
                    {
                        "role": "user",
                        "content": (
                            f"上一轮真机判题与 ASan/UBSan 校验未完全通过，具体报错如下：\n{diag_text}\n\n"
                            "请针对上述精确报错修复算法边界、数据类型溢出、I/O 格式或越界问题，重新输出完整合法的 JSON 对象（包含修正后的全部 `solutions` 与 `samples`）。"
                        ),
                    },
                ]
                async with api_sem:
                    if datetime.now(BJ_TZ) < deadline:
                        r_content, _ = await call_deepseek_flash(
                            http_client,
                            base_url=base_url,
                            api_key=api_key,
                            messages=retry_msgs,
                            stats=stats,
                            deadline=deadline,
                        )
                    else:
                        r_content = None
                if r_content:
                    r_parsed = extract_json_object(r_content)
                    r_sols = r_parsed.get("solutions") if isinstance(r_parsed, dict) else None
                    if isinstance(r_sols, list) and r_sols:
                        r_kept, r_diags, _ = await loop.run_in_executor(
                            judge_pool,
                            lambda: evaluate_candidate_solutions_sync(
                                item,
                                r_sols,
                                compiler=compiler,
                                testdata_root=testdata_root,
                                max_code_sim=args.max_code_sim,
                            ),
                        )
                        if len(r_kept) > len(kept) or (r_kept and not kept):
                            kept = r_kept
                            diags = r_diags
                            model_samples = r_parsed.get("samples") or model_samples
                            recovered_by_retry = True

            if kept:
                if not args.dry_run:
                    async with db_write_lock:
                        await commit_revived_problem(session_factory, item, kept, model_samples)
                async with summary_lock:
                    counters["processed"] += 1
                    counters["revived"] += 1
                    if recovered_by_retry:
                        counters["retry_recovered"] += 1
                    if len(kept) >= 3:
                        counters["multi_solution_3plus"] += 1
                    pk = f"P{min(max(item.phase, 0), 5)}"
                    counters["phase_revived"][pk] = counters["phase_revived"].get(pk, 0) + 1
                    counters["tier_revived"][tier_names[item.priority_tier]] += 1
                    proc_n = counters["processed"]
                    rev_n = counters["revived"]
                    if proc_n % 10 == 0:
                        _write_summary()
                print(
                    f"[PASS #{rev_n}/{proc_n}] {item.pid} (T{item.priority_tier+1}/P{item.phase}/{item.primary_node_code}) "
                    f"sols={len(kept)} cases={len(item.cases)} retry={recovered_by_retry}",
                    flush=True,
                )
            else:
                async with summary_lock:
                    counters["processed"] += 1
                    counters["skipped_failed"] += 1
                    if len(counters["recent_failures"]) < 30:
                        counters["recent_failures"].append(
                            {"pid": item.pid, "reason": "; ".join(diags[:3])[:300]}
                        )
                    proc_n = counters["processed"]
                    if proc_n % 10 == 0:
                        _write_summary()
                print(
                    f"[SKIP #{proc_n}] {item.pid} (T{item.priority_tier+1}/P{item.phase}): {'; '.join(diags[:2])[:220]}",
                    flush=True,
                )

        # Dispatch tasks bounded by concurrency while checking deadline before each spawn
        active_tasks: set[asyncio.Task[None]] = set()
        max_inflight = max(1, args.api_workers) + max(1, args.judge_workers)
        for item in queue:
            if datetime.now(BJ_TZ) >= deadline:
                counters["skipped_deadline"] += 1
                break
            while len(active_tasks) >= max_inflight:
                done, active_tasks = await asyncio.wait(active_tasks, return_when=asyncio.FIRST_COMPLETED)
                for t in done:
                    t.result()
                if datetime.now(BJ_TZ) >= deadline:
                    break
            if datetime.now(BJ_TZ) >= deadline:
                counters["skipped_deadline"] += 1
                break
            active_tasks.add(asyncio.create_task(_process_one(item)))

        if active_tasks:
            await asyncio.gather(*active_tasks, return_exceptions=True)

    judge_pool.shutdown(wait=True)
    _write_summary()
    final_snap = _snapshot()
    print(json.dumps(final_snap, ensure_ascii=False, indent=2), flush=True)
    return final_snap


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="V7.1 DeepSeek-Flash Cloud Unreviewed Problem Reviver")
    ap.add_argument("--testdata-dir", default="/data/testdata", help="Root testdata directory on server.")
    ap.add_argument("--api-workers", type=int, default=10, help="Concurrent DeepSeek HTTP API workers.")
    ap.add_argument("--judge-workers", type=int, default=2, help="Concurrent local g++/ASan judge workers.")
    ap.add_argument(
        "--deadline",
        default="2026-12-30T08:47:00+08:00",
        help="Hard ISO-8601 deadline; stop dispatching new problems after this time.",
    )
    ap.add_argument("--min-cases", type=int, default=5, help="Minimum official testcase count required (skip weak <5).")
    ap.add_argument("--max-code-sim", type=float, default=0.88, help="Max allowed token similarity between AC solutions.")
    ap.add_argument("--limit", type=int, default=0, help="Optional cap on number of problems to process (0=unlimited).")
    ap.add_argument("--base-url", default=None, help="Optional override for DeepSeek API base_url.")
    ap.add_argument("--out", default="/tmp/v7_deepseek_revive_summary.json", help="Summary JSON output path.")
    ap.add_argument("--dry-run", action="store_true", help="Run API + real judge without committing to DB.")
    return ap.parse_args()


def main() -> None:
    args = parse_args()
    asyncio.run(run_revive_pipeline(args))


if __name__ == "__main__":
    main()
