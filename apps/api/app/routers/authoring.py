from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache
from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import require_coach
from app.models.entities import (
    KnowledgeNode,
    Problem,
    ProblemKnowledgeNode,
    ProblemSolution,
    User,
)
from app.schemas.api import (
    AuthoringAnalyzeRequest,
    AuthoringFetchRequest,
    AuthoringGenerateTestdataRequest,
    AuthoringPublishRequest,
    CurateProblemRequest,
)
from app.services.adaptive_engine import invalidate_track_cache
from app.services.authoring_service import (
    analyze_problem_draft,
    fetch_problem_source,
    generate_sandbox_testdata,
    get_curation_queue,
    publish_authored_problem,
)
from app.services.normalizers import (
    normalize_dimension_weights,
    normalize_six_part_analysis,
)

router = APIRouter(prefix="/authoring", tags=["authoring"])


@router.post("/fetch")
async def authoring_fetch(
    payload: AuthoringFetchRequest,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await fetch_problem_source(
        db,
        tenant_id=user.tenant_id,
        source=payload.source,
        identifier=payload.identifier,
        url=payload.url,
        raw_text=payload.raw_text,
    )


@router.post("/analyze")
async def authoring_analyze(
    payload: AuthoringAnalyzeRequest,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    res = await analyze_problem_draft(
        db,
        user=user,
        title=payload.title,
        raw_statement=payload.raw_statement,
        samples=payload.samples,
        source=payload.source,
        difficulty_rating=payload.difficulty_rating,
        target_node_ids=payload.target_node_ids,
    )
    await db.commit()
    return res


@router.post("/generate-testdata")
async def authoring_generate_testdata(
    payload: AuthoringGenerateTestdataRequest,
    _: User = Depends(require_coach),
) -> dict[str, Any]:
    return await generate_sandbox_testdata(
        slug=payload.slug,
        std_code=payload.std_code,
        language=payload.language,
        samples=payload.samples,
        gen_code=payload.gen_code,
        validator_code=payload.validator_code,
        case_count=payload.case_count,
        time_limit_ms=payload.time_limit_ms,
        memory_limit_mb=payload.memory_limit_mb,
    )


@router.post("/publish", status_code=201)
async def authoring_publish(
    payload: AuthoringPublishRequest,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await publish_authored_problem(db, user=user, payload=payload)


@router.get("/curation-queue")
async def authoring_curation_queue(
    phase: int | None = Query(default=None, ge=0, le=5),
    quality_tier: str | None = Query(default=None, pattern="^(S|A|B)$"),
    copyright_status: str | None = Query(default=None, pattern="^(clean|review_required)$"),
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await get_curation_queue(
        db,
        tenant_id=user.tenant_id,
        phase=phase,
        quality_tier=quality_tier,
        copyright_status=copyright_status,
    )


@router.patch("/problems/{problem_id}/curate")
async def curate_problem(
    problem_id: str,
    payload: CurateProblemRequest,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    prob = (
        await db.execute(
            select(Problem).where(Problem.id == problem_id, Problem.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if prob is None:
        raise AppError(404, "未找到题目", "NOT_FOUND")

    if payload.quality_tier is not None:
        prob.quality_tier = payload.quality_tier
    if payload.usage_pools is not None:
        prob.usage_pools = list(dict.fromkeys([str(x).strip() for x in payload.usage_pools if str(x).strip()]))
    if payload.copyright_status is not None:
        prob.copyright_status = payload.copyright_status
    if payload.cognitive_level is not None:
        prob.cognitive_level = payload.cognitive_level
    if payload.difficulty_rating is not None:
        prob.difficulty_rating = payload.difficulty_rating
    if payload.dimension_weights is not None:
        prob.dimension_weights = normalize_dimension_weights(payload.dimension_weights)
    if payload.source_series is not None:
        prob.source_series = payload.source_series.strip()

    all_nodes = (
        await db.execute(select(KnowledgeNode).where(KnowledgeNode.tenant_id == user.tenant_id))
    ).scalars().all()
    node_by_id = {n.id: n for n in all_nodes}
    node_by_code = {n.code: n for n in all_nodes}

    if payload.node_links is not None:
        old_links = (
            await db.execute(select(ProblemKnowledgeNode).where(ProblemKnowledgeNode.problem_id == prob.id))
        ).scalars().all()
        for ol in old_links:
            await db.delete(ol)
        await db.flush()
        seen: set[str] = set()
        for lnk in payload.node_links:
            nd = node_by_id.get(lnk.node_id) if lnk.node_id else node_by_code.get(lnk.node_code or "")
            if nd is None or nd.id in seen:
                continue
            seen.add(nd.id)
            if lnk.is_primary:
                prob.node_id = nd.id
            db.add(
                ProblemKnowledgeNode(
                    tenant_id=user.tenant_id,
                    problem_id=prob.id,
                    node_id=nd.id,
                    is_primary=lnk.is_primary,
                    role=lnk.role,
                    weight=lnk.weight,
                )
            )

    if payload.solutions is not None:
        old_sols = (
            await db.execute(select(ProblemSolution).where(ProblemSolution.problem_id == prob.id))
        ).scalars().all()
        for os_row in old_sols:
            await db.delete(os_row)
        await db.flush()
        for idx, s in enumerate(payload.solutions):
            req_ids = list(s.required_node_ids or [])
            for rcode in s.required_node_codes or []:
                nd = node_by_code.get(rcode)
                if nd and nd.id not in req_ids:
                    req_ids.append(nd.id)
            db.add(
                ProblemSolution(
                    tenant_id=user.tenant_id,
                    problem_id=prob.id,
                    approach_name=s.approach_name.strip(),
                    time_complexity=s.time_complexity.strip(),
                    space_complexity=s.space_complexity.strip(),
                    target_stage=s.target_stage.strip(),
                    required_node_ids=req_ids,
                    six_part_analysis=normalize_six_part_analysis(s.six_part_analysis),
                    std_code=s.std_code,
                    is_verified=s.is_verified,
                    sort_order=s.sort_order or idx,
                )
            )

    await db.commit()
    await cache.delete(f"problem_meta:{user.tenant_id}:{prob.id}")
    await invalidate_track_cache(user.tenant_id)
    return {
        "ok": True,
        "problem_id": prob.id,
        "quality_tier": prob.quality_tier,
        "usage_pools": prob.usage_pools,
        "copyright_status": prob.copyright_status,
        "cognitive_level": prob.cognitive_level,
        "difficulty_rating": prob.difficulty_rating,
    }
