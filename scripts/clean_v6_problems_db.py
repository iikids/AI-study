"""Idempotent V6 Problem Bank Maintenance & Cleanup Script.

Usage (local or inside Docker `api` container):
    python scripts/clean_v6_problems_db.py
    # or inside Docker api container:
    PYTHONPATH=/app python /app/scripts/clean_v6_problems_db.py

Performs 4 safe, idempotent operations:
  1. Batch-cleans raw legacy HTML tags/entities and malformed ```language fences in `problems.content_md`
     (e.g. `TRSAN169 谷仓的安保` and all similar OJ imports) and backfills missing `samples`.
  2. Moves out-of-scope CSP-J/comprehensive objective papers (e.g. `CSPJ0201`, `CSPJ0202`, or any
     objective problem mentioning `for`/stack/recursion/arrays) off early Phase 0 nodes
     (`p0_01`..`p0_04`) to appropriate canonical nodes (`p0_12_p0_capstone`, `p1_03_array_string`,
     `p1_07_func_recursion`, or `p2_14_cspj_prelim_exam_craft`).
  3. Idempotently imports any missing problems from `packages/shared-specs/v3/curated_v3_advanced.json`.
  4. Safely archives redundant duplicate-`pid` problem rows while preserving the highest-quality /
     referenced canonical row.
"""
from __future__ import annotations

import asyncio
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

# Ensure `apps/api` or `/app` is on sys.path whether run from repo root or Docker container
_SCRIPT_PATH = Path(__file__).resolve()
for _cand in (
    _SCRIPT_PATH.parent.parent / "apps" / "api",
    _SCRIPT_PATH.parent.parent,
    Path("/app"),
    Path.cwd(),
):
    if (_cand / "app" / "core" / "config.py").exists():
        if str(_cand) not in sys.path:
            sys.path.insert(0, str(_cand))
        break

from sqlalchemy import func, select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402
from sqlalchemy.orm import selectinload  # noqa: E402

from app.core.cache import cache  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.database import get_session_factory  # noqa: E402
from app.models.entities import (  # noqa: E402
    KnowledgeNode,
    Problem,
    ProblemKnowledgeNode,
    ProblemSolution,
    Submission,
    Tenant,
    Track,
)
from app.services.adaptive_engine import invalidate_track_cache  # noqa: E402
from app.services.hydro_parser import (  # noqa: E402
    _safe_slug,
    extract_samples_from_md,
    needs_legacy_html_cleanup,
    normalize_legacy_html_md,
)
from app.services.normalizers import (  # noqa: E402
    normalize_dimension_weights,
    normalize_six_part_analysis,
)
from app.services.v3_helpers import invalidate_v3_curriculum_cache  # noqa: E402

EARLY_P0_CODES = {
    "p0_01_computer_env",
    "p0_02_var_types",
    "p0_03_seq_io",
    "p0_04_operators",
}

_CSPJ_EXAM_RE = re.compile(
    r"(?:CSPJ|CSP-J|CSP-S|NOIP|初赛|阅读程序|完善程序|堆栈|栈|队列|二叉树|图论|拓扑|最短路|动态规划|时间复杂度|二分查找|哈夫曼|排列组合|主定理)",
    re.IGNORECASE,
)
_FUNC_RECURSION_RE = re.compile(
    r"(?:递归|recursion|指针|链表|函数调用|汉诺塔|斐波那契|\bint\s+\w+\s*\([^)]*\)\s*\{)",
    re.IGNORECASE,
)
_ARRAY_SORT_RE = re.compile(
    r"(?:数组|二维数组|冒泡排序|选择排序|插入排序|快速排序|sort\s*\(|vector\s*<|\b[a-z]\s*\[[^\]]+\])",
    re.IGNORECASE,
)
_LOOP_BRANCH_RE = re.compile(
    r"(?:\bfor\s*\(|\bwhile\s*\(|\bif\s*\(|循环|分支)",
    re.IGNORECASE,
)


def _locate_curated_v3_advanced() -> Path | None:
    settings = get_settings()
    candidates: list[Path] = [
        settings.resolved_shared_specs_dir / "v3" / "curated_v3_advanced.json",
        Path("/app/packages/shared-specs/v3/curated_v3_advanced.json"),
    ]
    for parent in _SCRIPT_PATH.parents:
        candidates.append(parent / "packages" / "shared-specs" / "v3" / "curated_v3_advanced.json")
    for c in candidates:
        if c.exists() and c.is_file():
            return c
    return None


