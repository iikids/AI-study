"""V7 Stage 3 Dual-Agent Coding Batch Local Hard Verification Gate.

Enforces all 4 hard gates on every problem in a Stage 3 coding batch JSON before
allowing import via `v7_import_verified_batch.py --mode import-coding`:

  Gate A (Statement Quality):
    - Chinese title (>= 2 CJK chars), complete Chinese `content_md` with
      题目描述 / 输入格式 / 输出格式 / 数据范围 sections, >= 2 non-empty samples,
      0 raw HTML tags, 0 untranslated multi-sentence English paragraphs.
  Gate B (True Multi-Solution Diversity + 6-Part Editorial + Anti-Clone):
    - >= 3 solutions (at least 2 full-score `AC` solutions + optional `partial`
      brute/subtask solutions; configurable via `--min-solutions`),
    - Distinct `approach_name`s & complete 6-part analysis
      (`题意拆解`/`直观想法`/`解题思路`/`避坑提醒`/`参考代码(或代码注释)`/`做题口诀`),
    - Comment- & boilerplate-stripped C++ token similarity between ANY two
      `std_code` implementations MUST be <= 0.88 (blocks disguised clones!).
  Gate C (Compact Multi-Subtask Testdata <= 250 KB):
    - Executes Python `testdata_generator` (or validates inline `subtasks`/`testcases`)
      producing >= 10 cases, builds Hydro `config.yaml` + `.in`/`.out` and compresses
      into `ZIP_DEFLATED(level=9)` `testdata.zip` strictly <= 250 KB.
  Gate D (Real-Machine `g++ -O2 -std=c++17` + ASan/UBSan Cross-Verification):
    - Compiles ALL solutions with `g++ -O2 -std=c++17`,
    - Runs ASan/UBSan (`-fsanitize=address,undefined`, with `-D_GLIBCXX_DEBUG` fallback
      on toolchains lacking `libasan`) on small cases + samples for every `AC` solution,
    - Requires ALL `AC` solutions to match 100% (token-normalized) on EVERY generated
      testcase AND EVERY problem sample without TLE/RE/WA,
    - Requires ALL `partial` solutions to compile cleanly and pass 100% of their
      declared `expected_subtasks` (defaulting to Subtask 1).

Usage:
    python scripts/v7_verify_coding_batch.py \\
        --input packages/shared-specs/v7/batches/pub_001.json \\
        --zip-out-dir /tmp/v7_zips --out verify_report.json
"""
from __future__ import annotations

import argparse
import contextlib
import difflib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@contextlib.contextmanager
def _safe_temp_dir(prefix: str = "v7_tmp_") -> Iterator[Path]:
    """Create a temp directory whose cleanup survives transient Windows WinError 5/32 locks."""
    tmp = tempfile.mkdtemp(prefix=prefix)
    try:
        yield Path(tmp)
    finally:
        for delay in (0.0, 0.05, 0.15, 0.35):
            if delay:
                time.sleep(delay)
            try:
                shutil.rmtree(tmp)
                break
            except OSError:
                continue
        else:
            shutil.rmtree(tmp, ignore_errors=True)

try:
    import yaml  # type: ignore[import-untyped]
except ImportError:  # pragma: no cover - bare system Python fallback
    yaml = None

# Ensure apps/api & apps/api/scripts are importable when available
_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SCRIPT_DIR.parent
for _cand in (_REPO_ROOT / "apps" / "api", _REPO_ROOT / "apps" / "api" / "scripts", Path("/app"), Path("/app/scripts")):
    if _cand.exists() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

try:
    from v7_audit_existing_problems import (  # noqa: E402
        AuditTestCase,
        _compile_cpp,
        token_normalize_match,
        verify_cpp_solution,
    )
    from v7_import_verified_batch import (  # noqa: E402
        _distribute_scores,
        load_input_items,
    )

    from app.services.hydro_parser import _safe_slug  # noqa: E402
