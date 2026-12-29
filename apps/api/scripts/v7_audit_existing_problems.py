"""V7 Stage 2 Real-Machine Problem Auditor (5,563+ existing `oi_code` problems).

Inspects every `oi_code` problem in the database:
  1. Verifies `testdata_path` (directory, Hydro `config.yaml` Subtasks, `.zip`, or inline `eval_spec.testcases`)
     and checks whether `samples` are clean and non-empty.
  2. Compiles every `ProblemSolution.std_code` (plus legacy `Problem.std_code` if present) with
     `g++ -O2 -std=c++17` and executes all testcases in isolated temp directories with timeout
     protection (`max(2.0, time_limit_ms / 1000.0 * 1.5)`) and token-normalized comparison.
  3. Marks `ProblemSolution.is_verified = True` on 100% AC, `False` otherwise.
  4. Updates `Problem.audit_status` (`verified` | `needs_fix` | `unreviewed`), `audit_notes`,
     `audited_at`, and `audited_by = 'v7_real_judge_verifier'`.
  5. Exports a structured JSON audit report including status counts, `needs_fix` details,
     0-solution & 1-solution gap lists sorted by phase/tier, and Phase 0-1 English-title list.

Usage:
    PYTHONPATH=apps/api python apps/api/scripts/v7_audit_existing_problems.py \\
        --batch-size 200 --offset 0 --workers 4 --only-unreviewed --out report.json
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import math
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
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

# Ensure apps/api is importable both on host and inside Docker container (/app)
_SCRIPT_DIR = Path(__file__).resolve().parent
_API_ROOT = _SCRIPT_DIR.parent
for _cand in (_API_ROOT, Path("/app")):
    if (_cand / "app" / "core" / "database.py").exists() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402
from sqlalchemy.orm import joinedload, selectinload  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.database import ensure_v7_schema_columns, get_session_factory  # noqa: E402
from app.models.entities import (  # noqa: E402
    Problem,
    ProblemKnowledgeNode,
    Tenant,
)
from app.services.hydro_parser import needs_legacy_html_cleanup  # noqa: E402

_NATURAL_RE = re.compile(r"(\d+)")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_MAX_ZIP_EXTRACT_BYTES = 64 * 1024 * 1024  # 64 MiB safety cap against zip bombs
_MAX_SINGLE_CASE_BYTES = 16 * 1024 * 1024  # 16 MiB per case safety cap
_TIER_ORDER = {"S": 0, "A": 1, "B": 2}


def natural_sort_key(text: str) -> list[Any]:
    return [int(part) if part.isdigit() else part.lower() for part in _NATURAL_RE.split(text)]


@dataclass
class AuditTestCase:
    case_id: str
    subtask_id: int
    input_text: str
    expected_output: str
    input_name: str = ""


@dataclass
class SolutionVerifyResult:
    verdict: str  # AC | CE | WA | TLE | RE | SE
    passed_cases: int = 0
    total_cases: int = 0
    passed_subtasks: list[int] = field(default_factory=list)
    total_subtasks: list[int] = field(default_factory=list)
    failed_case_id: str | None = None
    reason: str = ""
    compile_output: str = ""
    asan_mode: str = "none"


def token_normalize_match(actual: str, expected: str) -> bool:
    """Token-normalized OI comparison (ignores trailing spaces, CRLF, and extra blank lines)."""
    return actual.split() == expected.split()


def check_float_match(actual: str, expected: str, eps: float) -> bool:
    """Floating-point token comparison matching `hydro-judge/app/checkers.py` (`rcmp4`/`rcmp6`/`rcmp9`)."""
    act_tokens = actual.split()
    exp_tokens = expected.split()
    if len(act_tokens) != len(exp_tokens):
        return False
    for a, e in zip(act_tokens, exp_tokens):
        try:
            fa = float(a)
            fe = float(e)
        except ValueError:
            return False
        if math.isnan(fa) or math.isinf(fa) or math.isnan(fe) or math.isinf(fe):
            return False
        abs_err = abs(fa - fe)
        rel_err = abs_err / max(1.0, abs(fe))
        if min(abs_err, rel_err) > eps:
            return False
    return True


def check_output_match(actual: str, expected: str, checker_type: str = "default") -> bool:
    """Builtin checker parity with `services/hydro-judge/app/checkers.py`."""
    ct = (checker_type or "default").strip().lower()
    if ct == "rcmp4":
        return check_float_match(actual, expected, 1e-4)
    if ct in ("rcmp6", "float", "float_eps"):
        return check_float_match(actual, expected, 1e-6)
    if ct == "rcmp9":
        return check_float_match(actual, expected, 1e-9)
    if ct == "yesno":
        return [t.upper() for t in actual.split()] == [t.upper() for t in expected.split()]
    return token_normalize_match(actual, expected)


def resolve_checker_spec(
    *,
    testdata_path: str | None,
    config_yaml: str | None,
    testdata_root: Path,
) -> tuple[str, str | None]:
    """Resolve `(checker_type, checker_code)` from `config.yaml` and `testdata_path` (dir or zip)."""
    loc = resolve_testdata_location(testdata_path, testdata_root)
    cfg: dict[str, Any] = {}
    zip_entries: dict[str, str] = {}

    if loc is not None and loc.is_dir():
        cfg_file = loc / "config.yaml"
        if cfg_file.is_file():
            try:
                loaded = yaml.safe_load(cfg_file.read_text(encoding="utf-8", errors="replace"))
                if isinstance(loaded, dict):
                    cfg.update(loaded)
            except Exception:
                pass
    elif loc is not None and loc.is_file() and loc.suffix.lower() == ".zip" and zipfile.is_zipfile(loc):
        try:
            with zipfile.ZipFile(loc, "r") as zf:
                for info in zf.infolist():
                    if info.is_dir() or info.file_size > 2 * 1024 * 1024:
                        continue
                    bn = Path(info.filename.replace("\\", "/")).name
                    if bn.lower() == "config.yaml" or bn.lower().endswith((".cpp", ".cc", ".cxx")):
                        zip_entries[bn] = zf.read(info).decode("utf-8", errors="replace")
                if "config.yaml" in zip_entries:
                    loaded = yaml.safe_load(zip_entries["config.yaml"])
                    if isinstance(loaded, dict):
                        cfg.update(loaded)
        except Exception:
            pass

    if config_yaml:
        try:
            loaded_ov = yaml.safe_load(config_yaml)
            if isinstance(loaded_ov, dict):
                cfg.update(loaded_ov)
        except Exception:
            pass

    checker_type = str(cfg.get("checker_type") or "default").strip().lower()
    checker_name = str(cfg.get("checker") or "").strip()
    if checker_name.lower() in ("wcmp", "ncmp", "fcmp", "rcmp4", "rcmp6", "rcmp9", "yesno"):
        checker_type = checker_name.lower()

    checker_code: str | None = None
    if checker_type == "testlib" and checker_name:
        if loc is not None and loc.is_dir():
            cand = (loc / checker_name).resolve()
            try:
                cand.relative_to(loc.resolve())
                if cand.is_file():
                    checker_code = cand.read_text(encoding="utf-8", errors="replace")
            except ValueError:
                pass
        elif Path(checker_name).name in zip_entries:
            checker_code = zip_entries[Path(checker_name).name]

    return checker_type, checker_code


def run_spj_checker_bin(
    checker_bin: Path,
    tmp_dir: Path,
    *,
    input_text: str,
    actual_output: str,
    expected_output: str,
    timeout_s: float = 5.0,
) -> tuple[str, str]:
    """Run compiled C++ SPJ binary `./checker inf ouf ans` (exact parity with go-judge)."""
    inf_p = tmp_dir / "_spj_inf.txt"
    ouf_p = tmp_dir / "_spj_ouf.txt"
    ans_p = tmp_dir / "_spj_ans.txt"
    inf_p.write_text(input_text, encoding="utf-8", newline="\n")
    ouf_p.write_text(actual_output, encoding="utf-8", newline="\n")
    ans_p.write_text(expected_output, encoding="utf-8", newline="\n")
    try:
        proc = subprocess.run(
            [str(checker_bin), str(inf_p), str(ouf_p), str(ans_p)],
            capture_output=True,
            text=True,
            timeout=timeout_s,
            cwd=str(tmp_dir),
            check=False,
        )
    except subprocess.TimeoutExpired:
        return "SE", "SPJ checker timed out"
    msg = ((proc.stderr or "") + " " + (proc.stdout or "")).strip()[:240]
    if proc.returncode == 0:
        return "AC", msg or "ok"
    if proc.returncode in (1, 2):
        return "WA", msg or "SPJ Wrong Answer"
    return "SE", msg or f"SPJ error (exit={proc.returncode})"


def _parse_hydro_config_cases(
    cfg_text: str,
    file_reader: dict[str, str],
) -> list[AuditTestCase]:
    """Parse Hydro `config.yaml` subtasks/cases against an in-memory or path-indexed map."""
    try:
        cfg = yaml.safe_load(cfg_text) or {}
    except Exception:
        return []
    if not isinstance(cfg, dict):
        return []

    raw_subtasks = cfg.get("subtasks")
    if not isinstance(raw_subtasks, list):
        return []

    # Build basename lookup fallback (handles `testdata/1.in` vs `1.in`)
    by_norm: dict[str, str] = {}
    by_base: dict[str, str] = {}
    for k, v in file_reader.items():
        norm = k.replace("\\", "/").lstrip("./")
        by_norm[norm] = v
        by_norm[norm.lower()] = v
        base = Path(norm).name
        by_base.setdefault(base, v)
        by_base.setdefault(base.lower(), v)

    def _lookup(name: str) -> str | None:
        cleaned = str(name or "").replace("\\", "/").lstrip("./")
        for cand in (cleaned, cleaned.lower(), Path(cleaned).name, Path(cleaned).name.lower()):
            if cand in by_norm:
                return by_norm[cand]
            if cand in by_base:
                return by_base[cand]
        return None

    cases: list[AuditTestCase] = []
    for st_idx, st in enumerate(raw_subtasks, start=1):
        if not isinstance(st, dict):
            continue
        st_id = int(st.get("id") or st_idx)
        raw_cases = st.get("cases") or []
        if not isinstance(raw_cases, list):
            continue
        for c_idx, c in enumerate(raw_cases, start=1):
            in_name = ""
            out_name = ""
            if isinstance(c, dict):
                in_name = str(c.get("input") or c.get("in") or "")
                out_name = str(c.get("output") or c.get("out") or c.get("ans") or "")
            elif isinstance(c, (list, tuple)) and len(c) >= 2:
                in_name = str(c[0])
                out_name = str(c[1])
            if not in_name or not out_name:
                continue
            in_txt = _lookup(in_name)
            out_txt = _lookup(out_name)
            if in_txt is None or out_txt is None:
                continue
            cases.append(
                AuditTestCase(
                    case_id=f"s{st_id}_c{c_idx}",
                    subtask_id=st_id,
                    input_text=in_txt,
                    expected_output=out_txt,
                    input_name=Path(in_name).name,
                )
            )
    return cases


def _discover_paired_cases(file_reader: dict[str, str]) -> list[AuditTestCase]:
    """Auto-pair `.in` with `.out` / `.ans` files in natural sort order."""
    ins: dict[str, tuple[str, str]] = {}
    outs: dict[str, str] = {}
    for raw_name, content in file_reader.items():
        norm = raw_name.replace("\\", "/")
        p = Path(norm)
        suf = p.suffix.lower()
        stem_key = str(p.with_suffix("")).lower()
        base_stem = p.stem.lower()
        if suf == ".in":
            ins[stem_key] = (p.name, content)
        elif suf in (".out", ".ans"):
            # Prefer `.out` over `.ans` if both exist
            if suf == ".out" or stem_key not in outs:
                outs[stem_key] = content
                outs.setdefault(base_stem, content)

    cases: list[AuditTestCase] = []
    for idx, stem_key in enumerate(sorted(ins.keys(), key=natural_sort_key), start=1):
        in_name, in_txt = ins[stem_key]
        base_stem = Path(in_name).stem.lower()
        out_txt = outs.get(stem_key)
        if out_txt is None:
            out_txt = outs.get(base_stem)
        if out_txt is None:
            continue
        cases.append(
            AuditTestCase(
                case_id=f"c{idx}",
                subtask_id=1,
                input_text=in_txt,
                expected_output=out_txt,
                input_name=in_name,
            )
        )
    return cases


def _read_zip_testdata(zip_path: Path, config_yaml_override: str | None) -> tuple[list[AuditTestCase], bool, str]:
    if not zipfile.is_zipfile(zip_path):
        return [], False, f"corrupt zip file: {zip_path.name}"
    file_reader: dict[str, str] = {}
    cfg_text = config_yaml_override or ""
    total_bytes = 0
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue
                if info.file_size > _MAX_SINGLE_CASE_BYTES:
                    continue
                total_bytes += info.file_size
                if total_bytes > _MAX_ZIP_EXTRACT_BYTES:
                    return [], False, "zip exceeds 64MiB safety cap"
                norm = info.filename.replace("\\", "/").lstrip("./")
                low = Path(norm).name.lower()
                if low == "config.yaml" and not cfg_text:
                    cfg_text = zf.read(info).decode("utf-8", errors="replace")
                elif Path(norm).suffix.lower() in (".in", ".out", ".ans"):
                    file_reader[norm] = zf.read(info).decode("utf-8", errors="replace")
    except Exception as exc:
        return [], False, f"failed reading zip {zip_path.name}: {exc}"

    cases = _parse_hydro_config_cases(cfg_text, file_reader) if cfg_text else []
    if not cases:
        cases = _discover_paired_cases(file_reader)
    if not cases:
        return [], False, f"no valid .in/.out testcases inside {zip_path.name}"
    return cases, True, ""


def _read_dir_testdata(dir_path: Path, config_yaml_override: str | None) -> tuple[list[AuditTestCase], bool, str]:
    # Check for direct .in/.out files first; fallback to embedded testdata.zip
    file_reader: dict[str, str] = {}
    cfg_text = config_yaml_override or ""
    cfg_file = dir_path / "config.yaml"
    if not cfg_text and cfg_file.exists() and cfg_file.is_file():
        cfg_text = cfg_file.read_text(encoding="utf-8", errors="replace")

    for p in sorted(dir_path.rglob("*")):
        if not p.is_file():
            continue
        if p.name.lower() == "config.yaml" and not cfg_text:
            cfg_text = p.read_text(encoding="utf-8", errors="replace")
            continue
        if p.suffix.lower() in (".in", ".out", ".ans"):
            try:
                if p.stat().st_size > _MAX_SINGLE_CASE_BYTES:
                    continue
                rel = str(p.relative_to(dir_path)).replace("\\", "/")
                file_reader[rel] = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue

    cases = _parse_hydro_config_cases(cfg_text, file_reader) if cfg_text else []
    if not cases:
        cases = _discover_paired_cases(file_reader)
    if cases:
        return cases, True, ""

    # Fallback: check if directory contains a testdata.zip archive
    for zcand in (dir_path / "testdata.zip", *sorted(dir_path.glob("*.zip"))):
        if zcand.exists() and zcand.is_file():
            return _read_zip_testdata(zcand, cfg_text or None)

    return [], False, f"no valid .in/.out testcases in directory {dir_path}"


def resolve_testdata_location(raw_path: str | None, testdata_root: Path) -> Path | None:
    if not raw_path or not raw_path.strip():
        return None
    cleaned = raw_path.strip()
    cand = Path(cleaned)
    candidates: list[Path] = []
    if cand.is_absolute():
        candidates.append(cand)
        # Also allow mapping `/data/testdata/<rel>` onto local `--testdata-root`
        norm_s = cleaned.replace("\\", "/")
        if "/testdata/" in norm_s:
            rel_after = norm_s.split("/testdata/", 1)[1].lstrip("/")
            if rel_after:
                candidates.append(testdata_root / rel_after)
    else:
        candidates.append(testdata_root / cleaned.lstrip("/\\"))
        candidates.append(Path.cwd() / cleaned)
    for c in candidates:
        if c.exists():
            return c
    return None


def load_problem_testcases(
    *,
    testdata_path: str | None,
    config_yaml: str | None,
    eval_spec: dict[str, Any] | None,
    testdata_root: Path,
) -> tuple[list[AuditTestCase], bool, str]:
    """Load testcases from directory, .zip archive, or inline eval_spec.testcases."""
    loc = resolve_testdata_location(testdata_path, testdata_root)
    if loc is not None:
        if loc.is_file() and loc.suffix.lower() == ".zip":
            return _read_zip_testdata(loc, config_yaml)
        if loc.is_dir():
            return _read_dir_testdata(loc, config_yaml)
        return [], False, f"unsupported testdata path type: {loc}"

    inline = (eval_spec or {}).get("testcases") or (eval_spec or {}).get("cases") or []
    if isinstance(inline, list) and inline:
        cases: list[AuditTestCase] = []
        for idx, tc in enumerate(inline, start=1):
            if not isinstance(tc, dict):
                continue
            in_txt = str(tc.get("input") or "")
            out_txt = str(tc.get("expected_output") if tc.get("expected_output") is not None else tc.get("output", ""))
            if not in_txt and not out_txt:
                continue
            cases.append(
                AuditTestCase(
                    case_id=str(tc.get("id") or f"inline_{idx}"),
                    subtask_id=int(tc.get("subtask_id") or 1),
                    input_text=in_txt,
                    expected_output=out_txt,
                    input_name=f"inline_{idx}.in",
                )
            )
        if cases:
            return cases, True, ""

    if testdata_path:
        return [], False, f"testdata_path not found: {testdata_path}"
    return [], False, "missing testdata_path and inline testcases"


def check_samples_clean(samples: list[dict[str, Any]] | None) -> tuple[bool, str]:
    if not samples or not isinstance(samples, list):
        return False, "samples empty"
    valid_cnt = 0
    for s in samples:
        if not isinstance(s, dict):
            continue
        inp = str(s.get("input") or "")
        out = str(s.get("output") or "")
        if not inp.strip() and not out.strip():
            continue
        if needs_legacy_html_cleanup(inp) or needs_legacy_html_cleanup(out):
            return False, "samples contain raw HTML artifacts"
        valid_cnt += 1
    if valid_cnt == 0:
        return False, "samples have no non-empty pairs"
    return True, ""


def _compile_cpp(
    compiler: str,
    src_path: Path,
    bin_path: Path,
    *,
    asan: bool = False,
    compile_timeout_s: float = 20.0,
) -> tuple[bool, str, str]:
    """Compile C++17 source. Returns `(ok, compile_output, mode_used)`."""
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

    # ASan/UBSan mode with graceful fallback if host compiler (e.g. MinGW) lacks libasan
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


@contextlib.contextmanager
def _safe_temp_dir(prefix: str = "v7_verify_") -> Iterator[Path]:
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


def verify_cpp_solution(
    *,
    std_code: str,
    cases: list[AuditTestCase],
    time_limit_ms: int = 1000,
    compiler: str | None = None,
    run_asan_on_small: bool = False,
    small_cases_override: list[AuditTestCase] | None = None,
    checker_type: str = "default",
    checker_code: str | None = None,
) -> SolutionVerifyResult:
    """Compile and execute a C++17 solution against all testcases in an isolated temp directory."""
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
    eff_checker_type = (checker_type or "default").strip().lower()

    with _safe_temp_dir(prefix="v7_verify_") as tmp_dir:
        src_path = tmp_dir / "main.cpp"
        bin_path = tmp_dir / f"main{exe_suffix}"
        src_path.write_text(std_code, encoding="utf-8", newline="\n")

        # Compile custom SPJ checker once if configured (`checker_type == "testlib"`)
        spj_bin: Path | None = None
        if eff_checker_type == "testlib" and checker_code and checker_code.strip():
            chk_src = tmp_dir / "checker.cpp"
            chk_bin = tmp_dir / f"checker{exe_suffix}"
            chk_src.write_text(checker_code, encoding="utf-8", newline="\n")
            ok_chk, chk_out, _ = _compile_cpp(gpp, chk_src, chk_bin, asan=False)
            if not ok_chk:
                return SolutionVerifyResult(
                    verdict="SE",
                    total_cases=len(cases),
                    total_subtasks=all_subtasks,
                    reason=f"SPJ checker CE: {chk_out[:300]}",
                    compile_output=chk_out,
                )
            spj_bin = chk_bin

        # Optional ASan/UBSan pass on small samples/cases (used by import-coding)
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
                if sc.expected_output:
                    if spj_bin is not None:
                        sv, sm = run_spj_checker_bin(
                            spj_bin,
                            tmp_dir,
                            input_text=sc.input_text,
                            actual_output=proc_a.stdout,
                            expected_output=sc.expected_output,
                        )
                        if sv != "AC":
                            return SolutionVerifyResult(
                                verdict=sv,
                                total_cases=len(cases),
                                total_subtasks=all_subtasks,
                                failed_case_id=sc.case_id,
                                reason=f"ASan SPJ {sv} on {sc.case_id}: {sm}",
                                asan_mode=asan_mode,
                            )
                    elif not check_output_match(proc_a.stdout, sc.expected_output, eff_checker_type):
                        return SolutionVerifyResult(
                            verdict="WA",
                            total_cases=len(cases),
                            total_subtasks=all_subtasks,
                            failed_case_id=sc.case_id,
                            reason=f"ASan output mismatch on {sc.case_id}",
                            asan_mode=asan_mode,
                        )

        # Standard -O2 -std=c++17 full verification across all testcases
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

            if spj_bin is not None:
                sv, sm = run_spj_checker_bin(
                    spj_bin,
                    tmp_dir,
                    input_text=tc.input_text,
                    actual_output=proc.stdout,
                    expected_output=tc.expected_output,
                )
                if sv != "AC":
                    subtask_ok[tc.subtask_id] = False
                    if first_fail_verdict is None:
                        first_fail_verdict = sv
                        first_fail_case = tc.case_id
                        first_fail_reason = f"SPJ {sv} on {tc.case_id} ({tc.input_name}): {sm}"
                    continue
            elif not check_output_match(proc.stdout, tc.expected_output, eff_checker_type):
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


def _audit_problem_worker(
    payload: dict[str, Any],
    testdata_root: Path,
    compiler: str | None,
) -> dict[str, Any]:
    """Pure synchronous worker function executed inside ThreadPoolExecutor (no SQLAlchemy objects)."""
    cases, data_ok, data_err = load_problem_testcases(
        testdata_path=payload["testdata_path"],
        config_yaml=payload["config_yaml"],
        eval_spec=payload["eval_spec"],
        testdata_root=testdata_root,
    )
    checker_type, checker_code = resolve_checker_spec(
        testdata_path=payload["testdata_path"],
        config_yaml=payload["config_yaml"],
        testdata_root=testdata_root,
    )
    sample_ok, sample_err = check_samples_clean(payload["samples"])

    sol_results: list[dict[str, Any]] = []
    any_ac = False
    tested_sols = 0

    for sol in payload["solutions"]:
        code = str(sol.get("std_code") or "").strip()
        if not code:
            sol_results.append(
                {
                    "solution_id": sol["id"],
                    "approach_name": sol["approach_name"],
                    "has_code": False,
                    "is_verified": False,
                    "verdict": "EMPTY",
                    "reason": "empty std_code",
                }
            )
            continue
        tested_sols += 1
        if not data_ok:
            sol_results.append(
                {
                    "solution_id": sol["id"],
                    "approach_name": sol["approach_name"],
                    "has_code": True,
                    "is_verified": False,
                    "verdict": "NO_DATA",
                    "reason": data_err,
                }
            )
            continue
        res = verify_cpp_solution(
            std_code=code,
            cases=cases,
            time_limit_ms=payload["time_limit_ms"],
            compiler=compiler,
            checker_type=checker_type,
            checker_code=checker_code,
        )
        ok = res.verdict == "AC"
        if ok:
            any_ac = True
        sol_results.append(
            {
                "solution_id": sol["id"],
                "approach_name": sol["approach_name"],
                "has_code": True,
                "is_verified": ok,
                "verdict": res.verdict,
                "passed_cases": res.passed_cases,
                "total_cases": res.total_cases,
                "failed_case_id": res.failed_case_id,
                "reason": res.reason,
            }
        )

    # Also check legacy Problem.std_code attribute if present and no ProblemSolution existed
    legacy_code = str(payload.get("legacy_std_code") or "").strip()
    if tested_sols == 0 and legacy_code and data_ok:
        tested_sols = 1
        lres = verify_cpp_solution(
            std_code=legacy_code,
            cases=cases,
            time_limit_ms=payload["time_limit_ms"],
            compiler=compiler,
            checker_type=checker_type,
            checker_code=checker_code,
        )
        if lres.verdict == "AC":
            any_ac = True
        sol_results.append(
            {
                "solution_id": None,
                "approach_name": "legacy_std_code",
                "has_code": True,
                "is_verified": lres.verdict == "AC",
                "verdict": lres.verdict,
                "passed_cases": lres.passed_cases,
                "total_cases": lres.total_cases,
                "failed_case_id": lres.failed_case_id,
                "reason": lres.reason,
            }
        )

    notes_parts: list[str] = []
    if not data_ok:
        audit_status = "needs_fix"
        notes_parts.append(f"数据异常: {data_err}")
    elif tested_sols == 0:
        audit_status = "unreviewed"
        notes_parts.append(f"数据完整({len(cases)}点)，0条可测标程待补齐")
    elif any_ac:
        audit_status = "verified"
        ac_cnt = sum(1 for r in sol_results if r["is_verified"])
        notes_parts.append(f"真机核验通过: {ac_cnt}/{tested_sols} 条标程全点AC ({len(cases)}点)")
    else:
        audit_status = "needs_fix"
        first_err = next((r["reason"] for r in sol_results if r.get("reason")), "all solutions failed")
        notes_parts.append(f"标程全挂({tested_sols}条): {first_err[:240]}")

    if not sample_ok:
        notes_parts.append(f"样例提示: {sample_err}")

    return {
        "problem_id": payload["id"],
        "data_ok": data_ok,
        "data_error": data_err,
        "case_count": len(cases),
        "sample_ok": sample_ok,
        "sample_error": sample_err,
        "tested_solutions": tested_sols,
        "solution_results": sol_results,
        "audit_status": audit_status,
        "audit_notes": " | ".join(notes_parts),
    }


async def audit_existing_problems(
    db: AsyncSession,
    *,
    tenant_slug: str = "default",
    batch_size: int = 200,
    offset: int = 0,
    limit: int | None = None,
    workers: int = 4,
    only_unreviewed: bool = False,
    dry_run: bool = False,
    testdata_root: Path | None = None,
    compiler: str | None = None,
) -> dict[str, Any]:
    """Audit existing `oi_code` problems in batches with real `g++ -O2 -std=c++17` execution."""
    t0 = time.monotonic()
    settings = get_settings()
    td_root = (testdata_root or Path(settings.TESTDATA_ROOT)).resolve()
    max_workers = max(1, min(int(workers or 4), 8))
    b_size = max(1, min(int(batch_size or 200), 500))

    tenant = (await db.execute(select(Tenant).where(Tenant.slug == tenant_slug))).scalar_one_or_none()
    if tenant is None:
        return {"ok": False, "error": f"tenant '{tenant_slug}' not found"}

    base_filters = [
        Problem.tenant_id == tenant.id,
        Problem.competition == "oi",
        Problem.kind == "oi_code",
        Problem.is_archived.is_(False),
    ]
    if only_unreviewed:
        base_filters.append(Problem.audit_status == "unreviewed")

    status_counts = {"verified": 0, "needs_fix": 0, "unreviewed": 0}
    by_phase: dict[str, dict[str, int]] = {}
    needs_fix_items: list[dict[str, Any]] = []
    zero_solution_items: list[dict[str, Any]] = []
    single_solution_items: list[dict[str, Any]] = []
    phase01_english_titles: list[dict[str, Any]] = []
    sample_issues_count = 0
    total_scanned = 0
    cur_offset = max(0, int(offset or 0))
    loop = asyncio.get_running_loop()

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        while True:
            fetch_n = b_size
            if limit is not None:
                rem = max(0, int(limit) - total_scanned)
                if rem == 0:
                    break
                fetch_n = min(fetch_n, rem)

            rows = (
                await db.execute(
                    select(Problem)
                    .options(
                        joinedload(Problem.node),
                        selectinload(Problem.solutions),
                        selectinload(Problem.node_links),
                    )
                    .where(*base_filters)
                    .order_by(Problem.created_at.asc(), Problem.id.asc())
                    .offset(cur_offset)
                    .limit(fetch_n)
                )
            ).scalars().unique().all()

            if not rows:
                break
            cur_offset += len(rows)

            payloads: list[dict[str, Any]] = []
            prob_by_id: dict[str, Problem] = {}
            for p in rows:
                prob_by_id[p.id] = p
                payloads.append(
                    {
                        "id": p.id,
                        "testdata_path": p.testdata_path,
                        "config_yaml": p.config_yaml,
                        "eval_spec": p.eval_spec or {},
                        "samples": p.samples or [],
                        "time_limit_ms": int(p.time_limit_ms or 1000),
                        "legacy_std_code": getattr(p, "std_code", None),
                        "solutions": [
                            {
                                "id": s.id,
                                "approach_name": s.approach_name,
                                "std_code": s.std_code or "",
                            }
                            for s in (p.solutions or [])
                        ],
                    }
                )

            futs = [
                loop.run_in_executor(pool, _audit_problem_worker, pl, td_root, compiler)
                for pl in payloads
            ]
            batch_results = await asyncio.gather(*futs)
            now_utc = datetime.now(timezone.utc)

            for res in batch_results:
                prob = prob_by_id[res["problem_id"]]
                total_scanned += 1
                st = res["audit_status"]
                status_counts[st] = status_counts.get(st, 0) + 1
                phase = int(prob.node.phase or 0) if prob.node else 0
                ph_key = str(phase)
                ph_bucket = by_phase.setdefault(ph_key, {"total": 0, "verified": 0, "needs_fix": 0, "unreviewed": 0})
                ph_bucket["total"] += 1
                ph_bucket[st] = ph_bucket.get(st, 0) + 1

                if not res["sample_ok"]:
                    sample_issues_count += 1

                sol_by_id = {s.id: s for s in (prob.solutions or [])}
                if not dry_run:
                    for sr in res["solution_results"]:
                        sid = sr.get("solution_id")
                        if sid and sid in sol_by_id:
                            sol_by_id[sid].is_verified = bool(sr["is_verified"])
                    prob.audit_status = st
                    prob.audit_notes = res["audit_notes"]
                    prob.audited_at = now_utc
                    prob.audited_by = "v7_real_judge_verifier"

                is_example = any(
                    isinstance(lnk, ProblemKnowledgeNode) and lnk.role == "example"
                    for lnk in (prob.node_links or [])
                ) or ("example" in (prob.usage_pools or []))
                node_code = prob.node.code if prob.node else ""

                if st == "needs_fix":
                    needs_fix_items.append(
                        {
                            "id": prob.id,
                            "pid": prob.pid,
                            "slug": prob.slug,
                            "title": prob.title,
                            "phase": phase,
                            "node_code": node_code,
                            "quality_tier": prob.quality_tier or "A",
                            "data_ok": res["data_ok"],
                            "data_error": res["data_error"],
                            "sample_ok": res["sample_ok"],
                            "failed_solutions": [
                                sr for sr in res["solution_results"] if not sr["is_verified"]
                            ],
                        }
                    )

                sol_with_code_cnt = sum(1 for s in (prob.solutions or []) if (s.std_code or "").strip())
                gap_entry = {
                    "id": prob.id,
                    "pid": prob.pid,
                    "slug": prob.slug,
                    "title": prob.title,
                    "phase": phase,
                    "node_code": node_code,
                    "quality_tier": prob.quality_tier or "A",
                    "difficulty_rating": int(prob.difficulty_rating or 1000),
                    "is_example": is_example,
                    "audit_status": st,
                    "solution_count": sol_with_code_cnt,
                }
                if sol_with_code_cnt == 0:
                    zero_solution_items.append(gap_entry)
                elif sol_with_code_cnt == 1:
                    single_solution_items.append(gap_entry)

                if phase <= 1 and not _CJK_RE.search(prob.title or ""):
                    phase01_english_titles.append(
                        {
                            "id": prob.id,
                            "pid": prob.pid,
                            "slug": prob.slug,
                            "title": prob.title,
                            "phase": phase,
                            "node_code": node_code,
                            "quality_tier": prob.quality_tier or "A",
                            "statement_preview": (prob.content_md or "")[:240],
                        }
                    )

            if not dry_run:
                await db.commit()

            if len(rows) < fetch_n:
                break

    def _gap_sort(it: dict[str, Any]) -> tuple[int, int, int, int, str]:
        return (
            int(it["phase"]),
            _TIER_ORDER.get(str(it["quality_tier"]), 3),
            0 if it["is_example"] else 1,
            int(it["difficulty_rating"]),
            str(it["pid"]),
        )

    zero_solution_items.sort(key=_gap_sort)
    single_solution_items.sort(key=_gap_sort)

    return {
        "ok": True,
        "dry_run": dry_run,
        "summary": {
            "total_scanned": total_scanned,
            "verified": status_counts["verified"],
            "needs_fix": status_counts["needs_fix"],
            "unreviewed": status_counts["unreviewed"],
            "zero_solution_count": len(zero_solution_items),
            "single_solution_count": len(single_solution_items),
            "phase01_english_title_count": len(phase01_english_titles),
            "sample_issues_count": sample_issues_count,
            "elapsed_seconds": round(time.monotonic() - t0, 2),
            "by_phase": by_phase,
        },
        "needs_fix_items": needs_fix_items,
        "zero_solution_items": zero_solution_items,
        "single_solution_items": single_solution_items,
        "phase01_english_title_items": phase01_english_titles,
    }


async def _main() -> None:
    parser = argparse.ArgumentParser(
        description="Real-machine g++ -O2 -std=c++17 auditor for existing OI coding problems."
    )
    parser.add_argument("--batch-size", type=int, default=200)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--only-unreviewed", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--testdata-root", type=str, default=None)
    parser.add_argument("--tenant", type=str, default="default")
    parser.add_argument("--out", type=str, default=None, help="Output path for JSON report.")
    args = parser.parse_args()

    await ensure_v7_schema_columns()
    session_factory = get_session_factory()
    async with session_factory() as db:
        report = await audit_existing_problems(
            db,
            tenant_slug=args.tenant,
            batch_size=args.batch_size,
            offset=args.offset,
            limit=args.limit,
            workers=args.workers,
            only_unreviewed=args.only_unreviewed,
            dry_run=args.dry_run,
            testdata_root=Path(args.testdata_root) if args.testdata_root else None,
        )

    out_json = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(out_json, encoding="utf-8")
        print(json.dumps(report.get("summary", report), ensure_ascii=False, indent=2))
    else:
        print(out_json)


if __name__ == "__main__":
    asyncio.run(_main())
