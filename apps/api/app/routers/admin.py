from __future__ import annotations

import asyncio
import io
import zipfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache
from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import (
    hash_password_async,
    require_author,
    require_coach,
    require_super_admin,
)
from app.models.entities import (
    AIProvider,
    ClassMember,
    Exam,
    KnowledgeEdge,
    KnowledgeNode,
    Lesson,
    Problem,
    ProblemKnowledgeNode,
    ProblemSolution,
    Track,
    User,
)
from app.schemas.api import (
    AIGenerateDraftRequest,
    AIProviderCreateRequest,
    AIProviderUpdateRequest,
    AdminCreateUserRequest,
    BatchBuildPPTXRequest,
    BulkMigrateRequest,
    EdgeCreateRequest,
    LessonCreateRequest,
    LessonUpdateRequest,
    NodeCreateRequest,
    NodeUpdateRequest,
    ProblemCreateRequest,
    ProblemUpdateRequest,
)
from app.services.adaptive_engine import invalidate_track_cache
from app.services.ai_gateway import (
    generate_author_draft,
    mask_api_key,
    test_provider_connection,
)
from app.services.hydro_parser import _safe_slug, parse_hydro_zip, persist_testdata_to_disk
from app.services.normalizers import (
    normalize_dimension_weights,
    normalize_purpose,
    normalize_quick_checks_storage,
    normalize_six_part_analysis,
)
from app.services.pptx_generator import generate_pptx_from_slides
from app.services.v3_helpers import invalidate_v3_curriculum_cache, write_audit_log

router = APIRouter(prefix="/admin", tags=["admin"])


def _serialize_provider(p: AIProvider) -> dict[str, Any]:
    return {
        "id": p.id,
        "name": p.name,
        "provider_type": p.provider_type,
        "base_url": p.base_url,
        "api_key_masked": mask_api_key(p.api_key),
        "has_api_key": bool(p.api_key and not p.api_key.startswith("placeholder")),
        "model_name": p.model_name,
        "purpose": normalize_purpose(p.purpose),
        "daily_token_limit_per_student": p.daily_token_limit_per_student,
        "is_active": p.is_active,
        "is_default": p.is_default,
        "updated_at": p.updated_at.isoformat(),
    }