except ImportError:  # pragma: no cover - zero-dependency stdlib fallback
    _SAFE_SLUG_RE = re.compile(r"[^a-zA-Z0-9_-]+")

    def _safe_slug(raw: str) -> str:
        cleaned = _SAFE_SLUG_RE.sub("-", raw.strip().lower()).strip("-")
        return cleaned[:80] or "problem"

    def _distribute_scores(total: int, count: int) -> list[int]:
        if count <= 0:
            return []
        base, rem = divmod(total, count)
        return [base + (1 if i < rem else 0) for i in range(count)]

    def load_input_items(inputs: list[Path]) -> list[dict[str, Any]]:
        files: list[Path] = []
        for p in inputs:
            if p.is_dir():
                files.extend(sorted(f for f in p.rglob("*.json") if f.is_file()))
                files.extend(sorted(f for f in p.rglob("*.jsonl") if f.is_file()))
            elif p.is_file():
                files.append(p)
            else:
                raise FileNotFoundError(f"Input path does not exist: {p}")

        items: list[dict[str, Any]] = []
        for f in files:
            text = f.read_text(encoding="utf-8").strip()
            if not text:
                continue
            if f.suffix.lower() == ".jsonl":
                for ln in text.splitlines():
                    ln = ln.strip()
                    if ln:
                        obj = json.loads(ln)
                        if isinstance(obj, dict):
                            items.append(obj)
                continue
            raw = json.loads(text)
            if isinstance(raw, list):
                items.extend(x for x in raw if isinstance(x, dict))
            elif isinstance(raw, dict):
                for k in ("items", "problems", "records", "papers", "titles", "data"):
                    val = raw.get(k)
                    if isinstance(val, list):
                        items.extend(x for x in val if isinstance(x, dict))
                        break
                else:
                    items.append(raw)
        return items

    @dataclass
    class AuditTestCase:  # type: ignore[no-redef]
        case_id: str
        subtask_id: int
        input_text: str
        expected_output: str
        input_name: str = ""

    @dataclass
    class SolutionVerifyResult:
        verdict: str
        passed_cases: int = 0
        total_cases: int = 0
        passed_subtasks: list[int] = field(default_factory=list)
        total_subtasks: list[int] = field(default_factory=list)
        failed_case_id: str | None = None
        reason: str = ""
        compile_output: str = ""
        asan_mode: str = "none"

    def token_normalize_match(actual: str, expected: str) -> bool:
        return actual.split() == expected.split()

    def _compile_cpp(
        compiler: str,
        src_path: Path,
        bin_path: Path,
        *,
        asan: bool = False,
        compile_timeout_s: float = 20.0,
    ) -> tuple[bool, str, str]:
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
                proc = subprocess.run(
                    cmd, capture_output=True, text=True, timeout=compile_timeout_s, check=False
                )
            except subprocess.TimeoutExpired:
                return False, f"Compilation timed out after {compile_timeout_s}s", "o2"
            out = ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip()
            return proc.returncode == 0, out[:4000], "o2"

        asan_variants = [
            ("asan_ubsan", ["-O1", "-g", "-Wall", "-Wextra", "-fsanitize=address,undefined", "-fno-omit-frame-pointer"]),
            ("glibcxx_debug", ["-O1", "-g", "-Wall", "-Wextra", "-D_GLIBCXX_DEBUG", "-fno-omit-frame-pointer"]),
        ]
        last_out = ""
        for mode_name, flags in asan_variants:
            cmd = [compiler, "-std=c++17", *flags, "-fdiagnostics-color=never", "-o", str(bin_path), str(src_path)]
            try:
                proc = subprocess.run(
                    cmd, capture_output=True, text=True, timeout=compile_timeout_s, check=False
                )
            except subprocess.TimeoutExpired:
                return False, f"ASan compilation timed out after {compile_timeout_s}s", mode_name
            out = ((proc.stderr or "") + "\n" + (proc.stdout or "")).strip()
            last_out = out
            if proc.returncode == 0:
                return True, out[:4000], mode_name
            low = out.lower()
            if mode_name == "asan_ubsan" and any(
                tok in low for tok in ("cannot find -lasan", "libasan", "unrecognized command-line option", "cannot find -lubsan")
            ):
                continue
            return False, out[:4000], mode_name
        return False, last_out[:4000], "asan_failed"

    def verify_cpp_solution(
        *,
        std_code: str,
        cases: list[AuditTestCase],
        time_limit_ms: int = 1000,
        compiler: str | None = None,
        run_asan_on_small: bool = False,
        small_cases_override: list[AuditTestCase] | None = None,
    ) -> SolutionVerifyResult:
        if not std_code or not std_code.strip():
            return SolutionVerifyResult(verdict="CE", total_cases=len(cases), reason="empty std_code")
        if not cases:
            return SolutionVerifyResult(verdict="SE", total_cases=0, reason="no testcases")

        gpp = compiler or shutil.which("g++")
        if not gpp:
            return SolutionVerifyResult(verdict="SE", total_cases=len(cases), reason="g++ compiler not found in PATH")

        all_subtasks = sorted({c.subtask_id for c in cases})
        per_case_timeout = max(2.0, (int(time_limit_ms or 1000) / 1000.0) * 1.5)
        exe_suffix = ".exe" if os.name == "nt" else ""

        with _safe_temp_dir(prefix="v7_verify_") as tmp_dir:
            src_path = tmp_dir / "main.cpp"
            bin_path = tmp_dir / f"main{exe_suffix}"
            src_path.write_text(std_code, encoding="utf-8", newline="\n")

            asan_mode = "none"
            if run_asan_on_small:
                asan_bin = tmp_dir / f"main_asan{exe_suffix}"
                ok_a, out_a, asan_mode = _compile_cpp(gpp, src_path, asan_bin, asan=True)
                if not ok_a:
                    return SolutionVerifyResult(
                        verdict="CE",
                        total_cases=len(cases),
                        total_subtasks=all_subtasks,
                        reason=f"ASan compile failed ({asan_mode}): {out_a[:300]}",
                        compile_output=out_a,
                        asan_mode=asan_mode,
                    )
                small_pool = (
                    small_cases_override
                    if small_cases_override is not None
                    else [c for c in cases if len(c.input_text) <= 8192][:5]
                )
                asan_env = dict(os.environ)
                asan_env["ASAN_OPTIONS"] = "detect_leaks=0:halt_on_error=1:color=never"
                asan_env["UBSAN_OPTIONS"] = "print_stacktrace=1:halt_on_error=1:color=never"
                for sc in small_pool:
                    try:
                        proc_a = subprocess.run(
                            [str(asan_bin)],
                            input=sc.input_text,
                            capture_output=True,
                            text=True,
                            timeout=max(per_case_timeout * 2.0, 4.0),
                            cwd=str(tmp_dir),
                            env=asan_env,
                            check=False,
                        )
                    except subprocess.TimeoutExpired:
                        return SolutionVerifyResult(
                            verdict="TLE",
                            total_cases=len(cases),
                            total_subtasks=all_subtasks,
                            failed_case_id=sc.case_id,
                            reason=f"ASan run TLE on {sc.case_id}",
                            asan_mode=asan_mode,
                        )
                    if proc_a.returncode != 0:
                        return SolutionVerifyResult(
                            verdict="RE",
                            total_cases=len(cases),
                            total_subtasks=all_subtasks,
                            failed_case_id=sc.case_id,
                            reason=f"ASan/UBSan RE on {sc.case_id} (exit={proc_a.returncode}): {(proc_a.stderr or '')[:300]}",
                            asan_mode=asan_mode,
                        )
                    if sc.expected_output and not token_normalize_match(proc_a.stdout, sc.expected_output):
                        return SolutionVerifyResult(
                            verdict="WA",
                            total_cases=len(cases),
                            total_subtasks=all_subtasks,
                            failed_case_id=sc.case_id,
                            reason=f"ASan output mismatch on {sc.case_id}",
                            asan_mode=asan_mode,
                        )

            ok_c, comp_out, _ = _compile_cpp(gpp, src_path, bin_path, asan=False)
            if not ok_c:
                return SolutionVerifyResult(
                    verdict="CE",
                    total_cases=len(cases),
                    total_subtasks=all_subtasks,
                    reason=f"Compile Error: {comp_out[:300]}",
                    compile_output=comp_out,
                    asan_mode=asan_mode,
                )

            passed = 0
            subtask_ok: dict[int, bool] = {sid: True for sid in all_subtasks}
            first_fail_verdict: str | None = None
            first_fail_case: str | None = None
            first_fail_reason = ""

            for tc in cases:
                try:
                    proc = subprocess.run(
                        [str(bin_path)],
                        input=tc.input_text,
                        capture_output=True,
                        text=True,
                        timeout=per_case_timeout,
                        cwd=str(tmp_dir),
                        check=False,
                    )
                except subprocess.TimeoutExpired:
                    subtask_ok[tc.subtask_id] = False
                    if first_fail_verdict is None:
                        first_fail_verdict = "TLE"
                        first_fail_case = tc.case_id
                        first_fail_reason = f"TLE on {tc.case_id} ({tc.input_name}) > {per_case_timeout:.2f}s"
                    continue

                if proc.returncode != 0:
                    subtask_ok[tc.subtask_id] = False
                    if first_fail_verdict is None:
                        first_fail_verdict = "RE"
                        first_fail_case = tc.case_id
                        first_fail_reason = (
                            f"RE on {tc.case_id} (exit={proc.returncode}): {(proc.stderr or '')[:180]}"
                        )
                    continue

                if not token_normalize_match(proc.stdout, tc.expected_output):
                    subtask_ok[tc.subtask_id] = False
                    if first_fail_verdict is None:
                        exp_prev = " ".join(tc.expected_output.split()[:8])[:80]
                        act_prev = " ".join(proc.stdout.split()[:8])[:80]
                        first_fail_verdict = "WA"
                        first_fail_case = tc.case_id
                        first_fail_reason = (
                            f"WA on {tc.case_id} ({tc.input_name}): expected '{exp_prev}', got '{act_prev}'"
                        )
                    continue

                passed += 1

            passed_subtasks = sorted(sid for sid, ok in subtask_ok.items() if ok)
            if first_fail_verdict is None:
                return SolutionVerifyResult(
                    verdict="AC",
                    passed_cases=passed,
                    total_cases=len(cases),
                    passed_subtasks=passed_subtasks,
                    total_subtasks=all_subtasks,
                    compile_output=comp_out,
                    asan_mode=asan_mode,
                )
            return SolutionVerifyResult(
                verdict=first_fail_verdict,
                passed_cases=passed,
                total_cases=len(cases),
                passed_subtasks=passed_subtasks,
                total_subtasks=all_subtasks,
                failed_case_id=first_fail_case,
                reason=first_fail_reason,
                compile_output=comp_out,
                asan_mode=asan_mode,
            )


