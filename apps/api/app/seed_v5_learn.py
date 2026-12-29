"""Idempotent V5.2 Learn Module Seeder & Cumulative Prerequisite Auto-Remapper.

Usage:
    python -m app.seed_v5_learn

Ingests V5.2 assets from `packages/shared-specs/v5/`:
  1. `slides_68_v5.json`        -> `Lesson.slides_json` (+ links prebuilt `/data/uploads/pptx/{code}.pptx`)
  2. `vibe_scripts_68_v5.json`  -> `Lesson.vibe_script_json`, `vibe_audio_url`, `vibe_duration_ms`
  3. `quick_checks_68_v5.json`  -> `Lesson.quick_checks` (normalized 3-type: single_choice, code_bug_hunt, fill_blank)
  4. `exam_score_benchmarks.json` -> `Lesson.exam_value_meta` (with built-in fallback for all 68 nodes)
  5. `v5_problems_pack.json` (or `problem_shards/*.json`) + `hydro_zips/*.zip`
     -> upserts `Problem`, `ProblemSolution`, `ProblemKnowledgeNode` (with `drill_tier` & `sort_order`)
     -> persists authentic Hydro testdata to `TESTDATA_ROOT`
  6. Runs cumulative 68-node C++ syntax/prerequisite alignment audit & auto-remaps any violating
     `problem_knowledge_nodes` links to the earliest legal downstream node (0 syntax leaks!).

Safe to run repeatedly (100% idempotent, zero duplicate rows).
"""
from __future__ import annotations

import asyncio
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.models.entities import (
    KnowledgeNode,
    Lesson,
    Problem,
    ProblemKnowledgeNode,
    ProblemSolution,
    Tenant,
    Track,
)
from app.services.adaptive_engine import invalidate_track_cache
from app.services.exam_score_estimator import get_node_exam_value_meta
from app.services.hydro_parser import _safe_slug, parse_hydro_zip, persist_testdata_to_disk
from app.services.normalizers import (
    normalize_dimension_weights,
    normalize_quick_checks_storage,
    normalize_six_part_analysis,
)
from app.services.v3_helpers import invalidate_v3_curriculum_cache

# Prefer curator's authoritative 68-node cumulative syntax auditor when repo `scripts/` is available
_EXTERNAL_DETECT_MIN_NODE = None
for _cand_root in (*Path(__file__).resolve().parents, Path("/app"), Path.cwd()):
    if (_cand_root / "scripts" / "audit_prerequisite_alignment.py").exists():
        if str(_cand_root) not in sys.path:
            sys.path.append(str(_cand_root))
        try:
            from scripts.audit_prerequisite_alignment import (  # type: ignore[import-not-found]
                detect_min_required_node as _EXTERNAL_DETECT_MIN_NODE,
            )
            break
        except Exception:
            _EXTERNAL_DETECT_MIN_NODE = None

# ---------------------------------------------------------------------------
# Cumulative C++ Syntax / Algorithm Prerequisite Rules (68-Node Canonical Order)
# ---------------------------------------------------------------------------
_COMMENT_OR_STRING_RE = re.compile(
    r"//[^\n]*|/\*[\s\S]*?\*/|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'"
)


def _strip_cpp_comments_and_strings(code: str) -> str:
    return _COMMENT_OR_STRING_RE.sub(" ", code or "")


def _has_nested_loop(clean_code: str) -> bool:
    """Detect loop nesting depth >= 2 via lightweight brace/loop token scan."""
    tokens = re.findall(r"\b(?:for|while)\b\s*\(|\{|\}", clean_code)
    loop_depths: list[int] = []
    brace_depth = 0
    pending_loop = False
    for tok in tokens:
        if tok.startswith(("for", "while")):
            if loop_depths:
                return True
            pending_loop = True
        elif tok == "{":
            brace_depth += 1
            if pending_loop:
                loop_depths.append(brace_depth)
                pending_loop = False
        elif tok == "}":
            if loop_depths and loop_depths[-1] == brace_depth:
                loop_depths.pop()
            brace_depth = max(0, brace_depth - 1)
    # Also catch single-statement nested loop `for (...) for (...)` without braces
    if re.search(r"\b(?:for|while)\s*\([^;{}]*;[^;{}]*;[^;{}]*\)\s*(?:for|while)\s*\(", clean_code):
        return True
    return False


