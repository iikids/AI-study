"""V7 Stage 2/3 Verified Batch Importer & Enricher (4 Modes, 100% Real-Judge Gated).

Modes (`--mode`):
  1. `titles`           — Idempotently batch-update Chinese titles (`Problem.title` only).
  2. `enrich-solutions` — Real-machine verify dual-agent multi-solutions (`g++ -O2 -std=c++17`)
                          against each problem's real `testdata_path` (optimal = 100% AC;
                          `expected_verdict="partial"` = compiles + passes target subtasks/cases),
                          idempotently upsert `problem_solutions` (`is_verified=True`), and set
                          `audit_status='verified'`, `audited_by='v7_dual_neon_xhigh'`.
                          Rejects failing items cleanly without writing to DB.
  3. `import-objective` — Validate & idempotently import GESP 1-8 / CSP-S prelim objective papers
                          (`oi_objective`, `audit_status='verified'`).
  4. `import-coding`    — Validate, generate compact multi-Subtask `testdata.zip` (strictly <= 250 KB),
                          verify with `g++ -O2 -std=c++17` + ASan/UBSan on small samples/cases,
                          and idempotently upsert `problems`, `problem_solutions`, and
                          `problem_knowledge_nodes` (`audit_status='verified'`, `exam_reserved` aware).

Usage:
    PYTHONPATH=apps/api python apps/api/scripts/v7_import_verified_batch.py \\
        --mode enrich-solutions --input shard1.json --workers 4 --out import_report.json
"""
from __future__ import annotations

import argparse
import asyncio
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
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

# Ensure apps/api & sibling scripts/ are importable both on host and inside Docker (/app)
_SCRIPT_DIR = Path(__file__).resolve().parent
_API_ROOT = _SCRIPT_DIR.parent
for _cand in (_API_ROOT, Path("/app"), _SCRIPT_DIR):
    if str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from v7_audit_existing_problems import (  # noqa: E402
    AuditTestCase,
    _compile_cpp,
    _safe_temp_dir,
    check_output_match,
    load_problem_testcases,
    natural_sort_key,
    resolve_checker_spec,
    resolve_testdata_location,
    run_spj_checker_bin,
    verify_cpp_solution,
)

from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402
from sqlalchemy.orm import selectinload  # noqa: E402

from app.core.cache import cache  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.database import ensure_v7_schema_columns, get_session_factory  # noqa: E402
from app.models.entities import (  # noqa: E402
    KnowledgeNode,
    Problem,
    ProblemKnowledgeNode,
    ProblemSolution,
    Tenant,
    Track,
)
from app.services.adaptive_engine import invalidate_track_cache  # noqa: E402
from app.services.hydro_parser import _safe_slug  # noqa: E402
from app.services.normalizers import (  # noqa: E402
    normalize_dimension_weights,
    normalize_six_part_analysis,
)
from app.services.problem_sources import (  # noqa: E402
    build_source_meta_from_item,
    sanitize_source_series,
)
from app.services.v3_helpers import invalidate_v3_curriculum_cache  # noqa: E402

DEFAULT_MAX_ZIP_BYTES = 250 * 1024  # 250 KB strict compact cap per problem testdata.zip
_AUDITOR_TAG = "v7_dual_neon_xhigh"


def _resolve_import_source_series(item: dict[str, Any], pid: str, *, default: str) -> str:
    raw_ss = str(item.get("source_series") or "").strip()
    raw_src = str(item.get("source") or "").strip()
    pid_u = (pid or "").strip().upper()
    chosen = raw_ss or raw_src or default
    if pid_u.startswith("LEG_GESP") and not raw_ss:
        chosen = "ccf_gesp"
    elif pid_u.startswith("LEG_") and chosen.lower() in ("", "original", "cses_classic"):
        chosen = "legacy_bank"
    return sanitize_source_series(chosen)


def load_input_items(inputs: list[Path]) -> list[dict[str, Any]]:
    """Load items from one or more JSON/JSONL files or directories of `.json` shards."""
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


def _distribute_scores(total: int, count: int) -> list[int]:
    if count <= 0:
        return []
    base, rem = divmod(total, count)
    return [base + (1 if i < rem else 0) for i in range(count)]


# ---------------------------------------------------------------------------
# Mode 1: `titles` (Batch Chinese Title Rewrite)
# ---------------------------------------------------------------------------
async def run_mode_titles(
    db: AsyncSession,
    items: list[dict[str, Any]],
    *,
    tenant_id: str,
    dry_run: bool = False,
) -> dict[str, Any]:
    updated = 0
    unchanged = 0
    rejected: list[dict[str, Any]] = []
    touched_ids: list[str] = []

    for idx, item in enumerate(items):
        new_title = str(item.get("zh_title") or item.get("new_title") or item.get("title") or "").strip()
        if not new_title:
            rejected.append({"index": idx, "item": item.get("pid") or item.get("id"), "reason": "empty title"})
            continue
        if len(new_title) > 200:
            rejected.append({"index": idx, "item": item.get("pid") or item.get("id"), "reason": "title > 200 chars"})
            continue

        prob: Problem | None = None
        if item.get("id"):
            prob = (
                await db.execute(
                    select(Problem).where(Problem.tenant_id == tenant_id, Problem.id == str(item["id"]))
                )
            ).scalar_one_or_none()
        if prob is None and item.get("slug"):
            prob = (
                await db.execute(
                    select(Problem).where(Problem.tenant_id == tenant_id, Problem.slug == str(item["slug"]))
                )
            ).scalar_one_or_none()
        if prob is None and (item.get("pid") or item.get("code")):
            pid_or_code = str(item.get("pid") or item.get("code"))
            prob = (
                await db.execute(
                    select(Problem).where(Problem.tenant_id == tenant_id, Problem.pid == pid_or_code)
                )
            ).scalars().first()

        if prob is None:
            rejected.append(
                {
                    "index": idx,
                    "item": item.get("id") or item.get("pid") or item.get("slug"),
                    "reason": "problem not found",
                }
            )
            continue

        if prob.title == new_title:
            unchanged += 1
            continue

        if not dry_run:
            prob.title = new_title
            touched_ids.append(prob.id)
        updated += 1

    if not dry_run and touched_ids:
        await db.commit()
        for pid in touched_ids:
            await cache.delete(f"problem_meta:{tenant_id}:{pid}")

    return {
        "ok": True,
        "mode": "titles",
        "dry_run": dry_run,
        "total_input": len(items),
        "updated": updated,
        "unchanged": unchanged,
        "rejected_count": len(rejected),
        "rejected": rejected,
    }


# ---------------------------------------------------------------------------
# Mode 2: `enrich-solutions` (Real-Machine Verify + Idempotent Upsert)
# ---------------------------------------------------------------------------
_CPP_COMMENT_RE = re.compile(r"//[^\n]*|/\*[\s\S]*?\*/")
_CPP_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+(?:\.\d+)?|[^\s]")