def _dump_config_yaml(
    time_limit_ms: int,
    memory_limit_mb: int,
    cfg_subtasks: list[dict[str, Any]],
) -> str:
    """Serialize Hydro `config.yaml`, falling back cleanly to pure stdlib when PyYAML is absent."""
    if yaml is not None:
        return yaml.safe_dump(
            {
                "type": "default",
                "time": f"{time_limit_ms}ms",
                "memory": f"{memory_limit_mb}m",
                "subtasks": cfg_subtasks,
            },
            sort_keys=False,
            allow_unicode=True,
        )
    lines: list[str] = [
        "type: default",
        f"time: {int(time_limit_ms)}ms",
        f"memory: {int(memory_limit_mb)}m",
        "subtasks:",
    ]
    for st in cfg_subtasks:
        lines.append(f"  - id: {int(st['id'])}")
        lines.append(f"    type: {st['type']}")
        lines.append(f"    score: {int(st['score'])}")
        lines.append("    cases:")
        for c in st["cases"]:
            lines.append(f"      - input: {c['input']}")
            lines.append(f"        output: {c['output']}")
    return "\n".join(lines) + "\n"

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_RAW_HTML_RE = re.compile(
    r"<\s*/?\s*(?:p|div|span|br|table|thead|tbody|tr|td|th|pre|code|ul|ol|li|h[1-6]|script|style|img|a)\b[^>]*>|&nbsp;|&lt;|&gt;",
    re.IGNORECASE,
)
_FENCED_CODE_RE = re.compile(r"```[\s\S]*?```")
_EN_WORD_RE = re.compile(r"\b[A-Za-z]{2,}\b")