def detect_required_min_node_code(
    std_code: str,
    node_order: dict[str, int],
) -> tuple[str | None, list[str]]:
    """
    Analyze verified C++ solution code and return `(earliest_legal_node_code, triggered_reasons)`.
    Returns `(None, [])` if `std_code` is empty.
    """
    if not std_code or not std_code.strip():
        return None, []
    clean = _strip_cpp_comments_and_strings(std_code)
    reqs: list[tuple[str, str]] = []

    # 1. STL advanced containers (Phase 2)
    if re.search(
        r"\b(?:priority_queue|unordered_map|unordered_set|multiset|multimap|deque|queue|stack|map|set)\s*<",
        clean,
    ):
        reqs.append(("p2_02_stl_containers", "uses STL container"))
    # 2. Binary search STL helpers (Phase 2)
    if re.search(r"\b(?:lower_bound|upper_bound|binary_search)\s*\(", clean):
        reqs.append(("p2_04_binary_search", "uses STL binary_search/lower_bound"))
    # 3. Struct definitions (Phase 2)
    if re.search(r"\bstruct\s+\w+", clean):
        reqs.append(("p2_01_struct_custom_sort", "uses struct"))
    # 4. std::sort (Phase 1 #9)
    if re.search(r"\bsort\s*\(", clean):
        reqs.append(("p1_09_bigint_basic_sort", "uses sort()"))
    # 5. 2D arrays / nested vectors (Phase 1 #6)
    if re.search(r"vector\s*<\s*vector\s*<", clean) or re.search(
        r"\b(?:int|long\s+long|double|char|bool)\s+\w+\s*\[[^\]]+\]\s*\[", clean
    ):
        reqs.append(("p1_06_2d_array", "uses 2D array / nested vector"))
    # 6. 1D arrays / vector (Phase 1 #3)
    elif re.search(r"\bvector\s*<", clean) or re.search(
        r"\b(?:int|long\s+long|double|char|bool)\s+\w+\s*\[[^\]]*\]", clean
    ):
        reqs.append(("p1_03_array_string", "uses 1D array / vector"))
    # 7. Strings / char helpers (Phase 0 #11)
    if re.search(r"\bstring\b|\bgetline\s*\(", clean):
        reqs.append(("p0_11_char_string_intro", "uses std::string / getline"))
    # 8. Math library functions (Phase 0 #10)
    if re.search(r"\b(?:sqrt|pow|ceil|floor|fabs|sin|cos|log2|__gcd|gcd)\s*\(", clean):
        reqs.append(("p0_10_math_funcs", "uses <cmath> / math functions"))
    # 9. Nested loops (Phase 0 #9)
    if _has_nested_loop(clean):
        reqs.append(("p0_09_nested_control", "uses nested loop"))
    # 10. Single loop (Phase 0 #6)
    elif re.search(r"\b(?:for|while)\s*\(|\bdo\s*\{", clean):
        reqs.append(("p0_06_single_loop", "uses for/while loop"))
    # 11. Branching (Phase 0 #5)
    if re.search(r"\bif\s*\(|\bswitch\s*\(|\?", clean):
        reqs.append(("p0_05_branching", "uses if/switch/ternary"))
    # 12. Arithmetic/logical operators beyond simple printing (Phase 0 #4)
    if re.search(r"%|&&|\|\||==|!=|<=|>=", clean):
        reqs.append(("p0_04_operators", "uses mod/relational/logical operators"))
    # 13. Standard input (Phase 0 #3)
    if re.search(r"\bcin\s*>>|\bscanf\s*\(|\bgetchar\s*\(", clean):
        reqs.append(("p0_03_seq_io", "uses cin/scanf input"))
    # 14. Variables beyond Hello World (Phase 0 #2)
    if re.search(r"\b(?:long\s+long|double|float|char|bool)\s+\w+|\bint\s+(?!main\b)\w+", clean):
        reqs.append(("p0_02_var_types", "uses typed variables"))

    if not reqs:
        return "p0_01_computer_env", []

    best_code: str | None = None
    best_idx = -1
    reasons: list[str] = []
    for code, reason in reqs:
        idx = node_order.get(code, -1)
        if idx > best_idx:
            best_idx = idx
            best_code = code
        reasons.append(reason)
    return best_code, reasons


def _load_json_if_exists(path: Path) -> Any:
    if not path.exists() or not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def _extract_by_node_code(raw: Any, *, list_keys: tuple[str, ...]) -> dict[str, Any]:
    """Normalize dict-by-node-code OR list-of-objects JSON payloads into `{node_code: obj}`."""
    if raw is None:
        return {}
    if isinstance(raw, dict):
        for lk in list_keys:
            val = raw.get(lk)
            if isinstance(val, list):
                out: dict[str, Any] = {}
                for item in val:
                    if isinstance(item, dict):
                        nc = str(item.get("node_code") or item.get("code") or "").strip()
                        if nc:
                            out[nc] = item
                return out
            if isinstance(val, dict):
                return {str(k): v for k, v in val.items()}
        # Direct map `{node_code: payload}` (ignore metadata keys like version/generated_at)
        meta_keys = {"version", "generated_at", "total_nodes", "total", "meta", "schema_version"}
        out = {}
        for k, v in raw.items():
            if k in meta_keys:
                continue
            if isinstance(v, (dict, list)):
                out[str(k)] = v
        return out
    if isinstance(raw, list):
        out = {}
        for item in raw:
            if isinstance(item, dict):
                nc = str(item.get("node_code") or item.get("code") or "").strip()
                if nc:
                    out[nc] = item
        return out
    return {}