def _normalize_output_lines(text: str) -> list[str]:
    """Hydro-standard normalized lines (strip trailing spaces per line & trailing blank lines)."""
    lines = [ln.rstrip() for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    while lines and lines[-1] == "":
        lines.pop()
    return lines


def _code_token_similarity(code_a: str, code_b: str) -> float:
    ta = _CPP_TOKEN_RE.findall(_CPP_COMMENT_RE.sub(" ", code_a or ""))
    tb = _CPP_TOKEN_RE.findall(_CPP_COMMENT_RE.sub(" ", code_b or ""))
    if not ta and not tb:
        return 1.0
    if not ta or not tb:
        return 0.0
    return difflib.SequenceMatcher(None, ta, tb, autojunk=False).ratio()


def _merge_checker_into_config_yaml(
    existing_yaml: str | None,
    *,
    time_limit_ms: int,
    memory_limit_mb: int,
    checker_type: str,
    checker_filename: str | None = None,
) -> str:
    cfg: dict[str, Any] = {}
    if existing_yaml:
        try:
            loaded = yaml.safe_load(existing_yaml)
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception:
            pass
    cfg.setdefault("type", "default")
    cfg.setdefault("time", f"{int(time_limit_ms or 1000)}ms")
    cfg.setdefault("memory", f"{int(memory_limit_mb or 256)}m")
    ct = (checker_type or "default").strip().lower()
    if ct in ("float", "float_eps"):
        ct = "rcmp6"
    cfg["checker_type"] = ct
    if ct == "testlib" and checker_filename:
        cfg["checker"] = checker_filename
    elif ct in ("rcmp4", "rcmp6", "rcmp9", "yesno", "wcmp", "ncmp", "fcmp"):
        cfg["checker"] = ct
    else:
        cfg.pop("checker", None)
    return yaml.safe_dump(cfg, sort_keys=False, allow_unicode=True)


def _atomic_write_text_break_hardlink(path: Path, text: str) -> None:
    """Atomically replace `path` with a brand-new inode (nlink=1), NEVER mutating shared hardlinks in place."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _atomic_write_bytes_break_hardlink(path: Path, data: bytes) -> None:
    """Atomically replace `path` with a brand-new inode (nlink=1), NEVER mutating shared hardlinks in place."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _backup_testdata_metadata_and_outs(td_dir: Path, bak_dir: Path) -> None:
    """Back up existing `.out`/`.ans`/`config.yaml`/`checker.cpp` once without clobbering original backup."""
    bak_dir.mkdir(parents=True, exist_ok=True)
    for p in td_dir.iterdir():
        if not p.is_file():
            continue
        low = p.name.lower()
        if p.suffix.lower() in (".out", ".ans") or low in ("config.yaml", "checker.cpp"):
            dest = bak_dir / p.name
            if not dest.exists():
                shutil.copy2(p, dest)


def _verify_solution_bundle_worker(
    *,
    problem_ref: str,
    problem_slug: str,
    testdata_path: str | None,
    config_yaml: str | None,
    eval_spec: dict[str, Any] | None,
    samples: list[dict[str, Any]] | None,
    time_limit_ms: int,
    memory_limit_mb: int,
    solutions: list[dict[str, Any]],
    testdata_root: Path,
    compiler: str | None,
    repair_dirty_out: bool = False,
    backup_root: Path | None = None,
    dry_run: bool = False,
    checker_type_override: str | None = None,
    checker_cpp_override: str | None = None,
) -> dict[str, Any]:
    if not solutions:
        return {
            "ok": False,
            "problem_ref": problem_ref,
            "reason": "empty solutions list",
            "solution_reports": [],
        }

    # Resolve checker specification (item override > DB/disk config.yaml > default)
    disk_checker_type, disk_checker_code = resolve_checker_spec(
        testdata_path=testdata_path,
        config_yaml=config_yaml,
        testdata_root=testdata_root,
    )
    eff_checker_code = (checker_cpp_override or "").strip() or disk_checker_code
    raw_ct = (checker_type_override or "").strip().lower()
    if raw_ct in ("float", "float_eps"):
        raw_ct = "rcmp6"
    if eff_checker_code and (raw_ct in ("", "testlib", "spj") or checker_cpp_override):
        eff_checker_type = "testlib"
    elif raw_ct:
        eff_checker_type = raw_ct
    else:
        eff_checker_type = disk_checker_type

    checker_modified = bool(
        (checker_cpp_override and checker_cpp_override.strip())
        or (raw_ct and raw_ct != disk_checker_type)
    )
    td_loc = resolve_testdata_location(testdata_path, testdata_root)
    bak_base = backup_root or Path("/tmp/dirty_out_bak")
    repaired_out_count = 0
    removed_orphan_outs: list[str] = []
    updated_config_yaml: str | None = None
    in_memory_cases: list[AuditTestCase] | None = None

    # -----------------------------------------------------------------------
    # Safe Dual-Solution Consensus Dirty-`.out` Repair Protocol
    # -----------------------------------------------------------------------
    if repair_dirty_out:
        if td_loc is None or not td_loc.is_dir():
            return {
                "ok": False,
                "problem_ref": problem_ref,
                "reason": f"repair-dirty-out requires a writable testdata directory, got '{testdata_path}'",
                "solution_reports": [],
            }
        in_files = sorted(
            [p for p in td_loc.iterdir() if p.is_file() and p.suffix.lower() == ".in"],
            key=lambda p: natural_sort_key(p.name),
        )
        if not in_files:
            return {
                "ok": False,
                "problem_ref": problem_ref,
                "reason": f"repair-dirty-out found no *.in files in {td_loc}",
                "solution_reports": [],
            }

        full_ac_sols = [
            (str(s.get("approach_name") or f"解法 {i + 1}").strip(), str(s.get("std_code") or "").strip())
            for i, s in enumerate(solutions)
            if str(s.get("expected_verdict") or "AC").strip().lower() != "partial"
            and str(s.get("std_code") or "").strip()
        ]
        if len(full_ac_sols) < 2:
            return {
                "ok": False,
                "problem_ref": problem_ref,
                "reason": f"repair-dirty-out requires >= 2 independent full-AC solutions, found {len(full_ac_sols)}",
                "solution_reports": [],
            }
        # Anti-clone guard: at least one pair must be genuinely distinct implementations
        min_pair_sim = min(
            _code_token_similarity(full_ac_sols[i][1], full_ac_sols[j][1])
            for i in range(len(full_ac_sols))
            for j in range(i + 1, len(full_ac_sols))
        )
        if min_pair_sim > 0.94:
            return {
                "ok": False,
                "problem_ref": problem_ref,
                "reason": f"repair-dirty-out rejected identical/cloned solutions (min token similarity={min_pair_sim:.3f} > 0.94)",
                "solution_reports": [],
            }

        gpp = compiler or shutil.which("g++")
        if not gpp:
            return {
                "ok": False,
                "problem_ref": problem_ref,
                "reason": "g++ compiler not found in PATH",
                "solution_reports": [],
            }

        per_timeout = max(2.0, (int(time_limit_ms or 1000) / 1000.0) * 1.5)
        exe_suffix = ".exe" if os.name == "nt" else ""

        with _safe_temp_dir(prefix="v7_repair_") as tmp_dir:
            spj_bin: Path | None = None
            if eff_checker_type == "testlib" and eff_checker_code:
                chk_src = tmp_dir / "checker.cpp"
                chk_bin = tmp_dir / f"checker{exe_suffix}"
                chk_src.write_text(eff_checker_code, encoding="utf-8", newline="\n")
                ok_chk, chk_out, _ = _compile_cpp(gpp, chk_src, chk_bin, asan=False)
                if not ok_chk:
                    return {
                        "ok": False,
                        "problem_ref": problem_ref,
                        "reason": f"SPJ checker CE: {chk_out[:300]}",
                        "solution_reports": [],
                    }
                spj_bin = chk_bin

            compiled_bins: list[tuple[str, Path]] = []
            for s_idx, (s_name, s_code) in enumerate(full_ac_sols):
                src_p = tmp_dir / f"sol_{s_idx}.cpp"
                bin_p = tmp_dir / f"sol_{s_idx}{exe_suffix}"
                src_p.write_text(s_code, encoding="utf-8", newline="\n")
                ok_c, comp_out, _ = _compile_cpp(gpp, src_p, bin_p, asan=False)
                if not ok_c:
                    return {
                        "ok": False,
                        "problem_ref": problem_ref,
                        "reason": f"repair-dirty-out solution '{s_name}' CE: {comp_out[:250]}",
                        "solution_reports": [],
                    }
                compiled_bins.append((s_name, bin_p))

            # Gate 3: Verify ALL full-AC solutions on ALL problem samples BEFORE touching any disk file!
            valid_samples = [
                (str(s.get("input") or ""), str(s.get("output") or ""))
                for s in (samples or [])
                if isinstance(s, dict) and str(s.get("input") or "").strip() and str(s.get("output") or "").strip()
            ]
            for smp_idx, (s_in, s_out) in enumerate(valid_samples, start=1):
                smp_outputs: list[tuple[str, str]] = []
                for s_name, bin_p in compiled_bins:
                    try:
                        proc = subprocess.run(
                            [str(bin_p)],
                            input=s_in,
                            capture_output=True,
                            text=True,
                            timeout=per_timeout,
                            cwd=str(tmp_dir),
                            check=False,
                        )
                    except subprocess.TimeoutExpired:
                        return {
                            "ok": False,
                            "problem_ref": problem_ref,
                            "reason": f"repair-dirty-out TLE on sample #{smp_idx} for '{s_name}'",
                            "solution_reports": [],
                        }
                    if proc.returncode != 0:
                        return {
                            "ok": False,
                            "problem_ref": problem_ref,
                            "reason": f"repair-dirty-out RE on sample #{smp_idx} for '{s_name}' (exit={proc.returncode})",
                            "solution_reports": [],
                        }
                    if spj_bin is not None:
                        sv, sm = run_spj_checker_bin(
                            spj_bin, tmp_dir, input_text=s_in, actual_output=proc.stdout, expected_output=s_out
                        )
                        if sv != "AC":
                            return {
                                "ok": False,
                                "problem_ref": problem_ref,
                                "reason": f"repair-dirty-out SPJ {sv} on sample #{smp_idx} for '{s_name}': {sm}",
                                "solution_reports": [],
                            }
                    elif not check_output_match(proc.stdout, s_out, eff_checker_type):
                        return {
                            "ok": False,
                            "problem_ref": problem_ref,
                            "reason": (
                                f"repair-dirty-out sample #{smp_idx} mismatch for '{s_name}': "
                                f"expected '{' '.join(s_out.split()[:6])[:60]}', "
                                f"got '{' '.join(proc.stdout.split()[:6])[:60]}'"
                            ),
                            "solution_reports": [],
                        }
                    smp_outputs.append((s_name, proc.stdout))

                # On non-SPJ problems, also verify all full-AC solutions agree on every sample
                if spj_bin is None and len(smp_outputs) >= 2:
                    ref_name, ref_out = smp_outputs[0]
                    for o_name, o_out in smp_outputs[1:]:
                        if eff_checker_type in ("rcmp4", "rcmp6", "rcmp9"):
                            same = check_output_match(o_out, ref_out, eff_checker_type)
                        else:
                            same = _normalize_output_lines(o_out) == _normalize_output_lines(ref_out)
                        if not same:
                            return {
                                "ok": False,
                                "problem_ref": problem_ref,
                                "reason": f"repair-dirty-out consensus mismatch on sample #{smp_idx} between '{ref_name}' and '{o_name}'",
                                "solution_reports": [],
                            }

            # Gate 4: Run ALL full-AC solutions on EVERY *.in file & enforce 100% consensus!
            consensus_outputs: list[tuple[Path, str, str]] = []
            for inf in in_files:
                in_txt = inf.read_text(encoding="utf-8", errors="replace")
                case_outs: list[tuple[str, str]] = []
                for s_name, bin_p in compiled_bins:
                    try:
                        proc = subprocess.run(
                            [str(bin_p)],
                            input=in_txt,
                            capture_output=True,
                            text=True,
                            timeout=per_timeout,
                            cwd=str(tmp_dir),
                            check=False,
                        )
                    except subprocess.TimeoutExpired:
                        return {
                            "ok": False,
                            "problem_ref": problem_ref,
                            "reason": f"repair-dirty-out TLE on {inf.name} for '{s_name}' > {per_timeout:.2f}s",
                            "solution_reports": [],
                        }
                    if proc.returncode != 0:
                        return {
                            "ok": False,
                            "problem_ref": problem_ref,
                            "reason": f"repair-dirty-out RE on {inf.name} for '{s_name}' (exit={proc.returncode})",
                            "solution_reports": [],
                        }
                    case_outs.append((s_name, proc.stdout))

                ref_name, ref_out = case_outs[0]
                for o_name, o_out in case_outs[1:]:
                    if spj_bin is not None:
                        sv1, sm1 = run_spj_checker_bin(
                            spj_bin, tmp_dir, input_text=in_txt, actual_output=ref_out, expected_output=o_out
                        )
                        sv2, sm2 = run_spj_checker_bin(
                            spj_bin, tmp_dir, input_text=in_txt, actual_output=o_out, expected_output=ref_out
                        )
                        if sv1 != "AC" or sv2 != "AC":
                            return {
                                "ok": False,
                                "problem_ref": problem_ref,
                                "reason": (
                                    f"repair-dirty-out SPJ cross-check failed on {inf.name} "
                                    f"between '{ref_name}' ({sv1}: {sm1}) and '{o_name}' ({sv2}: {sm2})"
                                ),
                                "solution_reports": [],
                            }
                    elif eff_checker_type in ("rcmp4", "rcmp6", "rcmp9"):
                        if not check_output_match(o_out, ref_out, eff_checker_type):
                            return {
                                "ok": False,
                                "problem_ref": problem_ref,
                                "reason": (
                                    f"repair-dirty-out float consensus mismatch on {inf.name} "
                                    f"between '{ref_name}' and '{o_name}': "
                                    f"'{ref_out.strip()[:50]}' vs '{o_out.strip()[:50]}'"
                                ),
                                "solution_reports": [],
                            }
                    else:
                        if _normalize_output_lines(o_out) != _normalize_output_lines(ref_out):
                            return {
                                "ok": False,
                                "problem_ref": problem_ref,
                                "reason": (
                                    f"repair-dirty-out exact consensus mismatch on {inf.name} "
                                    f"between '{ref_name}' and '{o_name}': "
                                    f"'{' '.join(ref_out.split()[:6])[:60]}' vs '{' '.join(o_out.split()[:6])[:60]}'"
                                ),
                                "solution_reports": [],
                            }

                norm_out = "\n".join(_normalize_output_lines(ref_out)) + "\n"
                consensus_outputs.append((inf, in_txt, norm_out))

        # Gate 5: Backup dirty `.out`s + rewrite consensus `.out`s + prune orphan `.out`/`.ans`
        valid_in_stems = {inf.stem.lower() for inf in in_files}
        if not dry_run:
            _backup_testdata_metadata_and_outs(td_loc, bak_base / (problem_slug or problem_ref))
            for inf, _, norm_out in consensus_outputs:
                out_path = td_loc / f"{inf.stem}.out"
                _atomic_write_text_break_hardlink(out_path, norm_out)
                repaired_out_count += 1
                ans_path = td_loc / f"{inf.stem}.ans"
                if ans_path.is_file():
                    ans_path.unlink()
            for p in list(td_loc.iterdir()):
                if p.is_file() and p.suffix.lower() in (".out", ".ans") and p.stem.lower() not in valid_in_stems:
                    removed_orphan_outs.append(p.name)
                    p.unlink()
            if checker_modified:
                if eff_checker_type == "testlib" and eff_checker_code:
                    _atomic_write_text_break_hardlink(td_loc / "checker.cpp", eff_checker_code)
                disk_cfg_file = td_loc / "config.yaml"
                base_cfg_txt = (
                    config_yaml
                    or (disk_cfg_file.read_text(encoding="utf-8", errors="replace") if disk_cfg_file.is_file() else None)
                )
                updated_config_yaml = _merge_checker_into_config_yaml(
                    base_cfg_txt,
                    time_limit_ms=time_limit_ms,
                    memory_limit_mb=memory_limit_mb,
                    checker_type=eff_checker_type,
                    checker_filename="checker.cpp" if eff_checker_type == "testlib" else None,
                )
                _atomic_write_text_break_hardlink(disk_cfg_file, updated_config_yaml)
        else:
            repaired_out_count = len(consensus_outputs)
            removed_orphan_outs = [
                p.name
                for p in td_loc.iterdir()
                if p.is_file() and p.suffix.lower() in (".out", ".ans") and p.stem.lower() not in valid_in_stems
            ]
            in_memory_cases = [
                AuditTestCase(
                    case_id=f"c{idx}",
                    subtask_id=1,
                    input_text=in_txt,
                    expected_output=norm_out,
                    input_name=inf.name,
                )
                for idx, (inf, in_txt, norm_out) in enumerate(consensus_outputs, start=1)
            ]

    # -----------------------------------------------------------------------
    # Final Real-Judge Verification across ALL Solutions (AC + Partial)
    # -----------------------------------------------------------------------
    if in_memory_cases is not None:
        cases, data_ok, data_err = in_memory_cases, True, ""
    else:
        cases, data_ok, data_err = load_problem_testcases(
            testdata_path=testdata_path,
            config_yaml=updated_config_yaml or config_yaml,
            eval_spec=eval_spec,
            testdata_root=testdata_root,
        )
    if not data_ok or not cases:
        return {
            "ok": False,
            "problem_ref": problem_ref,
            "reason": f"missing or invalid testdata: {data_err}",
            "solution_reports": [],
        }

    optimal_ac_count = 0
    sol_reports: list[dict[str, Any]] = []
    errors: list[str] = []

    for s_idx, sol in enumerate(solutions):
        name = str(sol.get("approach_name") or f"解法 {s_idx + 1}").strip()
        code = str(sol.get("std_code") or "").strip()
        exp_verdict = str(sol.get("expected_verdict") or "AC").strip().lower()
        exp_subtasks = [int(x) for x in (sol.get("expected_subtasks") or []) if str(x).isdigit()]

        res = verify_cpp_solution(
            std_code=code,
            cases=cases,
            time_limit_ms=time_limit_ms,
            compiler=compiler,
            checker_type=eff_checker_type,
            checker_code=eff_checker_code,
        )
        if exp_verdict == "partial":
            if res.verdict == "CE":
                sol_ok = False
                fail_msg = f"partial solution '{name}' failed to compile: {res.reason}"
            elif exp_subtasks:
                missing_st = [st for st in exp_subtasks if st not in res.passed_subtasks]
                sol_ok = len(missing_st) == 0
                fail_msg = (
                    ""
                    if sol_ok
                    else f"partial solution '{name}' failed expected subtasks {missing_st} ({res.reason})"
                )
            else:
                sol_ok = res.passed_cases >= 1
                fail_msg = (
                    ""
                    if sol_ok
                    else f"partial solution '{name}' passed 0/{res.total_cases} cases ({res.reason})"
                )
        else:
            sol_ok = res.verdict == "AC"
            if sol_ok:
                optimal_ac_count += 1
                fail_msg = ""
            else:
                fail_msg = f"optimal solution '{name}' got {res.verdict}: {res.reason}"

        sol_reports.append(
            {
                "approach_name": name,
                "expected_verdict": exp_verdict,
                "verdict": res.verdict,
                "passed_cases": res.passed_cases,
                "total_cases": res.total_cases,
                "passed_subtasks": res.passed_subtasks,
                "ok": sol_ok,
                "reason": fail_msg,
            }
        )
        if not sol_ok:
            errors.append(fail_msg)

    if optimal_ac_count == 0:
        errors.append("at least 1 optimal solution must achieve 100% AC")

    # Install float/SPJ checker onto disk if verification passed without `--repair-dirty-out`
    if not errors and checker_modified and not repair_dirty_out and not dry_run and td_loc is not None and td_loc.is_dir():
        _backup_testdata_metadata_and_outs(td_loc, bak_base / (problem_slug or problem_ref))
        if eff_checker_type == "testlib" and eff_checker_code:
            _atomic_write_text_break_hardlink(td_loc / "checker.cpp", eff_checker_code)
        disk_cfg_file = td_loc / "config.yaml"
        base_cfg_txt = (
            config_yaml
            or (disk_cfg_file.read_text(encoding="utf-8", errors="replace") if disk_cfg_file.is_file() else None)
        )
        updated_config_yaml = _merge_checker_into_config_yaml(
            base_cfg_txt,
            time_limit_ms=time_limit_ms,
            memory_limit_mb=memory_limit_mb,
            checker_type=eff_checker_type,
            checker_filename="checker.cpp" if eff_checker_type == "testlib" else None,
        )
        _atomic_write_text_break_hardlink(disk_cfg_file, updated_config_yaml)

    return {
        "ok": len(errors) == 0,
        "problem_ref": problem_ref,
        "case_count": len(cases),
        "checker_type": eff_checker_type,
        "checker_modified": checker_modified,
        "updated_config_yaml": updated_config_yaml,
        "repaired_out_count": repaired_out_count,
        "removed_orphan_outs": removed_orphan_outs,
        "backup_dir": str(bak_base / (problem_slug or problem_ref)) if (repaired_out_count or checker_modified) and not dry_run else None,
        "reason": "; ".join(errors),
        "solution_reports": sol_reports,
    }


async def run_mode_enrich_solutions(
    db: AsyncSession,
    items: list[dict[str, Any]],
    *,
    tenant_id: str,
    testdata_root: Path,
    workers: int = 4,
    dry_run: bool = False,
    replace_unverified: bool = False,
    repair_dirty_out: bool = False,
    backup_root: Path | None = None,
    compiler: str | None = None,
) -> dict[str, Any]:
    # Preload canonical node_code -> node_id map (1 query)
    node_rows = (
        await db.execute(select(KnowledgeNode.code, KnowledgeNode.id).where(KnowledgeNode.tenant_id == tenant_id))
    ).all()
    node_id_by_code = {code: nid for code, nid in node_rows}

    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    jobs: list[tuple[int, dict[str, Any], Problem]] = []

    for idx, item in enumerate(items):
        prob: Problem | None = None
        if item.get("id") or item.get("problem_id"):
            pid_val = str(item.get("id") or item.get("problem_id"))
            prob = (
                await db.execute(
                    select(Problem)
                    .options(selectinload(Problem.solutions))
                    .where(Problem.tenant_id == tenant_id, Problem.id == pid_val)
                )
            ).scalar_one_or_none()
        if prob is None and item.get("slug"):
            prob = (
                await db.execute(
                    select(Problem)
                    .options(selectinload(Problem.solutions))
                    .where(Problem.tenant_id == tenant_id, Problem.slug == str(item["slug"]))
                )
            ).scalar_one_or_none()
        if prob is None and (item.get("pid") or item.get("code")):
            pid_or_code = str(item.get("pid") or item.get("code"))
            prob = (
                await db.execute(
                    select(Problem)
                    .options(selectinload(Problem.solutions))
                    .where(Problem.tenant_id == tenant_id, Problem.pid == pid_or_code)
                )
            ).scalars().first()

        if prob is None:
            rejected.append(
                {
                    "index": idx,
                    "ref": item.get("id") or item.get("pid") or item.get("slug"),
                    "reason": "problem not found in DB",
                }
            )
            continue

        sols = item.get("solutions")
        if not isinstance(sols, list) or not sols:
            rejected.append({"index": idx, "ref": prob.pid, "reason": "missing or empty solutions[]"})
            continue

        jobs.append((idx, item, prob))

    loop = asyncio.get_running_loop()
    max_workers = max(1, min(int(workers or 4), 8))
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = [
            loop.run_in_executor(
                pool,
                lambda _item=it, _prob=pr: _verify_solution_bundle_worker(
                    problem_ref=_prob.pid or _prob.slug,
                    problem_slug=_prob.slug,
                    testdata_path=_prob.testdata_path,
                    config_yaml=_prob.config_yaml,
                    eval_spec=_prob.eval_spec or {},
                    samples=_item.get("samples") or _prob.samples or [],
                    time_limit_ms=int(_prob.time_limit_ms or 1000),
                    memory_limit_mb=int(_prob.memory_limit_mb or 256),
                    solutions=_item["solutions"],
                    testdata_root=testdata_root,
                    compiler=compiler,
                    repair_dirty_out=bool(repair_dirty_out or _item.get("repair_dirty_out")),
                    backup_root=backup_root,
                    dry_run=dry_run,
                    checker_type_override=_item.get("checker_type"),
                    checker_cpp_override=_item.get("checker_cpp") or _item.get("checker_code"),
                ),
            )
            for _, it, pr in jobs
        ]
        results = await asyncio.gather(*futs)

    now_utc = datetime.now(timezone.utc)
    touched_pids: list[str] = []
    total_replaced_unverified = 0
    total_repaired_out_files = 0
    total_removed_orphans = 0
    for (idx, item, prob), vres in zip(jobs, results):
        if not vres["ok"]:
            rejected.append(
                {
                    "index": idx,
                    "problem_id": prob.id,
                    "pid": prob.pid,
                    "reason": vres["reason"],
                    "solution_reports": vres["solution_reports"],
                }
            )
            continue

        stale_sols = [s for s in list(prob.solutions or []) if not bool(s.is_verified)]
        replaced_cnt = len(stale_sols) if replace_unverified else 0
        prev_audit_status = str(prob.audit_status or "")
        repaired_cnt = int(vres.get("repaired_out_count") or 0)
        orphans = list(vres.get("removed_orphan_outs") or [])

        if not dry_run:
            if replace_unverified and stale_sols:
                for stale in stale_sols:
                    prob.solutions.remove(stale)
                    await db.delete(stale)
                await db.flush()
                total_replaced_unverified += len(stale_sols)

            existing_by_name = {s.approach_name.strip(): s for s in (prob.solutions or [])}
            best_ac_code = ""
            for s_idx, sol in enumerate(item["solutions"]):
                name = str(sol.get("approach_name") or f"解法 {s_idx + 1}").strip()
                req_ids = list(sol.get("required_node_ids") or [])
                for nc in sol.get("required_node_codes") or []:
                    if nc in node_id_by_code and node_id_by_code[nc] not in req_ids:
                        req_ids.append(node_id_by_code[nc])
                six = normalize_six_part_analysis(sol.get("six_part_analysis"))
                code_str = str(sol.get("std_code") or "")
                exp_v = str(sol.get("expected_verdict") or "AC").strip().lower()
                if exp_v != "partial" and code_str.strip():
                    best_ac_code = code_str
                existing = existing_by_name.get(name)
                if existing is not None:
                    existing.time_complexity = str(sol.get("time_complexity") or existing.time_complexity)
                    existing.space_complexity = str(sol.get("space_complexity") or existing.space_complexity)
                    existing.target_stage = str(sol.get("target_stage") or existing.target_stage)
                    existing.required_node_ids = req_ids or existing.required_node_ids
                    existing.six_part_analysis = six
                    existing.std_code = code_str
                    existing.is_verified = True
                    existing.sort_order = int(sol.get("sort_order", s_idx))
                else:
                    new_sol = ProblemSolution(
                        tenant_id=tenant_id,
                        problem_id=prob.id,
                        approach_name=name,
                        time_complexity=str(sol.get("time_complexity") or ""),
                        space_complexity=str(sol.get("space_complexity") or ""),
                        target_stage=str(sol.get("target_stage") or "Phase 2"),
                        required_node_ids=req_ids,
                        six_part_analysis=six,
                        std_code=code_str,
                        is_verified=True,
                        sort_order=int(sol.get("sort_order", s_idx)),
                    )
                    prob.solutions.append(new_sol)
                    existing_by_name[name] = new_sol

            if best_ac_code:
                if hasattr(prob, "std_code"):
                    setattr(prob, "std_code", best_ac_code)
                if isinstance(prob.eval_spec, dict) and "std_code" in prob.eval_spec:
                    prob.eval_spec = {**prob.eval_spec, "std_code": best_ac_code}

            if vres.get("updated_config_yaml"):
                prob.config_yaml = str(vres["updated_config_yaml"])

            total_repaired_out_files += repaired_cnt
            total_removed_orphans += len(orphans)

            prob.audit_status = "verified"
            prob.audited_by = _AUDITOR_TAG
            prob.audited_at = now_utc
            if repaired_cnt > 0:
                prob.audit_notes = (
                    f"已由 V7 双代理双解共识修复脏测试点({repaired_cnt}点"
                    + (f"/清孤儿{len(orphans)}个" if orphans else "")
                    + ")并真机全点 AC 验真"
                )
            elif vres.get("checker_modified"):
                prob.audit_notes = f"已由 V7 双代理配置判分器({vres.get('checker_type')})并真机全点 AC 验真"
            elif replace_unverified and (stale_sols or prev_audit_status == "needs_fix"):
                prob.audit_notes = "已由 V7 双代理修复坏标程并真机全点 AC 验真"
            else:
                prob.audit_notes = (
                    f"双代理多解真机核验通过: {len(item['solutions'])} 条解法 ({vres['case_count']} 点)"
                )
            touched_pids.append(prob.id)

        accepted.append(
            {
                "index": idx,
                "problem_id": prob.id,
                "pid": prob.pid,
                "solutions_verified": len(item["solutions"]),
                "replaced_unverified_count": replaced_cnt,
                "repaired_out_count": repaired_cnt,
                "removed_orphan_outs": orphans,
                "checker_type": vres.get("checker_type", "default"),
                "backup_dir": vres.get("backup_dir"),
                "case_count": vres["case_count"],
            }
        )

    if not dry_run and touched_pids:
        await db.commit()
        for pid in touched_pids:
            await cache.delete(f"problem_meta:{tenant_id}:{pid}")

    return {
        "ok": True,
        "mode": "enrich-solutions",
        "dry_run": dry_run,
        "replace_unverified": replace_unverified,
        "repair_dirty_out": repair_dirty_out,
        "total_replaced_unverified": total_replaced_unverified,
        "total_repaired_out_files": total_repaired_out_files,
        "total_removed_orphans": total_removed_orphans,
        "total_input": len(items),
        "accepted_count": len(accepted),
        "rejected_count": len(rejected),
        "accepted": accepted,
        "rejected": rejected,
    }


# ---------------------------------------------------------------------------
# Mode 3: `import-objective` (GESP 1-8 / CSP-S Prelim Objective Papers)
# ---------------------------------------------------------------------------
def _validate_objective_item(
    item: dict[str, Any], node_by_code: dict[str, KnowledgeNode], node_by_id: dict[str, KnowledgeNode]
) -> tuple[bool, str, KnowledgeNode | None, list[dict[str, Any]], str]:
    title = str(item.get("title") or "").strip()
    if not title:
        return False, "missing title", None, [], ""

    raw_node = str(item.get("node_code") or item.get("primary_kp") or item.get("node_id") or "").strip()
    node = node_by_code.get(raw_node) or node_by_id.get(raw_node)
    if node is None:
        return False, f"unknown node_code/primary_kp '{raw_node}'", None, [], ""

    raw_qs = item.get("questions") or (item.get("eval_spec") or {}).get("questions")
    if not isinstance(raw_qs, list) or not raw_qs:
        return False, "missing or empty questions[]", node, [], ""

    norm_qs: list[dict[str, Any]] = []
    md_blocks: list[str] = []

    for q_idx, rq in enumerate(raw_qs, start=1):
        if not isinstance(rq, dict):
            return False, f"question #{q_idx} is not an object", node, [], ""
        qid = str(rq.get("id") or q_idx)
        qtype = str(rq.get("type") or "select").strip().lower()
        if qtype in ("single", "single_choice"):
            qtype = "select"
        elif qtype in ("multi", "multi_choice"):
            qtype = "multiselect"
        elif qtype in ("blank", "fill_blank"):
            qtype = "input"
        if qtype not in ("select", "multiselect", "input"):
            return False, f"question #{qid} invalid type '{qtype}'", node, [], ""

        prompt = str(rq.get("prompt") or rq.get("stem") or "").strip()
        if not prompt:
            return False, f"question #{qid} missing prompt", node, [], ""

        explanation = str(rq.get("explanation") or "").strip()
        if not explanation:
            return False, f"question #{qid} missing explanation", node, [], ""

        raw_score = rq.get("max_score") if rq.get("max_score") is not None else rq.get("score")
        try:
            score_val = int(raw_score) if raw_score is not None else 0
        except (TypeError, ValueError):
            score_val = 0
        if score_val <= 0:
            return False, f"question #{qid} must have positive score/max_score", node, [], ""

        expected = rq.get("expected") if rq.get("expected") is not None else rq.get("answer")
        if expected is None or expected == "" or expected == []:
            return False, f"question #{qid} missing expected/answer", node, [], ""

        options_out: list[dict[str, str]] = []
        choices_out: list[str] = []
        if qtype in ("select", "multiselect"):
            raw_opts = rq.get("options") or rq.get("choices")
            if not isinstance(raw_opts, list) or len(raw_opts) < 2:
                return False, f"question #{qid} requires >= 2 options/choices", node, [], ""
            for o_idx, opt in enumerate(raw_opts):
                default_k = chr(ord("A") + o_idx)
                if isinstance(opt, dict):
                    k = str(opt.get("key") or opt.get("label") or default_k).strip().upper()
                    t = str(opt.get("text") or opt.get("label") or "").strip()
                    if not t:
                        return False, f"question #{qid} option {k} has empty text", node, [], ""
                    options_out.append({"key": k, "text": t})
                    choices_out.append(k)
                else:
                    s = str(opt).strip()
                    m = re.match(r"^([A-F])[.、:：)\s]+(.+)$", s)
                    if m:
                        options_out.append({"key": m.group(1).upper(), "text": m.group(2).strip()})
                        choices_out.append(m.group(1).upper())
                    else:
                        options_out.append({"key": default_k, "text": s})
                        choices_out.append(default_k)

            if qtype == "select":
                exp_k = str(expected).strip().upper()[:1]
                if exp_k not in choices_out:
                    return False, f"question #{qid} expected '{exp_k}' not in choices {choices_out}", node, [], ""
                expected = exp_k
            else:
                exp_list = (
                    [str(x).strip().upper()[:1] for x in expected]
                    if isinstance(expected, list)
                    else [x.strip().upper()[:1] for x in re.split(r"[,\s]+", str(expected)) if x.strip()]
                )
                if not exp_list or any(k not in choices_out for k in exp_list):
                    return False, f"question #{qid} multiselect expected {exp_list} invalid", node, [], ""
                expected = exp_list

        q_entry: dict[str, Any] = {
            "id": qid,
            "type": qtype,
            "prompt": prompt,
            "expected": expected,
            "max_score": score_val,
            "choices": choices_out,
            "options": options_out,
            "explanation": explanation,
        }
        if rq.get("node_code"):
            q_entry["node_code"] = str(rq["node_code"])
        norm_qs.append(q_entry)

        marker = (
            f"{{{{ multiselect({qid}) }}}}"
            if qtype == "multiselect"
            else (f"{{{{ input({qid}) }}}}" if qtype == "input" else f"{{{{ select({qid}) }}}}")
        )
        opt_lines = "\n".join(f"- {o['key']}. {o['text']}" for o in options_out)
        md_blocks.append(f"### 第 {qid} 题（{score_val} 分）\n\n{prompt}\n\n{marker}" + (f"\n{opt_lines}" if opt_lines else ""))

    content_md = str(item.get("content_md") or "").strip() or "\n\n".join(md_blocks)
    return True, "", node, norm_qs, content_md


async def run_mode_import_objective(
    db: AsyncSession,
    items: list[dict[str, Any]],
    *,
    tenant_id: str,
    dry_run: bool = False,
) -> dict[str, Any]:
    nodes = (
        await db.execute(select(KnowledgeNode).where(KnowledgeNode.tenant_id == tenant_id))
    ).scalars().all()
    node_by_code = {n.code: n for n in nodes}
    node_by_id = {n.id: n for n in nodes}

    tracks = (await db.execute(select(Track).where(Track.tenant_id == tenant_id))).scalars().all()
    track_by_code = {t.code: t for t in tracks}

    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    now_utc = datetime.now(timezone.utc)
    touched_pids: list[str] = []

    for idx, item in enumerate(items):
        ok, err, node, norm_qs, content_md = _validate_objective_item(item, node_by_code, node_by_id)
        if not ok or node is None:
            rejected.append({"index": idx, "ref": item.get("pid") or item.get("slug") or item.get("title"), "reason": err})
            continue

        pid = str(item.get("pid") or item.get("code") or f"OBJ{idx + 1:04d}").strip()[:40]
        slug = _safe_slug(str(item.get("slug") or pid))
        pools = list(item.get("usage_pools") or ["practice_pool"])
        if item.get("exam_reserved") is True and "exam_reserved" not in pools:
            pools.append("exam_reserved")
        track_id = (
            track_by_code[item["track_code"]].id
            if item.get("track_code") in track_by_code
            else node.track_id
        )

        if not dry_run:
            existing = (
                await db.execute(
                    select(Problem)
                    .options(selectinload(Problem.node_links))
                    .where(Problem.tenant_id == tenant_id, Problem.slug == slug)
                )
            ).scalar_one_or_none()
            eval_spec: dict[str, Any] = {"type": "objective", "questions": norm_qs}
            source_meta = build_source_meta_from_item(item)
            if source_meta:
                eval_spec["source_meta"] = source_meta
            resolved_series = _resolve_import_source_series(item, pid, default="gesp")
            if existing is None:
                prob = Problem(
                    tenant_id=tenant_id,
                    track_id=track_id,
                    node_id=node.id,
                    slug=slug,
                    pid=pid,
                    title=str(item["title"]).strip()[:200],
                    competition="oi",
                    kind="oi_objective",
                    difficulty=int(item.get("difficulty") or 2),
                    difficulty_rating=int(item.get("difficulty_rating") or 1000),
                    cognitive_level=str(item.get("cognitive_level") or "T2"),
                    source_series=resolved_series,
                    quality_tier=str(item.get("quality_tier") or "A"),
                    usage_pools=pools,
                    copyright_status="clean",
                    dimension_weights=normalize_dimension_weights(
                        item.get("dimension_weights") or {"theory": 0.7, "impl": 0.15, "thinking": 0.15}
                    ),
                    content_md=content_md,
                    tags=list(item.get("tags") or []),
                    eval_spec=eval_spec,
                    is_archived=False,
                    audit_status="verified",
                    audit_notes=f"V7 客观卷结构校验通过 ({len(norm_qs)} 小题)",
                    audited_at=now_utc,
                    audited_by=_AUDITOR_TAG,
                )
                db.add(prob)
                await db.flush()
                db.add(
                    ProblemKnowledgeNode(
                        tenant_id=tenant_id,
                        problem_id=prob.id,
                        node_id=node.id,
                        is_primary=True,
                        role="practice",
                        weight=1.0,
                    )
                )
            else:
                prob = existing
                prob.track_id = track_id
                prob.node_id = node.id
                prob.pid = pid
                prob.title = str(item["title"]).strip()[:200]
                prob.difficulty = int(item.get("difficulty") or prob.difficulty)
                prob.difficulty_rating = int(item.get("difficulty_rating") or prob.difficulty_rating)
                if item.get("source_series") or item.get("source"):
                    prob.source_series = resolved_series
                prob.quality_tier = str(item.get("quality_tier") or prob.quality_tier)
                prob.usage_pools = pools
                prob.content_md = content_md
                prob.tags = list(item.get("tags") or prob.tags)
                prob.eval_spec = eval_spec
                prob.is_archived = False
                prob.audit_status = "verified"
                prob.audit_notes = f"V7 客观卷结构校验通过 ({len(norm_qs)} 小题)"
                prob.audited_at = now_utc
                prob.audited_by = _AUDITOR_TAG
                if all(lnk.node_id != node.id for lnk in (prob.node_links or [])):
                    db.add(
                        ProblemKnowledgeNode(
                            tenant_id=tenant_id,
                            problem_id=prob.id,
                            node_id=node.id,
                            is_primary=True,
                            role="practice",
                            weight=1.0,
                        )
                    )
            touched_pids.append(prob.id)

        accepted.append({"index": idx, "slug": slug, "pid": pid, "question_count": len(norm_qs)})

    if not dry_run and touched_pids:
        await db.commit()
        for pid in touched_pids:
            await cache.delete(f"problem_meta:{tenant_id}:{pid}")
        await invalidate_v3_curriculum_cache(tenant_id)
        await invalidate_track_cache(tenant_id)

    return {
        "ok": True,
        "mode": "import-objective",
        "dry_run": dry_run,
        "total_input": len(items),
        "accepted_count": len(accepted),
        "rejected_count": len(rejected),
        "accepted": accepted,
        "rejected": rejected,
    }


# ---------------------------------------------------------------------------
# Mode 4: `import-coding` (Compact <=250KB ZIP + ASan + g++ -O2 Full AC)
# ---------------------------------------------------------------------------
def _build_and_verify_coding_worker(
    item: dict[str, Any],
    *,
    max_zip_bytes: int,
    compiler: str | None,
) -> dict[str, Any]:
    """Generate/stage testdata, check <=250KB compact zip, run ASan + -O2 on all solutions."""
    slug = _safe_slug(str(item.get("slug") or item.get("pid") or item.get("code") or item.get("title") or "prob"))
    solutions = item.get("solutions")
    if not isinstance(solutions, list) or not solutions:
        return {"ok": False, "slug": slug, "reason": "missing or empty solutions[]"}

    optimal_sols = [
        s for s in solutions if isinstance(s, dict) and str(s.get("expected_verdict") or "AC").lower() != "partial"
    ]
    if not optimal_sols or not str(optimal_sols[0].get("std_code") or "").strip():
        return {"ok": False, "slug": slug, "reason": "at least 1 optimal solution with non-empty std_code is required"}

    gpp = compiler or shutil.which("g++")
    if not gpp:
        return {"ok": False, "slug": slug, "reason": "g++ compiler not found in PATH"}

    time_limit_ms = int(item.get("time_limit_ms") or 1000)
    memory_limit_mb = int(item.get("memory_limit_mb") or 256)
    primary_code = str(optimal_sols[0]["std_code"])

    with _safe_temp_dir(prefix="v7_coding_stage_") as tmp_dir:
        exe_suffix = ".exe" if os.name == "nt" else ""
        # Compile primary optimal std_code once (used both to generate missing outputs & verify)
        primary_src = tmp_dir / "primary_std.cpp"
        primary_bin = tmp_dir / f"primary_std{exe_suffix}"
        primary_src.write_text(primary_code, encoding="utf-8", newline="\n")
        ok_p, p_comp_out, _ = _compile_cpp(gpp, primary_src, primary_bin, asan=False)
        if not ok_p:
            return {
                "ok": False,
                "slug": slug,
                "reason": f"primary optimal solution CE: {p_comp_out[:300]}",
            }

        # Collect raw testcase tuples: (subtask_id, case_name_stem, input_text, expected_output_or_None)
        staged_cases: list[tuple[int, str, str, str | None]] = []
        subtask_meta: dict[int, dict[str, Any]] = {}

        gen_code = str(item.get("testdata_generator") or "").strip()
        raw_subtasks = item.get("subtasks")
        raw_testcases = item.get("testcases") or (item.get("eval_spec") or {}).get("testcases")

        if gen_code:
            gen_path = tmp_dir / "gen.py"
            gen_path.write_text(gen_code, encoding="utf-8", newline="\n")
            gen_specs = item.get("generator_cases")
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
                        st_cases = [{"seed": i + 1} for i in range(st_cases)]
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
                            return {"ok": False, "slug": slug, "reason": f"testdata_generator timed out on case #{c_seq}"}
                        if gp.returncode != 0 or not gp.stdout.strip():
                            return {
                                "ok": False,
                                "slug": slug,
                                "reason": f"testdata_generator failed on case #{c_seq}: {(gp.stderr or 'empty stdout')[:250]}",
                            }
                        staged_cases.append((sid, f"{c_seq}", gp.stdout, None))
            elif isinstance(gen_specs, list) and gen_specs:
                for c_seq, gc in enumerate(gen_specs, start=1):
                    sid = int(gc.get("subtask_id", 1)) if isinstance(gc, dict) else 1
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
                        return {"ok": False, "slug": slug, "reason": f"testdata_generator timed out on case #{c_seq}"}
                    if gp.returncode != 0 or not gp.stdout.strip():
                        return {
                            "ok": False,
                            "slug": slug,
                            "reason": f"testdata_generator failed on case #{c_seq}: {(gp.stderr or 'empty stdout')[:250]}",
                        }
                    staged_cases.append((sid, f"{c_seq}", gp.stdout, None))
            else:
                case_cnt = max(1, min(int(item.get("case_count") or 10), 20))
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
                        return {"ok": False, "slug": slug, "reason": f"testdata_generator timed out on case #{c_seq}"}
                    if gp.returncode != 0 or not gp.stdout.strip():
                        return {
                            "ok": False,
                            "slug": slug,
                            "reason": f"testdata_generator failed on case #{c_seq}: {(gp.stderr or 'empty stdout')[:250]}",
                        }
                    staged_cases.append((1, f"{c_seq}", gp.stdout, None))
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
                    if not isinstance(tc, dict):
                        continue
                    c_seq += 1
                    in_t = str(tc.get("input") or "")
                    exp_t = tc.get("expected_output") if tc.get("expected_output") is not None else tc.get("output")
                    staged_cases.append((sid, f"{c_seq}", in_t, str(exp_t) if exp_t is not None else None))
        elif isinstance(raw_testcases, list) and raw_testcases:
            for c_seq, tc in enumerate(raw_testcases, start=1):
                if not isinstance(tc, dict):
                    continue
                sid = int(tc.get("subtask_id") or 1)
                in_t = str(tc.get("input") or "")
                exp_t = tc.get("expected_output") if tc.get("expected_output") is not None else tc.get("output")
                staged_cases.append((sid, f"{c_seq}", in_t, str(exp_t) if exp_t is not None else None))

        if not staged_cases:
            return {"ok": False, "slug": slug, "reason": "no testcases or testdata_generator provided"}

        # Generate any missing .out using primary optimal binary
        per_timeout = max(2.0, (time_limit_ms / 1000.0) * 1.5)
        final_cases: list[AuditTestCase] = []
        case_files: dict[str, str] = {}
        subtask_case_names: dict[int, list[tuple[str, str]]] = {}

        for sid, stem, in_t, exp_t in staged_cases:
            out_t = exp_t
            if out_t is None:
                try:
                    rp = subprocess.run(
                        [str(primary_bin)],
                        input=in_t,
                        capture_output=True,
                        text=True,
                        timeout=per_timeout,
                        cwd=str(tmp_dir),
                        check=False,
                    )
                except subprocess.TimeoutExpired:
                    return {"ok": False, "slug": slug, "reason": f"primary std timed out generating output for case {stem}"}
                if rp.returncode != 0:
                    return {
                        "ok": False,
                        "slug": slug,
                        "reason": f"primary std RE generating output for case {stem}: {(rp.stderr or '')[:200]}",
                    }
                out_t = rp.stdout

            in_fn = f"{stem}.in"
            out_fn = f"{stem}.out"
            case_files[in_fn] = in_t
            case_files[out_fn] = out_t
            subtask_case_names.setdefault(sid, []).append((in_fn, out_fn))
            final_cases.append(
                AuditTestCase(
                    case_id=f"s{sid}_{stem}",
                    subtask_id=sid,
                    input_text=in_t,
                    expected_output=out_t,
                    input_name=in_fn,
                )
            )

        # Build Hydro config.yaml with multi-Subtask scores summing to 100
        sids = sorted(subtask_case_names.keys())
        declared_sum = sum(int(subtask_meta.get(sid, {}).get("score") or 0) for sid in sids)
        default_scores = _distribute_scores(100, len(sids))
        cfg_subtasks: list[dict[str, Any]] = []
        for idx_s, sid in enumerate(sids):
            st_score = (
                int(subtask_meta[sid]["score"])
                if declared_sum == 100 and subtask_meta.get(sid, {}).get("score", 0) > 0
                else default_scores[idx_s]
            )
            st_type = str(subtask_meta.get(sid, {}).get("type") or ("sum" if len(sids) == 1 else "min"))
            cfg_subtasks.append(
                {
                    "id": sid,
                    "type": st_type,
                    "score": st_score,
                    "cases": [{"input": inf, "output": outf} for inf, outf in subtask_case_names[sid]],
                }
            )
        config_yaml = yaml.safe_dump(
            {
                "type": "default",
                "time": f"{time_limit_ms}ms",
                "memory": f"{memory_limit_mb}m",
                "subtasks": cfg_subtasks,
            },
            sort_keys=False,
            allow_unicode=True,
        )

        # Build compact ZIP_DEFLATED testdata.zip and enforce strict <= 250 KB cap
        zip_path = tmp_dir / "testdata.zip"
        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            zf.writestr("config.yaml", config_yaml.encode("utf-8"))
            for fn, txt in case_files.items():
                zf.writestr(fn, txt.encode("utf-8"))
        zip_bytes = zip_path.read_bytes()
        if len(zip_bytes) > max_zip_bytes:
            return {
                "ok": False,
                "slug": slug,
                "reason": (
                    f"compact testdata.zip size {len(zip_bytes)} bytes exceeds "
                    f"{max_zip_bytes} bytes ({max_zip_bytes // 1024} KB) limit"
                ),
                "zip_bytes": len(zip_bytes),
            }

        # Build small sample pool for ASan/UBSan safety verification
        small_samples: list[AuditTestCase] = []
        for s_i, smp in enumerate(item.get("samples") or [], start=1):
            if isinstance(smp, dict) and (smp.get("input") or smp.get("output")):
                small_samples.append(
                    AuditTestCase(
                        case_id=f"sample_{s_i}",
                        subtask_id=1,
                        input_text=str(smp.get("input") or ""),
                        expected_output=str(smp.get("output") or ""),
                        input_name=f"sample_{s_i}.in",
                    )
                )
        for fc in final_cases:
            if len(small_samples) >= 5:
                break
            if len(fc.input_text) <= 8192:
                small_samples.append(fc)

        # Verify EVERY solution: optimal -> ASan on small + 100% AC on all; partial -> compiles + expected subtasks
        sol_reports: list[dict[str, Any]] = []
        errors: list[str] = []
        asan_mode_used = "none"

        for s_idx, sol in enumerate(solutions):
            if not isinstance(sol, dict):
                continue
            name = str(sol.get("approach_name") or f"解法 {s_idx + 1}").strip()
            code = str(sol.get("std_code") or "").strip()
            exp_verdict = str(sol.get("expected_verdict") or "AC").strip().lower()
            exp_subtasks = [int(x) for x in (sol.get("expected_subtasks") or []) if str(x).isdigit()]

            is_opt = exp_verdict != "partial"
            res = verify_cpp_solution(
                std_code=code,
                cases=final_cases,
                time_limit_ms=time_limit_ms,
                compiler=gpp,
                run_asan_on_small=is_opt,
                small_cases_override=small_samples if is_opt else None,
            )
            if is_opt and res.asan_mode != "none":
                asan_mode_used = res.asan_mode

            if is_opt:
                sol_ok = res.verdict == "AC"
                fail_msg = "" if sol_ok else f"optimal solution '{name}' failed ({res.verdict}): {res.reason}"
            else:
                if res.verdict == "CE":
                    sol_ok = False
                    fail_msg = f"partial solution '{name}' CE: {res.reason}"
                elif exp_subtasks:
                    miss = [st for st in exp_subtasks if st not in res.passed_subtasks]
                    sol_ok = len(miss) == 0
                    fail_msg = "" if sol_ok else f"partial solution '{name}' missed subtasks {miss}: {res.reason}"
                else:
                    sol_ok = res.passed_cases >= 1
                    fail_msg = "" if sol_ok else f"partial solution '{name}' passed 0 cases: {res.reason}"

            sol_reports.append(
                {
                    "approach_name": name,
                    "expected_verdict": exp_verdict,
                    "verdict": res.verdict,
                    "passed_cases": res.passed_cases,
                    "total_cases": res.total_cases,
                    "ok": sol_ok,
                    "reason": fail_msg,
                }
            )
            if not sol_ok:
                errors.append(fail_msg)

        if errors:
            return {
                "ok": False,
                "slug": slug,
                "reason": "; ".join(errors),
                "zip_bytes": len(zip_bytes),
                "asan_mode": asan_mode_used,
                "solution_reports": sol_reports,
            }

        return {
            "ok": True,
            "slug": slug,
            "config_yaml": config_yaml,
            "case_files": case_files,
            "zip_bytes": zip_bytes,
            "zip_size": len(zip_bytes),
            "case_count": len(final_cases),
            "subtask_count": len(sids),
            "asan_mode": asan_mode_used,
            "solution_reports": sol_reports,
        }


def _persist_compact_testdata(target_dir: Path, config_yaml: str, case_files: dict[str, str], zip_bytes: bytes) -> None:
    target_dir.mkdir(parents=True, exist_ok=True)
    for old in target_dir.iterdir():
        if old.is_file() and (old.suffix.lower() in (".in", ".out", ".ans", ".zip") or old.name == "config.yaml"):
            old.unlink()
    _atomic_write_bytes_break_hardlink(target_dir / "testdata.zip", zip_bytes)
    _atomic_write_text_break_hardlink(target_dir / "config.yaml", config_yaml)
    for fn, txt in case_files.items():
        _atomic_write_text_break_hardlink(target_dir / fn, txt)


async def run_mode_import_coding(
    db: AsyncSession,
    items: list[dict[str, Any]],
    *,
    tenant_id: str,
    testdata_dir: Path,
    workers: int = 4,
    max_zip_kb: int = 250,
    dry_run: bool = False,
    compiler: str | None = None,
) -> dict[str, Any]:
    nodes = (
        await db.execute(select(KnowledgeNode).where(KnowledgeNode.tenant_id == tenant_id))
    ).scalars().all()
    node_by_code = {n.code: n for n in nodes}
    node_by_id = {n.id: n for n in nodes}

    tracks = (await db.execute(select(Track).where(Track.tenant_id == tenant_id))).scalars().all()
    track_by_code = {t.code: t for t in tracks}

    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    valid_jobs: list[tuple[int, dict[str, Any], KnowledgeNode]] = []

    for idx, item in enumerate(items):
        title = str(item.get("title") or "").strip()
        content_md = str(item.get("content_md") or "").strip()
        raw_node = str(item.get("node_code") or item.get("primary_kp") or item.get("node_id") or "").strip()
        node = node_by_code.get(raw_node) or node_by_id.get(raw_node)
        if not title:
            rejected.append({"index": idx, "ref": item.get("pid") or item.get("slug"), "reason": "missing title"})
            continue
        if not content_md:
            rejected.append({"index": idx, "ref": item.get("pid") or title, "reason": "missing content_md"})
            continue
        if node is None:
            rejected.append({"index": idx, "ref": item.get("pid") or title, "reason": f"unknown node_code '{raw_node}'"})
            continue
        valid_jobs.append((idx, item, node))

    max_zip_bytes = max(16, int(max_zip_kb or 250)) * 1024
    max_workers = max(1, min(int(workers or 4), 8))
    loop = asyncio.get_running_loop()

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = [
            loop.run_in_executor(
                pool,
                lambda _it=it: _build_and_verify_coding_worker(
                    _it, max_zip_bytes=max_zip_bytes, compiler=compiler
                ),
            )
            for _, it, _ in valid_jobs
        ]
        results = await asyncio.gather(*futs)

    now_utc = datetime.now(timezone.utc)
    touched_pids: list[str] = []

    for (idx, item, primary_node), bres in zip(valid_jobs, results):
        if not bres["ok"]:
            rejected.append(
                {
                    "index": idx,
                    "ref": item.get("pid") or item.get("slug") or item.get("title"),
                    "reason": bres["reason"],
                    "zip_bytes": bres.get("zip_bytes"),
                    "solution_reports": bres.get("solution_reports") or [],
                }
            )
            continue

        slug = bres["slug"]
        pid = str(item.get("pid") or item.get("code") or slug.upper()).strip()[:40]
        pools = list(item.get("usage_pools") or ["practice_pool"])
        if item.get("exam_reserved") is True and "exam_reserved" not in pools:
            pools.append("exam_reserved")
        elif item.get("exam_reserved") is False:
            pools = [p for p in pools if p != "exam_reserved"] or ["practice_pool"]

        target_td_dir = (testdata_dir / slug).resolve()
        track_id = (
            track_by_code[item["track_code"]].id
            if item.get("track_code") in track_by_code
            else primary_node.track_id
        )

        if not dry_run:
            await asyncio.to_thread(
                _persist_compact_testdata,
                target_td_dir,
                bres["config_yaml"],
                bres["case_files"],
                bres["zip_bytes"],
            )

            existing = (
                await db.execute(
                    select(Problem)
                    .options(selectinload(Problem.solutions), selectinload(Problem.node_links))
                    .where(Problem.tenant_id == tenant_id, Problem.slug == slug)
                )
            ).scalar_one_or_none()

            audit_note = (
                f"V7 真机+ASan({bres['asan_mode']})核验通过: {len(item['solutions'])} 解法, "
                f"{bres['subtask_count']} Subtask / {bres['case_count']} 点, "
                f"zip={bres['zip_size']}B"
            )
            resolved_series = _resolve_import_source_series(item, pid, default="original")
            source_meta = build_source_meta_from_item(item)
            if existing is None:
                prob = Problem(
                    tenant_id=tenant_id,
                    track_id=track_id,
                    node_id=primary_node.id,
                    slug=slug,
                    pid=pid,
                    title=str(item["title"]).strip()[:200],
                    competition="oi",
                    kind="oi_code",
                    difficulty=int(item.get("difficulty") or 3),
                    difficulty_rating=int(item.get("difficulty_rating") or 1600),
                    cognitive_level=str(item.get("cognitive_level") or "T3"),
                    source_series=resolved_series,
                    quality_tier=str(item.get("quality_tier") or "A"),
                    usage_pools=pools,
                    copyright_status="clean",
                    dimension_weights=normalize_dimension_weights(item.get("dimension_weights")),
                    content_md=str(item["content_md"]).strip(),
                    tags=list(item.get("tags") or []),
                    eval_spec={"source_meta": source_meta} if source_meta else {},
                    time_limit_ms=int(item.get("time_limit_ms") or 1000),
                    memory_limit_mb=int(item.get("memory_limit_mb") or 256),
                    config_yaml=bres["config_yaml"],
                    testdata_path=str(target_td_dir),
                    samples=list(item.get("samples") or []),
                    is_archived=False,
                    audit_status="verified",
                    audit_notes=audit_note,
                    audited_at=now_utc,
                    audited_by=_AUDITOR_TAG,
                )
                db.add(prob)
                await db.flush()
            else:
                prob = existing
                prob.track_id = track_id
                prob.node_id = primary_node.id
                prob.pid = pid
                prob.title = str(item["title"]).strip()[:200]
                prob.difficulty = int(item.get("difficulty") or prob.difficulty)
                prob.difficulty_rating = int(item.get("difficulty_rating") or prob.difficulty_rating)
                prob.cognitive_level = str(item.get("cognitive_level") or prob.cognitive_level)
                if item.get("source_series") or item.get("source"):
                    prob.source_series = resolved_series
                prob.quality_tier = str(item.get("quality_tier") or prob.quality_tier)
                prob.usage_pools = pools
                prob.content_md = str(item["content_md"]).strip()
                prob.tags = list(item.get("tags") or prob.tags)
                if source_meta:
                    prob.eval_spec = {**(prob.eval_spec or {}), "source_meta": source_meta}
                prob.time_limit_ms = int(item.get("time_limit_ms") or prob.time_limit_ms)
                prob.memory_limit_mb = int(item.get("memory_limit_mb") or prob.memory_limit_mb)
                prob.config_yaml = bres["config_yaml"]
                prob.testdata_path = str(target_td_dir)
                if item.get("samples"):
                    prob.samples = list(item["samples"])
                prob.is_archived = False
                prob.audit_status = "verified"
                prob.audit_notes = audit_note
                prob.audited_at = now_utc
                prob.audited_by = _AUDITOR_TAG

            # Upsert verified ProblemSolution rows idempotently by approach_name
            existing_sols = {s.approach_name.strip(): s for s in (prob.solutions or [])} if existing is not None else {}
            for s_idx, sol in enumerate(item["solutions"]):
                name = str(sol.get("approach_name") or f"解法 {s_idx + 1}").strip()
                req_ids = list(sol.get("required_node_ids") or [])
                for nc in sol.get("required_node_codes") or []:
                    if nc in node_by_code and node_by_code[nc].id not in req_ids:
                        req_ids.append(node_by_code[nc].id)
                six = normalize_six_part_analysis(sol.get("six_part_analysis"))
                if name in existing_sols:
                    ex_s = existing_sols[name]
                    ex_s.time_complexity = str(sol.get("time_complexity") or ex_s.time_complexity)
                    ex_s.space_complexity = str(sol.get("space_complexity") or ex_s.space_complexity)
                    ex_s.target_stage = str(sol.get("target_stage") or ex_s.target_stage)
                    ex_s.required_node_ids = req_ids or ex_s.required_node_ids
                    ex_s.six_part_analysis = six
                    ex_s.std_code = str(sol.get("std_code") or "")
                    ex_s.is_verified = True
                    ex_s.sort_order = int(sol.get("sort_order", s_idx))
                else:
                    new_sol = ProblemSolution(
                        tenant_id=tenant_id,
                        problem_id=prob.id,
                        approach_name=name,
                        time_complexity=str(sol.get("time_complexity") or ""),
                        space_complexity=str(sol.get("space_complexity") or ""),
                        target_stage=str(sol.get("target_stage") or f"Phase {primary_node.phase}"),
                        required_node_ids=req_ids,
                        six_part_analysis=six,
                        std_code=str(sol.get("std_code") or ""),
                        is_verified=True,
                        sort_order=int(sol.get("sort_order", s_idx)),
                    )
                    if existing is not None:
                        prob.solutions.append(new_sol)
                    else:
                        db.add(new_sol)

            # Upsert ProblemKnowledgeNode links (primary + optional secondary node_links)
            existing_links = {lnk.node_id: lnk for lnk in (prob.node_links or [])} if existing is not None else {}
            raw_links = list(item.get("node_links") or [])
            if not raw_links:
                raw_links = [
                    {
                        "code": primary_node.code,
                        "is_primary": True,
                        "role": "example" if "example" in pools else "practice",
                        "weight": 1.0,
                    }
                ]
            for nl in raw_links:
                if isinstance(nl, str):
                    nl = {"code": nl, "is_primary": nl == primary_node.code, "role": "practice"}
                if not isinstance(nl, dict):
                    continue
                nc = str(nl.get("code") or nl.get("node_code") or "").strip()
                nd = node_by_code.get(nc) or node_by_id.get(str(nl.get("node_id") or ""))
                if nd is None:
                    continue
                if nd.id in existing_links:
                    lnk = existing_links[nd.id]
                    lnk.is_primary = bool(nl.get("is_primary", nd.id == primary_node.id))
                    lnk.role = str(nl.get("role") or lnk.role)
                    lnk.weight = float(nl.get("weight") or lnk.weight)
                else:
                    new_lnk = ProblemKnowledgeNode(
                        tenant_id=tenant_id,
                        problem_id=prob.id,
                        node_id=nd.id,
                        is_primary=bool(nl.get("is_primary", nd.id == primary_node.id)),
                        role=str(nl.get("role") or "practice"),
                        drill_tier=str(nl["drill_tier"]) if nl.get("drill_tier") else None,
                        sort_order=int(nl.get("sort_order") or 0),
                        weight=float(nl.get("weight") or 1.0),
                    )
                    db.add(new_lnk)
                    existing_links[nd.id] = new_lnk

            touched_pids.append(prob.id)

        accepted.append(
            {
                "index": idx,
                "slug": slug,
                "pid": pid,
                "exam_reserved": "exam_reserved" in pools,
                "solutions_verified": len(item["solutions"]),
                "case_count": bres["case_count"],
                "subtask_count": bres["subtask_count"],
                "zip_size": bres["zip_size"],
                "asan_mode": bres["asan_mode"],
            }
        )

    if not dry_run and touched_pids:
        await db.commit()
        for pid in touched_pids:
            await cache.delete(f"problem_meta:{tenant_id}:{pid}")
        await invalidate_v3_curriculum_cache(tenant_id)
        await invalidate_track_cache(tenant_id)

    return {
        "ok": True,
        "mode": "import-coding",
        "dry_run": dry_run,
        "total_input": len(items),
        "accepted_count": len(accepted),
        "rejected_count": len(rejected),
        "accepted": accepted,
        "rejected": rejected,
    }


async def run_import_batch(
    db: AsyncSession,
    *,
    mode: str,
    items: list[dict[str, Any]],
    tenant_slug: str = "default",
    testdata_dir: Path | None = None,
    workers: int = 4,
    max_zip_kb: int = 250,
    dry_run: bool = False,
    replace_unverified: bool = False,
    repair_dirty_out: bool = False,
    backup_dir: Path | None = None,
    compiler: str | None = None,
) -> dict[str, Any]:
    t0 = time.monotonic()
    tenant = (await db.execute(select(Tenant).where(Tenant.slug == tenant_slug))).scalar_one_or_none()
    if tenant is None:
        return {"ok": False, "error": f"tenant '{tenant_slug}' not found"}

    td_dir = (testdata_dir or Path(get_settings().TESTDATA_ROOT)).resolve()
    if mode == "titles":
        res = await run_mode_titles(db, items, tenant_id=tenant.id, dry_run=dry_run)
    elif mode == "enrich-solutions":
        res = await run_mode_enrich_solutions(
            db,
            items,
            tenant_id=tenant.id,
            testdata_root=td_dir,
            workers=workers,
            dry_run=dry_run,
            replace_unverified=replace_unverified,
            repair_dirty_out=repair_dirty_out,
            backup_root=backup_dir,
            compiler=compiler,
        )
    elif mode == "import-objective":
        res = await run_mode_import_objective(db, items, tenant_id=tenant.id, dry_run=dry_run)
    elif mode == "import-coding":
        res = await run_mode_import_coding(
            db,
            items,
            tenant_id=tenant.id,
            testdata_dir=td_dir,
            workers=workers,
            max_zip_kb=max_zip_kb,
            dry_run=dry_run,
            compiler=compiler,
        )
    else:
        raise ValueError(f"Unsupported mode: {mode}")

    res["elapsed_seconds"] = round(time.monotonic() - t0, 2)
    return res


async def _main() -> None:
    parser = argparse.ArgumentParser(description="V7 Stage 2/3 Real-Judge Verified Batch Importer.")
    parser.add_argument(
        "--mode",
        required=True,
        choices=["titles", "enrich-solutions", "import-objective", "import-coding"],
    )
    parser.add_argument("--input", nargs="+", required=True, help="JSON/JSONL file(s) or directory of shards.")
    parser.add_argument("--testdata-dir", type=str, default=None, help="Directory for testdata lookup/output.")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--max-zip-kb", type=int, default=250)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--replace-unverified",
        action="store_true",
        help="(enrich-solutions) Purge stale is_verified=False solutions once all new solutions pass real judge.",
    )
    parser.add_argument(
        "--repair-dirty-out",
        action="store_true",
        help="(enrich-solutions) Consensus-rewrite dirty *.out & prune orphan *.out only when >=2 distinct AC solutions agree 100%% on all samples & *.in.",
    )
    parser.add_argument(
        "--dirty-out-backup-dir",
        type=str,
        default="/tmp/dirty_out_bak",
        help="Backup directory before overwriting dirty *.out files.",
    )
    parser.add_argument("--tenant", type=str, default="default")
    parser.add_argument("--out", type=str, default=None, help="Output path for JSON report.")
    args = parser.parse_args()

    items = load_input_items([Path(p) for p in args.input])
    await ensure_v7_schema_columns()
    session_factory = get_session_factory()
    async with session_factory() as db:
        report = await run_import_batch(
            db,
            mode=args.mode,
            items=items,
            tenant_slug=args.tenant,
            testdata_dir=Path(args.testdata_dir) if args.testdata_dir else None,
            workers=args.workers,
            max_zip_kb=args.max_zip_kb,
            dry_run=args.dry_run,
            replace_unverified=args.replace_unverified,
            repair_dirty_out=args.repair_dirty_out,
            backup_dir=Path(args.dirty_out_backup_dir),
        )

    out_json = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(out_json, encoding="utf-8")
        summary = {k: v for k, v in report.items() if k not in ("accepted", "rejected")}
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(out_json)


if __name__ == "__main__":
    asyncio.run(_main())