# Comment & C++ boilerplate stripping for authentic anti-clone token similarity
_CPP_COMMENT_RE = re.compile(r"//[^\n]*|/\*[\s\S]*?\*/")
_CPP_BOILERPLATE_LINE_RE = re.compile(
    r"^\s*(?:#\s*(?:include|pragma|define\s+endl)\b|using\s+namespace\s+std\s*;|ios::sync_with_stdio|ios_base::sync_with_stdio|cin\.tie\s*\(|cout\.tie\s*\()",
    re.IGNORECASE,
)
_CPP_TOKEN_RE = re.compile(
    r"[A-Za-z_][A-Za-z0-9_]*|\d+(?:\.\d+)?|<<=|>>=|<=|>=|==|!=|&&|\|\||::|->|\+\+|--|<<|>>|\+=|-=|\*=|/=|%=|&=|\|=|\^=|[^\s]"
)

_REQUIRED_SECTIONS: list[tuple[str, re.Pattern[str]]] = [
    ("题目描述", re.compile(r"题目描述|题意|题目背景|问题描述")),
    ("输入格式", re.compile(r"输入格式|输入描述|输入说明|输入数据")),
    ("输出格式", re.compile(r"输出格式|输出描述|输出说明|输出数据")),
    ("数据范围", re.compile(r"数据范围|数据规模|约定|子任务|Subtask|提示|约束", re.IGNORECASE)),
]


def strip_cpp_to_tokens(code: str) -> list[str]:
    """Strip C++ comments and standard OI I/O boilerplate, then return lexical tokens."""
    no_comments = _CPP_COMMENT_RE.sub(" ", code or "")
    kept_lines = [
        ln for ln in no_comments.splitlines() if ln.strip() and not _CPP_BOILERPLATE_LINE_RE.match(ln)
    ]
    return _CPP_TOKEN_RE.findall("\n".join(kept_lines))


def compute_cpp_token_similarity(code_a: str, code_b: str) -> float:
    """Compute comment- & boilerplate-stripped C++ token similarity in [0.0, 1.0]."""
    toks_a = strip_cpp_to_tokens(code_a)
    toks_b = strip_cpp_to_tokens(code_b)
    if not toks_a and not toks_b:
        return 1.0
    if not toks_a or not toks_b:
        return 0.0
    return round(difflib.SequenceMatcher(None, toks_a, toks_b, autojunk=False).ratio(), 4)


def check_statement_quality(item: dict[str, Any]) -> list[str]:
    """Gate A: Chinese statement completeness, >=2 samples, 0 raw HTML, 0 English paragraphs."""
    errors: list[str] = []
    title = str(item.get("title") or "").strip()
    if len(_CJK_RE.findall(title)) < 2:
        errors.append(f"title must be Chinese (>=2 CJK chars), got '{title}'")
    if _RAW_HTML_RE.search(title):
        errors.append("title contains raw HTML tags")

    md = str(item.get("content_md") or "").strip()
    if len(md) < 80 or len(_CJK_RE.findall(md)) < 25:
        errors.append("content_md too short or insufficient Chinese description")
    if _RAW_HTML_RE.search(md):
        errors.append("content_md contains raw HTML tags or entities (&nbsp;/&lt;/&gt;)")

    for sec_name, pat in _REQUIRED_SECTIONS:
        if not pat.search(md):
            errors.append(f"content_md missing required section '{sec_name}'")

    # Check for untranslated multi-sentence English paragraphs outside fenced code blocks
    prose = _FENCED_CODE_RE.sub("", md)
    for para in re.split(r"\n\s*\n", prose):
        p = para.strip()
        if not p:
            continue
        en_words = _EN_WORD_RE.findall(p)
        cjk_chars = _CJK_RE.findall(p)
        if len(en_words) >= 25 and len(cjk_chars) <= 3:
            errors.append(f"content_md contains untranslated English paragraph: '{p[:70]}...'")
            break

    samples = item.get("samples")
    valid_samples = [
        s
        for s in (samples if isinstance(samples, list) else [])
        if isinstance(s, dict) and str(s.get("input") or "").strip() and str(s.get("output") or "").strip()
    ]
    if len(valid_samples) < 2:
        errors.append(f"requires >= 2 non-empty samples, found {len(valid_samples)}")

    return errors


def _extract_six_parts(sol: dict[str, Any]) -> dict[str, Any]:
    raw = sol.get("six_part_analysis")
    if not isinstance(raw, dict):
        raw = {}
    pitfalls = raw.get("pitfalls") or raw.get("避坑提醒")
    if isinstance(pitfalls, str):
        pitfalls_list = [ln.strip("- •").strip() for ln in pitfalls.splitlines() if ln.strip()]
    elif isinstance(pitfalls, list):
        pitfalls_list = [str(x).strip() for x in pitfalls if str(x).strip()]
    else:
        pitfalls_list = []

    return {
        "题意拆解": str(
            raw.get("problem_breakdown") or raw.get("breakdown") or raw.get("题意拆解") or ""
        ).strip(),
        "直观想法": str(
            raw.get("brute_force_bottleneck")
            or raw.get("naive_bottleneck")
            or raw.get("naive_idea")
            or raw.get("直观想法")
            or ""
        ).strip(),
        "解题思路": str(
            raw.get("core_insight_walkthrough")
            or raw.get("core_derivation")
            or raw.get("解题思路")
            or ""
        ).strip(),
        "避坑提醒": pitfalls_list,
        "参考代码": str(
            raw.get("annotated_code_notes")
            or raw.get("code_walkthrough")
            or raw.get("参考代码")
            or sol.get("std_code")
            or ""
        ).strip(),
        "做题口诀": str(raw.get("pattern_mantra") or raw.get("做题口诀") or "").strip(),
    }