def _resolve_hydro_zip_path(raw_path: str | None, pid: str, v5_dir: Path) -> Path | None:
    candidates: list[Path] = []
    if raw_path:
        p = Path(raw_path)
        if p.is_absolute():
            candidates.append(p)
        else:
            # Relative to repo root (shared_specs_dir = <repo>/packages/shared-specs)
            if len(v5_dir.parents) > 2:
                candidates.append(v5_dir.parents[2] / raw_path)
            candidates.append(v5_dir / raw_path)
            candidates.append(v5_dir / "hydro_zips" / Path(raw_path).name)
    if pid:
        candidates.append(v5_dir / "hydro_zips" / f"{pid}.zip")
        candidates.append(v5_dir / "hydro_zips" / f"{pid.lower()}.zip")
    for c in candidates:
        if c.exists() and c.is_file():
            return c
    return None


async def audit_and_remap_prerequisites(
    db: AsyncSession,
    *,
    tenant_id: str,
    explicit_remaps: dict[str, str] | None = None,
) -> dict[str, Any]:
    """
    Scan all active OI code problem links across canonical 68 nodes and remap any link
    whose verified C++ solution uses syntax/algorithms taught only in a later node.
    """
    canon_nodes = (
        await db.execute(
            select(KnowledgeNode)
            .join(Track, Track.id == KnowledgeNode.track_id)
            .where(
                KnowledgeNode.tenant_id == tenant_id,
                KnowledgeNode.is_canonical.is_(True),
                Track.competition == "oi",
            )
            .order_by(KnowledgeNode.phase.asc(), KnowledgeNode.sort_order.asc(), KnowledgeNode.code.asc())
        )
    ).scalars().all()
    if not canon_nodes:
        return {"checked": 0, "remapped": 0, "details": []}

    node_by_id = {n.id: n for n in canon_nodes}
    node_by_code = {n.code: n for n in canon_nodes}
    node_order = {n.code: idx for idx, n in enumerate(canon_nodes)}

    # Batch load all active OI code problems + solutions + node links (ZERO N+1, fresh identity map!)
    problems = (
        await db.execute(
            select(Problem)
            .options(selectinload(Problem.solutions), selectinload(Problem.node_links))
            .where(
                Problem.tenant_id == tenant_id,
                Problem.competition == "oi",
                Problem.kind == "oi_code",
                Problem.is_archived.is_(False),
            )
            .execution_options(populate_existing=True)
        )
    ).scalars().unique().all()

    checked = 0
    remapped = 0
    details: list[dict[str, Any]] = []
    remap_override = explicit_remaps or {}

    for prob in problems:
        std_code = ""
        if prob.solutions:
            std_code = str(prob.solutions[0].std_code or "")
        sample_inputs = [str(s.get("input") or "") for s in (prob.samples or []) if isinstance(s, dict)]
        # Explicit remap map from curator audit report (by slug or pid) takes priority
        forced_target = remap_override.get(prob.slug) or remap_override.get(prob.pid)
        if _EXTERNAL_DETECT_MIN_NODE is not None and (std_code or sample_inputs):
            try:
                ext_code, ext_reasons = _EXTERNAL_DETECT_MIN_NODE(
                    std_code=std_code,
                    content_md=prob.content_md or "",
                    sample_inputs=sample_inputs,
                    tags=list(prob.tags or []),
                )
                min_code, reasons = (ext_code if ext_code in node_order else None), list(ext_reasons)
            except Exception:
                min_code, reasons = detect_required_min_node_code(std_code, node_order)
        else:
            min_code, reasons = detect_required_min_node_code(std_code, node_order)
        if forced_target and forced_target in node_order:
            if min_code is None or node_order[forced_target] > node_order.get(min_code, -1):
                min_code = forced_target
                reasons = [*reasons, f"explicit_remap:{forced_target}"]

        if not min_code or min_code not in node_by_code:
            continue
        min_idx = node_order[min_code]
        target_node = node_by_code[min_code]

        existing_nids = {lnk.node_id for lnk in prob.node_links}
        for lnk in list(prob.node_links):
            cur_node = node_by_id.get(lnk.node_id)
            if cur_node is None:
                continue
            checked += 1
            cur_idx = node_order.get(cur_node.code, 999)
            if cur_idx < min_idx:
                if target_node.id in existing_nids:
                    prob.node_links.remove(lnk)
                else:
                    lnk.node_id = target_node.id
                    existing_nids.add(target_node.id)
                if prob.node_id == cur_node.id:
                    prob.node_id = target_node.id
                remapped += 1
                details.append(
                    {
                        "problem_slug": prob.slug,
                        "pid": prob.pid,
                        "from_node": cur_node.code,
                        "to_node": target_node.code,
                        "reasons": reasons[:3],
                    }
                )

    await db.flush()
    return {"checked": checked, "remapped": remapped, "details": details}