@router.post("/problems/import-hydro")
async def import_hydro_zip(
    file: UploadFile = File(...),
    track_code: str | None = Form(default=None),
    node_id: str | None = Form(default=None),
    user: User = Depends(require_author),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    raw_bytes = await file.read()
    if not raw_bytes:
        raise AppError(422, "上传文件不能为空", "VALIDATION_ERROR")

    try:
        parsed_list = await asyncio.to_thread(parse_hydro_zip, raw_bytes)
    except (zipfile.BadZipFile, ValueError) as exc:
        raise AppError(422, f"无效的 ZIP 压缩包: {exc}", "VALIDATION_ERROR") from exc

    if not parsed_list:
        raise AppError(422, "压缩包中未检测到有效的 Hydro 题目文件", "VALIDATION_ERROR")

    target_node: KnowledgeNode | None = None
    target_track: Track | None = None
    if node_id:
        target_node = (
            await db.execute(
                select(KnowledgeNode).where(
                    KnowledgeNode.id == node_id, KnowledgeNode.tenant_id == user.tenant_id
                )
            )
        ).scalar_one_or_none()
        if target_node:
            target_track = (
                await db.execute(select(Track).where(Track.id == target_node.track_id))
            ).scalar_one_or_none()

    if target_track is None and track_code:
        target_track = (
            await db.execute(
                select(Track).where(Track.tenant_id == user.tenant_id, Track.code == track_code)
            )
        ).scalar_one_or_none()

    if target_track is None:
        target_track = (
            await db.execute(
                select(Track)
                .where(Track.tenant_id == user.tenant_id)
                .order_by(Track.sort_order)
                .limit(1)
            )
        ).scalar_one_or_none()
    if target_track is None:
        raise AppError(400, "请先初始化赛项与知识节点", "VALIDATION_ERROR")

    all_nodes = (
        await db.execute(
            select(KnowledgeNode)
            .where(KnowledgeNode.tenant_id == user.tenant_id)
            .order_by(KnowledgeNode.sort_order)
        )
    ).scalars().all()
    track_nodes = [n for n in all_nodes if n.track_id == target_track.id] or all_nodes
    if not track_nodes:
        raise AppError(400, "目标赛项暂无知识节点，无法挂载题目", "VALIDATION_ERROR")

    imported: list[dict[str, Any]] = []
    warnings: list[str] = []

    for parsed in parsed_list:
        warnings.extend(parsed.warnings)
        chosen_node = target_node
        if chosen_node is None:
            tag_blob = " ".join(parsed.tags).lower()
            for n in track_nodes:
                if n.title.lower() in tag_blob or any(t.lower() in n.title.lower() for t in parsed.tags):
                    chosen_node = n
                    break
            if chosen_node is None:
                chosen_node = track_nodes[0]

        testdata_path = None
        if parsed.kind == "oi_code":
            testdata_path = await asyncio.to_thread(
                persist_testdata_to_disk,
                parsed.slug,
                parsed.testdata_files,
                parsed.config_yaml,
            )

        existing = (
            await db.execute(
                select(Problem).where(
                    Problem.tenant_id == user.tenant_id, Problem.slug == parsed.slug
                )
            )
        ).scalar_one_or_none()

        if existing is None:
            prob = Problem(
                tenant_id=user.tenant_id,
                track_id=chosen_node.track_id,
                node_id=chosen_node.id,
                slug=parsed.slug,
                pid=parsed.pid,
                title=parsed.title,
                competition=parsed.competition,
                kind=parsed.kind,
                difficulty=parsed.difficulty,
                difficulty_rating=650 + parsed.difficulty * 220,
                content_md=parsed.content_md,
                tags=parsed.tags,
                time_limit_ms=parsed.time_limit_ms,
                memory_limit_mb=parsed.memory_limit_mb,
                config_yaml=parsed.config_yaml,
                eval_spec=parsed.eval_spec,
                testdata_path=testdata_path,
                samples=parsed.samples,
            )
            db.add(prob)
            await db.flush()
            db.add(
                ProblemKnowledgeNode(
                    tenant_id=user.tenant_id,
                    problem_id=prob.id,
                    node_id=chosen_node.id,
                    is_primary=True,
                    role="practice",
                )
            )
        else:
            existing.track_id = chosen_node.track_id
            existing.node_id = chosen_node.id
            existing.pid = parsed.pid
            existing.title = parsed.title
            existing.competition = parsed.competition
            existing.kind = parsed.kind
            existing.difficulty = parsed.difficulty
            existing.content_md = parsed.content_md
            existing.tags = parsed.tags
            existing.time_limit_ms = parsed.time_limit_ms
            existing.memory_limit_mb = parsed.memory_limit_mb
            existing.config_yaml = parsed.config_yaml
            existing.eval_spec = parsed.eval_spec
            if testdata_path:
                existing.testdata_path = testdata_path
            existing.samples = parsed.samples
            prob = existing
            await cache.delete(f"problem_meta:{user.tenant_id}:{prob.id}")

        imported.append(
            {
                "id": prob.id,
                "slug": prob.slug,
                "pid": prob.pid,
                "title": prob.title,
                "kind": prob.kind,
                "testcase_count": parsed.testcase_count,
                "node_id": prob.node_id,
            }
        )

    await db.commit()
    await invalidate_track_cache(user.tenant_id)
    return {
        "imported_count": len(imported),
        "problems": imported,
        "warnings": warnings,
    }


# --- Dedicated Bulk Migration Endpoint for @curator (super_admin) ---
@router.post("/migrate/bulk-import")
async def bulk_import_migrated_assets(
    payload: BulkMigrateRequest,
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, int]:
    """Idempotent batched upsert endpoint for old-OJ read-only migration (4,000+ problems)."""
    tracks = (
        await db.execute(select(Track).where(Track.tenant_id == user.tenant_id))
    ).scalars().all()
    track_by_code = {t.code: t for t in tracks}
    default_track = tracks[0] if tracks else None

    nodes = (
        await db.execute(select(KnowledgeNode).where(KnowledgeNode.tenant_id == user.tenant_id))
    ).scalars().all()
    node_by_code = {n.code: n for n in nodes}
    default_node = nodes[0] if nodes else None

    if default_track is None or default_node is None:
        raise AppError(400, "请先运行 seed 初始化 68 节点标准课程主干", "VALIDATION_ERROR")

    # Pre-fetch existing problems by slug for zero N+1 batch lookup
    incoming_slugs = [
        _safe_slug(str(p.get("slug") or p.get("pid") or ""))
        for p in payload.problems
        if p.get("slug") or p.get("pid")
    ]
    existing_probs: dict[str, Problem] = {}
    if incoming_slugs:
        rows = (
            await db.execute(
                select(Problem).where(
                    Problem.tenant_id == user.tenant_id, Problem.slug.in_(incoming_slugs)
                )
            )
        ).scalars().all()
        existing_probs = {p.slug: p for p in rows}

    probs_upserted = 0
    sols_upserted = 0

    for item in payload.problems:
        slug = _safe_slug(str(item.get("slug") or item.get("pid") or ""))
        if not slug:
            continue
        p_node = node_by_code.get(str(item.get("primary_node_code") or "")) or default_node
        tr = track_by_code.get(str(item.get("track_code") or "")) or track_by_code.get("oi_csp_j") or default_track

        pools = list(dict.fromkeys([str(x) for x in (item.get("usage_pools") or ["practice_pool"]) if str(x)]))
        c_status = str(item.get("copyright_status") or "clean")
        if any("acwing" in str(t).lower() for t in (item.get("tags") or [])):
            c_status = "review_required"

        prob = existing_probs.get(slug)
        if prob is None:
            prob = Problem(
                tenant_id=user.tenant_id,
                track_id=tr.id,
                node_id=p_node.id,
                slug=slug,
                pid=str(item.get("pid") or slug)[:40],
                title=str(item.get("title") or slug)[:200],
                competition=str(item.get("competition") or "oi"),
                kind=str(item.get("kind") or "oi_code"),
                difficulty=max(1, min(5, int(item.get("difficulty") or 2))),
                difficulty_rating=int(item.get("difficulty_rating") or 1000),
                cognitive_level=str(item.get("cognitive_level") or "T2"),
                source_series=str(item.get("source_series") or "legacy_oj")[:64],
                quality_tier=str(item.get("quality_tier") or "B")[:8],
                usage_pools=pools,
                copyright_status=c_status,
                dimension_weights=normalize_dimension_weights(item.get("dimension_weights")),
                content_md=str(item.get("content_md") or ""),
                tags=[str(t) for t in (item.get("tags") or [])],
                time_limit_ms=int(item.get("time_limit_ms") or 1000),
                memory_limit_mb=int(item.get("memory_limit_mb") or 256),
                config_yaml=item.get("config_yaml"),
                eval_spec=item.get("eval_spec") or {},
                testdata_path=item.get("testdata_path"),
                samples=item.get("samples") or [],
                is_diagnostic=bool(item.get("is_diagnostic", False)),
                is_archived=bool(item.get("is_archived", False)),
            )
            db.add(prob)
            await db.flush()
            existing_probs[slug] = prob
        else:
            prob.track_id = tr.id
            prob.node_id = p_node.id
            prob.title = str(item.get("title") or prob.title)[:200]
            prob.difficulty_rating = int(item.get("difficulty_rating") or prob.difficulty_rating)
            prob.cognitive_level = str(item.get("cognitive_level") or prob.cognitive_level)
            prob.source_series = str(item.get("source_series") or prob.source_series)[:64]
            prob.quality_tier = str(item.get("quality_tier") or prob.quality_tier)[:8]
            prob.usage_pools = pools
            prob.copyright_status = c_status
            if "is_archived" in item:
                prob.is_archived = bool(item["is_archived"])
            if item.get("dimension_weights"):
                prob.dimension_weights = normalize_dimension_weights(item.get("dimension_weights"))
            if item.get("content_md"):
                prob.content_md = str(item["content_md"])
            if item.get("testdata_path"):
                prob.testdata_path = str(item["testdata_path"])
            if item.get("eval_spec"):
                prob.eval_spec = item["eval_spec"]
            if item.get("samples"):
                prob.samples = item["samples"]

        probs_upserted += 1

        # Support both `knowledge_nodes` ({node_code}) and `node_codes` ({code})
        raw_links = item.get("knowledge_nodes") or item.get("node_codes") or [
            {"node_code": p_node.code, "is_primary": True, "role": "practice", "weight": 1.0}
        ]
        old_links = (
            await db.execute(select(ProblemKnowledgeNode).where(ProblemKnowledgeNode.problem_id == prob.id))
        ).scalars().all()
        for ol in old_links:
            await db.delete(ol)
        await db.flush()
        seen_nids: set[str] = set()
        for lnk in raw_links:
            nc = str(lnk.get("node_code") or lnk.get("code") or "")
            nd = node_by_code.get(nc)
            if nd is None or nd.id in seen_nids:
                continue
            seen_nids.add(nd.id)
            db.add(
                ProblemKnowledgeNode(
                    tenant_id=user.tenant_id,
                    problem_id=prob.id,
                    node_id=nd.id,
                    is_primary=bool(lnk.get("is_primary", nd.id == p_node.id)),
                    role=str(lnk.get("role") or "practice"),
                    weight=float(lnk.get("weight") or 1.0),
                )
            )

        # Support both `problem_solutions` and `solutions`
        raw_sols = item.get("problem_solutions") or item.get("solutions") or []
        if raw_sols:
            old_sols = (
                await db.execute(select(ProblemSolution).where(ProblemSolution.problem_id == prob.id))
            ).scalars().all()
            for os_row in old_sols:
                await db.delete(os_row)
            await db.flush()
            for idx, s in enumerate(raw_sols):
                req_ids = [
                    node_by_code[rc].id
                    for rc in (s.get("required_node_codes") or [])
                    if rc in node_by_code
                ]
                db.add(
                    ProblemSolution(
                        tenant_id=user.tenant_id,
                        problem_id=prob.id,
                        approach_name=str(s.get("approach_name") or "参考题解")[:160],
                        time_complexity=str(s.get("time_complexity") or "")[:64],
                        space_complexity=str(s.get("space_complexity") or "")[:64],
                        target_stage=str(s.get("target_stage") or "Phase 2")[:32],
                        required_node_ids=req_ids,
                        six_part_analysis=normalize_six_part_analysis(s.get("six_part_analysis")),
                        std_code=str(s.get("std_code") or ""),
                        is_verified=bool(s.get("is_verified", True)),
                        sort_order=int(s.get("approach_order") or s.get("sort_order") or idx),
                    )
                )
                sols_upserted += 1

    # Lesson overlays (strictly allowed for Phase 0/1 self-authored packs)
    upload_root = Path(get_settings().UPLOAD_ROOT).resolve()
    lessons_updated = 0
    for ov in payload.lesson_overlays:
        nd = node_by_code.get(str(ov.get("node_code") or ""))
        if nd is None:
            continue
        safe_pptx: str | None = None
        if ov.get("pptx_path"):
            cand = Path(str(ov["pptx_path"])).resolve()
            try:
                cand.relative_to(upload_root)
                safe_pptx = str(cand)
            except ValueError:
                safe_pptx = None
        ls = (
            await db.execute(select(Lesson).where(Lesson.node_id == nd.id).order_by(Lesson.sort_order).limit(1))
        ).scalar_one_or_none()
        if ls is None:
            ls = Lesson(
                tenant_id=user.tenant_id,
                node_id=nd.id,
                title=str(ov.get("title") or nd.title),
                content_md=str(ov.get("knowledge_md") or ""),
                story_md=str(ov.get("story_md") or ""),
                knowledge_md=str(ov.get("knowledge_md") or ""),
                slides_md=str(ov.get("slides_md") or ""),
                pptx_path=safe_pptx,
                estimated_minutes=45,
            )
            db.add(ls)
        else:
            if ov.get("story_md"):
                ls.story_md = str(ov["story_md"])
            if ov.get("knowledge_md"):
                ls.knowledge_md = str(ov["knowledge_md"])
                ls.content_md = str(ov["knowledge_md"])
            if ov.get("slides_md"):
                ls.slides_md = str(ov["slides_md"])
            if ov.get("quick_checks"):
                ls.quick_checks = normalize_quick_checks_storage(ov["quick_checks"])
            if ov.get("interactive_blocks"):
                ls.interactive_blocks = list(ov["interactive_blocks"])
            if safe_pptx:
                ls.pptx_path = safe_pptx
        lessons_updated += 1

    # Optional V3 batch archive of legacy stub slugs (never breaks FKs!)
    archived_count = 0
    if payload.archive_slugs:
        clean_arch = [_safe_slug(s) for s in payload.archive_slugs if str(s).strip()]
        raw_arch = [str(s).strip() for s in payload.archive_slugs if str(s).strip()]
        arch_targets = list(dict.fromkeys([*clean_arch, *raw_arch]))
        if arch_targets:
            arch_probs = (
                await db.execute(
                    select(Problem).where(
                        Problem.tenant_id == user.tenant_id,
                        (Problem.slug.in_(arch_targets)) | (Problem.pid.in_(arch_targets)),
                    )
                )
            ).scalars().all()
            for ap in arch_probs:
                ap.is_archived = True
                archived_count += 1

    # Exams upsert (also tags included problems with exam_reserved for anti-leakage!)
    exams_upserted = 0
    for ex_in in payload.exams:
        etitle = str(ex_in.get("title") or "").strip()
        if not etitle:
            continue
        tr = track_by_code.get(str(ex_in.get("track_code") or "oi_csp_j")) or default_track
        pslugs = [_safe_slug(s) for s in (ex_in.get("problem_slugs") or [])]
        matched_probs = (
            await db.execute(
                select(Problem).where(Problem.tenant_id == user.tenant_id, Problem.slug.in_(pslugs))
            )
        ).scalars().all() if pslugs else []
        p_by_slug = {p.slug: p for p in matched_probs}
        pids = []
        for s in pslugs:
            mp = p_by_slug.get(s)
            if mp:
                pids.append(mp.id)
                pools = list(mp.usage_pools or [])
                if "exam_reserved" not in pools:
                    pools.append("exam_reserved")
                    mp.usage_pools = pools

        ex = (
            await db.execute(select(Exam).where(Exam.tenant_id == user.tenant_id, Exam.title == etitle))
        ).scalar_one_or_none()
        if ex is None:
            db.add(
                Exam(
                    tenant_id=user.tenant_id,
                    track_id=tr.id,
                    created_by_id=user.id,
                    title=etitle,
                    competition=str(ex_in.get("competition") or "oi"),
                    track_code=tr.code,
                    duration_minutes=int(ex_in.get("duration_minutes") or 180),
                    problem_ids=pids,
                    strict_fullscreen=True,
                )
            )
        else:
            ex.problem_ids = pids
            ex.duration_minutes = int(ex_in.get("duration_minutes") or ex.duration_minutes)
        exams_upserted += 1

    await db.commit()
    await invalidate_track_cache(user.tenant_id)
    await invalidate_v3_curriculum_cache(user.tenant_id)
    await cache.delete_prefix(f"problem_meta:{user.tenant_id}:")
    return {
        "problems_upserted": probs_upserted,
        "solutions_upserted": sols_upserted,
        "lessons_updated": lessons_updated,
        "exams_upserted": exams_upserted,
        "archived_count": archived_count,
    }


@router.post("/lessons/batch-build-pptx")
async def batch_build_all_lesson_pptx(
    payload: BatchBuildPPTXRequest | None = None,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Generate styled 16:9 .pptx files for all 68 canonical OI node lessons."""
    req = payload or BatchBuildPPTXRequest()
    stmt = (
        select(Lesson, KnowledgeNode)
        .join(KnowledgeNode, KnowledgeNode.id == Lesson.node_id)
        .join(Track, Track.id == KnowledgeNode.track_id)
        .where(
            Lesson.tenant_id == user.tenant_id,
            KnowledgeNode.is_canonical.is_(True),
            Track.competition == "oi",
        )
        .order_by(KnowledgeNode.phase.asc(), KnowledgeNode.sort_order.asc(), Lesson.sort_order.asc())
    )
    if req.node_codes:
        stmt = stmt.where(KnowledgeNode.code.in_(req.node_codes))

    rows = (await db.execute(stmt)).all()
    seen_nodes: set[str] = set()
    out_dir = (Path(get_settings().UPLOAD_ROOT) / "pptx").resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    built_count = 0
    skipped_count = 0
    results: list[dict[str, Any]] = []

    for ls, nd in rows:
        if nd.id in seen_nodes:
            continue
        seen_nodes.add(nd.id)
        target = (out_dir / f"{ls.id}.pptx").resolve()
        if req.only_missing and ls.pptx_path and Path(ls.pptx_path).exists():
            skipped_count += 1
            continue
        slides_src = ls.slides_md or ls.knowledge_md or ls.content_md
        if not slides_src:
            skipped_count += 1
            continue
        slide_count = await asyncio.to_thread(
            generate_pptx_from_slides, slides_src, ls.title, target
        )
        ls.pptx_path = str(target)
        built_count += 1
        results.append(
            {
                "lesson_id": ls.id,
                "node_code": nd.code,
                "slide_count": slide_count,
                "file_size_bytes": target.stat().st_size if target.exists() else 0,
            }
        )

    await db.commit()
    await invalidate_track_cache(user.tenant_id)
    await invalidate_v3_curriculum_cache(user.tenant_id)
    return {
        "ok": True,
        "built_count": built_count,
        "skipped_count": skipped_count,
        "total_lessons": len(seen_nodes),
        "results": results,
    }


# --- Lesson PPTX Upload / Generation ---
@router.post("/lessons/{lesson_id}/pptx")
async def upload_or_generate_lesson_pptx(
    lesson_id: str,
    request: Request,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    lesson = (
        await db.execute(
            select(Lesson).where(Lesson.id == lesson_id, Lesson.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if lesson is None:
        raise AppError(404, "未找到课件", "NOT_FOUND")

    out_dir = (Path(get_settings().UPLOAD_ROOT) / "pptx").resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    target = (out_dir / f"{lesson.id}.pptx").resolve()

    uploaded_raw: bytes | None = None
    content_type = (request.headers.get("content-type") or "").lower()
    if "multipart/form-data" in content_type:
        form = await request.form()
        maybe_file = form.get("file")
        if maybe_file is not None and hasattr(maybe_file, "read"):
            uploaded_raw = await maybe_file.read()  # type: ignore[union-attr]

    slide_count = 0
    if uploaded_raw is not None:
        if not uploaded_raw:
            raise AppError(422, "上传的 PPTX 文件不能为空", "VALIDATION_ERROR")
        if len(uploaded_raw) > 50 * 1024 * 1024:
            raise AppError(422, "PPTX 文件不能超过 50MB", "VALIDATION_ERROR")
        if not zipfile.is_zipfile(io.BytesIO(uploaded_raw)):
            raise AppError(422, "无效的 PPTX 文件格式", "VALIDATION_ERROR")
        with zipfile.ZipFile(io.BytesIO(uploaded_raw), "r") as zf:
            names = zf.namelist()
            if not any(n.startswith("ppt/") for n in names):
                raise AppError(422, "上传文件不是合法的 PowerPoint (.pptx) 文档", "VALIDATION_ERROR")
            slide_count = sum(1 for n in names if n.startswith("ppt/slides/slide") and n.endswith(".xml"))
        await asyncio.to_thread(target.write_bytes, uploaded_raw)
    else:
        slides_src = lesson.slides_md or lesson.knowledge_md or lesson.content_md
        if not slides_src:
            raise AppError(422, "该课件暂无 slides_md 内容可供生成 PPTX", "VALIDATION_ERROR")
        slide_count = await asyncio.to_thread(
            generate_pptx_from_slides, slides_src, lesson.title, target
        )

    lesson.pptx_path = str(target)
    await db.commit()
    await invalidate_v3_curriculum_cache(user.tenant_id)
    return {
        "ok": True,
        "pptx_path": str(target),
        "download_url": f"/api/v1/lessons/{lesson.id}/pptx",
        "slide_count": slide_count,
    }


# --- Knowledge Nodes & Edges CRUD ---
@router.post("/nodes", status_code=201)
async def create_node(
    payload: NodeCreateRequest,
    user: User = Depends(require_author),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    track = (
        await db.execute(
            select(Track).where(Track.tenant_id == user.tenant_id, Track.code == payload.track_code)
        )
    ).scalar_one_or_none()
    if track is None:
        raise AppError(404, "未找到目标赛项", "NOT_FOUND")
    node = KnowledgeNode(
        tenant_id=user.tenant_id,
        track_id=track.id,
        code=payload.code.strip(),
        title=payload.title.strip(),
        category=payload.category.strip(),
        difficulty=payload.difficulty,
        exam_weight=payload.exam_weight,
        phase=payload.phase,
        gesp_level=payload.gesp_level,
        estimated_hours=payload.estimated_hours,
        position_x=payload.position_x,
        position_y=payload.position_y,
        summary=payload.summary.strip(),
        sort_order=payload.sort_order,
    )
    db.add(node)
    await db.commit()
    await db.refresh(node)
    await invalidate_track_cache(user.tenant_id)
    return {"id": node.id, "code": node.code, "title": node.title, "track_code": track.code}


@router.patch("/nodes/{node_id}")
async def update_node(
    node_id: str,
    payload: NodeUpdateRequest,
    user: User = Depends(require_author),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    node = (
        await db.execute(
            select(KnowledgeNode).where(
                KnowledgeNode.id == node_id, KnowledgeNode.tenant_id == user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if node is None:
        raise AppError(404, "未找到知识点", "NOT_FOUND")
    for field, val in payload.model_dump(exclude_none=True).items():
        setattr(node, field, val)
    await db.commit()
    await invalidate_track_cache(user.tenant_id)
    return {"id": node.id, "code": node.code, "title": node.title}


@router.delete("/nodes/{node_id}")
async def delete_node(
    node_id: str,
    user: User = Depends(require_author),
    db: AsyncSession = Depends(get_db),
) -> dict[str, bool]:
    node = (
        await db.execute(
            select(KnowledgeNode).where(
                KnowledgeNode.id == node_id, KnowledgeNode.tenant_id == user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if node is None:
        raise AppError(404, "未找到知识点", "NOT_FOUND")
    await db.delete(node)
    await db.commit()
    await cache.delete_prefix(f"problem_meta:{user.tenant_id}:")
    await invalidate_track_cache(user.tenant_id)
    return {"ok": True}


@router.post("/edges", status_code=201)
async def create_edge(
    payload: EdgeCreateRequest,
    user: User = Depends(require_author),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if payload.source_node_id == payload.target_node_id:
        raise AppError(422, "知识点不能将自身设为前置依赖", "VALIDATION_ERROR")
    track = (
        await db.execute(
            select(Track).where(Track.tenant_id == user.tenant_id, Track.code == payload.track_code)
        )
    ).scalar_one_or_none()
    if track is None:
        raise AppError(404, "未找到目标赛项", "NOT_FOUND")
    nodes = (
        await db.execute(
            select(KnowledgeNode.id).where(
                KnowledgeNode.tenant_id == user.tenant_id,
                KnowledgeNode.id.in_([payload.source_node_id, payload.target_node_id]),
            )
        )
    ).scalars().all()
    if len(nodes) < 2:
        raise AppError(404, "前置或目标知识点不存在", "NOT_FOUND")
    edge = KnowledgeEdge(
        tenant_id=user.tenant_id,
        track_id=track.id,
        source_node_id=payload.source_node_id,
        target_node_id=payload.target_node_id,
        relation=payload.relation,
    )
    db.add(edge)
    await db.commit()
    await db.refresh(edge)
    await invalidate_track_cache(user.tenant_id)
    return {"id": edge.id, "source_node_id": edge.source_node_id, "target_node_id": edge.target_node_id}


@router.delete("/edges/{edge_id}")
async def delete_edge(
    edge_id: str,
    user: User = Depends(require_author),
    db: AsyncSession = Depends(get_db),
) -> dict[str, bool]:
    edge = (
        await db.execute(
            select(KnowledgeEdge).where(
                KnowledgeEdge.id == edge_id, KnowledgeEdge.tenant_id == user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if edge is None:
        raise AppError(404, "未找到依赖边", "NOT_FOUND")
    await db.delete(edge)
    await db.commit()
    await invalidate_track_cache(user.tenant_id)
    return {"ok": True}


# --- Lessons CRUD ---
@router.post("/lessons", status_code=201)
async def create_lesson(
    payload: LessonCreateRequest,
    user: User = Depends(require_author),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    node = (
        await db.execute(
            select(KnowledgeNode).where(
                KnowledgeNode.id == payload.node_id, KnowledgeNode.tenant_id == user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if node is None:
        raise AppError(404, "未找到挂载知识点", "NOT_FOUND")
    lesson = Lesson(
        tenant_id=user.tenant_id,
        node_id=node.id,
        title=payload.title.strip(),
        content_md=payload.content_md or payload.knowledge_md,
        story_md=payload.story_md,
        knowledge_md=payload.knowledge_md or payload.content_md,
        slides_md=payload.slides_md,
        quick_checks=normalize_quick_checks_storage(payload.quick_checks),
        interactive_blocks=payload.interactive_blocks,
        video_url=payload.video_url,
        estimated_minutes=payload.estimated_minutes,
        sort_order=payload.sort_order,
    )
    db.add(lesson)
    await db.commit()
    await db.refresh(lesson)
    await invalidate_track_cache(user.tenant_id)
    return {"id": lesson.id, "node_id": lesson.node_id, "title": lesson.title}


@router.patch("/lessons/{lesson_id}")
async def update_lesson(
    lesson_id: str,
    payload: LessonUpdateRequest,
    user: User = Depends(require_author),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    lesson = (
        await db.execute(
            select(Lesson).where(Lesson.id == lesson_id, Lesson.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if lesson is None:
        raise AppError(404, "未找到课件", "NOT_FOUND")
    data = payload.model_dump(exclude_none=True)
    if "quick_checks" in data:
        data["quick_checks"] = normalize_quick_checks_storage(data["quick_checks"])
    for field, val in data.items():
        setattr(lesson, field, val)
    await db.commit()
    return {"id": lesson.id, "title": lesson.title}


@router.delete("/lessons/{lesson_id}")
async def delete_lesson(
    lesson_id: str,
    user: User = Depends(require_author),
    db: AsyncSession = Depends(get_db),
) -> dict[str, bool]:
    lesson = (
        await db.execute(
            select(Lesson).where(Lesson.id == lesson_id, Lesson.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if lesson is None:
        raise AppError(404, "未找到课件", "NOT_FOUND")
    await db.delete(lesson)
    await db.commit()
    await invalidate_track_cache(user.tenant_id)
    return {"ok": True}


# --- Problems CRUD ---
@router.post("/problems", status_code=201)
async def create_problem(
    payload: ProblemCreateRequest,
    user: User = Depends(require_author),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    track = (
        await db.execute(
            select(Track).where(Track.tenant_id == user.tenant_id, Track.code == payload.track_code)
        )
    ).scalar_one_or_none()
    if track is None:
        raise AppError(404, "未找到目标赛项", "NOT_FOUND")
    node = (
        await db.execute(
            select(KnowledgeNode).where(
                KnowledgeNode.id == payload.node_id, KnowledgeNode.tenant_id == user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if node is None:
        raise AppError(404, "未找到目标知识点", "NOT_FOUND")

    prob = Problem(
        tenant_id=user.tenant_id,
        track_id=track.id,
        node_id=node.id,
        slug=payload.slug.strip(),
        pid=payload.pid.strip(),
        title=payload.title.strip(),
        competition=payload.competition,
        kind=payload.kind,
        difficulty=payload.difficulty,
        difficulty_rating=payload.difficulty_rating,
        cognitive_level=payload.cognitive_level,
        source_series=payload.source_series.strip() or "original",
        quality_tier=payload.quality_tier,
        usage_pools=payload.usage_pools,
        copyright_status=payload.copyright_status,
        dimension_weights=normalize_dimension_weights(payload.dimension_weights),
        content_md=payload.content_md,
        tags=payload.tags,
        time_limit_ms=payload.time_limit_ms,
        memory_limit_mb=payload.memory_limit_mb,
        config_yaml=payload.config_yaml,
        eval_spec=payload.eval_spec,
        starter_code=payload.starter_code,
        samples=payload.samples,
        is_diagnostic=payload.is_diagnostic,
    )
    db.add(prob)
    await db.flush()
    db.add(
        ProblemKnowledgeNode(
            tenant_id=user.tenant_id,
            problem_id=prob.id,
            node_id=node.id,
            is_primary=True,
            role="practice",
        )
    )
    await db.commit()
    await db.refresh(prob)
    await invalidate_track_cache(user.tenant_id)
    return {"id": prob.id, "slug": prob.slug, "pid": prob.pid, "title": prob.title, "kind": prob.kind}


@router.patch("/problems/{problem_id}")
async def update_problem(
    problem_id: str,
    payload: ProblemUpdateRequest,
    user: User = Depends(require_author),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    prob = (
        await db.execute(
            select(Problem).where(Problem.id == problem_id, Problem.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if prob is None:
        raise AppError(404, "未找到题目", "NOT_FOUND")
    data = payload.model_dump(exclude_none=True)
    if "dimension_weights" in data:
        data["dimension_weights"] = normalize_dimension_weights(data["dimension_weights"])
    for field, val in data.items():
        setattr(prob, field, val)
    await db.commit()
    await cache.delete(f"problem_meta:{user.tenant_id}:{prob.id}")
    await invalidate_track_cache(user.tenant_id)
    return {"id": prob.id, "slug": prob.slug, "title": prob.title}


@router.delete("/problems/{problem_id}")
async def delete_problem(
    problem_id: str,
    user: User = Depends(require_author),
    db: AsyncSession = Depends(get_db),
) -> dict[str, bool]:
    prob = (
        await db.execute(
            select(Problem).where(Problem.id == problem_id, Problem.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if prob is None:
        raise AppError(404, "未找到题目", "NOT_FOUND")
    await db.delete(prob)
    await db.commit()
    await cache.delete(f"problem_meta:{user.tenant_id}:{prob.id}")
    await invalidate_track_cache(user.tenant_id)
    return {"ok": True}


# --- AI-Assisted Authoring ---
@router.post("/ai/generate-draft")
async def ai_generate_draft(
    payload: AIGenerateDraftRequest,
    user: User = Depends(require_author),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    source = None
    if payload.source_problem_id:
        source = (
            await db.execute(
                select(Problem).where(
                    Problem.id == payload.source_problem_id,
                    Problem.tenant_id == user.tenant_id,
                )
            )
        ).scalar_one_or_none()
    draft = await generate_author_draft(
        db,
        user=user,
        mode=payload.mode,
        source_problem=source,
        topic=payload.topic,
        difficulty=payload.difficulty,
    )
    await db.commit()
    return draft


# --- AI Providers & Quota Management (super_admin) ---
@router.get("/ai-providers")
async def list_ai_providers(
    user: User = Depends(require_author),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(AIProvider)
            .where(AIProvider.tenant_id == user.tenant_id)
            .order_by(AIProvider.is_default.desc(), AIProvider.created_at.asc())
        )
    ).scalars().all()
    return [_serialize_provider(p) for p in rows]


@router.post("/ai-providers", status_code=201)
async def create_ai_provider(
    payload: AIProviderCreateRequest,
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if payload.is_default:
        existing_defaults = (
            await db.execute(
                select(AIProvider).where(
                    AIProvider.tenant_id == user.tenant_id, AIProvider.is_default.is_(True)
                )
            )
        ).scalars().all()
        for p in existing_defaults:
            p.is_default = False

    provider = AIProvider(
        tenant_id=user.tenant_id,
        name=payload.name.strip(),
        provider_type=payload.provider_type.strip(),
        base_url=payload.base_url.strip(),
        api_key=payload.api_key.strip(),
        model_name=payload.model_name.strip(),
        purpose=normalize_purpose(payload.purpose),
        daily_token_limit_per_student=payload.daily_token_limit_per_student,
        is_active=payload.is_active,
        is_default=payload.is_default,
    )
    db.add(provider)
    await db.flush()
    await write_audit_log(
        db,
        actor=user,
        action="ai_provider.create",
        target_type="ai_provider",
        target_id=provider.id,
        detail={"name": provider.name, "model_name": provider.model_name, "purpose": provider.purpose},
    )
    await db.commit()
    await db.refresh(provider)
    return _serialize_provider(provider)


@router.patch("/ai-providers/{provider_id}")
async def update_ai_provider(
    provider_id: str,
    payload: AIProviderUpdateRequest,
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    provider = (
        await db.execute(
            select(AIProvider).where(
                AIProvider.id == provider_id, AIProvider.tenant_id == user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if provider is None:
        raise AppError(404, "未找到该 AI 模型配置", "NOT_FOUND")

    data = payload.model_dump(exclude_none=True)
    if "purpose" in data:
        data["purpose"] = normalize_purpose(data["purpose"])
    if data.get("is_default"):
        existing_defaults = (
            await db.execute(
                select(AIProvider).where(
                    AIProvider.tenant_id == user.tenant_id, AIProvider.is_default.is_(True)
                )
            )
        ).scalars().all()
        for p in existing_defaults:
            p.is_default = False

    for field, val in data.items():
        if field == "api_key" and val == "":
            continue
        setattr(provider, field, val)
    await write_audit_log(
        db,
        actor=user,
        action="ai_provider.update",
        target_type="ai_provider",
        target_id=provider.id,
        detail={"name": provider.name, "updated_fields": [k for k in data.keys() if k != "api_key"]},
    )
    await db.commit()
    await db.refresh(provider)
    return _serialize_provider(provider)


@router.delete("/ai-providers/{provider_id}")
async def delete_ai_provider(
    provider_id: str,
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, bool]:
    provider = (
        await db.execute(
            select(AIProvider).where(
                AIProvider.id == provider_id, AIProvider.tenant_id == user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if provider is None:
        raise AppError(404, "未找到该 AI 模型配置", "NOT_FOUND")
    await write_audit_log(
        db,
        actor=user,
        action="ai_provider.delete",
        target_type="ai_provider",
        target_id=provider.id,
        detail={"name": provider.name, "model_name": provider.model_name},
    )
    await db.delete(provider)
    await db.commit()
    return {"ok": True}


@router.post("/ai-providers/{provider_id}/test")
async def test_ai_provider(
    provider_id: str,
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    provider = (
        await db.execute(
            select(AIProvider).where(
                AIProvider.id == provider_id, AIProvider.tenant_id == user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if provider is None:
        raise AppError(404, "未找到该 AI 模型配置", "NOT_FOUND")
    return await test_provider_connection(provider)


# --- User Management (super_admin) ---
@router.get("/users")
async def list_users(
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    users = (
        await db.execute(
            select(User)
            .where(User.tenant_id == user.tenant_id)
            .order_by(User.created_at.asc())
        )
    ).scalars().all()
    return [
        {
            "id": u.id,
            "username": u.username,
            "display_name": u.display_name,
            "email": u.email,
            "role": u.role,
            "target_track_code": u.target_track_code,
            "oi_rating": int(u.oi_rating or 800),
            "learning_pace": u.learning_pace or "junior",
            "is_active": u.is_active,
        }
        for u in users
    ]


@router.post("/users", status_code=201)
async def create_user(
    payload: AdminCreateUserRequest,
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    dup = (
        await db.execute(
            select(User).where(
                User.tenant_id == user.tenant_id, User.username == payload.username.strip()
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise AppError(409, "用户名已存在", "CONFLICT")

    new_u = User(
        tenant_id=user.tenant_id,
        username=payload.username.strip(),
        email=payload.email,
        password_hash=await hash_password_async(payload.password),
        display_name=payload.display_name.strip(),
        role=payload.role,
        target_track_code=payload.target_track_code or "oi_csp_j",
        learning_pace=payload.learning_pace,
    )
    db.add(new_u)
    await db.flush()
    if payload.class_id:
        db.add(ClassMember(tenant_id=user.tenant_id, class_id=payload.class_id, user_id=new_u.id))
    await db.commit()
    return {
        "id": new_u.id,
        "username": new_u.username,
        "display_name": new_u.display_name,
        "role": new_u.role,
    }