def _pick_objective_remap_target(prob: Problem, cur_code: str) -> str | None:
    """Determine if an objective problem placed on early Phase 0 node (p0_01..p0_04) is out of scope."""
    if cur_code not in EARLY_P0_CODES:
        return None
    pid_up = (prob.pid or "").upper()
    blob = f"{prob.pid or ''}\n{prob.title or ''}\n{prob.content_md or ''}"
    if pid_up.startswith(("CSPJ", "CSPS", "CSP-", "NOIP")) or _CSPJ_EXAM_RE.search(blob):
        return "p2_14_cspj_prelim_exam_craft"
    if _FUNC_RECURSION_RE.search(blob):
        return "p1_07_func_recursion"
    if _ARRAY_SORT_RE.search(blob):
        return "p1_03_array_string"
    if _LOOP_BRANCH_RE.search(blob):
        return "p0_12_p0_capstone"
    return None


async def run_v6_problems_cleanup(
    db: AsyncSession,
    *,
    curated_v3_path: Path | None = None,
) -> dict[str, Any]:
    tenant = (await db.execute(select(Tenant).where(Tenant.slug == "default"))).scalar_one_or_none()
    if tenant is None:
        return {"ok": False, "error": "default tenant not found"}

    nodes = (
        await db.execute(
            select(KnowledgeNode)
            .join(Track, Track.id == KnowledgeNode.track_id)
            .where(
                KnowledgeNode.tenant_id == tenant.id,
                KnowledgeNode.is_canonical.is_(True),
                Track.competition == "oi",
            )
        )
    ).scalars().all()
    node_by_code = {n.code: n for n in nodes}
    node_by_id = {n.id: n for n in nodes}

    tracks = (await db.execute(select(Track).where(Track.tenant_id == tenant.id))).scalars().all()
    track_by_code = {t.code: t for t in tracks}

    stats: dict[str, Any] = {
        "ok": True,
        "html_cleaned": 0,
        "samples_backfilled": 0,
        "early_p0_objectives_remapped": 0,
        "remapped_details": [],
        "curated_v3_imported": 0,
        "duplicate_pids_archived": 0,
    }

    # --- Step 1 & 2: Batch-clean legacy HTML + remap early Phase 0 out-of-scope objective problems ---
    all_probs = (
        await db.execute(
            select(Problem)
            .options(selectinload(Problem.node_links), selectinload(Problem.solutions))
            .where(Problem.tenant_id == tenant.id)
        )
    ).scalars().unique().all()

    for prob in all_probs:
        # Step 1: HTML -> clean Markdown + sample extraction
        if prob.content_md and needs_legacy_html_cleanup(prob.content_md):
            cleaned = normalize_legacy_html_md(prob.content_md)
            if cleaned != prob.content_md:
                prob.content_md = cleaned
                stats["html_cleaned"] += 1
        if not prob.samples and prob.content_md:
            extracted = extract_samples_from_md(prob.content_md)
            if extracted:
                prob.samples = extracted
                stats["samples_backfilled"] += 1

        # Step 2: Early Phase 0 out-of-scope objective papers (e.g. CSPJ0201 / CSPJ0202)
        if prob.is_archived or prob.kind != "oi_objective":
            continue

        primary_node = node_by_id.get(prob.node_id)
        cur_code = primary_node.code if primary_node else ""
        target_code = _pick_objective_remap_target(prob, cur_code)
        moved_this = False

        if target_code and target_code in node_by_code:
            target_node = node_by_code[target_code]
            prob.node_id = target_node.id
            existing_nids = {lnk.node_id for lnk in prob.node_links}
            for lnk in list(prob.node_links):
                lnk_node = node_by_id.get(lnk.node_id)
                if lnk_node and lnk_node.code in EARLY_P0_CODES:
                    if target_node.id in existing_nids:
                        prob.node_links.remove(lnk)
                    else:
                        lnk.node_id = target_node.id
                        existing_nids.add(target_node.id)
            if target_node.id not in existing_nids:
                db.add(
                    ProblemKnowledgeNode(
                        tenant_id=tenant.id,
                        problem_id=prob.id,
                        node_id=target_node.id,
                        is_primary=True,
                        role="practice",
                        weight=1.0,
                    )
                )
            moved_this = True
            stats["remapped_details"].append(
                {"pid": prob.pid, "title": prob.title, "from": cur_code, "to": target_code}
            )
        else:
            # Also scan secondary ProblemKnowledgeNode links sitting on p0_01..p0_04
            existing_nids = {lnk.node_id for lnk in prob.node_links}
            for lnk in list(prob.node_links):
                lnk_node = node_by_id.get(lnk.node_id)
                if not lnk_node or lnk_node.code not in EARLY_P0_CODES:
                    continue
                t_code = _pick_objective_remap_target(prob, lnk_node.code)
                if t_code and t_code in node_by_code:
                    t_node = node_by_code[t_code]
                    if t_node.id in existing_nids:
                        prob.node_links.remove(lnk)
                    else:
                        lnk.node_id = t_node.id
                        existing_nids.add(t_node.id)
                    moved_this = True
                    stats["remapped_details"].append(
                        {"pid": prob.pid, "title": prob.title, "from": lnk_node.code, "to": t_code}
                    )
        if moved_this:
            stats["early_p0_objectives_remapped"] += 1

    await db.flush()

    # --- Step 3: Idempotently import packages/shared-specs/v3/curated_v3_advanced.json if missing ---
    adv_path = curated_v3_path or _locate_curated_v3_advanced()
    if adv_path is not None and adv_path.exists():
        raw_adv = json.loads(adv_path.read_text(encoding="utf-8"))
        adv_items = raw_adv.get("problems", []) if isinstance(raw_adv, dict) else (raw_adv if isinstance(raw_adv, list) else [])
        existing_slugs = {p.slug for p in all_probs}
        existing_pids_up = {(p.pid or "").strip().upper() for p in all_probs if not p.is_archived}

        for item in adv_items:
            if not isinstance(item, dict):
                continue
            pid = str(item.get("pid") or "").strip()
            slug = str(item.get("slug") or _safe_slug(pid or item.get("title") or "")).strip()
            if not slug or slug in existing_slugs or (pid and pid.upper() in existing_pids_up):
                continue

            primary_code = str(item.get("primary_node_code") or "").strip()
            node_codes = list(item.get("node_codes") or [])
            if not primary_code and node_codes:
                first_nc = node_codes[0]
                primary_code = str(first_nc.get("code") or "") if isinstance(first_nc, dict) else str(first_nc)
            primary_node = node_by_code.get(primary_code)
            if primary_node is None:
                continue

            track = track_by_code.get(str(item.get("track_code") or "oi_csp_s")) or track_by_code.get("oi_csp_j")
            if track is None:
                continue

            content_md = normalize_legacy_html_md(str(item.get("content_md") or ""))
            samples = list(item.get("samples") or [])
            if not samples and content_md:
                samples = extract_samples_from_md(content_md)
            testcases = list(item.get("testcases") or [])
            eval_spec = dict(item.get("eval_spec") or {})
            if testcases and "testcases" not in eval_spec:
                eval_spec["testcases"] = testcases

            new_prob = Problem(
                tenant_id=tenant.id,
                track_id=track.id,
                node_id=primary_node.id,
                slug=slug,
                pid=pid or slug.upper()[:24],
                title=str(item.get("title") or slug),
                competition=str(item.get("competition") or "oi"),
                kind=str(item.get("kind") or "oi_code"),
                difficulty=int(item.get("difficulty") or 3),
                difficulty_rating=int(item.get("difficulty_rating") or 1600),
                cognitive_level=str(item.get("cognitive_level") or "T3"),
                source_series=str(item.get("source_series") or "classic_original"),
                quality_tier=str(item.get("quality_tier") or "S"),
                usage_pools=list(item.get("usage_pools") or ["practice_pool"]),
                copyright_status=str(item.get("copyright_status") or "clean"),
                dimension_weights=normalize_dimension_weights(item.get("dimension_weights")),
                content_md=content_md,
                tags=list(item.get("tags") or []),
                time_limit_ms=int(item.get("time_limit_ms") or 1000),
                memory_limit_mb=int(item.get("memory_limit_mb") or 256),
                eval_spec=eval_spec,
                samples=samples,
                is_archived=False,
            )
            db.add(new_prob)
            await db.flush()

            linked_nids: set[str] = set()
            for idx_nc, nc_spec in enumerate(node_codes or [primary_code]):
                if isinstance(nc_spec, dict):
                    nc = str(nc_spec.get("code") or nc_spec.get("node_code") or "")
                    role = str(nc_spec.get("role") or ("example" if "example" in (new_prob.usage_pools or []) else "practice"))
                    weight = float(nc_spec.get("weight") or (1.0 if idx_nc == 0 else 0.7))
                else:
                    nc = str(nc_spec)
                    role = "example" if "example" in (new_prob.usage_pools or []) else "practice"
                    weight = 1.0 if idx_nc == 0 else 0.7
                nd = node_by_code.get(nc)
                if nd is None or nd.id in linked_nids:
                    continue
                linked_nids.add(nd.id)
                db.add(
                    ProblemKnowledgeNode(
                        tenant_id=tenant.id,
                        problem_id=new_prob.id,
                        node_id=nd.id,
                        is_primary=(nd.id == primary_node.id),
                        role=role,
                        weight=weight,
                    )
                )

            for s_idx, sol in enumerate(item.get("solutions") or []):
                if not isinstance(sol, dict):
                    continue
                req_codes = sol.get("required_node_codes") or []
                req_ids = [node_by_code[c].id for c in req_codes if c in node_by_code]
                db.add(
                    ProblemSolution(
                        tenant_id=tenant.id,
                        problem_id=new_prob.id,
                        approach_name=str(sol.get("approach_name") or f"解法 {s_idx + 1}"),
                        time_complexity=str(sol.get("time_complexity") or ""),
                        space_complexity=str(sol.get("space_complexity") or ""),
                        target_stage=str(sol.get("target_stage") or "phase_3"),
                        required_node_ids=req_ids,
                        six_part_analysis=normalize_six_part_analysis(sol.get("six_part_analysis")),
                        std_code=str(sol.get("std_code") or ""),
                        is_verified=bool(sol.get("is_verified", True)),
                        sort_order=s_idx,
                    )
                )

            existing_slugs.add(slug)
            if pid:
                existing_pids_up.add(pid.upper())
            all_probs.append(new_prob)
            stats["curated_v3_imported"] += 1

        await db.flush()

    # --- Step 4: Archive redundant duplicate-PID active rows safely ---
    active_by_pid: dict[str, list[Problem]] = defaultdict(list)
    for p in all_probs:
        if p.is_archived:
            continue
        key = (p.pid or "").strip().upper()
        if key:
            active_by_pid[key].append(p)

    dup_groups = {k: v for k, v in active_by_pid.items() if len(v) > 1}
    if dup_groups:
        dup_prob_ids = [p.id for grp in dup_groups.values() for p in grp]
        sub_cnt_rows = (
            await db.execute(
                select(Submission.problem_id, func.count(Submission.id))
                .where(Submission.problem_id.in_(dup_prob_ids))
                .group_by(Submission.problem_id)
            )
        ).all()
        sub_counts = {pid: int(cnt or 0) for pid, cnt in sub_cnt_rows}
        tier_rank = {"S": 0, "A": 1, "B": 2}

        for _, grp in dup_groups.items():
            grp.sort(
                key=lambda p: (
                    0 if sub_counts.get(p.id, 0) > 0 else 1,
                    0 if p.testdata_path else 1,
                    -len(p.solutions or []),
                    tier_rank.get(str(p.quality_tier or "B"), 3),
                    p.created_at,
                    p.id,
                )
            )
            for dup in grp[1:]:
                dup.is_archived = True
                stats["duplicate_pids_archived"] += 1

    await db.commit()
    try:
        await cache.delete_prefix(f"problem_meta:{tenant.id}:")
        await invalidate_track_cache(tenant.id)
        await invalidate_v3_curriculum_cache(tenant.id)
    except Exception:
        pass
    return stats


async def _main() -> None:
    factory = get_session_factory()
    async with factory() as db:
        report = await run_v6_problems_cleanup(db)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(_main())