async def _backfill_example_floors(db: AsyncSession, tenant_id: str) -> int:
    """
    Post-remap idempotent backfill: ensure every canonical OI node meets the V5.2
    example floor (Phase 0-1 >= 4, Phase 2-5 >= 3) by promoting the highest-quality
    legal `role='practice'` problems on that node to `role='example'`.
    """
    canon_nodes = (
        await db.execute(
            select(KnowledgeNode)
            .join(Track, Track.id == KnowledgeNode.track_id)
            .where(
                KnowledgeNode.tenant_id == tenant_id,
                KnowledgeNode.is_canonical.is_(True),
                Track.competition == "oi",
            )
            .order_by(KnowledgeNode.phase.asc(), KnowledgeNode.sort_order.asc())
        )
    ).scalars().all()
    if not canon_nodes:
        return 0
    node_phase = {n.id: int(n.phase or 0) for n in canon_nodes}
    node_ids = list(node_phase.keys())

    # Single batched query for all clean non-archived ProblemKnowledgeNode links + Problem (+ solutions)
    rows = (
        await db.execute(
            select(ProblemKnowledgeNode, Problem)
            .join(Problem, Problem.id == ProblemKnowledgeNode.problem_id)
            .options(selectinload(Problem.solutions))
            .where(
                ProblemKnowledgeNode.tenant_id == tenant_id,
                ProblemKnowledgeNode.node_id.in_(node_ids),
                Problem.is_archived.is_(False),
                Problem.copyright_status == "clean",
            )
            .execution_options(populate_existing=True)
        )
    ).unique().all()

    ex_by_node: dict[str, list[ProblemKnowledgeNode]] = {nid: [] for nid in node_ids}
    prac_by_node: dict[str, list[tuple[ProblemKnowledgeNode, Problem]]] = {nid: [] for nid in node_ids}
    for lnk, prob in rows:
        if "exam_reserved" in (prob.usage_pools or []):
            continue
        if lnk.role == "example":
            ex_by_node[lnk.node_id].append(lnk)
        else:
            prac_by_node[lnk.node_id].append((lnk, prob))

    tier_rank = {"S": 0, "A": 1, "B": 2}
    promoted = 0

    for nid in node_ids:
        target = 4 if node_phase[nid] <= 1 else 3
        cur_ex = len(ex_by_node[nid])
        need = target - cur_ex
        if need <= 0:
            continue

        candidates = prac_by_node[nid]
        if not candidates:
            continue

        def _rank_key(item: tuple[ProblemKnowledgeNode, Problem]) -> tuple[Any, ...]:
            _, p = item
            has_std = any(bool((s.std_code or "").strip()) for s in (p.solutions or []))
            return (
                0 if p.kind == "oi_code" else 1,
                0 if has_std else 1,
                tier_rank.get(str(p.quality_tier or "B"), 3),
                0 if p.testdata_path else 1,
                int(p.difficulty_rating or 1000),
                p.pid,
            )

        candidates.sort(key=_rank_key)
        max_sort = max((int(x.sort_order or 0) for x in ex_by_node[nid]), default=0)
        for lnk, prob in candidates[:need]:
            lnk.role = "example"
            max_sort += 1
            if int(lnk.sort_order or 0) <= 0:
                lnk.sort_order = max_sort
            pools = list(prob.usage_pools or ["practice_pool"])
            if "example" not in pools:
                pools.append("example")
                prob.usage_pools = pools
            promoted += 1

    await db.flush()
    return promoted


async def _assign_default_drill_tiers(db: AsyncSession, tenant_id: str) -> int:
    """Ensure every canonical node's example links have deterministic drill_tier & sort_order."""
    canon_nodes = (
        await db.execute(
            select(KnowledgeNode)
            .join(Track, Track.id == KnowledgeNode.track_id)
            .where(
                KnowledgeNode.tenant_id == tenant_id,
                KnowledgeNode.is_canonical.is_(True),
                Track.competition == "oi",
            )
        )
    ).scalars().all()
    node_phase = {n.id: int(n.phase or 0) for n in canon_nodes}
    if not node_phase:
        return 0

    rows = (
        await db.execute(
            select(ProblemKnowledgeNode, Problem.difficulty_rating, Problem.quality_tier)
            .join(Problem, Problem.id == ProblemKnowledgeNode.problem_id)
            .where(
                ProblemKnowledgeNode.tenant_id == tenant_id,
                ProblemKnowledgeNode.node_id.in_(list(node_phase.keys())),
                ProblemKnowledgeNode.role == "example",
                Problem.is_archived.is_(False),
            )
        )
    ).all()

    by_node: dict[str, list[tuple[ProblemKnowledgeNode, int, str]]] = {}
    for lnk, rating, qtier in rows:
        by_node.setdefault(lnk.node_id, []).append((lnk, int(rating or 1000), str(qtier or "A")))

    updated = 0
    tier_rank = {"S": 0, "A": 1, "B": 2}
    p01_tiers = ["imitation", "core", "variation", "challenge"]
    p25_tiers = ["core", "variation", "challenge", "challenge"]

    for nid, entries in by_node.items():
        # Preserve existing explicit sort_order > 0, tie-break by rating ASC
        entries.sort(
            key=lambda x: (
                (0, x[0].sort_order) if int(x[0].sort_order or 0) > 0 else (1, 0),
                x[1],
                tier_rank.get(x[2], 3),
            )
        )
        seq = p01_tiers if node_phase.get(nid, 0) <= 1 else p25_tiers
        for idx, (lnk, _, _) in enumerate(entries):
            changed = False
            if not lnk.drill_tier:
                lnk.drill_tier = seq[min(idx, len(seq) - 1)]
                changed = True
            if int(lnk.sort_order or 0) <= 0:
                lnk.sort_order = idx + 1
                changed = True
            if changed:
                updated += 1
    await db.flush()
    return updated


