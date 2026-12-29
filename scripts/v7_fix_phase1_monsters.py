"""V7 Idempotent Phase 0/1 Monster Problem Relocator.

Moves mis-assigned high-difficulty contest problems (such as `CSP2026*` e.g. `CSP2026D4T6`,
`NOI`/`省选` problems, or `difficulty_rating >= 1800` / Phase 4-5 algorithmic problems)
off Phase 0/1 nodes to matching canonical Phase 4/5 nodes.

Usage:
    PYTHONPATH=apps/api python scripts/v7_fix_phase1_monsters.py [--dry-run]
    # Inside API container:
    python /app/scripts/v7_fix_phase1_monsters.py [--dry-run]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path
from typing import Any

# Ensure apps/api is importable both on host and inside Docker container
_SCRIPT_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _SCRIPT_DIR.parent
for _cand in (_REPO_ROOT / "apps" / "api", Path("/app"), _REPO_ROOT):
    if (_cand / "app" / "core" / "database.py").exists() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession  # noqa: E402
from sqlalchemy.orm import selectinload  # noqa: E402

from app.core.database import get_session_factory  # noqa: E402
from app.models.entities import (  # noqa: E402
    KnowledgeNode,
    Problem,
    ProblemKnowledgeNode,
    Tenant,
    Track,
)
from app.services.adaptive_engine import invalidate_track_cache  # noqa: E402
from app.services.v3_helpers import invalidate_v3_curriculum_cache  # noqa: E402

_MONSTER_PID_RE = re.compile(
    r"(?:^|[^A-Z0-9])(CSP2026[A-Z0-9_-]*|CSP[-_]?2026|NOI202\d|CTS202\d|APIO202\d|WC202\d)",
    re.IGNORECASE,
)
_MONSTER_TITLE_RE = re.compile(
    r"(CSP\s*2026|省选|NOI\s*202\d|APIO|WC\s*202\d|CTS\s*202\d)",
    re.IGNORECASE,
)

# Keyword routing rules (checked in order) -> (canonical_node_code, min_rating, min_diff)
_TARGET_NODE_RULES: list[tuple[re.Pattern[str], str, int, int]] = [
    (re.compile(r"网络流|最大流|费用流|最小割|dinic|ek\b|mcmf|二分图最大权", re.IGNORECASE), "p5_03_network_flow", 2200, 5),
    (re.compile(r"后缀自动机|\bsam\b|后缀数组|\bsa\b|回文自动机|\bpam\b", re.IGNORECASE), "p5_05_sam_suffix", 2250, 5),
    (re.compile(r"树链剖分|\bhld\b|点分治|边分治|动态点分治|虚树", re.IGNORECASE), "p5_02_hld_centroid", 2200, 5),
    (re.compile(r"主席树|可持久化|平衡树|fhq|treap|splay|lct|link[- ]cut", re.IGNORECASE), "p5_01_bst_persistent", 2200, 5),
    (re.compile(r"斜率优化|凸包优化|wqs|决策单调性|李超线段树", re.IGNORECASE), "p5_04_dp_convex_wqs", 2200, 5),
    (re.compile(r"线性基|生成函数|\bntt\b|\bfft\b|多项式|fwt|拉格朗日插值", re.IGNORECASE), "p5_06_linear_basis_gf", 2250, 5),
    (re.compile(r"线段树合并|线段树分裂|权值线段树|扫描线|吉司机|beats", re.IGNORECASE), "p4_01_segtree_advanced", 1950, 4),
    (re.compile(r"莫队|分块|根号分治", re.IGNORECASE), "p4_02_sqrt_mo", 1950, 4),
    (re.compile(r"数位\s*dp|digit\s*dp", re.IGNORECASE), "p4_05_digit_dp", 1900, 4),
    (re.compile(r"概率\s*dp|期望\s*dp|高斯消元|马尔可夫", re.IGNORECASE), "p4_04_prob_exp_dp", 1950, 4),
    (re.compile(r"ac\s*自动机|\bkmp\b|manacher|z函数|exkmp", re.IGNORECASE), "p4_07_string_kmp_ac", 1900, 4),
    (re.compile(r"莫比乌斯|欧拉函数|中国剩余|\bcrt\b|exgcd|原根|bsgs|lucas", re.IGNORECASE), "p4_08_number_theory_adv", 1950, 4),
    (re.compile(r"2-sat|欧拉回路|差分约束|圆方树|斯坦纳树|强连通", re.IGNORECASE), "p4_06_graph_advanced", 1950, 4),
    (re.compile(r"单调队列优化|数据结构优化\s*dp|线段树优化\s*dp", re.IGNORECASE), "p4_03_dp_ds_opt", 1950, 4),
    (re.compile(r"博弈|sg\s*函数|nim|构造", re.IGNORECASE), "p4_09_constructive_game", 1950, 4),
]

_HIGH_PHASE_KEYWORD_RE = re.compile(
    r"网络流|最大流|费用流|最小割|dinic|后缀自动机|后缀数组|树链剖分|点分治|虚树|"
    r"主席树|可持久化|splay|fhq\s*treap|\blct\b|斜率优化|wqs\s*二分|李超线段树|"
    r"线性基|生成函数|\bntt\b|\bfft\b|多项式|线段树合并|莫队|ac\s*自动机|2-sat|圆方树",
    re.IGNORECASE,
)


def classify_phase1_monster(prob: Problem) -> tuple[bool, str, str, int, int]:
    """Return `(is_monster, reason, target_node_code, min_rating, min_difficulty)`."""
    pid_s = str(prob.pid or "")
    slug_s = str(prob.slug or "")
    title_s = str(prob.title or "")
    series_s = str(prob.source_series or "").strip().lower()
    tags_s = " ".join(str(t) for t in (prob.tags or []))
    body_s = f"{pid_s} {slug_s} {title_s} {tags_s} {(prob.content_md or '')[:1200]}"
    rating = int(prob.difficulty_rating or 1000)

    reasons: list[str] = []
    if _MONSTER_PID_RE.search(pid_s) or _MONSTER_PID_RE.search(slug_s):
        reasons.append(f"monster_pid:{pid_s or slug_s}")
    if _MONSTER_TITLE_RE.search(title_s):
        reasons.append("monster_title")
    if rating >= 1800:
        reasons.append(f"high_rating:{rating}")
    if series_s in ("noip", "provincial", "noi"):
        reasons.append(f"high_series:{series_s}")
    if _HIGH_PHASE_KEYWORD_RE.search(f"{title_s} {tags_s} {(prob.content_md or '')[:800]}"):
        reasons.append("phase45_algorithm_keyword")

    if not reasons:
        return False, "", "", rating, int(prob.difficulty or 2)

    for pat, target_code, min_r, min_d in _TARGET_NODE_RULES:
        if pat.search(body_s):
            return True, ",".join(reasons), target_code, max(rating, min_r), max(int(prob.difficulty or 4), min_d)

    # Default target: Phase 5 for T5/T6 / provincial / rating >= 2100, else Phase 4 NOIP Sprint
    is_p5 = (
        rating >= 2100
        or series_s in ("provincial", "noi")
        or bool(re.search(r"D\d+T[56]|T[56]\b|省选|NOI", f"{pid_s} {title_s}", re.IGNORECASE))
    )
    if is_p5:
        return True, ",".join(reasons), "p5_04_dp_convex_wqs", max(rating, 2150), 5
    return True, ",".join(reasons), "p4_10_noip_sprint", max(rating, 1950), 4


async def fix_phase1_monsters(
    db: AsyncSession,
    *,
    tenant_slug: str = "default",
    dry_run: bool = False,
) -> dict[str, Any]:
    """Idempotently relocate mis-assigned Phase 0/1 monster problems to canonical Phase 4/5 nodes."""
    tenant = (await db.execute(select(Tenant).where(Tenant.slug == tenant_slug))).scalar_one_or_none()
    if tenant is None:
        return {"ok": False, "error": f"tenant '{tenant_slug}' not found", "relocated": 0, "items": []}

    canon_nodes = (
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

    node_by_id = {n.id: n for n in canon_nodes}
    node_by_code = {n.code: n for n in canon_nodes}
    p4_fallback = next((n for n in canon_nodes if int(n.phase or 0) == 4), None)
    p5_fallback = next((n for n in canon_nodes if int(n.phase or 0) == 5), None) or p4_fallback

    low_phase_nids = {n.id for n in canon_nodes if int(n.phase or 0) <= 1}
    if not low_phase_nids or (p4_fallback is None and p5_fallback is None):
        return {
            "ok": True,
            "dry_run": dry_run,
            "checked": 0,
            "relocated": 0,
            "items": [],
        }

    # Fetch all active problems linked to Phase 0/1 via primary node_id OR ProblemKnowledgeNode
    pkn_low_pids = set(
        (
            await db.execute(
                select(ProblemKnowledgeNode.problem_id).where(
                    ProblemKnowledgeNode.tenant_id == tenant.id,
                    ProblemKnowledgeNode.node_id.in_(list(low_phase_nids)),
                )
            )
        ).scalars().all()
    )
    cond = (
        Problem.node_id.in_(list(low_phase_nids)) | Problem.id.in_(list(pkn_low_pids))
        if pkn_low_pids
        else Problem.node_id.in_(list(low_phase_nids))
    )
    candidates = (
        await db.execute(
            select(Problem)
            .options(selectinload(Problem.node_links))
            .where(
                Problem.tenant_id == tenant.id,
                Problem.competition == "oi",
                Problem.is_archived.is_(False),
                cond,
            )
            .execution_options(populate_existing=True)
        )
    ).scalars().unique().all()

    relocated_items: list[dict[str, Any]] = []
    for prob in candidates:
        is_monster, reason, target_code, min_rating, min_diff = classify_phase1_monster(prob)
        if not is_monster:
            continue

        target_node = node_by_code.get(target_code)
        if target_node is None:
            target_node = p5_fallback if target_code.startswith("p5_") else p4_fallback
        if target_node is None:
            continue

        from_node = node_by_id.get(prob.node_id)
        from_code = from_node.code if from_node else prob.node_id

        relocated_items.append(
            {
                "problem_id": prob.id,
                "pid": prob.pid,
                "slug": prob.slug,
                "title": prob.title,
                "from_node": from_code,
                "to_node": target_node.code,
                "to_phase": int(target_node.phase or 4),
                "reason": reason,
                "old_rating": int(prob.difficulty_rating or 1000),
                "new_rating": min_rating,
            }
        )

        if dry_run:
            continue

        # Update primary node, track, rating, difficulty & cognitive level
        prob.node_id = target_node.id
        prob.track_id = target_node.track_id
        prob.difficulty_rating = max(int(prob.difficulty_rating or 1000), min_rating)
        prob.difficulty = max(int(prob.difficulty or 4), min_diff)
        if (prob.cognitive_level or "T2").upper() in ("T1", "T2"):
            prob.cognitive_level = "T4" if int(target_node.phase or 4) >= 5 else "T3"

        # Clean up all Phase 0/1 ProblemKnowledgeNode links on this problem
        existing_nids = {lnk.node_id for lnk in prob.node_links}
        has_target_link = target_node.id in existing_nids
        for lnk in list(prob.node_links):
            if lnk.node_id in low_phase_nids:
                if has_target_link:
                    prob.node_links.remove(lnk)
                else:
                    lnk.node_id = target_node.id
                    lnk.is_primary = True
                    if lnk.role == "example":
                        lnk.role = "practice"
                    has_target_link = True
                    existing_nids.add(target_node.id)
        if not has_target_link:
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

    if not dry_run and relocated_items:
        await db.commit()
        await invalidate_track_cache(tenant.id)
        await invalidate_v3_curriculum_cache(tenant.id)

    return {
        "ok": True,
        "dry_run": dry_run,
        "checked": len(candidates),
        "relocated": len(relocated_items),
        "items": relocated_items,
    }


async def _main() -> None:
    parser = argparse.ArgumentParser(description="Relocate Phase 0/1 monster problems to Phase 4/5.")
    parser.add_argument("--dry-run", action="store_true", help="Report matches without writing to DB.")
    parser.add_argument("--tenant", default="default", help="Tenant slug (default: 'default').")
    args = parser.parse_args()

    session_factory = get_session_factory()
    async with session_factory() as db:
        res = await fix_phase1_monsters(db, tenant_slug=args.tenant, dry_run=args.dry_run)
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    asyncio.run(_main())
