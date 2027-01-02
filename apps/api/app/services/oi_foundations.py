"""Install original, independently graded exercises without overwriting local edits."""

from __future__ import annotations

import json
from pathlib import Path

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import KnowledgeNode, Problem, ProblemKnowledgeNode, ProblemSolution, Track
from app.services.normalizers import normalize_dimension_weights


async def seed_foundations(
    db: AsyncSession,
    tenant_id: str,
    tracks_by_code: dict[str, Track],
    nodes_by_code: dict[str, KnowledgeNode],
    shared_dir: Path,
) -> int:
    paths = [shared_dir / "v8" / filename for filename in ("oi_foundations.json", "oi_advanced.json")]
    items = [
        item
        for path in paths
        if path.is_file()
        for item in json.loads(path.read_text(encoding="utf-8-sig"))["problems"]
    ]
    if not items:
        return 0
    track_codes = ("oi_cpp_0", "oi_gesp", "oi_csp_j", "oi_csp_s", "oi_noip", "oi_provincial")
    existing = list(
        await db.execute(
            select(Problem.pid, Problem.slug).where(
                Problem.tenant_id == tenant_id,
                or_(
                    Problem.slug.in_([item["slug"] for item in items]),
                    Problem.pid.in_([item["pid"] for item in items]),
                ),
            )
        )
    )
    pids = {row.pid for row in existing}
    slugs = {row.slug for row in existing}
    added = 0
    for item in items:
        node = nodes_by_code.get(item["primary_node_code"])
        if not node or item["pid"] in pids or item["slug"] in slugs:
            continue
        phase = int(node.phase or 0)
        track = tracks_by_code.get(track_codes[phase])
        if not track:
            continue
        answer, cases = item["solutions"][0], item["testcases"]
        if not (
            item.get("kind") == "oi_code"
            and item.get("usage_pools") == ["practice_pool"]
            and item.get("audit_status") == "verified"
            and item.get("copyright_status") == "clean"
            and answer.get("is_verified") is True
            and answer.get("std_code", "").strip()
            and cases
            and all(isinstance(c.get("input"), str) and (c.get("output") or "").strip() for c in cases)
        ):
            raise ValueError(f"练习 {item['pid']} 的审核信息、题目用途或判题资料不完整。")
        inline = [
            dict(
                id=str(i + 1),
                subtask_id=1,
                input=case["input"],
                expected_output=case["output"],
                score=100 // len(cases) + int(i < 100 % len(cases)),
            )
            for i, case in enumerate(cases)
        ]
        problem = Problem(
            tenant_id=tenant_id,
            track_id=track.id,
            node_id=node.id,
            pid=item["pid"],
            slug=item["slug"],
            title=item["title"],
            competition="oi",
            kind="oi_code",
            difficulty=min(5, phase + 1),
            difficulty_rating=item["difficulty_rating"],
            cognitive_level=item["cognitive_level"],
            source_series="Classic_Original",
            quality_tier="A",
            usage_pools=["practice_pool"],
            copyright_status="clean",
            audit_status="verified",
            content_md=item["content_md"],
            tags=item["tags"],
            samples=item["samples"],
            time_limit_ms=1000,
            memory_limit_mb=256,
            eval_spec={"type": "default", "testcases": inline},
            dimension_weights=normalize_dimension_weights(None),
        )
        db.add(problem)
        await db.flush()
        db.add(
            ProblemKnowledgeNode(
                tenant_id=tenant_id,
                problem_id=problem.id,
                node_id=node.id,
                is_primary=True,
                role="practice",
                weight=1.0,
                drill_tier=item["drill_tier"],
            )
        )
        db.add(
            ProblemSolution(
                tenant_id=tenant_id,
                problem_id=problem.id,
                required_node_ids=[node.id],
                target_stage=f"Phase {phase}",
                **answer,
            )
        )
        pids.add(problem.pid)
        slugs.add(problem.slug)
        added += 1
    await db.flush()
    return added