def _sync_v6_handout_media(base_v5: Path, upload_root: Path) -> int:
    """Idempotently copy packages/shared-specs/v6/handout_media/* into UPLOAD_ROOT/images/handouts/."""
    candidates = [
        base_v5.parent / "v6" / "handout_media",
        Path("/app/packages/shared-specs/v6/handout_media"),
    ]
    src_dir = next((c for c in candidates if c.exists() and c.is_dir()), None)
    if src_dir is None:
        return 0
    dst_dir = upload_root / "images" / "handouts"
    dst_dir.mkdir(parents=True, exist_ok=True)
    copied = 0
    for src_file in sorted(src_dir.rglob("*")):
        if not src_file.is_file():
            continue
        rel = src_file.relative_to(src_dir)
        dst_file = dst_dir / rel
        dst_file.parent.mkdir(parents=True, exist_ok=True)
        if dst_file.exists():
            try:
                if dst_file.stat().st_size == src_file.stat().st_size:
                    continue
            except OSError:
                pass
        shutil.copy2(src_file, dst_file)
        copied += 1
    return copied


async def seed_v5_learn(
    db: AsyncSession,
    *,
    v5_dir: Path | None = None,
    run_prereq_remap: bool = True,
) -> dict[str, Any]:
    """Idempotently ingest all V5.2 courseware, media links, quick checks, benchmarks & problems."""
    settings = get_settings()
    base_v5 = (v5_dir or (settings.resolved_shared_specs_dir / "v5")).resolve()
    upload_root = Path(settings.UPLOAD_ROOT).resolve()

    tenant = (await db.execute(select(Tenant).where(Tenant.slug == "default"))).scalar_one_or_none()
    if tenant is None:
        return {"ok": False, "error": "default tenant not found; run app.seed first"}

    tracks = (await db.execute(select(Track).where(Track.tenant_id == tenant.id))).scalars().all()
    track_by_code = {t.code: t for t in tracks}

    nodes = (
        await db.execute(
            select(KnowledgeNode)
            .join(Track, Track.id == KnowledgeNode.track_id)
            .where(
                KnowledgeNode.tenant_id == tenant.id,
                KnowledgeNode.is_canonical.is_(True),
                Track.competition == "oi",
            )
            .order_by(KnowledgeNode.phase.asc(), KnowledgeNode.sort_order.asc())
        )
    ).scalars().all()
    node_by_code = {n.code: n for n in nodes}
    node_ids = [n.id for n in nodes]

    lessons = (
        await db.execute(
            select(Lesson)
            .where(Lesson.tenant_id == tenant.id, Lesson.node_id.in_(node_ids))
            .order_by(Lesson.sort_order.asc(), Lesson.created_at.asc())
        )
    ).scalars().all() if node_ids else []
    lesson_by_node_id: dict[str, Lesson] = {}
    for ls in lessons:
        lesson_by_node_id.setdefault(ls.node_id, ls)

    # 1. Load V5 JSON artifacts (gracefully tolerate missing files in partial/offline environments)
    v4_human_map = _extract_by_node_code(
        _load_json_if_exists(base_v5.parent / "v4" / "courseware_68_human.json"),
        list_keys=("lessons", "nodes"),
    )
    slides_map = _extract_by_node_code(
        _load_json_if_exists(base_v5 / "slides_68_v5.json"),
        list_keys=("lessons", "nodes", "items", "slides_by_node"),
    )
    vibe_map = _extract_by_node_code(
        _load_json_if_exists(base_v5 / "vibe_scripts_68_v5.json"),
        list_keys=("scripts", "lessons", "nodes", "items"),
    )
    qc_map = _extract_by_node_code(
        _load_json_if_exists(base_v5 / "quick_checks_68_v5.json"),
        list_keys=("quick_checks", "lessons", "nodes", "items"),
    )
    bench_raw = _load_json_if_exists(base_v5 / "exam_score_benchmarks.json") or {}
    bench_node_meta = (
        bench_raw.get("exam_value_meta")
        or bench_raw.get("node_exam_value")
        or bench_raw.get("node_exam_meta")
        or {}
        if isinstance(bench_raw, dict)
        else {}
    )

    stats = {
        "ok": True,
        "handouts_synced": 0,
        "handout_media_synced": _sync_v6_handout_media(base_v5, upload_root),
        "slides_updated": 0,
        "vibe_updated": 0,
        "quick_checks_updated": 0,
        "exam_meta_updated": 0,
        "pptx_linked": 0,
        "problems_upserted": 0,
        "hydro_zips_extracted": 0,
        "prereq_checked": 0,
        "prereq_remapped": 0,
        "examples_backfilled": 0,
        "drill_tiers_assigned": 0,
    }

    # 2. Upsert V5 fields onto canonical lessons
    for n_code, node in node_by_code.items():
        lesson = lesson_by_node_id.get(node.id)
        if lesson is None:
            lesson = Lesson(
                tenant_id=tenant.id,
                node_id=node.id,
                title=node.title,
                content_md=node.summary or "",
                knowledge_md=node.summary or "",
                sort_order=1,
            )
            db.add(lesson)
            await db.flush()
            lesson_by_node_id[node.id] = lesson

        # 2.0 Sync updated V4/V5/V6 human-written handouts (incl. interactive_blocks; preserves vibe/slides_json)
        h_doc = v4_human_map.get(n_code)
        if isinstance(h_doc, dict):
            if h_doc.get("story_md"):
                lesson.story_md = str(h_doc["story_md"])
            if h_doc.get("knowledge_md"):
                lesson.knowledge_md = str(h_doc["knowledge_md"])
                lesson.content_md = str(h_doc["knowledge_md"])
            if h_doc.get("slides_md"):
                lesson.slides_md = str(h_doc["slides_md"])
            if isinstance(h_doc.get("interactive_blocks"), list) and h_doc["interactive_blocks"]:
                lesson.interactive_blocks = h_doc["interactive_blocks"]
            stats["handouts_synced"] += 1

        # 2a. slides_json
        sl_doc = slides_map.get(n_code)
        if isinstance(sl_doc, dict) and (sl_doc.get("slides") or sl_doc.get("steps")):
            lesson.slides_json = sl_doc
            stats["slides_updated"] += 1
            if isinstance(sl_doc.get("exam_value_meta"), dict):
                lesson.exam_value_meta = sl_doc["exam_value_meta"]

        # 2b. vibe_script_json + audio url + duration_ms
        vb_doc = vibe_map.get(n_code)
        if isinstance(vb_doc, dict) and vb_doc.get("scenes"):
            lesson.vibe_script_json = vb_doc
            lesson.vibe_audio_url = str(vb_doc.get("audio_url") or f"/uploads/audio/vibe/{n_code}.mp3")
            dur_ms = int(vb_doc.get("total_duration_ms") or 0)
            if dur_ms <= 0:
                dur_ms = sum(int(sc.get("duration_ms") or 0) for sc in vb_doc.get("scenes") or [] if isinstance(sc, dict))
            lesson.vibe_duration_ms = max(0, dur_ms)
            stats["vibe_updated"] += 1

        # 2c. 3-type quick_checks
        qc_raw = qc_map.get(n_code)
        qc_list: list[dict[str, Any]] | None = None
        if isinstance(qc_raw, list):
            qc_list = qc_raw
        elif isinstance(qc_raw, dict):
            cand = qc_raw.get("quick_checks") or qc_raw.get("items") or qc_raw.get("questions")
            if isinstance(cand, list):
                qc_list = cand
        if qc_list:
            lesson.quick_checks = normalize_quick_checks_storage(qc_list)
            stats["quick_checks_updated"] += 1

        # 2d. exam_value_meta (external benchmarks JSON > existing lesson meta > built-in fallback)
        if isinstance(bench_node_meta, dict) and isinstance(bench_node_meta.get(n_code), dict):
            lesson.exam_value_meta = bench_node_meta[n_code]
            stats["exam_meta_updated"] += 1
        elif not lesson.exam_value_meta:
            lesson.exam_value_meta = get_node_exam_value_meta(
                n_code,
                phase=int(node.phase or 0),
                gesp_level=node.gesp_level,
                exam_weight=int(node.exam_weight or 75),
            )
            stats["exam_meta_updated"] += 1

        # 2e. Link prebuilt PptxGenJS deck if present under UPLOAD_ROOT/pptx/{n_code}.pptx
        v5_pptx = (upload_root / "pptx" / f"{n_code}.pptx").resolve()
        if v5_pptx.exists() and v5_pptx.is_file():
            lesson.pptx_path = str(v5_pptx)
            stats["pptx_linked"] += 1

    await db.flush()

    # 3. Ingest v5_problems_pack.json (or problem_shards/*.json fallback) + Hydro ZIPs
    problem_items: list[dict[str, Any]] = []
    pack_path = base_v5 / "v5_problems_pack.json"
    pack_raw = _load_json_if_exists(pack_path)
    if isinstance(pack_raw, dict) and isinstance(pack_raw.get("problems"), list):
        problem_items.extend(pack_raw["problems"])
    elif isinstance(pack_raw, list):
        problem_items.extend(pack_raw)
    else:
        shards_dir = base_v5 / "problem_shards"
        if shards_dir.exists() and shards_dir.is_dir():
            for sp in sorted(shards_dir.glob("*.json")):
                sr = _load_json_if_exists(sp)
                if isinstance(sr, dict) and isinstance(sr.get("problems"), list):
                    problem_items.extend(sr["problems"])
                elif isinstance(sr, list):
                    problem_items.extend(sr)

    for item in problem_items:
        if not isinstance(item, dict):
            continue
        pid = str(item.get("pid") or "").strip()
        slug = str(item.get("slug") or _safe_slug(pid or item.get("title") or "")).strip()
        if not slug:
            continue

        primary_code = str(item.get("primary_node_code") or "").strip()
        node_links_spec = item.get("node_codes") or item.get("node_links") or []
        if not primary_code and isinstance(node_links_spec, list) and node_links_spec:
            first_nl = node_links_spec[0]
            primary_code = str(first_nl.get("code") or first_nl.get("node_code") or "") if isinstance(first_nl, dict) else str(first_nl)

        primary_node = node_by_code.get(primary_code)
        if primary_node is None:
            continue

        track_code = str(item.get("track_code") or "oi_csp_j").strip()
        track = track_by_code.get(track_code) or track_by_code.get("oi_csp_j")
        if track is None:
            continue

        # Optional Hydro ZIP extraction to TESTDATA_ROOT
        testdata_path_str: str | None = None
        config_yaml_str: str | None = item.get("config_yaml")
        samples = item.get("samples") or []
        content_md = str(item.get("content_md") or "")

        zip_path = _resolve_hydro_zip_path(item.get("hydro_zip"), pid, base_v5)
        if zip_path is not None:
            parsed_list = parse_hydro_zip(zip_path.read_bytes())
            if parsed_list:
                hp = parsed_list[0]
                td_dir = persist_testdata_to_disk(slug, hp.testdata_files, hp.config_yaml or "")
                if td_dir:
                    testdata_path_str = str(td_dir)
                    stats["hydro_zips_extracted"] += 1
                if hp.config_yaml:
                    config_yaml_str = hp.config_yaml
                if not samples and hp.samples:
                    samples = hp.samples
                if not content_md and hp.content_md:
                    content_md = hp.content_md

        existing_prob = (
            await db.execute(
                select(Problem)
                .options(selectinload(Problem.solutions), selectinload(Problem.node_links))
                .where(Problem.tenant_id == tenant.id, Problem.slug == slug)
            )
        ).scalar_one_or_none()

        if existing_prob is None:
            prob = Problem(
                tenant_id=tenant.id,
                track_id=track.id,
                node_id=primary_node.id,
                slug=slug,
                pid=pid or slug.upper()[:24],
                title=str(item.get("title") or slug),
                competition=str(item.get("competition") or "oi"),
                kind=str(item.get("kind") or "oi_code"),
                difficulty=int(item.get("difficulty") or 2),
                source_series=str(item.get("source_series") or "v5_curated_original"),
                quality_tier=str(item.get("quality_tier") or "A"),
                usage_pools=list(item.get("usage_pools") or ["practice_pool"]),
                copyright_status=str(item.get("copyright_status") or "clean"),
                audit_status=str(item.get("audit_status") or "verified"),
                cognitive_level=str(item.get("cognitive_level") or "T2"),
                difficulty_rating=int(item.get("difficulty_rating") or 1000),
                dimension_weights=normalize_dimension_weights(item.get("dimension_weights")),
                content_md=content_md,
                tags=list(item.get("tags") or []),
                time_limit_ms=int(item.get("time_limit_ms") or 1000),
                memory_limit_mb=int(item.get("memory_limit_mb") or 256),
                config_yaml=config_yaml_str,
                eval_spec=dict(item.get("eval_spec") or {}),
                testdata_path=testdata_path_str,
                starter_code=dict(item.get("starter_code") or {}),
                samples=list(samples),
                is_diagnostic=bool(item.get("is_diagnostic", False)),
                is_archived=False,
            )
            db.add(prob)
            await db.flush()
        else:
            prob = existing_prob
            prob.track_id = track.id
            prob.node_id = primary_node.id
            prob.pid = pid or prob.pid
            prob.title = str(item.get("title") or prob.title)
            prob.difficulty = int(item.get("difficulty") or prob.difficulty)
            prob.difficulty_rating = int(item.get("difficulty_rating") or prob.difficulty_rating)
            prob.cognitive_level = str(item.get("cognitive_level") or prob.cognitive_level)
            prob.source_series = str(item.get("source_series") or prob.source_series)
            prob.quality_tier = str(item.get("quality_tier") or prob.quality_tier)
            prob.usage_pools = list(item.get("usage_pools") or prob.usage_pools)
            prob.copyright_status = str(item.get("copyright_status") or "clean")
            prob.dimension_weights = normalize_dimension_weights(item.get("dimension_weights"))
            if content_md:
                prob.content_md = content_md
            if samples:
                prob.samples = list(samples)
            if item.get("tags"):
                prob.tags = list(item["tags"])
            if testdata_path_str:
                prob.testdata_path = testdata_path_str
            if config_yaml_str:
                prob.config_yaml = config_yaml_str
            prob.is_archived = False

        # Upsert solutions (replace cleanly if provided; avoid lazy-load on brand-new Problem)
        sols_in = item.get("solutions") or []
        if isinstance(sols_in, list) and sols_in:
            if existing_prob is not None:
                prob.solutions.clear()
                await db.flush()
            for s_idx, sol in enumerate(sols_in):
                if not isinstance(sol, dict):
                    continue
                req_codes = sol.get("required_node_codes") or []
                req_ids = [node_by_code[c].id for c in req_codes if c in node_by_code]
                new_sol = ProblemSolution(
                    tenant_id=tenant.id,
                    problem_id=prob.id,
                    approach_name=str(sol.get("approach_name") or "标准解法"),
                    time_complexity=str(sol.get("time_complexity") or ""),
                    space_complexity=str(sol.get("space_complexity") or ""),
                    target_stage=str(sol.get("target_stage") or f"Phase {primary_node.phase}"),
                    required_node_ids=req_ids,
                    six_part_analysis=normalize_six_part_analysis(sol.get("six_part_analysis")),
                    std_code=str(sol.get("std_code") or ""),
                    is_verified=bool(sol.get("is_verified", True)),
                    sort_order=int(sol.get("sort_order", s_idx)),
                )
                if existing_prob is not None:
                    prob.solutions.append(new_sol)
                else:
                    db.add(new_sol)

        # Upsert ProblemKnowledgeNode links with drill_tier & sort_order
        existing_links = {lnk.node_id: lnk for lnk in prob.node_links} if existing_prob is not None else {}
        if not node_links_spec:
            node_links_spec = [
                {
                    "code": primary_code,
                    "is_primary": True,
                    "role": "example" if "example" in (prob.usage_pools or []) else "practice",
                    "drill_tier": item.get("drill_tier"),
                    "sort_order": int(item.get("sort_order") or 0),
                    "weight": 1.0,
                }
            ]
        for nl in node_links_spec:
            if isinstance(nl, str):
                nl = {"code": nl, "is_primary": nl == primary_code, "role": "practice"}
            if not isinstance(nl, dict):
                continue
            nc = str(nl.get("code") or nl.get("node_code") or "").strip()
            nd = node_by_code.get(nc)
            if nd is None:
                continue
            role = str(nl.get("role") or "practice")
            drill_tier = nl.get("drill_tier")
            sort_order = int(nl.get("sort_order") or 0)
            weight = float(nl.get("weight") or 1.0)
            is_primary = bool(nl.get("is_primary", nc == primary_code))
            if nd.id in existing_links:
                lnk = existing_links[nd.id]
                lnk.role = role
                lnk.is_primary = is_primary
                lnk.weight = weight
                if drill_tier is not None:
                    lnk.drill_tier = str(drill_tier)
                if sort_order > 0:
                    lnk.sort_order = sort_order
            else:
                new_lnk = ProblemKnowledgeNode(
                    tenant_id=tenant.id,
                    problem_id=prob.id,
                    node_id=nd.id,
                    is_primary=is_primary,
                    role=role,
                    drill_tier=str(drill_tier) if drill_tier else None,
                    sort_order=sort_order,
                    weight=weight,
                )
                db.add(new_lnk)
                existing_links[nd.id] = new_lnk

        stats["problems_upserted"] += 1

    await db.flush()

    # 4. Run cumulative prerequisite alignment & auto-remap (0 syntax leaks!)
    if run_prereq_remap:
        audit_report = _load_json_if_exists(base_v5 / "prerequisite_audit_report.json") or {}
        explicit_remaps: dict[str, str] = {}
        if isinstance(audit_report, dict):
            raw_remaps = audit_report.get("remaps") or audit_report.get("violations") or []
            if isinstance(raw_remaps, dict):
                explicit_remaps = {str(k): str(v) for k, v in raw_remaps.items()}
            elif isinstance(raw_remaps, list):
                for r in raw_remaps:
                    if isinstance(r, dict):
                        tgt = str(r.get("remap_to") or r.get("recommended_node") or "").strip()
                        if tgt:
                            for k_fld in ("slug", "pid"):
                                k_val = str(r.get(k_fld) or "").strip()
                                if k_val:
                                    explicit_remaps[k_val] = tgt

        remap_res = await audit_and_remap_prerequisites(
            db, tenant_id=tenant.id, explicit_remaps=explicit_remaps
        )
        stats["prereq_checked"] = remap_res["checked"]
        stats["prereq_remapped"] = remap_res["remapped"]

    # 5. Backfill example floor (Phase 0-1 >= 4, Phase 2-5 >= 3) on any node depleted by remap
    stats["examples_backfilled"] = await _backfill_example_floors(db, tenant.id)

    # 6. Fill default drill_tier & sort_order on all example links
    stats["drill_tiers_assigned"] = await _assign_default_drill_tiers(db, tenant.id)

    await db.commit()
    await invalidate_track_cache(tenant.id)
    await invalidate_v3_curriculum_cache(tenant.id)
    return stats


async def main() -> None:
    session_factory = get_session_factory()
    async with session_factory() as db:
        res = await seed_v5_learn(db)
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