def check_solutions_structure_and_diversity(
    item: dict[str, Any],
    *,
    min_solutions: int = 3,
    min_ac_solutions: int = 2,
    max_code_sim: float = 0.88,
) -> tuple[list[str], list[dict[str, Any]]]:
    """Gate B: >=3 distinct solutions (>=2 AC), full 6-part editorial, token similarity <= 0.88."""
    errors: list[str] = []
    sim_pairs: list[dict[str, Any]] = []

    sols = item.get("solutions")
    if not isinstance(sols, list) or len(sols) < min_solutions:
        cnt = len(sols) if isinstance(sols, list) else 0
        errors.append(f"requires >= {min_solutions} solutions, found {cnt}")
        return errors, sim_pairs

    ac_cnt = 0
    seen_names: set[str] = set()
    codes: list[tuple[str, str]] = []

    for idx, sol in enumerate(sols):
        if not isinstance(sol, dict):
            errors.append(f"solution #{idx + 1} is not a dict")
            continue
        name = str(sol.get("approach_name") or "").strip()
        if not name:
            errors.append(f"solution #{idx + 1} missing approach_name")
            name = f"解法{idx + 1}"
        elif name.lower() in seen_names:
            errors.append(f"duplicate approach_name '{name}'")
        seen_names.add(name.lower())

        code = str(sol.get("std_code") or "").strip()
        if not code:
            errors.append(f"solution '{name}' has empty std_code")
        codes.append((name, code))

        exp_v = str(sol.get("expected_verdict") or "AC").strip().lower()
        if exp_v != "partial":
            ac_cnt += 1

        six = _extract_six_parts(sol)
        for part_k, part_v in six.items():
            if not part_v:
                errors.append(f"solution '{name}' missing 6-part section '{part_k}'")

    if ac_cnt < min_ac_solutions:
        errors.append(f"requires >= {min_ac_solutions} full-AC solutions, found {ac_cnt}")

    # Pairwise comment-stripped C++ token similarity check (reject fake clones > max_code_sim!)
    for i in range(len(codes)):
        for j in range(i + 1, len(codes)):
            name_i, code_i = codes[i]
            name_j, code_j = codes[j]
            if not code_i or not code_j:
                continue
            sim = compute_cpp_token_similarity(code_i, code_j)
            sim_pairs.append({"pair": [name_i, name_j], "similarity": sim})
            if sim > max_code_sim:
                errors.append(
                    f"fake multi-solution clone detected: '{name_i}' vs '{name_j}' "
                    f"token similarity {sim:.3f} > {max_code_sim:.2f}"
                )

    return errors, sim_pairs


