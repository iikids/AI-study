"""V7 Objective Paper Hard Validator (100 GESP 1-8 + 50 CSP-S First-Round).

Validates objective paper JSON batches against:
  1. Exact live platform contracts:
     - `apps/api/scripts/v7_import_verified_batch.py` (--mode import-objective)
     - `apps/api/app/services/hydro_parser.py` (grade_objective / public_objective_schema)
     - `apps/api/app/services/smart_exam_service.py` (OFFICIAL_EXAM_PRESETS rating bands)
     - `apps/web/src/utils/hydroObjective.ts` ({{ select(id) }} + bullet option parser parity)
  2. Structural & Scoring Rules:
     - GESP 1-8 (`gesp_1`..`gesp_8`): 25 questions = 15 single choice (A-D, 2pt) + 10 T/F (A/B, 2pt) = 50 pts.
     - CSP-S Prelim (`csp_s_prelim`): 43 questions = 15 MC (2pt=30) + 3 Reading (12+14+14=40) + 2 Completion (15+15=30) = 100 pts.
     - Strict positive integer `max_score`, option keys strictly in `[A-F]` (no T/F keys!),
       non-empty reasoning explanations (>=15 chars), balanced answer letter distribution,
       valid canonical `node_code` (from `node_catalog.json`), zero answer leakage in prompts.
  3. Cross-Paper & Intra-Paper Deduplication:
     - Exact normalized stem hash check across ALL questions in ALL input files.
     - Fast 3-gram character shingle Jaccard check (default threshold 0.78) across all stems.
  4. Optional C++17 Compilation & Execution Verification (`--compile-check`):
     - Compiles & runs every structured `code_verifications[]` entry (both `reading` and `completion`,
       substituting the EXACT winning option text for every `/*__BLANK_<qid>__*/` placeholder!)
       via `g++ -std=c++17 -O2 -Wall -Wextra`, asserting token-normalized stdout matches `expected_stdout`!
     - Also auto-extracts & compiles every complete ` ```cpp ... int main ... ``` ` block in
       `content_md` and `questions[].prompt` (excluding explicit blanked completion code) to catch syntax bugs!

Usage:
    python scripts/v7_validate_objective_papers.py <file_or_glob ...> \\
        [--manifest packages/shared-specs/v7/objective_manifest.json] \\
        [--compile-check] [--jaccard-threshold 0.78] [--out report.json]
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CATALOG = ROOT / "packages" / "shared-specs" / "v2" / "node_catalog.json"
DEFAULT_MANIFEST = ROOT / "packages" / "shared-specs" / "v7" / "objective_manifest.json"

# Exact mirror of apps/web/src/utils/hydroObjective.ts
HYDRO_TAG_RE = re.compile(r"\{\{\s*(select|multiselect|input)\(\s*([^)]+?)\s*\)\s*\}\}")
HYDRO_OPT_LINE_RE = re.compile(r"^\s*[-*]\s+(.*)$")
HYDRO_EXPLICIT_KEY_RE = re.compile(r"^([A-Z])(?:\s*[.、:：)\]]\s*|\s+)(.*)$")
BACKEND_OPT_KEY_RE = re.compile(r"^([A-F])[.、:：)\s]+(.+)$")
CPP_FENCE_RE = re.compile(r"```(?:cpp|c\+\+)\s*\n(.*?)```", re.S | re.I)
BLANK_PLACEHOLDER_RE = re.compile(r"/\*\s*__BLANK_([A-Za-z0-9_]+)__\s*\*/")
COMPLETION_MARKER_RE = re.compile(r"[①②③④⑤]|___+|\(\s*[1-5]\s*\)|/\*\s*__BLANK_")
ANSWER_LEAK_RE = re.compile(r"(?:正确答案|标准答案|参考答案)\s*[:：]\s*[A-D]")

# Official slot rating bands from smart_exam_service.py
SLOT_RATING_BANDS: dict[str, tuple[int, int]] = {
    "gesp_1": (600, 850),
    "gesp_2": (650, 920),
    "gesp_3": (750, 1050),
    "gesp_4": (850, 1150),
    "gesp_5": (1000, 1320),
    "gesp_6": (1150, 1480),
    "gesp_7": (1350, 1680),
    "gesp_8": (1500, 1850),
    "csp_j_prelim": (850, 1450),
    "csp_s_prelim": (1250, 1850),
}

CSPS_EXPECTED_SCORES: list[int] = (
    [2] * 15
    + [1, 1, 1, 1, 4, 4]
    + [2, 2, 2, 2, 3, 3]
    + [2, 2, 2, 2, 3, 3]
    + [3] * 10
)


def parse_hydro_objective_markdown(markdown: str) -> list[dict[str, Any]]:
    """Python mirror of apps/web/src/utils/hydroObjective.ts::parseHydroObjective."""
    lines = markdown.replace("\r\n", "\n").split("\n")
    widgets: list[dict[str, Any]] = []
    i = 0
    in_fence = False
    letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

    while i < len(lines):
        line = lines[i]
        if re.match(r"^\s*```", line):
            in_fence = not in_fence
            i += 1
            continue
        if in_fence:
            i += 1
            continue

        m = HYDRO_TAG_RE.search(line)
        if not m:
            i += 1
            continue

        kind = m.group(1)
        raw_id = m.group(2).strip()
        after = line[m.end() :].strip()

        if kind == "input":
            widgets.append({"id": raw_id, "kind": "input", "options": []})
            if after and HYDRO_TAG_RE.search(after):
                lines[i] = after
                continue
            i += 1
            continue

        options: list[dict[str, str]] = []
        i += 1
        if i < len(lines) and lines[i].strip() == "" and i + 1 < len(lines) and HYDRO_OPT_LINE_RE.match(lines[i + 1]):
            i += 1

        while i < len(lines):
            om = HYDRO_OPT_LINE_RE.match(lines[i])
            if not om:
                break
            raw_text = om.group(1).strip()
            em = HYDRO_EXPLICIT_KEY_RE.match(raw_text)
            if em:
                options.append({"key": em.group(1), "label": em.group(2).strip()})
            else:
                key = letters[len(options)] if len(options) < len(letters) else str(len(options) + 1)
                options.append({"key": key, "label": raw_text})
            i += 1

        widgets.append({"id": raw_id, "kind": kind, "options": options})

    return widgets


def normalize_stem_text(text: str) -> str:
    s = re.sub(r"```[\s\S]*?```", " ", text or "")
    s = re.sub(r"[`*_~#>\-\[\]()（）【】「」：:，,。.？?！!；;\"'“”‘’\s]+", "", s)
    return s.lower()


def char_shingles(norm: str, k: int = 3) -> set[str]:
    if len(norm) < k:
        return {norm} if norm else set()
    return {norm[i : i + k] for i in range(len(norm) - k + 1)}


def normalize_option(opt: Any, idx: int) -> tuple[str, str]:
    default_k = chr(ord("A") + idx)
    if isinstance(opt, dict):
        k = str(opt.get("key") or opt.get("label") or default_k).strip().upper()
        t = str(opt.get("text") or opt.get("label") or "").strip()
        return k, t
    s = str(opt).strip()
    m = BACKEND_OPT_KEY_RE.match(s)
    if m:
        return m.group(1).upper(), m.group(2).strip()
    return default_k, s


def normalize_tokens(text: str) -> str:
    return " ".join((text or "").split())


def run_cpp_compile_and_cases(
    job: tuple[str, str, list[dict[str, Any]], str, Path, bool],
) -> tuple[str, list[str]]:
    """Compile a C++17 snippet and optionally execute test_cases."""
    label, src, test_cases, gpp, tmp_dir, strict_warnings = job
    errs: list[str] = []
    safe_name = re.sub(r"[^A-Za-z0-9_]+", "_", label)[:80]
    cpp_path = tmp_dir / f"{safe_name}.cpp"
    exe_suffix = ".exe" if os.name == "nt" else ""
    bin_path = tmp_dir / f"{safe_name}{exe_suffix}"
    cpp_path.write_text(src, encoding="utf-8", newline="\n")

    cmd = [gpp, "-std=c++17", "-O2"]
    if strict_warnings:
        cmd.extend(["-Wall", "-Wextra"])
    cmd.extend([str(cpp_path), "-o", str(bin_path)])

    try:
        comp = subprocess.run(cmd, capture_output=True, text=True, timeout=25, check=False)
    except subprocess.TimeoutExpired:
        return label, [f"[{label}] g++ compilation timed out"]

    if comp.returncode != 0:
        return label, [f"[{label}] C++17 compile error: {(comp.stderr or comp.stdout).strip()[:360]}"]

    for tc_idx, tc in enumerate(test_cases, start=1):
        inp = str(tc.get("input") or "")
        want = tc.get("expected_stdout")
        try:
            run = subprocess.run(
                [str(bin_path)],
                input=inp,
                capture_output=True,
                text=True,
                timeout=3.0,
                check=False,
            )
        except subprocess.TimeoutExpired:
            errs.append(f"[{label}] case #{tc_idx} timed out (>3s)")
            continue
        if run.returncode != 0:
            errs.append(f"[{label}] case #{tc_idx} runtime error (exit={run.returncode}): {run.stderr.strip()[:200]}")
            continue
        if want is not None:
            got_norm = normalize_tokens(run.stdout)
            want_norm = normalize_tokens(str(want))
            if got_norm != want_norm:
                errs.append(
                    f"[{label}] case #{tc_idx} stdout mismatch: got={got_norm!r} want={want_norm!r}"
                    + (f" (linked_qid={tc.get('linked_qid')})" if tc.get("linked_qid") else "")
                )

    return label, errs


def load_papers_from_files(paths: list[Path]) -> list[tuple[str, dict[str, Any]]]:
    loaded: list[tuple[str, dict[str, Any]]] = []
    for p in paths:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            items = raw
        elif isinstance(raw, dict):
            items = raw.get("papers") or raw.get("items") or raw.get("problems") or ([raw] if "questions" in raw else [])
        else:
            raise ValueError(f"Unsupported JSON root in {p}")
        for idx, it in enumerate(items):
            if not isinstance(it, dict):
                raise ValueError(f"Non-object item #{idx} in {p}")
            loaded.append((str(p), it))
    return loaded


def validate_papers(
    paper_entries: list[tuple[str, dict[str, Any]]],
    *,
    valid_nodes: dict[str, dict[str, Any]],
    manifest_by_code: dict[str, dict[str, Any]],
    compile_check: bool = False,
    jaccard_threshold: float = 0.78,
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    paper_summaries: list[dict[str, Any]] = []

    seen_pids: set[str] = set()
    seen_slugs: set[str] = set()
    seen_uids: set[str] = set()

    # Cross-paper dedup structures
    exact_stem_map: dict[str, list[str]] = defaultdict(list)
    shingle_records: list[tuple[str, set[str], str]] = []
    inv_shingle_index: dict[str, list[int]] = defaultdict(list)

    cpp_jobs: list[tuple[str, str, list[dict[str, Any]], bool]] = []

    for src_file, paper in paper_entries:
        code = str(paper.get("code") or paper.get("pid") or "").strip()
        slug = str(paper.get("slug") or "").strip()
        uid = str(paper.get("source_uid") or "").strip()
        title = str(paper.get("title") or "").strip()
        exam_level = str(paper.get("exam_level") or "").strip().lower()
        ref = code or slug or title or f"{src_file}#?"

        p_errs: list[str] = []
        p_warns: list[str] = []

        # 1. Core metadata checks
        if not code:
            p_errs.append("missing code/pid")
        elif code in seen_pids:
            p_errs.append(f"duplicate code/pid '{code}'")
        else:
            seen_pids.add(code)

        if not slug:
            p_errs.append("missing slug")
        elif slug in seen_slugs:
            p_errs.append(f"duplicate slug '{slug}'")
        else:
            seen_slugs.add(slug)

        if uid:
            if uid in seen_uids:
                p_errs.append(f"duplicate source_uid '{uid}'")
            else:
                seen_uids.add(uid)

        if not title:
            p_errs.append("missing title")

        node_code = str(paper.get("node_code") or paper.get("primary_kp") or "").strip()
        if node_code not in valid_nodes:
            p_errs.append(f"unknown primary node_code '{node_code}'")

        if exam_level not in SLOT_RATING_BANDS:
            p_errs.append(f"invalid or missing exam_level '{exam_level}' (expected gesp_1..gesp_8 or csp_s_prelim)")
        else:
            r_val = int(paper.get("difficulty_rating") or 0)
            r_lo, r_hi = SLOT_RATING_BANDS[exam_level]
            if not (r_lo <= r_val <= r_hi):
                p_errs.append(f"difficulty_rating {r_val} outside {exam_level} slot band [{r_lo}, {r_hi}]")

        # Anti-leakage pool consistency
        pools = list(paper.get("usage_pools") or [])
        er_flag = bool(paper.get("exam_reserved", False))
        if er_flag and "exam_reserved" not in pools:
            p_errs.append("exam_reserved=True but 'exam_reserved' missing from usage_pools")
        if not er_flag and "exam_reserved" in pools:
            p_errs.append("exam_reserved=False but 'exam_reserved' present in usage_pools")
        if er_flag and "practice_pool" in pools:
            p_errs.append("exam_reserved paper must NOT include 'practice_pool' (anti-leakage guard)")

        # Manifest cross-check if registered
        bp = manifest_by_code.get(code)
        if bp:
            if bp.get("exam_level") != exam_level:
                p_errs.append(f"manifest exam_level mismatch: got '{exam_level}' want '{bp['exam_level']}'")
            if bp.get("track_code") and paper.get("track_code") != bp["track_code"]:
                p_errs.append(f"manifest track_code mismatch: got '{paper.get('track_code')}' want '{bp['track_code']}'")
            if bool(bp.get("exam_reserved")) != er_flag:
                p_errs.append(f"manifest exam_reserved mismatch: got {er_flag} want {bp['exam_reserved']}")

        # 2. Questions validation
        raw_qs = paper.get("questions") or (paper.get("eval_spec") or {}).get("questions") or []
        if not isinstance(raw_qs, list) or not raw_qs:
            p_errs.append("missing or empty questions[]")
            raw_qs = []

        is_gesp = exam_level.startswith("gesp_")
        is_csps = exam_level == "csp_s_prelim"

        if is_gesp and len(raw_qs) != 25:
            p_errs.append(f"GESP paper must have exactly 25 questions (15 MC + 10 T/F), got {len(raw_qs)}")
        elif is_csps and len(raw_qs) != 43:
            p_errs.append(f"CSP-S prelim paper must have exactly 43 questions (15 MC + 18 Reading + 10 Completion), got {len(raw_qs)}")

        total_score = 0
        q_by_id: dict[str, dict[str, Any]] = {}
        mc_expected_dist: Counter[str] = Counter()
        tf_expected_dist: Counter[str] = Counter()
        scores_seq: list[int] = []

        for q_idx, rq in enumerate(raw_qs, start=1):
            if not isinstance(rq, dict):
                p_errs.append(f"Q#{q_idx} is not an object")
                continue
            qid = str(rq.get("id") or q_idx).strip()
            if qid != str(q_idx):
                p_errs.append(f"Q#{q_idx} id='{qid}' not sequential (expected '{q_idx}')")
            qtype = str(rq.get("type") or "select").strip().lower()
            if qtype not in ("select", "multiselect", "input"):
                p_errs.append(f"Q#{qid} invalid type '{qtype}'")

            prompt = str(rq.get("prompt") or rq.get("stem") or "").strip()
            if len(prompt) < 6:
                p_errs.append(f"Q#{qid} prompt missing or too short")
            elif ANSWER_LEAK_RE.search(prompt):
                p_errs.append(f"Q#{qid} prompt leaks answer text!")

            explanation = str(rq.get("explanation") or "").strip()
            if len(explanation) < 15:
                p_errs.append(f"Q#{qid} explanation missing or too brief (<15 chars)")

            raw_score = rq.get("max_score") if rq.get("max_score") is not None else rq.get("score")
            if isinstance(raw_score, float) and not raw_score.is_integer():
                p_errs.append(f"Q#{qid} non-integer max_score {raw_score} (grade_objective truncates to int!)")
            try:
                score_val = int(raw_score)
            except (TypeError, ValueError):
                score_val = 0
            if score_val <= 0:
                p_errs.append(f"Q#{qid} max_score must be positive integer, got {raw_score!r}")
            total_score += score_val
            scores_seq.append(score_val)

            q_nc = str(rq.get("node_code") or "").strip()
            if q_nc and q_nc not in valid_nodes:
                p_errs.append(f"Q#{qid} unknown node_code '{q_nc}'")

            # Options & expected answer check
            raw_opts = rq.get("options") or rq.get("choices") or []
            norm_opts: list[tuple[str, str]] = []
            if qtype in ("select", "multiselect"):
                if not isinstance(raw_opts, list) or len(raw_opts) < 2:
                    p_errs.append(f"Q#{qid} requires >= 2 options")
                else:
                    keys_seen: list[str] = []
                    for oi, opt in enumerate(raw_opts):
                        k, t = normalize_option(opt, oi)
                        if k not in {"A", "B", "C", "D", "E", "F"}:
                            p_errs.append(f"Q#{qid} option key '{k}' invalid (must be A..F; T/F must use A/B!)")
                        if not t:
                            p_errs.append(f"Q#{qid} option {k} has empty text")
                        keys_seen.append(k)
                        norm_opts.append((k, t))
                    if len(keys_seen) != len(set(keys_seen)):
                        p_errs.append(f"Q#{qid} duplicate option keys {keys_seen}")

                    expected = rq.get("expected") if rq.get("expected") is not None else rq.get("answer")
                    if qtype == "select":
                        exp_k = str(expected or "").strip().upper()
                        if exp_k not in keys_seen:
                            p_errs.append(f"Q#{qid} expected '{exp_k}' not in option keys {keys_seen}")
                        else:
                            if len(keys_seen) == 2:
                                tf_expected_dist[exp_k] += 1
                            elif len(keys_seen) == 4:
                                mc_expected_dist[exp_k] += 1

                    # Enforce exact option counts per section
                    if is_gesp:
                        if 1 <= q_idx <= 15 and keys_seen != ["A", "B", "C", "D"]:
                            p_errs.append(f"GESP Q#{qid} (single choice) must have option keys A..D, got {keys_seen}")
                        elif 16 <= q_idx <= 25 and keys_seen != ["A", "B"]:
                            p_errs.append(f"GESP Q#{qid} (true/false) must have option keys ['A','B'], got {keys_seen}")
                        if score_val != 2:
                            p_errs.append(f"GESP Q#{qid} must be 2 points, got {score_val}")
                    elif is_csps:
                        is_tf_slot = (16 <= q_idx <= 19) or (22 <= q_idx <= 25) or (28 <= q_idx <= 31)
                        if is_tf_slot and keys_seen != ["A", "B"]:
                            p_errs.append(f"CSP-S Q#{qid} (reading T/F) must have option keys ['A','B'], got {keys_seen}")
                        elif not is_tf_slot and keys_seen != ["A", "B", "C", "D"]:
                            p_errs.append(f"CSP-S Q#{qid} (MC/Completion) must have option keys A..D, got {keys_seen}")

            q_by_id[qid] = {
                "id": qid,
                "type": qtype,
                "prompt": prompt,
                "options": dict(norm_opts),
                "expected": str(rq.get("expected") if rq.get("expected") is not None else rq.get("answer") or "").strip().upper(),
                "max_score": score_val,
            }

            # Register stem for cross-paper dedup (completion blanks share short boilerplate stems like "① 处应填",
            # so skip Jaccard on completion_* prompts while still guarding all MC / T/F / Reading stems!)
            q_sec = str(rq.get("section") or "").strip().lower()
            is_completion_q = q_sec.startswith("completion") or (is_csps and 34 <= q_idx <= 43)
            norm_s = normalize_stem_text(prompt)
            if not is_completion_q and len(norm_s) >= 16:
                q_tag = f"{ref}#Q{qid}"
                h = hashlib.sha1(norm_s.encode("utf-8")).hexdigest()
                exact_stem_map[h].append(q_tag)
                sh = char_shingles(norm_s, 3)
                rec_idx = len(shingle_records)
                shingle_records.append((q_tag, sh, prompt[:60]))
                for g in sh:
                    inv_shingle_index[g].append(rec_idx)

        # Total score check
        if is_gesp and total_score != 50:
            p_errs.append(f"GESP total_score={total_score} != 50")
        elif is_csps:
            if total_score != 100:
                p_errs.append(f"CSP-S total_score={total_score} != 100")
            if len(scores_seq) == 43 and scores_seq != CSPS_EXPECTED_SCORES:
                p_errs.append(f"CSP-S score distribution mismatch (expected 30 + 12 + 14 + 14 + 30 = 100)")

        # Answer letter balance warning
        mc_tot = sum(mc_expected_dist.values())
        if mc_tot >= 10:
            top_k, top_cnt = mc_expected_dist.most_common(1)[0]
            if top_cnt / mc_tot > 0.55:
                p_warns.append(f"skewed MC answer distribution: {dict(mc_expected_dist)} ({top_k}={top_cnt}/{mc_tot})")
        tf_tot = sum(tf_expected_dist.values())
        if tf_tot >= 8:
            top_k, top_cnt = tf_expected_dist.most_common(1)[0]
            if top_cnt / tf_tot > 0.80:
                p_warns.append(f"skewed T/F answer distribution: {dict(tf_expected_dist)}")

        # 3. HydroObjectiveRenderer.tsx content_md parity check!
        content_md = str(paper.get("content_md") or "").strip()
        if not content_md:
            if is_csps:
                p_errs.append("CSP-S paper MUST provide explicit content_md with 3 reading + 2 completion code blocks")
        else:
            if ANSWER_LEAK_RE.search(content_md):
                p_errs.append("content_md contains potential answer leakage ('正确答案：...')")
            widgets = parse_hydro_objective_markdown(content_md)
            w_ids = [w["id"] for w in widgets]
            expected_ids = [str(i) for i in range(1, len(raw_qs) + 1)]
            if w_ids != expected_ids:
                p_errs.append(
                    f"content_md {{ select(id) }} markers {w_ids[:6]}..({len(w_ids)}) != questions[] ids ({len(expected_ids)})"
                )
            else:
                for w in widgets:
                    q_info = q_by_id.get(w["id"])
                    if q_info and q_info["type"] in ("select", "multiselect"):
                        w_keys = [o["key"] for o in w["options"]]
                        q_keys = list(q_info["options"].keys())
                        if w_keys != q_keys:
                            p_errs.append(f"content_md Q#{w['id']} option keys {w_keys} != questions[] {q_keys}")

            if is_csps:
                cpp_blocks_md = CPP_FENCE_RE.findall(content_md)
                if len(cpp_blocks_md) < 5:
                    p_errs.append(f"CSP-S content_md has only {len(cpp_blocks_md)} ```cpp blocks (need >= 5: 3 reading + 2 completion)")

        # 4. Queue C++17 compile/execution verifications!
        if compile_check:
            cvers = paper.get("code_verifications") or []
            if is_csps and not isinstance(cvers, list):
                p_errs.append("code_verifications must be a list")
            elif isinstance(cvers, list):
                seen_sections: set[str] = set()
                for cv_i, cv in enumerate(cvers, start=1):
                    if not isinstance(cv, dict):
                        p_errs.append(f"code_verifications[{cv_i}] not an object")
                        continue
                    kind = str(cv.get("kind") or ("completion" if cv.get("template_code") else "reading")).lower()
                    sec = str(cv.get("section") or f"cv_{cv_i}")
                    seen_sections.add(sec)
                    tcs = list(cv.get("test_cases") or [])

                    if kind == "completion":
                        tpl = str(cv.get("template_code") or "")
                        if not tpl.strip():
                            p_errs.append(f"code_verifications[{sec}] missing template_code")
                            continue
                        blanks = BLANK_PLACEHOLDER_RE.findall(tpl)
                        if not blanks:
                            p_errs.append(f"code_verifications[{sec}] template_code has no /*__BLANK_<qid>__*/ placeholders")
                            continue
                        filled = tpl
                        fill_ok = True
                        for b_qid in blanks:
                            q_info = q_by_id.get(b_qid)
                            if not q_info:
                                p_errs.append(f"code_verifications[{sec}] blank '{b_qid}' not found in questions[]")
                                fill_ok = False
                                continue
                            win_text = q_info["options"].get(q_info["expected"], "").strip()
                            # Strip backticks around inline code option text like `l + (r - l) / 2`
                            if win_text.startswith("`") and win_text.endswith("`") and len(win_text) >= 2:
                                win_text = win_text[1:-1].strip()
                            if not win_text:
                                p_errs.append(f"code_verifications[{sec}] empty winning option text for Q#{b_qid}")
                                fill_ok = False
                                continue
                            filled = re.sub(rf"/\*\s*__BLANK_{re.escape(b_qid)}__\s*\*/", lambda _m, s=win_text: s, filled)
                        if fill_ok:
                            cpp_jobs.append((f"{ref}:{sec}", filled, tcs, True))
                    else:
                        cpp_src = str(cv.get("cpp_code") or "")
                        if not cpp_src.strip():
                            p_errs.append(f"code_verifications[{sec}] missing cpp_code")
                            continue
                        cpp_jobs.append((f"{ref}:{sec}", cpp_src, tcs, True))

                if is_csps:
                    req_secs = {"reading_1", "reading_2", "reading_3", "completion_1", "completion_2"}
                    miss_secs = sorted(req_secs - seen_sections)
                    if miss_secs:
                        p_errs.append(f"CSP-S code_verifications missing required sections: {miss_secs}")

            # Also auto-extract & compile complete main() C++ blocks directly from content_md & prompts
            if content_md:
                for bi, blk in enumerate(CPP_FENCE_RE.findall(content_md), start=1):
                    if "int main" in blk and not COMPLETION_MARKER_RE.search(blk):
                        cpp_jobs.append((f"{ref}:md_cpp_{bi}", blk, [], False))
            for qid, q_info in q_by_id.items():
                for bi, blk in enumerate(CPP_FENCE_RE.findall(q_info["prompt"]), start=1):
                    if "int main" in blk and not COMPLETION_MARKER_RE.search(blk):
                        cpp_jobs.append((f"{ref}:Q{qid}_cpp_{bi}", blk, [], False))

        for e in p_errs:
            errors.append(f"[{ref}] {e}")
        for w in p_warns:
            warnings.append(f"[{ref}] {w}")

        paper_summaries.append(
            {
                "code": code,
                "exam_level": exam_level,
                "questions": len(raw_qs),
                "total_score": total_score,
                "exam_reserved": er_flag,
                "errors": len(p_errs),
                "warnings": len(p_warns),
            }
        )

    # 5. Cross-paper exact & Jaccard near-duplicate detection
    dup_exact_count = 0
    for h, tags in exact_stem_map.items():
        if len(tags) > 1:
            dup_exact_count += 1
            errors.append(f"[DUP EXACT] Identical stem across {tags[:6]}")

    near_dups: list[tuple[float, str, str]] = []
    if jaccard_threshold < 1.0 and len(shingle_records) > 1:
        checked_pairs: set[tuple[int, int]] = set()
        for idx_a, (tag_a, sh_a, _) in enumerate(shingle_records):
            if len(sh_a) < 8:
                continue
            cand_counts: Counter[int] = Counter()
            for g in sh_a:
                postings = inv_shingle_index[g]
                if len(postings) > 80:  # skip ultra-common boilerplate n-grams
                    continue
                for idx_b in postings:
                    if idx_b > idx_a:
                        cand_counts[idx_b] += 1
            for idx_b, overlap in cand_counts.items():
                if (idx_a, idx_b) in checked_pairs:
                    continue
                checked_pairs.add((idx_a, idx_b))
                tag_b, sh_b, _ = shingle_records[idx_b]
                # Skip exact duplicates already reported
                if sh_a == sh_b:
                    continue
                union = len(sh_a) + len(sh_b) - overlap
                jac = overlap / union if union else 0.0
                if jac >= jaccard_threshold:
                    near_dups.append((jac, tag_a, tag_b))
                    errors.append(f"[DUP JACCARD {jac:.2f}] Near-duplicate stems: {tag_a} <-> {tag_b}")

    # 6. Execute queued C++17 compile + test_case jobs in parallel
    cpp_checked = 0
    cpp_failed = 0
    if compile_check and cpp_jobs:
        gpp = shutil.which("g++")
        if not gpp:
            errors.append("[COMPILE] g++ compiler not found in PATH")
        else:
            with tempfile.TemporaryDirectory(prefix="v7_obj_cpp_") as tmp:
                td = Path(tmp)
                with ThreadPoolExecutor(max_workers=min(8, max(1, os.cpu_count() or 4))) as ex:
                    results = list(
                        ex.map(
                            run_cpp_compile_and_cases,
                            [(lbl, src, tcs, gpp, td, strict) for lbl, src, tcs, strict in cpp_jobs],
                        )
                    )
                cpp_checked = len(results)
                for _, cerrs in results:
                    if cerrs:
                        cpp_failed += 1
                        errors.extend(cerrs)

    return {
        "ok": len(errors) == 0,
        "papers_checked": len(paper_entries),
        "total_errors": len(errors),
        "total_warnings": len(warnings),
        "exact_stem_duplicates": dup_exact_count,
        "near_stem_duplicates": len(near_dups),
        "cpp_programs_checked": cpp_checked,
        "cpp_programs_failed": cpp_failed,
        "errors": errors,
        "warnings": warnings,
        "papers": paper_summaries,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Validate V7 GESP 1-8 & CSP-S Prelim objective papers.")
    ap.add_argument("inputs", nargs="+", help="JSON files or glob patterns to validate")
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST, help="Path to objective_manifest.json")
    ap.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG, help="Path to node_catalog.json")
    ap.add_argument("--compile-check", action="store_true", help="Compile & run C++17 programs with g++ -std=c++17")
    ap.add_argument("--jaccard-threshold", type=float, default=0.78, help="Near-duplicate stem Jaccard threshold")
    ap.add_argument("--out", type=Path, default=None, help="Optional JSON report output path")
    args = ap.parse_args()

    resolved_paths: list[Path] = []
    for pat in args.inputs:
        matches = sorted(glob.glob(pat, recursive=True))
        if matches:
            resolved_paths.extend(Path(m) for m in matches if Path(m).is_file())
        elif Path(pat).is_file():
            resolved_paths.append(Path(pat))
    if not resolved_paths:
        print(f"No input JSON files matched: {args.inputs}", file=sys.stderr)
        sys.exit(2)

    cat = json.loads(args.catalog.read_text(encoding="utf-8"))
    valid_nodes = {n["code"]: n for n in cat["nodes"]}

    manifest_by_code: dict[str, dict[str, Any]] = {}
    if args.manifest and args.manifest.exists():
        mf = json.loads(args.manifest.read_text(encoding="utf-8"))
        for grp in ("gesp_papers", "csps_papers"):
            for p in mf.get(grp) or []:
                manifest_by_code[str(p["code"])] = p

    entries = load_papers_from_files(resolved_paths)
    report = validate_papers(
        entries,
        valid_nodes=valid_nodes,
        manifest_by_code=manifest_by_code,
        compile_check=args.compile_check,
        jaccard_threshold=args.jaccard_threshold,
    )

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    status = "PASS" if report["ok"] else "FAILED"
    print(
        f"[V7 OBJECTIVE VALIDATOR {status}] papers={report['papers_checked']} | "
        f"errors={report['total_errors']} | warnings={report['total_warnings']} | "
        f"dup_exact={report['exact_stem_duplicates']} | dup_near={report['near_stem_duplicates']} | "
        f"cpp_checked={report['cpp_programs_checked']} (failed={report['cpp_programs_failed']})"
    )
    for e in report["errors"][:50]:
        print("  ERR:", e)
    if len(report["errors"]) > 50:
        print(f"  ... and {len(report['errors']) - 50} more errors")
    for w in report["warnings"][:20]:
        print("  WARN:", w)

    sys.exit(0 if report["ok"] else 1)


if __name__ == "__main__":
    main()
