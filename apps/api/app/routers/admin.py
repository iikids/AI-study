from __future__ import annotations

import asyncio
import zipfile
from typing import Any

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.cache import cache
from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import hash_password_async, require_author, require_super_admin
from app.models.entities import (
    AIProvider,
    ClassMember,
    KnowledgeEdge,
    KnowledgeNode,
    Lesson,
    Problem,
    Track,
    User,
)
from app.schemas.api import (
    AIGenerateDraftRequest,
    AIProviderCreateRequest,
    AIProviderUpdateRequest,
    AdminCreateUserRequest,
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
from app.services.hydro_parser import parse_hydro_zip, persist_testdata_to_disk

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
        "purpose": p.purpose,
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

    # Resolve default track & nodes for tag auto-mapping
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
            # Tag-based auto-match against node title/category/code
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
        content_md=payload.content_md,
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
    for field, val in payload.model_dump(exclude_none=True).items():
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
    for field, val in payload.model_dump(exclude_none=True).items():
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
        purpose=payload.purpose,
        daily_token_limit_per_student=payload.daily_token_limit_per_student,
        is_active=payload.is_active,
        is_default=payload.is_default,
    )
    db.add(provider)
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
            continue  # Keep existing key if blank submitted
        setattr(provider, field, val)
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