def verify_single_coding_problem(
    item: dict[str, Any],
    *,
    min_solutions: int = 3,
    min_ac_solutions: int = 2,
    min_cases: int = 10,
    max_zip_kb: int = 250,
    max_code_sim: float = 0.88,
    zip_out_dir: Path | None = None,
    compiler: str | None = None,
) -> dict[str, Any]:
    """Run all 4 hard gates on one Stage 3 coding problem."""
    slug = _safe_slug(str(item.get("slug") or item.get("pid") or item.get("code") or item.get("title") or "prob"))
    pid = str(item.get("pid") or item.get("code") or slug).strip()

    errors: list[str] = []
    # Gate A: Statement & Samples
    errors.extend(check_statement_quality(item))

    # Gate B: Multi-solution structure, 6-part editorial & anti-clone token similarity
    sol_errs, sim_pairs = check_solutions_structure_and_diversity(
        item,
        min_solutions=min_solutions,
        min_ac_solutions=min_ac_solutions,
        max_code_sim=max_code_sim,
    )
    errors.extend(sol_errs)

    if errors:
        return {
            "ok": False,
            "pid": pid,
            "slug": slug,
            "stage": "static_gates",
            "errors": errors,
            "similarity_pairs": sim_pairs,
        }

    # Gate C + D: Generate multi-Subtask testdata, verify <=250KB ZIP, compile & cross-check ALL solutions!
    gpp = compiler or shutil.which("g++")
    if not gpp:
        return {
            "ok": False,
            "pid": pid,
            "slug": slug,
            "stage": "environment",
            "errors": ["g++ compiler not found in PATH"],
            "similarity_pairs": sim_pairs,
        }

    solutions: list[dict[str, Any]] = list(item["solutions"])
    ac_sols = [s for s in solutions if str(s.get("expected_verdict") or "AC").strip().lower() != "partial"]
    primary_code = str(ac_sols[0]["std_code"])
    time_limit_ms = int(item.get("time_limit_ms") or 1000)
    memory_limit_mb = int(item.get("memory_limit_mb") or 256)
    max_zip_bytes = max(16, int(max_zip_kb)) * 1024

    with _safe_temp_dir(prefix="v7_gate_") as tmp_dir:
        exe_suffix = ".exe" if os.name == "nt" else ""
        prim_src = tmp_dir / "primary.cpp"
        prim_bin = tmp_dir / f"primary{exe_suffix}"
        prim_src.write_text(primary_code, encoding="utf-8", newline="\n")
        ok_p, comp_p, _ = _compile_cpp(gpp, prim_src, prim_bin, asan=False)
        if not ok_p:
            return {
                "ok": False,
                "pid": pid,
                "slug": slug,
                "stage": "compile_primary",
                "errors": [f"primary AC solution '{ac_sols[0].get('approach_name')}' CE: {comp_p[:300]}"],
                "similarity_pairs": sim_pairs,
            }

        # Stage inputs from Python testdata_generator or inline subtasks/testcases
        staged: list[tuple[int, str, str, str | None]] = []
        subtask_meta: dict[int, dict[str, Any]] = {}
        gen_code = str(item.get("testdata_generator") or "").strip()
        raw_subtasks = item.get("subtasks")
        raw_tcs = item.get("testcases") or (item.get("eval_spec") or {}).get("testcases")

        if gen_code:
            gen_path = tmp_dir / "gen.py"
            gen_path.write_text(gen_code, encoding="utf-8", newline="\n")
            if isinstance(raw_subtasks, list) and raw_subtasks:
                c_seq = 0
                for st_idx, st in enumerate(raw_subtasks, start=1):
                    if not isinstance(st, dict):
                        continue
                    sid = int(st.get("id") or st_idx)
                    subtask_meta[sid] = {
                        "score": int(st.get("score") or 0),
                        "type": str(st.get("type") or "min"),
                    }
                    st_cases = st.get("cases") or st.get("generator_cases") or []
                    if isinstance(st_cases, int):
                        st_cases = [{"seed": c_seq + i + 1} for i in range(st_cases)]
                    for gc in st_cases:
                        c_seq += 1
                        cli_args = (
                            [str(a) for a in gc.get("args", [])]
                            if isinstance(gc, dict) and gc.get("args")
                            else [str(gc.get("seed", c_seq) if isinstance(gc, dict) else gc)]
                        )
                        try:
                            gp = subprocess.run(
                                [sys.executable, str(gen_path), *cli_args],
                                capture_output=True,
                                text=True,
                                timeout=15.0,
                                cwd=str(tmp_dir),
                                check=False,
                            )
                        except subprocess.TimeoutExpired:
                            return {
                                "ok": False,
                                "pid": pid,
                                "slug": slug,
                                "stage": "generator",
                                "errors": [f"testdata_generator TLE on case #{c_seq}"],
                                "similarity_pairs": sim_pairs,
                            }
                        if gp.returncode != 0 or not gp.stdout.strip():
                            return {
                                "ok": False,
                                "pid": pid,
                                "slug": slug,
                                "stage": "generator",
                                "errors": [f"testdata_generator failed on case #{c_seq}: {(gp.stderr or 'empty stdout')[:250]}"],
                                "similarity_pairs": sim_pairs,
                            }
                        staged.append((sid, f"{c_seq}", gp.stdout, None))
            else:
                case_cnt = max(min_cases, min(int(item.get("case_count") or min_cases), 30))
                for c_seq in range(1, case_cnt + 1):
                    try:
                        gp = subprocess.run(
                            [sys.executable, str(gen_path), str(c_seq)],
                            capture_output=True,
                            text=True,
                            timeout=15.0,
                            cwd=str(tmp_dir),
                            check=False,
                        )
                    except subprocess.TimeoutExpired:
                        return {
                            "ok": False,
                            "pid": pid,
                            "slug": slug,
                            "stage": "generator",
                            "errors": [f"testdata_generator TLE on case #{c_seq}"],
                            "similarity_pairs": sim_pairs,
                        }
                    if gp.returncode != 0 or not gp.stdout.strip():
                        return {
                            "ok": False,
                            "pid": pid,
                            "slug": slug,
                            "stage": "generator",
                            "errors": [f"testdata_generator failed on case #{c_seq}: {(gp.stderr or 'empty stdout')[:250]}"],
                            "similarity_pairs": sim_pairs,
                        }
                    # Default split into 2 subtasks (small first 40%, full remaining 60%)
                    sid = 1 if c_seq <= max(2, case_cnt // 3) else 2
                    staged.append((sid, f"{c_seq}", gp.stdout, None))
        elif isinstance(raw_subtasks, list) and raw_subtasks:
            c_seq = 0
            for st_idx, st in enumerate(raw_subtasks, start=1):
                if not isinstance(st, dict):
                    continue
                sid = int(st.get("id") or st_idx)
                subtask_meta[sid] = {
                    "score": int(st.get("score") or 0),
                    "type": str(st.get("type") or "min"),
                }
                for tc in st.get("cases") or []:
                    if isinstance(tc, dict):
                        c_seq += 1
                        exp = tc.get("expected_output") if tc.get("expected_output") is not None else tc.get("output")
                        staged.append((sid, f"{c_seq}", str(tc.get("input") or ""), str(exp) if exp is not None else None))
        elif isinstance(raw_tcs, list) and raw_tcs:
            for c_seq, tc in enumerate(raw_tcs, start=1):
                if isinstance(tc, dict):
                    sid = int(tc.get("subtask_id") or 1)
                    exp = tc.get("expected_output") if tc.get("expected_output") is not None else tc.get("output")
                    staged.append((sid, f"{c_seq}", str(tc.get("input") or ""), str(exp) if exp is not None else None))

        if len(staged) < min_cases:
            return {
                "ok": False,
                "pid": pid,
                "slug": slug,
                "stage": "testdata_count",
                "errors": [f"requires >= {min_cases} testcases, got {len(staged)}"],
                "similarity_pairs": sim_pairs,
            }

        # Run primary AC solution on every case to produce authoritative outputs (or verify supplied outputs)
        per_timeout = max(2.0, (time_limit_ms / 1000.0) * 1.5)
        final_cases: list[AuditTestCase] = []
        case_files: dict[str, str] = {}
        subtask_case_names: dict[int, list[tuple[str, str]]] = {}

        for sid, stem, in_t, exp_t in staged:
            try:
                rp = subprocess.run(
                    [str(prim_bin)],
                    input=in_t,
                    capture_output=True,
                    text=True,
                    timeout=per_timeout,
                    cwd=str(tmp_dir),
                    check=False,
                )
            except subprocess.TimeoutExpired:
                return {
                    "ok": False,
                    "pid": pid,
                    "slug": slug,
                    "stage": "primary_run",
                    "errors": [f"primary AC solution TLE on case {stem}"],
                    "similarity_pairs": sim_pairs,
                }
            if rp.returncode != 0:
                return {
                    "ok": False,
                    "pid": pid,
                    "slug": slug,
                    "stage": "primary_run",
                    "errors": [f"primary AC solution RE on case {stem}: {(rp.stderr or '')[:200]}"],
                    "similarity_pairs": sim_pairs,
                }
            if exp_t is not None and not token_normalize_match(rp.stdout, exp_t):
                return {
                    "ok": False,
                    "pid": pid,
                    "slug": slug,
                    "stage": "primary_run",
                    "errors": [f"primary AC solution disagrees with supplied expected_output on case {stem}"],
                    "similarity_pairs": sim_pairs,
                }
            out_t = exp_t if exp_t is not None else rp.stdout
            case_files[f"{stem}.in"] = in_t
            case_files[f"{stem}.out"] = out_t
            subtask_case_names.setdefault(sid, []).append((f"{stem}.in", f"{stem}.out"))
            final_cases.append(
                AuditTestCase(
                    case_id=f"s{sid}_{stem}",
                    subtask_id=sid,
                    input_text=in_t,
                    expected_output=out_t,
                    input_name=f"{stem}.in",
                )
            )

        # Build compact Hydro ZIP_DEFLATED(level=9) and enforce <= 250 KB cap
        sids = sorted(subtask_case_names.keys())
        declared_sum = sum(int(subtask_meta.get(sid, {}).get("score") or 0) for sid in sids)
        default_scores = _distribute_scores(100, len(sids))
        cfg_subtasks = [
            {
                "id": sid,
                "type": str(subtask_meta.get(sid, {}).get("type") or ("sum" if len(sids) == 1 else "min")),
                "score": (
                    int(subtask_meta[sid]["score"])
                    if declared_sum == 100 and subtask_meta.get(sid, {}).get("score", 0) > 0
                    else default_scores[i]
                ),
                "cases": [{"input": inf, "output": outf} for inf, outf in subtask_case_names[sid]],
            }
            for i, sid in enumerate(sids)
        ]
        config_yaml = _dump_config_yaml(time_limit_ms, memory_limit_mb, cfg_subtasks)
        zip_path = tmp_dir / "testdata.zip"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            zf.writestr("config.yaml", config_yaml.encode("utf-8"))
            for fn, txt in case_files.items():
                zf.writestr(fn, txt.encode("utf-8"))
        zip_bytes = zip_path.read_bytes()
        if len(zip_bytes) > max_zip_bytes:
            return {
                "ok": False,
                "pid": pid,
                "slug": slug,
                "stage": "zip_size_cap",
                "zip_bytes": len(zip_bytes),
                "errors": [
                    f"testdata.zip size {len(zip_bytes)} bytes exceeds {max_zip_bytes} bytes ({max_zip_kb} KB) limit"
                ],
                "similarity_pairs": sim_pairs,
            }

        # Build sample testcases + small cases for ASan/UBSan verification
        sample_cases: list[AuditTestCase] = [
            AuditTestCase(
                case_id=f"sample_{idx}",
                subtask_id=0,
                input_text=str(s["input"]),
                expected_output=str(s["output"]),
                input_name=f"sample_{idx}.in",
            )
            for idx, s in enumerate(item["samples"], start=1)
            if isinstance(s, dict) and str(s.get("input") or "").strip() and str(s.get("output") or "").strip()
        ]
        small_asan_pool = [*sample_cases, *[c for c in final_cases if len(c.input_text) <= 8192][:4]]

        # Cross-verify EVERY solution against ALL testcases + problem samples!
        sol_reports: list[dict[str, Any]] = []
        verify_errors: list[str] = []
        asan_mode = "none"

        for sol in solutions:
            name = str(sol.get("approach_name") or "").strip()
            code = str(sol.get("std_code") or "")
            exp_v = str(sol.get("expected_verdict") or "AC").strip().lower()
            is_ac = exp_v != "partial"
            exp_subtasks = [int(x) for x in (sol.get("expected_subtasks") or []) if str(x).isdigit()]
            if not is_ac and not exp_subtasks:
                exp_subtasks = [sids[0]]

            all_run_cases = [*sample_cases, *final_cases] if is_ac else final_cases
            res = verify_cpp_solution(
                std_code=code,
                cases=all_run_cases,
                time_limit_ms=time_limit_ms,
                compiler=gpp,
                run_asan_on_small=is_ac,
                small_cases_override=small_asan_pool if is_ac else None,
            )
            if is_ac and res.asan_mode != "none":
                asan_mode = res.asan_mode

            if is_ac:
                ok_sol = res.verdict == "AC"
                err_msg = "" if ok_sol else f"AC solution '{name}' failed ({res.verdict}): {res.reason}"
            else:
                if res.verdict == "CE":
                    ok_sol = False
                    err_msg = f"partial solution '{name}' CE: {res.reason}"
                else:
                    miss = [st for st in exp_subtasks if st not in res.passed_subtasks]
                    ok_sol = len(miss) == 0
                    err_msg = (
                        ""
                        if ok_sol
                        else f"partial solution '{name}' missed expected subtasks {miss} ({res.reason})"
                    )

            sol_reports.append(
                {
                    "approach_name": name,
                    "expected_verdict": exp_v,
                    "verdict": res.verdict,
                    "passed_cases": res.passed_cases,
                    "total_cases": res.total_cases,
                    "passed_subtasks": res.passed_subtasks,
                    "ok": ok_sol,
                    "reason": err_msg,
                }
            )
            if not ok_sol:
                verify_errors.append(err_msg)

        if verify_errors:
            return {
                "ok": False,
                "pid": pid,
                "slug": slug,
                "stage": "judge_cross_check",
                "zip_bytes": len(zip_bytes),
                "asan_mode": asan_mode,
                "errors": verify_errors,
                "similarity_pairs": sim_pairs,
                "solution_reports": sol_reports,
            }

        # Optionally emit verified compact testdata.zip to `--zip-out-dir`
        written_zip: str | None = None
        if zip_out_dir is not None:
            dest_dir = zip_out_dir / slug
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest_zip = dest_dir / "testdata.zip"
            dest_zip.write_bytes(zip_bytes)
            written_zip = str(dest_zip)

        return {
            "ok": True,
            "pid": pid,
            "slug": slug,
            "case_count": len(final_cases),
            "subtask_count": len(sids),
            "zip_bytes": len(zip_bytes),
            "written_zip": written_zip,
            "asan_mode": asan_mode,
            "max_code_similarity": max((p["similarity"] for p in sim_pairs), default=0.0),
            "similarity_pairs": sim_pairs,
            "solution_reports": sol_reports,
            "errors": [],
        }


def verify_coding_batch(
    items: list[dict[str, Any]],
    *,
    workers: int = 4,
    min_solutions: int = 3,
    min_ac_solutions: int = 2,
    min_cases: int = 10,
    max_zip_kb: int = 250,
    max_code_sim: float = 0.88,
    zip_out_dir: Path | None = None,
    compiler: str | None = None,
) -> dict[str, Any]:
    t0 = time.monotonic()
    max_workers = max(1, min(int(workers or 4), 8))

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = [
            pool.submit(
                verify_single_coding_problem,
                it,
                min_solutions=min_solutions,
                min_ac_solutions=min_ac_solutions,
                min_cases=min_cases,
                max_zip_kb=max_zip_kb,
                max_code_sim=max_code_sim,
                zip_out_dir=zip_out_dir,
                compiler=compiler,
            )
            for it in items
        ]
        results = [f.result() for f in futs]

    passed = [r for r in results if r["ok"]]
    failed = [r for r in results if not r["ok"]]
    return {
        "ok": len(failed) == 0,
        "summary": {
            "total": len(results),
            "passed": len(passed),
            "failed": len(failed),
            "elapsed_seconds": round(time.monotonic() - t0, 2),
        },
        "passed_items": passed,
        "failed_items": failed,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="V7 Stage 3 Dual-Agent Coding Batch Hard Gate.")
    parser.add_argument("--input", nargs="+", required=True, help="Batch JSON/JSONL file(s) or directory.")
    parser.add_argument("--zip-out-dir", type=str, default=None, help="Optional dir to write verified testdata.zip.")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--min-solutions", type=int, default=3)
    parser.add_argument("--min-ac-solutions", type=int, default=2)
    parser.add_argument("--min-cases", type=int, default=10)
    parser.add_argument("--max-zip-kb", type=int, default=250)
    parser.add_argument("--max-code-sim", type=float, default=0.88)
    parser.add_argument("--out", type=str, default=None, help="Output JSON report path.")
    args = parser.parse_args()

    items = load_input_items([Path(p) for p in args.input])
    report = verify_coding_batch(
        items,
        workers=args.workers,
        min_solutions=args.min_solutions,
        min_ac_solutions=args.min_ac_solutions,
        min_cases=args.min_cases,
        max_zip_kb=args.max_zip_kb,
        max_code_sim=args.max_code_sim,
        zip_out_dir=Path(args.zip_out_dir) if args.zip_out_dir else None,
    )

    out_str = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(out_str, encoding="utf-8")
        print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    else:
        print(out_str)

    sys.exit(0 if report["ok"] else 1)


if __name__ == "__main__":
    main()
