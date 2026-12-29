from __future__ import annotations

import asyncio
import secrets
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse
from sqlalchemy import String, case, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.core.cache import cache
from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import require_coach
from app.models.entities import (
    AIUsageLog,
    Bootcamp,
    BootcampMember,
    Campus,
    ClassMember,
    ClassRoom,
    DiagnosticSession,
    Exam,
    ExamAttempt,
    KnowledgeNode,
    Lesson,
    MistakeReflection,
    ParentReportToken,
    Problem,
    ProblemKnowledgeNode,
    ProblemSolution,
    User,
)
from app.routers.coach import _ensure_coach_owns_student
from app.schemas.api import (
    AIGeneratePPTRequest,
    ExportMp4Request,
    ParentReportLinkCreateRequest,
    TeacherExamPublishRequest,
    TeacherExamReplaceSlotRequest,
    TeacherExamUpdateRequest,
    TeacherLessonUpdateRequest,
    TeacherProblemPoolUpdateRequest,
    TeacherSmartDraftRequest,
    TeacherStageUpdateRequest,
)
from app.services.adaptive_engine import (
    build_5dim_radar,
    invalidate_track_cache,
    stage_label_for_rating,
)
from app.services.ai_gateway import (
    _provider_is_callable,
    call_openai_compatible,
    resolve_provider,
)
from app.services.bootcamp_service import get_benchmark
from app.services.exam_score_estimator import estimate_student_exam_readiness
from app.services.hydro_parser import (
    extract_samples_from_md,
    needs_legacy_html_cleanup,
    normalize_legacy_html_md,
)
from app.services.normalizers import (
    REFLECTION_TAG_META,
    normalize_quick_checks_storage,
    normalize_six_part_analysis,
)
from app.services.pptx_generator import generate_pptx_from_slides
from app.services.problem_sources import (
    format_source_breakdown,
    normalize_source_filter_key,
    problem_source_key_sql_expr,
    resolve_problem_source,
)
from app.services.smart_exam_service import (
    PRESET_BY_LEVEL,
    _get_preset_core_node_ids,
    generate_teacher_smart_draft,
    hydrate_teacher_exam,
    list_public_presets,
    select_problem_for_slot,
)
from app.services.v5_mp4_exporter import (
    get_export_job,
    get_export_job_file,
    start_mp4_export_job,
)
from app.services.v3_helpers import (
    PHASE_META,
    as_utc,
    build_curriculum_68,
    compute_days_until_expiry,
    count_slides_md,
    format_expiry_shanghai,
    invalidate_v3_curriculum_cache,
    normalize_enabled_competitions,
    quality_tier_sort_expr,
    source_series_sort_expr,
    write_audit_log,
)

router = APIRouter(tags=["teacher"])

PHASE_RATING_RANGES: dict[int, tuple[int, int]] = {
    0: (0, 849),
    1: (850, 1099),
    2: (1100, 1449),
    3: (1450, 1849),
    4: (1850, 2149),
    5: (2150, 4000),
}


def _build_deterministic_classroom_deck(
    node: KnowledgeNode,
    lesson: Lesson,
    examples: list[Problem],
    focus_notes: str = "",
) -> tuple[str, str]:
    """Generate a rich 12-slide classroom Marp deck + 5-section handout tailored to the node."""
    phase_title, phase_sub = PHASE_META.get(int(node.phase or 0), (f"Phase {node.phase}", "OI 进阶"))
    gesp_txt = f"GESP {node.gesp_level} 级" if node.gesp_level else phase_sub
    summary = (node.summary or f"掌握「{node.title}」的核心思想、复杂度边界与 C++17 考场实现").strip()
    focus_line = f"- 教研重点强调：{focus_notes.strip()}" if focus_notes.strip() else "- 目标：课堂能手模推演，课后独立完成 T1–T3 阶梯过关"

    sample_cpp = (
        "#include <iostream>\n"
        "#include <vector>\n"
        "#include <algorithm>\n"
        "using namespace std;\n\n"
        "int main() {\n"
        "    ios::sync_with_stdio(false);\n"
        "    cin.tie(nullptr);\n"
        "    int n;\n"
        "    if (!(cin >> n)) return 0;\n"
        "    vector<long long> a(n);\n"
        "    for (int i = 0; i < n; ++i) cin >> a[i];\n"
        "    // 核心逻辑：按「" + node.title + "」模型处理状态与边界\n"
        "    long long ans = 0;\n"
        "    for (long long x : a) ans += x;\n"
        "    cout << ans << '\\n';\n"
        "    return 0;\n"
        "}"
    )
    if lesson.interactive_blocks:
        for blk in lesson.interactive_blocks:
            c = str(blk.get("code") or "").strip()
            if c and "#include" in c:
                sample_cpp = c
                break
    elif examples and examples[0].solutions:
        c = str(examples[0].solutions[0].std_code or "").strip()
        if c:
            sample_cpp = c

    ex1_title = examples[0].title if len(examples) >= 1 else f"经典母题一：{node.title} 基础模型"
    ex2_title = examples[1].title if len(examples) >= 2 else f"经典母题二：{node.title} 进阶变式"
    ex1_rating = int(examples[0].difficulty_rating or 1000) if len(examples) >= 1 else 1000
    ex2_rating = int(examples[1].difficulty_rating or 1200) if len(examples) >= 2 else 1200

    slides = [
        f"# {node.title}\n\n- 课程定位：{phase_title} · {gesp_txt} · {node.category}\n- 建议学时：{node.estimated_hours} 小时\n- 核心目标：{summary}\n{focus_line}",
        f"## 痛点引入：为什么暴力解法会 TLE？\n\n- 考场数据规模常见上限：$n \\le 10^5 \\sim 10^6$，时间限制 `1000ms`\n- 朴素枚举需要 $O(n^2)$ 次操作，约 $10^{10}$ 级运算必然超时\n- 痛点根源：存在大量**重复计算**或**无效状态枚举**\n- 本节核心使命：用「{node.title}」将时间复杂度压缩至可过线级别",
        "## 核心直觉与生活类比\n\n- 把问题抽象为「输入约束 → 状态表示 → 单步转移/决策 → 答案汇总」\n- 观察不变式（Invariant）：每一步推进后，哪些性质始终成立？\n- 抓住单调性 / 局部最优 / 子问题重叠这三大突破口\n- 先在小样例 $n=5$ 上画表验证，再推广到一般规模",
        f"## 算法原理与核心模型\n\n- 核心主题：**{node.title}**（{node.category}）\n- 关键数据结构：合理选用 `vector` / 静态数组 / STL 容器维护状态\n- 边界初始化：明确起点、哨兵值与极值（`LLONG_MAX / INF`）\n- 正确性保证：每一步决策都不漏解、不重复计入非法状态",
        "## 分步手模推演（第 1 步：建表与初始化）\n\n- 设输入样例规模 $n=5$，先写下初始数组与关键指针/状态值\n- 步骤 1：读入数据并完成预处理（排序 / 建表 / 初始化边界）\n- 步骤 2：列出第 1 轮迭代前后的变量变化表\n- 课堂互动：请同学口述第 2 轮结束后核心变量的取值",
        "## 分步手模推演（第 2 步：状态推进与复杂度）\n\n- 步骤 3：追踪关键分支命中条件，验证是否跳过冗余计算\n- 步骤 4：检查循环终止条件与最终答案提取位置\n- 时间复杂度分析：定位最深循环/摊还次数，确认 $\\le 10^7$ 次操作\n- 空间复杂度分析：估算数组字节数，确保远低于 `256MB`",
        f"## C++17 核心代码模板\n\n```cpp\n{sample_cpp[:1100]}\n```",
        "## 模板逐行精讲与关键细节\n\n- `ios::sync_with_stdio(false); cin.tie(nullptr);` 加速竞赛读写\n- 涉及累加、乘积或坐标差时优先使用 `long long` 防止 32 位溢出\n- 索引严格区分 `0-based` 与 `1-based`，杜绝越界读写\n- 输出换行使用 `'\\n'` 替代 `endl`，避免频繁刷新缓冲区导致 TLE",
        f"## 经典例题一拆解：{ex1_title}\n\n- 参考难度：Rating {ex1_rating}（核心母题）\n- 审题抓手：先看数据范围反推目标复杂度，再锁定「{node.title}」模型\n- 暴力思路与瓶颈：直接按题意逐个枚举会触发冗余计算\n- 转化关键：提炼核心状态变量，将问题映射回本节标准模板",
        "## 经典例题一关键实现要点\n\n- 确认多组测试数据（如有）时的数组清空策略，避免脏数据残留\n- 构造极端边界样例：$n=1$、全相等、严格递增/递减、最大取值\n- 对拍思路：写 10 行暴力程序在 $n \\le 10$ 上随机对拍 1000 组\n- 提交前自检：时间、空间、`long long`、输出格式四项逐一勾选",
        f"## 经典例题二进阶变式：{ex2_title}\n\n- 参考难度：Rating {ex2_rating}（变式拔高）\n- 变式变化点：增加了额外约束或反向求解条件\n- 解题策略：先固定一维或做等价变形，再套用本节核心思想\n- 多解法对比：对比基础做法与优化做法在代码量与考场稳健度上的取舍",
        "## 考场 5 大高频避坑清单与总结\n\n- 坑点 1：`int` 溢出 → 凡中间值可能超 $2 \\times 10^9$ 一律 `long long`\n- 坑点 2：边界越界 → 数组多开 `+10`，循环上下界手模校验\n- 坑点 3：多测未清空 → 用局部 `vector` 或显式 `fill` 清零\n- 坑点 4：特殊输入漏判 → 单独验证 $n=0/1$ 与无解分支\n- 过关指引：完成随堂 2 题检验 → 进入「练」独立 AC 达 80% 点亮绿灯！",
    ]
    slides_md = "---\nmarp: true\ntheme: default\n---\n\n" + "\n\n---\n\n".join(slides)

    knowledge_md = (
        f"# {node.title} · 课堂深度讲义\n\n"
        f"> **阶段定位**：{phase_title}（{gesp_txt}） · **分类**：{node.category} · **建议学时**：{node.estimated_hours}h\n\n"
        f"## 一、情境痛点与暴力瓶颈\n\n"
        f"{summary}\n\n"
        f"在真实竞赛（GESP / CSP / NOIP）中，当数据规模达到 $10^5$ 甚至更高时，朴素 $O(n^2)$ 模拟会因大量重复状态而直接 TLE。"
        f"掌握「{node.title}」能够让我们从问题结构中提取关键不变式，将算法复杂度降到可稳定 AC 的量级。\n\n"
        f"## 二、核心原理与状态推演\n\n"
        f"1. **抽象建模**：明确输入约束、目标函数与合法状态集合。\n"
        f"2. **状态设计**：选择清晰且无后效性/易维护的数据表示。\n"
        f"3. **手模验证**：在 $n=5$ 的小样例上逐步画出每一步变量变化，确认边界条件无歧义。\n\n"
        f"## 三、复杂度分析\n\n"
        f"- **时间复杂度**：聚焦最内层有效操作次数与摊还代价，保证总运算量控制在 $10^7 \\sim 10^8$ 以内。\n"
        f"- **空间复杂度**：合理控制数组维度，注意 `long long`（8 字节）在大数据量下的内存占用。\n\n"
        f"## 四、现代 C++17 精注模板\n\n"
        f"```cpp\n{sample_cpp}\n```\n\n"
        f"## 五、考场 5 大高频避坑清单\n\n"
        f"1. **整数溢出**：中间乘积与前缀累加统一使用 `long long`。\n"
        f"2. **数组越界**：仔细核对 `0-based` 与 `1-based` 下标边界。\n"
        f"3. **多测残留**：多组数据时每次重置状态容器，禁止脏状态污染下一组。\n"
        f"4. **极端样例**：务必手测 $n=1$、全相同、极值输入与无解情况。\n"
        f"5. **I/O 瓶颈**：大数据量务必关闭同步流并用 `'\\n'` 换行。\n"
    )
    return slides_md, knowledge_md


@router.get("/teacher/student-pool")
async def list_teacher_student_pool(
    q: str | None = Query(default=None),
    campus_id: str | None = Query(default=None),
    phase: int | None = Query(default=None, ge=0, le=5),
    unassigned_only: bool = Query(default=False),
    exclude_class_id: str | None = Query(default=None),
    exclude_bootcamp_id: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=30, ge=1, le=100),
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Searchable student pool picker for classes and bootcamps (ZERO N+1)."""
    filters = [
        User.tenant_id == user.tenant_id,
        User.role == "student",
        User.is_active.is_(True),
    ]
    if campus_id:
        filters.append(User.campus_id == campus_id)
    if phase is not None:
        lo, hi = PHASE_RATING_RANGES[phase]
        filters.append(User.oi_rating >= lo)
        filters.append(User.oi_rating <= hi)
    if q and q.strip():
        like = f"%{q.strip()}%"
        filters.append(or_(User.display_name.ilike(like), User.username.ilike(like)))

    if unassigned_only:
        assigned_uids = (
            await db.execute(
                select(ClassMember.user_id).where(ClassMember.tenant_id == user.tenant_id)
            )
        ).scalars().all()
        if assigned_uids:
            filters.append(~User.id.in_(list(set(assigned_uids))))

    if exclude_class_id:
        in_cls = (
            await db.execute(
                select(ClassMember.user_id).where(ClassMember.class_id == exclude_class_id)
            )
        ).scalars().all()
        if in_cls:
            filters.append(~User.id.in_(list(set(in_cls))))

    if exclude_bootcamp_id:
        in_camp = (
            await db.execute(
                select(BootcampMember.user_id).where(BootcampMember.bootcamp_id == exclude_bootcamp_id)
            )
        ).scalars().all()
        if in_camp:
            filters.append(~User.id.in_(list(set(in_camp))))

    total = int((await db.execute(select(func.count(User.id)).where(*filters))).scalar() or 0)
    students = (
        await db.execute(
            select(User)
            .where(*filters)
            .order_by(User.oi_rating.desc(), User.username.asc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()

    sids = [s.id for s in students]
    cids = list({s.campus_id for s in students if s.campus_id})
    campus_map: dict[str, str] = {}
    if cids:
        c_rows = (await db.execute(select(Campus.id, Campus.name).where(Campus.id.in_(cids)))).all()
        campus_map = {cid: cname for cid, cname in c_rows}

    cls_ids_map: dict[str, list[str]] = defaultdict(list)
    cls_names_map: dict[str, list[str]] = defaultdict(list)
    if sids:
        cm_rows = (
            await db.execute(
                select(ClassMember.user_id, ClassRoom.id, ClassRoom.name)
                .join(ClassRoom, ClassRoom.id == ClassMember.class_id)
                .where(ClassMember.user_id.in_(sids))
            )
        ).all()
        for uid, clid, clname in cm_rows:
            cls_ids_map[uid].append(clid)
            cls_names_map[uid].append(clname)

    return {
        "items": [
            {
                "id": s.id,
                "username": s.username,
                "display_name": s.display_name,
                "campus_id": s.campus_id,
                "campus_name": campus_map.get(s.campus_id, "") if s.campus_id else "",
                "oi_rating": int(s.oi_rating or 800),
                "stage_label": stage_label_for_rating(int(s.oi_rating or 800)),
                "assigned_track_code": s.assigned_track_code or s.target_track_code or "oi_csp_j",
                "enabled_competitions": normalize_enabled_competitions(s.enabled_competitions),
                "expires_at": format_expiry_shanghai(s.expires_at),
                "days_until_expiry": compute_days_until_expiry(s.expires_at),
                "class_ids": cls_ids_map.get(s.id, []),
                "class_names": cls_names_map.get(s.id, []),
            }
            for s in students
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.patch("/teacher/students/{student_id}/stage")
async def update_student_stage(
    student_id: str,
    payload: TeacherStageUpdateRequest,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    student = (
        await db.execute(
            select(User).where(User.id == student_id, User.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if student is None:
        raise AppError(404, "未找到该学生", "NOT_FOUND")
    await _ensure_coach_owns_student(db, user, student)

    if payload.assigned_track_code is not None:
        tc = payload.assigned_track_code.strip()
        student.assigned_track_code = tc
        student.target_track_code = tc
    if payload.learning_pace is not None:
        student.learning_pace = payload.learning_pace
    if payload.oi_rating is not None:
        student.oi_rating = payload.oi_rating

    await db.commit()
    return {
        "ok": True,
        "student_id": student.id,
        "assigned_track_code": student.assigned_track_code,
        "oi_rating": int(student.oi_rating or 800),
        "stage_label": stage_label_for_rating(int(student.oi_rating or 800)),
    }


@router.get("/teacher/curriculum-68")
async def get_teacher_curriculum_68(
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await build_curriculum_68(
        db, tenant_id=user.tenant_id, user=None, include_teacher_meta=True
    )


async def _update_teacher_lesson_impl(
    lesson_id: str,
    payload: TeacherLessonUpdateRequest,
    user: User,
    db: AsyncSession,
) -> dict[str, Any]:
    lesson = (
        await db.execute(
            select(Lesson).where(Lesson.id == lesson_id, Lesson.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if lesson is None:
        raise AppError(404, "未找到该课件", "NOT_FOUND")

    data = payload.model_dump(exclude_none=True)
    rebuild_pptx = bool(data.pop("rebuild_pptx", True))
    if "quick_checks" in data:
        data["quick_checks"] = normalize_quick_checks_storage(data["quick_checks"])
    for k, v in data.items():
        setattr(lesson, k, v)
    if payload.knowledge_md is not None:
        lesson.content_md = payload.knowledge_md

    slides_count = count_slides_md(lesson.slides_md)
    if rebuild_pptx and (lesson.slides_md or lesson.knowledge_md):
        out_dir = (Path(get_settings().UPLOAD_ROOT) / "pptx").resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        target = (out_dir / f"{lesson.id}.pptx").resolve()
        slides_count = await asyncio.to_thread(
            generate_pptx_from_slides,
            lesson.slides_md or lesson.knowledge_md,
            lesson.title,
            target,
        )
        lesson.pptx_path = str(target)

    await db.commit()
    await invalidate_track_cache(user.tenant_id)
    await invalidate_v3_curriculum_cache(user.tenant_id)
    has_pptx = bool(lesson.pptx_path and Path(lesson.pptx_path).exists()) or slides_count > 0
    return {
        "ok": True,
        "id": lesson.id,
        "node_id": lesson.node_id,
        "title": lesson.title,
        "slides_count": slides_count,
        "has_pptx": has_pptx,
        "pptx_download_url": f"/api/v1/lessons/{lesson.id}/pptx" if has_pptx else None,
    }


@router.put("/teacher/lessons/{lesson_id}")
async def put_teacher_lesson(
    lesson_id: str,
    payload: TeacherLessonUpdateRequest,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await _update_teacher_lesson_impl(lesson_id, payload, user, db)


@router.patch("/teacher/lessons/{lesson_id}")
async def patch_teacher_lesson(
    lesson_id: str,
    payload: TeacherLessonUpdateRequest,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await _update_teacher_lesson_impl(lesson_id, payload, user, db)


@router.post("/teacher/lessons/{lesson_id}/ai-generate-ppt")
async def ai_generate_lesson_ppt(
    lesson_id: str,
    payload: AIGeneratePPTRequest,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Generate a classroom-ready 10-14 slide Marp deck + structured handout and build .pptx."""
    lesson = (
        await db.execute(
            select(Lesson)
            .options(joinedload(Lesson.node))
            .where(Lesson.id == lesson_id, Lesson.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if lesson is None or lesson.node is None:
        raise AppError(404, "未找到该课件或关联知识点", "NOT_FOUND")
    node = lesson.node

    # Pull up to 2 clean examples for grounding
    ex_pids = (
        await db.execute(
            select(ProblemKnowledgeNode.problem_id).where(
                ProblemKnowledgeNode.node_id == node.id,
                ProblemKnowledgeNode.role == "example",
            )
        )
    ).scalars().all()
    examples = (
        await db.execute(
            select(Problem)
            .options(selectinload(Problem.solutions))
            .where(
                Problem.tenant_id == user.tenant_id,
                Problem.is_archived.is_(False),
                Problem.copyright_status == "clean",
                or_(Problem.id.in_(ex_pids), Problem.node_id == node.id) if ex_pids else (Problem.node_id == node.id),
            )
            .order_by(quality_tier_sort_expr(), Problem.difficulty_rating.asc())
            .limit(2)
        )
    ).scalars().unique().all()

    slides_md, knowledge_md = _build_deterministic_classroom_deck(
        node, lesson, list(examples), focus_notes=payload.focus_notes
    )
    provider_used = "local-oi-template"

    provider = await resolve_provider(db, user.tenant_id, purpose="authoring")
    if _provider_is_callable(provider) and provider is not None:
        try:
            prompt = (
                f"请为信息学奥赛知识点「{node.title}」（Phase {node.phase}，{node.category}，摘要：{node.summary}）"
                f"编写一份 {payload.target_slides} 页课堂可直接投屏的 Marp Markdown 幻灯片（页间用 `---` 分隔）。\n"
                f"结构必须包含：封面目标、痛点引入（为何暴力TLE）、核心直觉类比、算法原理、2页分步手模推演、"
                f"C++17精注代码模板、2道经典例题拆解、考场5大避坑对比与总结。\n"
                f"补充要求：{payload.focus_notes or '严谨清晰、适合线下/网课直接放映，不要提及第三方机构名称'}。\n"
                f"只输出 Marp Markdown 正文。"
            )
            ai_text, p_tok, c_tok = await call_openai_compatible(
                base_url=provider.base_url,
                api_key=provider.api_key,
                model_name=provider.model_name,
                messages=[
                    {"role": "system", "content": "你是资深信息学奥赛金牌教研员，擅长编写课堂级 Marp 教学幻灯片。"},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.3,
                max_tokens=2400,
                timeout=22.0,
            )
            if ai_text and count_slides_md(ai_text) >= 6:
                slides_md = ai_text
                provider_used = f"{provider.name} ({provider.model_name})"
            db.add(
                AIUsageLog(
                    tenant_id=user.tenant_id,
                    user_id=user.id,
                    provider_id=provider.id,
                    purpose="authoring",
                    model_name=provider.model_name,
                    prompt_tokens=p_tok,
                    completion_tokens=c_tok,
                    total_tokens=p_tok + c_tok,
                )
            )
        except Exception:
            provider_used = "local-oi-template (fallback)"

    lesson.slides_md = slides_md
    if payload.rebuild_knowledge:
        lesson.knowledge_md = knowledge_md
        lesson.content_md = knowledge_md

    slides_count = count_slides_md(lesson.slides_md)
    if payload.rebuild_pptx:
        out_dir = (Path(get_settings().UPLOAD_ROOT) / "pptx").resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        target = (out_dir / f"{lesson.id}.pptx").resolve()
        slides_count = await asyncio.to_thread(
            generate_pptx_from_slides, lesson.slides_md, lesson.title, target
        )
        lesson.pptx_path = str(target)

    await db.commit()
    await invalidate_track_cache(user.tenant_id)
    await invalidate_v3_curriculum_cache(user.tenant_id)
    return {
        "ok": True,
        "lesson_id": lesson.id,
        "node_id": node.id,
        "title": lesson.title,
        "slides_count": slides_count,
        "slides_md": lesson.slides_md,
        "knowledge_md": lesson.knowledge_md,
        "pptx_download_url": f"/api/v1/lessons/{lesson.id}/pptx",
        "provider_used": provider_used,
    }


# --- Parent Read-Only Share Links ---
@router.post("/teacher/students/{student_id}/parent-report-link", status_code=201)
async def create_parent_report_link(
    student_id: str,
    payload: ParentReportLinkCreateRequest,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    student = (
        await db.execute(
            select(User).where(User.id == student_id, User.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if student is None:
        raise AppError(404, "未找到该学生", "NOT_FOUND")
    await _ensure_coach_owns_student(db, user, student)

    now = datetime.now(timezone.utc)
    tok = secrets.token_urlsafe(24)
    row = ParentReportToken(
        tenant_id=user.tenant_id,
        student_id=student.id,
        created_by=user.id,
        token=tok,
        expires_at=now + timedelta(days=payload.expires_days),
        revoked=False,
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return {
        "id": row.id,
        "student_id": row.student_id,
        "token": row.token,
        "share_path": f"/parent-report/{row.token}",
        "expires_at": row.expires_at.isoformat(),
        "revoked": row.revoked,
        "created_at": row.created_at.isoformat(),
    }


@router.get("/teacher/students/{student_id}/parent-report-links")
async def list_parent_report_links(
    student_id: str,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    student = (
        await db.execute(
            select(User).where(User.id == student_id, User.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if student is None:
        raise AppError(404, "未找到该学生", "NOT_FOUND")
    await _ensure_coach_owns_student(db, user, student)

    rows = (
        await db.execute(
            select(ParentReportToken)
            .where(
                ParentReportToken.tenant_id == user.tenant_id,
                ParentReportToken.student_id == student.id,
            )
            .order_by(ParentReportToken.created_at.desc())
            .limit(20)
        )
    ).scalars().all()
    return [
        {
            "id": r.id,
            "student_id": r.student_id,
            "token": r.token,
            "share_path": f"/parent-report/{r.token}",
            "expires_at": r.expires_at.isoformat(),
            "revoked": r.revoked,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


@router.delete("/teacher/parent-report-links/{link_id}")
async def revoke_parent_report_link(
    link_id: str,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    row = (
        await db.execute(
            select(ParentReportToken)
            .options(joinedload(ParentReportToken.student))
            .where(
                ParentReportToken.id == link_id,
                ParentReportToken.tenant_id == user.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise AppError(404, "未找到该分享链接", "NOT_FOUND")
    if row.student is not None:
        await _ensure_coach_owns_student(db, user, row.student)
    row.revoked = True
    await db.commit()
    return {"ok": True, "id": row.id, "revoked": True}


@router.get("/teacher/students/{student_id}/exam-readiness")
async def get_teacher_student_exam_readiness(
    student_id: str,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Coach view of a student's real-time 12-exam readiness estimation."""
    student = (
        await db.execute(
            select(User).where(User.id == student_id, User.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if student is None:
        raise AppError(404, "未找到该学生", "NOT_FOUND")
    await _ensure_coach_owns_student(db, user, student)
    return await estimate_student_exam_readiness(db, student)


@router.get("/public/parent-report/{token}")
@router.get("/parent/report/{token}")
async def get_public_parent_report(
    token: str,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Zero-auth read-only parent learning report card (strictly no sensitive PII)."""
    row = (
        await db.execute(
            select(ParentReportToken)
            .options(joinedload(ParentReportToken.student))
            .where(ParentReportToken.token == token.strip())
        )
    ).scalar_one_or_none()
    if row is None or row.student is None:
        raise AppError(404, "学情报告链接无效", "REPORT_LINK_INVALID")

    now = datetime.now(timezone.utc)
    exp_u = as_utc(row.expires_at)
    if row.revoked:
        raise AppError(410, "该家长学情分享链接已被老师撤销", "REPORT_LINK_REVOKED")
    if exp_u is not None and exp_u < now:
        raise AppError(410, "该家长学情分享链接已过期", "REPORT_LINK_EXPIRED")

    student = row.student
    campus_name: str | None = None
    if student.campus_id:
        campus_name = (
            await db.execute(select(Campus.name).where(Campus.id == student.campus_id))
        ).scalar_one_or_none()

    curr = await build_curriculum_68(
        db, tenant_id=student.tenant_id, user=student, include_teacher_meta=False
    )
    total_nodes = curr["total_nodes"] or 68
    overall_pct = round((curr["mastered_count"] / total_nodes) * 100.0, 1)

    # Recent mock exams + mixed diagnostics
    exam_attempts = (
        await db.execute(
            select(ExamAttempt)
            .options(joinedload(ExamAttempt.exam))
            .where(ExamAttempt.user_id == student.id, ExamAttempt.status == "submitted")
            .order_by(ExamAttempt.submitted_at.desc())
            .limit(5)
        )
    ).scalars().all()
    diag_sessions = (
        await db.execute(
            select(DiagnosticSession)
            .where(DiagnosticSession.user_id == student.id, DiagnosticSession.status == "submitted")
            .order_by(DiagnosticSession.submitted_at.desc())
            .limit(5)
        )
    ).scalars().all()

    recent_exams: list[dict[str, Any]] = []
    for a in exam_attempts:
        acc = round((a.score / a.max_score) * 100.0, 1) if a.max_score else 0.0
        recent_exams.append(
            {
                "title": a.exam.title if a.exam else "阶段仿真模考",
                "type": "mock_exam",
                "score": a.score,
                "max_score": a.max_score,
                "accuracy": acc,
                "date": (a.submitted_at or a.started_at).isoformat(),
            }
        )
    for ds in diag_sessions:
        acc = round((ds.total_score / ds.max_score) * 100.0, 1) if ds.max_score else 0.0
        recent_exams.append(
            {
                "title": f"综合定级测评 ({ds.preset})",
                "type": "diagnostic",
                "score": ds.total_score,
                "max_score": ds.max_score,
                "objective_score": ds.objective_score,
                "coding_score": ds.coding_score,
                "accuracy": acc,
                "date": (ds.submitted_at or ds.started_at).isoformat(),
            }
        )
    recent_exams.sort(key=lambda x: x["date"], reverse=True)

    ref_rows = (
        await db.execute(
            select(MistakeReflection.tag, func.count(MistakeReflection.id))
            .where(MistakeReflection.user_id == student.id)
            .group_by(MistakeReflection.tag)
        )
    ).all()
    pitfall_checklist = [
        {
            "tag": tag,
            "label": REFLECTION_TAG_META.get(tag, (tag, ""))[0],
            "advice": REFLECTION_TAG_META.get(tag, (tag, ""))[1],
            "count": int(cnt),
        }
        for tag, cnt in sorted(ref_rows, key=lambda x: x[1], reverse=True)
    ]

    bootcamp_out = None
    bm_row = (
        await db.execute(
            select(BootcampMember, Bootcamp)
            .join(Bootcamp, Bootcamp.id == BootcampMember.bootcamp_id)
            .where(
                BootcampMember.user_id == student.id,
                Bootcamp.tenant_id == student.tenant_id,
                Bootcamp.status == "active",
            )
            .order_by(Bootcamp.created_at.desc())
            .limit(1)
        )
    ).first()
    if bm_row is not None:
        member, camp = bm_row
        bench = get_benchmark(camp.target_award, camp.province_tier)
        cur_day = (
            max(1, min(camp.days, (date.today() - camp.start_date).days + 1))
            if camp.start_date
            else 1
        )
        bootcamp_out = {
            "bootcamp_name": camp.name,
            "target_award_name": bench["name"],
            "tier": member.tier,
            "feasibility": member.feasibility,
            "award_readiness": round(float(member.award_readiness or 0.0), 1),
            "sub_goal": member.sub_goal,
            "current_day": cur_day,
            "days": camp.days,
        }

    exam_readiness = await estimate_student_exam_readiness(db, student)

    return {
        "student": {
            "display_name": student.display_name,
            "stage_label": stage_label_for_rating(int(student.oi_rating or 800)),
            "oi_rating": int(student.oi_rating or 800),
            "campus_name": campus_name,
            "assigned_track_code": student.assigned_track_code or student.target_track_code or "oi_csp_j",
        },
        "radar_5dim": build_5dim_radar(student),
        "exam_readiness": exam_readiness,
        "curriculum_progress": {
            "mastered_nodes": curr["mastered_count"],
            "learning_nodes": curr["learning_count"],
            "total_nodes": total_nodes,
            "overall_pct": overall_pct,
            "phases": [
                {
                    "phase": ph["phase"],
                    "title": ph["title"],
                    "subtitle": ph["subtitle"],
                    "total_nodes": ph["total_nodes"],
                    "mastered_nodes": ph["mastered_nodes"],
                    "avg_mastery": ph["avg_mastery"],
                }
                for ph in curr["phases"]
            ],
        },
        "recent_exams": recent_exams[:6],
        "pitfall_checklist": pitfall_checklist,
        "bootcamp_readiness": bootcamp_out,
        "generated_at": now.isoformat(),
        "expires_at": row.expires_at.isoformat(),
    }


# --- V4 Teacher Smart Exam Generator, Slot Reviewer & Targeted Push ---
@router.get("/teacher/exams/presets")
async def get_teacher_exam_presets(
    _: User = Depends(require_coach),
) -> list[dict[str, Any]]:
    return list_public_presets()


@router.post("/teacher/exams/smart-draft", status_code=201)
async def create_teacher_smart_exam_draft(
    payload: TeacherSmartDraftRequest,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if payload.target_class_id:
        cls = (
            await db.execute(
                select(ClassRoom).where(
                    ClassRoom.id == payload.target_class_id,
                    ClassRoom.tenant_id == user.tenant_id,
                )
            )
        ).scalar_one_or_none()
        if cls is None:
            raise AppError(404, "未找到目标班级", "NOT_FOUND")
        if user.role == "coach" and cls.coach_id != user.id:
            raise AppError(403, "无权为其他教练的班级组卷", "FORBIDDEN")

    exam = await generate_teacher_smart_draft(
        db,
        teacher=user,
        exam_level=payload.exam_level,
        title=payload.title,
        target_class_id=payload.target_class_id,
        target_bootcamp_id=payload.target_bootcamp_id,
        focus_node_ids=payload.focus_node_ids,
        duration_minutes=payload.duration_minutes,
    )
    await db.commit()
    await db.refresh(exam)
    return await hydrate_teacher_exam(db, user.tenant_id, exam)


@router.get("/teacher/exams")
async def list_teacher_exams(
    status: str | None = Query(default=None, pattern="^(draft|published)$"),
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = (
        select(Exam)
        .where(
            Exam.tenant_id == user.tenant_id,
            Exam.is_active.is_(True),
            Exam.source_type != "smart_personal",
        )
        .order_by(Exam.created_at.desc())
        .limit(60)
    )
    if user.role == "coach":
        stmt = stmt.where(or_(Exam.created_by_id == user.id, Exam.source_type == "template"))
    if status:
        stmt = stmt.where(Exam.status == status)
    exams = (await db.execute(stmt)).scalars().all()
    exam_ids = [e.id for e in exams]

    # Single batched SQL aggregation for attempt stats & class names (ZERO N+1!)
    stats_map: dict[str, tuple[int, float | None]] = {}
    if exam_ids:
        a_rows = (
            await db.execute(
                select(ExamAttempt.exam_id, func.count(ExamAttempt.id), func.avg(ExamAttempt.score))
                .where(ExamAttempt.exam_id.in_(exam_ids), ExamAttempt.status == "submitted")
                .group_by(ExamAttempt.exam_id)
            )
        ).all()
        stats_map = {eid: (int(cnt or 0), round(float(avg), 1) if avg is not None else None) for eid, cnt, avg in a_rows}

    cids = list({e.target_class_id for e in exams if e.target_class_id})
    cls_map: dict[str, str] = {}
    if cids:
        cls_map = {
            cid: cname
            for cid, cname in (await db.execute(select(ClassRoom.id, ClassRoom.name).where(ClassRoom.id.in_(cids)))).all()
        }

    out: list[dict[str, Any]] = []
    for ex in exams:
        preset = PRESET_BY_LEVEL.get(ex.exam_level or "")
        bp = list(ex.paper_blueprint or [])
        total_score = (
            sum(int(s.get("score", 100)) for s in bp)
            if bp
            else (int(preset["total_score"]) if preset else len(ex.problem_ids or []) * 100)
        )
        cnt, avg = stats_map.get(ex.id, (0, None))
        out.append(
            {
                "id": ex.id,
                "title": ex.title,
                "competition": ex.competition,
                "track_code": ex.track_code,
                "source_type": ex.source_type or "template",
                "exam_level": ex.exam_level,
                "exam_level_label": preset["name"] if preset else "自定义模考",
                "status": ex.status or "published",
                "duration_minutes": ex.duration_minutes,
                "total_score": total_score,
                "problem_count": len(ex.problem_ids or []),
                "target_class_id": ex.target_class_id,
                "target_class_name": cls_map.get(ex.target_class_id) if ex.target_class_id else None,
                "target_bootcamp_id": ex.target_bootcamp_id,
                "target_student_ids": list(ex.target_student_ids or []),
                "attempt_count": cnt,
                "avg_score": avg,
                "created_at": ex.created_at.isoformat(),
            }
        )
    return out


async def _load_owned_teacher_exam(db: AsyncSession, user: User, exam_id: str) -> Exam:
    exam = (
        await db.execute(
            select(Exam).where(Exam.id == exam_id, Exam.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if exam is None:
        raise AppError(404, "未找到该考卷", "NOT_FOUND")
    if user.role == "coach" and exam.created_by_id and exam.created_by_id != user.id:
        raise AppError(403, "无权编辑其他教练创建的考卷", "FORBIDDEN")
    return exam


@router.get("/teacher/exams/{exam_id}")
async def get_teacher_exam_detail(
    exam_id: str,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    exam = await _load_owned_teacher_exam(db, user, exam_id)
    return await hydrate_teacher_exam(db, user.tenant_id, exam)


@router.post("/teacher/exams/{exam_id}/replace-slot")
async def replace_teacher_exam_slot(
    exam_id: str,
    payload: TeacherExamReplaceSlotRequest,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """1-click smart swap (or manual swap) for any single slot in a teacher exam draft without duplicates."""
    exam = await _load_owned_teacher_exam(db, user, exam_id)
    blueprint = [dict(s) for s in (exam.paper_blueprint or [])]
    p_ids = list(exam.problem_ids or [])
    if not blueprint and p_ids:
        blueprint = [
            {
                "slot_index": i,
                "slot_label": f"第 {i + 1} 题",
                "problem_id": pid,
                "kind": "oi_code",
                "score": 100,
                "target_rating_min": 800,
                "target_rating_max": 1800,
            }
            for i, pid in enumerate(p_ids)
        ]

    if payload.slot_index < 0 or payload.slot_index >= len(blueprint):
        raise AppError(422, f"无效的题位编号: {payload.slot_index}", "VALIDATION_ERROR")

    slot = blueprint[payload.slot_index]
    current_pids = {str(s["problem_id"]) for s in blueprint if s.get("problem_id")}

    replacement: Problem | None = None
    if payload.replacement_problem_id:
        replacement = (
            await db.execute(
                select(Problem).where(
                    Problem.id == payload.replacement_problem_id,
                    Problem.tenant_id == user.tenant_id,
                    Problem.is_archived.is_(False),
                    Problem.copyright_status == "clean",
                )
            )
        ).scalar_one_or_none()
        if replacement is None:
            raise AppError(404, "指定的替换题目不存在或不可用", "NOT_FOUND")
        if replacement.id in current_pids and replacement.id != slot.get("problem_id"):
            raise AppError(409, "该题目已在当前试卷其他题位中，不能重复选入", "CONFLICT")
    else:
        preset = PRESET_BY_LEVEL.get(exam.exam_level or "")
        core_nodes = (
            await _get_preset_core_node_ids(db, user.tenant_id, preset)
            if preset
            else set()
        )
        replacement = await select_problem_for_slot(
            db,
            tenant_id=user.tenant_id,
            slot_kind=str(slot.get("kind") or "oi_code"),
            target_rating_min=int(slot.get("target_rating_min", 800)),
            target_rating_max=int(slot.get("target_rating_max", 1800)),
            exclude_ids=current_pids,
            preferred_node_ids=set(),
            core_node_ids=core_nodes,
            randomize_top_k=5,
        )
        if replacement is None:
            raise AppError(404, "同题型题库暂无更多不重复候选题目可换", "NOT_FOUND")

    slot["problem_id"] = replacement.id
    slot["kind"] = replacement.kind
    blueprint[payload.slot_index] = slot
    exam.paper_blueprint = blueprint
    exam.problem_ids = [str(s["problem_id"]) for s in blueprint if s.get("problem_id")]
    await db.commit()
    await db.refresh(exam)
    hydrated = await hydrate_teacher_exam(db, user.tenant_id, exam)
    hydrated["replaced_slot"] = hydrated["slots"][payload.slot_index]
    return hydrated


@router.patch("/teacher/exams/{exam_id}")
async def update_teacher_exam(
    exam_id: str,
    payload: TeacherExamUpdateRequest,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    exam = await _load_owned_teacher_exam(db, user, exam_id)
    if payload.title is not None:
        exam.title = payload.title.strip()
    if payload.duration_minutes is not None:
        exam.duration_minutes = payload.duration_minutes
    if payload.slot_scores:
        bp = [dict(s) for s in (exam.paper_blueprint or [])]
        for k, val in payload.slot_scores.items():
            try:
                idx = int(k)
            except ValueError:
                continue
            if 0 <= idx < len(bp) and 1 <= int(val) <= 300:
                bp[idx]["score"] = int(val)
        exam.paper_blueprint = bp
    await db.commit()
    await db.refresh(exam)
    return await hydrate_teacher_exam(db, user.tenant_id, exam)


@router.post("/teacher/exams/{exam_id}/publish")
async def publish_teacher_exam(
    exam_id: str,
    payload: TeacherExamPublishRequest,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Approve draft and push directly to a class, bootcamp, and/or picked students."""
    exam = await _load_owned_teacher_exam(db, user, exam_id)
    if payload.target_class_id is not None:
        if payload.target_class_id:
            cls = (
                await db.execute(
                    select(ClassRoom).where(
                        ClassRoom.id == payload.target_class_id,
                        ClassRoom.tenant_id == user.tenant_id,
                    )
                )
            ).scalar_one_or_none()
            if cls is None:
                raise AppError(404, "目标班级不存在", "NOT_FOUND")
            if user.role == "coach" and cls.coach_id != user.id:
                raise AppError(403, "无权向其他教练的班级推送考卷", "FORBIDDEN")
        exam.target_class_id = payload.target_class_id or None

    if payload.target_bootcamp_id is not None:
        if payload.target_bootcamp_id:
            camp = (
                await db.execute(
                    select(Bootcamp).where(
                        Bootcamp.id == payload.target_bootcamp_id,
                        Bootcamp.tenant_id == user.tenant_id,
                    )
                )
            ).scalar_one_or_none()
            if camp is None:
                raise AppError(404, "目标集训营不存在", "NOT_FOUND")
            if user.role == "coach" and camp.coach_id != user.id:
                raise AppError(403, "无权向其他教练的集训营推送考卷", "FORBIDDEN")
        exam.target_bootcamp_id = payload.target_bootcamp_id or None

    clean_sids = list(dict.fromkeys(x.strip() for x in (payload.target_student_ids or []) if x and x.strip()))
    if clean_sids:
        valid_sids = (
            await db.execute(
                select(User.id).where(
                    User.tenant_id == user.tenant_id,
                    User.role == "student",
                    User.id.in_(clean_sids),
                )
            )
        ).scalars().all()
        exam.target_student_ids = list(valid_sids)
    elif "target_student_ids" in payload.model_fields_set:
        exam.target_student_ids = []

    exam.source_type = "teacher_assigned"
    exam.status = "published"
    await db.commit()
    await db.refresh(exam)
    return await hydrate_teacher_exam(db, user.tenant_id, exam)


# --- V5.2 Teacher 1-Click 1080p MP4 Export (Async Job + Content-Hash Cache + 500MB LRU) ---
def _build_fallback_vibe_script(node: KnowledgeNode, lesson: Lesson) -> dict[str, Any]:
    """Synthesize a clean 4-scene V5.2 fallback Vibe script when a lesson has slides only."""
    phase_title, phase_sub = PHASE_META.get(int(node.phase or 0), (f"Phase {node.phase}", "OI 精讲"))
    stage_label = f"GESP {node.gesp_level}级" if node.gesp_level else phase_sub
    summary = (node.summary or lesson.title or node.title).strip()
    badge_txt = f"{phase_title.split('·')[0].strip()} · {stage_label}"
    return {
        "node_code": node.code,
        "title": lesson.title or node.title,
        "phase": int(node.phase or 0),
        "track": "grammar" if int(node.phase or 0) <= 1 else "algorithm",
        "steps": ["① 是什么", "② 核心模型", "③ 代码精讲", "④ 避坑总结"],
        "theme": "clean_dark",
        "stage_label": badge_txt,
        "total_duration_ms": 12000,
        "scenes": [
            {
                "id": "s1",
                "type": "title_intro",
                "step_index": 0,
                "chapter_title": f"① {lesson.title or node.title}",
                "start_ms": 0,
                "duration_ms": 3000,
                "visual": {
                    "badge": badge_txt,
                    "headline": lesson.title or node.title,
                    "subtitle": summary,
                },
                "beats": [
                    {
                        "id": "b1",
                        "subtitle": f"欢迎来到本节精讲：{lesson.title or node.title}",
                        "duration_ms": 3000,
                        "focus": {"reveal": "all"},
                    }
                ],
            },
            {
                "id": "s2",
                "type": "concept_visual",
                "step_index": 1,
                "chapter_title": "② 核心思想与解题步骤",
                "start_ms": 3000,
                "duration_ms": 3000,
                "visual": {
                    "mode": "pipeline",
                    "nodes": [
                        {"id": "n1", "label": "审题看数据范围", "sub": "由规模上限反推目标复杂度"},
                        {"id": "n2", "label": f"应用 {node.title}", "sub": summary[:42]},
                        {"id": "n3", "label": "核对边界提交", "sub": "检查溢出、下标与极端样例"},
                    ],
                },
                "beats": [
                    {
                        "id": "b2",
                        "subtitle": summary,
                        "duration_ms": 3000,
                        "focus": {"active_node_id": "n2", "caption": summary[:60]},
                    }
                ],
            },
            {
                "id": "s3",
                "type": "pitfall_fix",
                "step_index": 2,
                "chapter_title": "③ 考场高频避坑对比",
                "start_ms": 6000,
                "duration_ms": 3000,
                "visual": {
                    "bad_code": ["// 易错：未防溢出或漏判边界", "int ans = a * b;"],
                    "bad_reason": "中间乘积超过 2e9 时 32 位 int 会直接溢出为负数",
                    "good_code": ["// 推荐：使用 long long 防溢出", "long long ans = 1LL * a * b;"],
                    "good_tip": "写代码前先估算中间结果范围，谨防 32 位整型溢出与越界。",
                },
                "beats": [
                    {
                        "id": "b3",
                        "subtitle": "考场务必留意整型溢出、边界越界与多测清空。",
                        "duration_ms": 3000,
                        "focus": {"stage": "fix"},
                    }
                ],
            },
            {
                "id": "s4",
                "type": "summary_close",
                "step_index": 3,
                "chapter_title": "④ 本节核心复盘",
                "start_ms": 9000,
                "duration_ms": 3000,
                "visual": {
                    "points": [
                        f"掌握「{node.title}」核心原理与标准写法",
                        "完成随堂 3 题即时检验",
                        "手敲通过本节配套经典例题",
                    ],
                    "closing": "完成随堂检验与例题实操，即可解锁本节实战练题！",
                },
                "beats": [
                    {
                        "id": "b4",
                        "subtitle": "完成随堂检验与例题实操，即可解锁本节实战练题！",
                        "duration_ms": 3000,
                        "focus": {"visible_count": 3, "show_closing": True},
                    }
                ],
            },
        ],
    }


@router.post("/teacher/courseware/{node_id}/export-mp4")
async def export_courseware_mp4(
    node_id: str,
    payload: ExportMp4Request | None = None,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Queue (or instantly return cached) 1080p MP4 micro-lecture export for classroom offline use."""
    req = payload or ExportMp4Request()
    node = (
        await db.execute(
            select(KnowledgeNode).where(
                KnowledgeNode.tenant_id == user.tenant_id,
                or_(KnowledgeNode.id == node_id, KnowledgeNode.code == node_id),
            )
        )
    ).scalar_one_or_none()

    lesson: Lesson | None = None
    if node is not None:
        lesson = (
            await db.execute(
                select(Lesson)
                .where(Lesson.tenant_id == user.tenant_id, Lesson.node_id == node.id)
                .order_by(Lesson.sort_order.asc(), Lesson.created_at.asc())
                .limit(1)
            )
        ).scalar_one_or_none()
    else:
        lesson = (
            await db.execute(
                select(Lesson)
                .options(joinedload(Lesson.node))
                .where(Lesson.tenant_id == user.tenant_id, Lesson.id == node_id)
            )
        ).scalar_one_or_none()
        if lesson is not None:
            node = lesson.node

    if node is None or lesson is None:
        raise AppError(404, "未找到对应的知识点课件", "NOT_FOUND")

    vibe_script = (
        lesson.vibe_script_json
        if isinstance(lesson.vibe_script_json, dict) and lesson.vibe_script_json.get("scenes")
        else _build_fallback_vibe_script(node, lesson)
    )
    return start_mp4_export_job(
        tenant_id=user.tenant_id,
        node_id=node.id,
        node_code=node.code,
        title=lesson.title or node.title,
        vibe_script=vibe_script,
        vibe_audio_url=lesson.vibe_audio_url,
        force_rebuild=req.force_rebuild,
        include_narration=req.include_narration,
    )


@router.get("/teacher/courseware/export-jobs/{job_id}")
async def poll_courseware_mp4_job(
    job_id: str,
    user: User = Depends(require_coach),
) -> dict[str, Any]:
    job = get_export_job(job_id, tenant_id=user.tenant_id)
    if job is None:
        raise AppError(404, "未找到该导出任务或任务已过期", "NOT_FOUND")
    return job


@router.get("/teacher/courseware/export-jobs/{job_id}/download")
async def download_courseware_mp4_job(
    job_id: str,
    user: User = Depends(require_coach),
) -> FileResponse:
    found = get_export_job_file(job_id, tenant_id=user.tenant_id)
    if found is None:
        raise AppError(404, "导出视频尚未完成或缓存已清理，请重新导出", "NOT_FOUND")
    file_path, filename = found
    return FileResponse(
        path=str(file_path),
        media_type="video/mp4",
        filename=filename,
    )


# --- V7 Teacher Problem Bank, Solution Inspection & Pool/Audit Management ---
@router.get("/teacher/problems")
async def list_teacher_problems(
    phase: int | None = Query(default=None, ge=0, le=5),
    node_id: str | None = Query(default=None),
    kind: str | None = Query(default=None),
    quality_tier: str | None = Query(default=None),
    source: str | None = Query(default=None),
    source_series: str | None = Query(default=None),
    cognitive_level: str | None = Query(default=None),
    audit_status: str | None = Query(default=None),
    exam_reserved_only: bool | None = Query(default=None),
    min_solutions: int | None = Query(default=None, ge=0, le=10),
    include_archived: bool = Query(default=False),
    q: str | None = Query(default=None, max_length=120),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """V7 Teacher Problem Bank list with audit_status, exam_reserved toggle & solution counts (ZERO N+1)."""
    base_filters = [
        Problem.tenant_id == user.tenant_id,
        Problem.competition == "oi",
    ]
    if not include_archived:
        base_filters.append(Problem.is_archived.is_(False))

    # Catalog-wide 6-metric summary in 2 indexed SQL aggregations (ZERO N+1)
    summary_row = (
        await db.execute(
            select(
                func.count(Problem.id),
                func.coalesce(
                    func.sum(case((Problem.audit_status.in_(["verified", "approved"]), 1), else_=0)),
                    0,
                ),
                func.coalesce(
                    func.sum(
                        case(
                            (
                                or_(
                                    Problem.audit_status == "unreviewed",
                                    Problem.audit_status.is_(None),
                                    Problem.audit_status == "",
                                ),
                                1,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ),
                func.coalesce(
                    func.sum(
                        case(
                            (Problem.audit_status.in_(["needs_fix", "needs_revision", "rejected"]), 1),
                            else_=0,
                        )
                    ),
                    0,
                ),
                func.coalesce(
                    func.sum(
                        case(
                            (cast(Problem.usage_pools, String).ilike('%"exam_reserved"%'), 1),
                            else_=0,
                        )
                    ),
                    0,
                ),
            )
            .join(KnowledgeNode, KnowledgeNode.id == Problem.node_id)
            .where(*base_filters)
        )
    ).one()
    multi_sol_subq = (
        select(ProblemSolution.problem_id)
        .join(Problem, Problem.id == ProblemSolution.problem_id)
        .join(KnowledgeNode, KnowledgeNode.id == Problem.node_id)
        .where(*base_filters)
        .group_by(ProblemSolution.problem_id)
        .having(func.count(ProblemSolution.id) >= 2)
        .subquery()
    )
    multi_sol_count = int(
        (await db.execute(select(func.count()).select_from(multi_sol_subq))).scalar() or 0
    )
    src_key_expr = problem_source_key_sql_expr()
    src_rows = (
        await db.execute(
            select(src_key_expr.label("source_key"), func.count(Problem.id))
            .join(KnowledgeNode, KnowledgeNode.id == Problem.node_id)
            .where(*base_filters)
            .group_by(src_key_expr)
        )
    ).all()
    source_breakdown = format_source_breakdown({str(k): int(c or 0) for k, c in src_rows})
    catalog_summary = {
        "total": int(summary_row[0] or 0),
        "verified": int(summary_row[1] or 0),
        "unreviewed": int(summary_row[2] or 0),
        "needs_fix": int(summary_row[3] or 0),
        "exam_reserved": int(summary_row[4] or 0),
        "multi_solution": multi_sol_count,
        "source_breakdown": source_breakdown,
    }

    filters = list(base_filters)
    if phase is not None:
        filters.append(KnowledgeNode.phase == phase)
    if node_id and node_id.strip():
        raw_nid = node_id.strip()
        resolved_nid = (
            await db.execute(
                select(KnowledgeNode.id).where(
                    KnowledgeNode.tenant_id == user.tenant_id,
                    or_(KnowledgeNode.id == raw_nid, KnowledgeNode.code == raw_nid),
                )
            )
        ).scalar_one_or_none()
        if resolved_nid is None:
            return {
                "items": [],
                "total": 0,
                "page": page,
                "page_size": page_size,
                "summary": catalog_summary,
            }
        pkn_pids = (
            await db.execute(
                select(ProblemKnowledgeNode.problem_id).where(
                    ProblemKnowledgeNode.tenant_id == user.tenant_id,
                    ProblemKnowledgeNode.node_id == resolved_nid,
                )
            )
        ).scalars().all()
        if pkn_pids:
            filters.append(or_(Problem.node_id == resolved_nid, Problem.id.in_(pkn_pids)))
        else:
            filters.append(Problem.node_id == resolved_nid)
    if kind and kind.strip():
        filters.append(Problem.kind == kind.strip())
    if quality_tier and quality_tier.strip():
        filters.append(func.upper(Problem.quality_tier) == quality_tier.strip().upper())
    norm_source = normalize_source_filter_key(source)
    if norm_source:
        filters.append(src_key_expr == norm_source)
    if source_series and source_series.strip():
        filters.append(func.lower(Problem.source_series) == source_series.strip().lower())
    if cognitive_level and cognitive_level.strip():
        filters.append(func.upper(Problem.cognitive_level) == cognitive_level.strip().upper())
    if audit_status and audit_status.strip():
        filters.append(Problem.audit_status == audit_status.strip().lower())
    if exam_reserved_only is True:
        filters.append(cast(Problem.usage_pools, String).ilike('%"exam_reserved"%'))
    elif exam_reserved_only is False:
        filters.append(~cast(Problem.usage_pools, String).ilike('%"exam_reserved"%'))
    if min_solutions is not None and min_solutions > 0:
        sol_subq = (
            select(ProblemSolution.problem_id)
            .where(ProblemSolution.tenant_id == user.tenant_id)
            .group_by(ProblemSolution.problem_id)
            .having(func.count(ProblemSolution.id) >= min_solutions)
        )
        filters.append(Problem.id.in_(sol_subq))
    if q and q.strip():
        like = f"%{q.strip()}%"
        filters.append(
            or_(
                Problem.title.ilike(like),
                Problem.pid.ilike(like),
                Problem.slug.ilike(like),
                Problem.source_series.ilike(like),
            )
        )

    total = int(
        (
            await db.execute(
                select(func.count(Problem.id))
                .join(KnowledgeNode, KnowledgeNode.id == Problem.node_id)
                .where(*filters)
            )
        ).scalar()
        or 0
    )

    rows = (
        await db.execute(
            select(
                Problem.id,
                Problem.pid,
                Problem.slug,
                Problem.title,
                Problem.kind,
                Problem.difficulty,
                Problem.difficulty_rating,
                Problem.cognitive_level,
                Problem.quality_tier,
                Problem.source_series,
                Problem.eval_spec,
                Problem.usage_pools,
                Problem.audit_status,
                Problem.audit_notes,
                Problem.audited_at,
                Problem.audited_by,
                Problem.is_archived,
                Problem.testdata_path,
                Problem.tags,
                Problem.node_id,
                KnowledgeNode.phase,
                KnowledgeNode.code.label("node_code"),
                KnowledgeNode.title.label("node_title"),
            )
            .join(KnowledgeNode, KnowledgeNode.id == Problem.node_id)
            .where(*filters)
            .order_by(
                KnowledgeNode.phase.asc(),
                quality_tier_sort_expr(),
                source_series_sort_expr(),
                Problem.difficulty_rating.asc(),
                Problem.pid.asc(),
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()

    page_pids = [r.id for r in rows]
    sol_stats: dict[str, tuple[int, int]] = {}
    if page_pids:
        s_rows = (
            await db.execute(
                select(
                    ProblemSolution.problem_id,
                    func.count(ProblemSolution.id),
                    func.sum(case((ProblemSolution.is_verified.is_(True), 1), else_=0)),
                )
                .where(ProblemSolution.problem_id.in_(page_pids))
                .group_by(ProblemSolution.problem_id)
            )
        ).all()
        sol_stats = {pid: (int(tot or 0), int(ver or 0)) for pid, tot, ver in s_rows}

    items_out: list[dict[str, Any]] = []
    for r in rows:
        src_info = resolve_problem_source(
            source_series=r.source_series,
            pid=r.pid,
            slug=r.slug,
            eval_spec=r.eval_spec,
        )
        items_out.append(
            {
                "id": r.id,
                "pid": r.pid,
                "slug": r.slug,
                "title": r.title,
                "kind": r.kind,
                "phase": int(r.phase or 0),
                "node_id": r.node_id,
                "node_code": r.node_code,
                "node_title": r.node_title,
                "difficulty": int(r.difficulty or 2),
                "difficulty_rating": int(r.difficulty_rating or 1000),
                "cognitive_level": r.cognitive_level or "T2",
                "quality_tier": r.quality_tier or "A",
                "source_key": src_info["source_key"],
                "source_label": src_info["source_label"],
                "source_series": src_info["source_series"],
                "source_uid": src_info["source_uid"],
                "source_url": src_info["source_url"],
                "usage_pools": list(r.usage_pools or ["practice_pool"]),
                "is_exam_reserved": "exam_reserved" in (r.usage_pools or []),
                "audit_status": r.audit_status or "unreviewed",
                "audit_notes": r.audit_notes or "",
                "audited_at": r.audited_at.isoformat() if r.audited_at else None,
                "audited_by": r.audited_by,
                "is_archived": bool(r.is_archived),
                "has_testdata": bool(r.testdata_path),
                "solution_count": sol_stats.get(r.id, (0, 0))[0],
                "verified_solution_count": sol_stats.get(r.id, (0, 0))[1],
                "tags": r.tags or [],
            }
        )

    return {
        "items": items_out,
        "total": total,
        "page": page,
        "page_size": page_size,
        "summary": catalog_summary,
    }


@router.get("/teacher/problems/{problem_id}")
async def get_teacher_problem_detail(
    problem_id: str,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """V7 Teacher Problem Detail with full multi-solution 6-part analyses, std_code & required_node_titles."""
    problem = (
        await db.execute(
            select(Problem)
            .options(
                joinedload(Problem.node),
                selectinload(Problem.solutions),
                selectinload(Problem.node_links).joinedload(ProblemKnowledgeNode.node),
            )
            .where(
                Problem.tenant_id == user.tenant_id,
                or_(Problem.id == problem_id, Problem.slug == problem_id),
            )
        )
    ).scalar_one_or_none()
    if problem is None:
        raise AppError(404, "未找到该题目", "NOT_FOUND")

    # Batch-resolve all required_node_ids across solutions (ZERO N+1!)
    req_nids: set[str] = set()
    for s in problem.solutions or []:
        for nid in s.required_node_ids or []:
            if nid:
                req_nids.add(str(nid))
    req_title_map: dict[str, str] = {}
    if req_nids:
        n_rows = (
            await db.execute(
                select(KnowledgeNode.id, KnowledgeNode.title).where(KnowledgeNode.id.in_(list(req_nids)))
            )
        ).all()
        req_title_map = {nid: title for nid, title in n_rows}

    clean_md = (
        normalize_legacy_html_md(problem.content_md)
        if needs_legacy_html_cleanup(problem.content_md)
        else (problem.content_md or "")
    )
    clean_samples = list(problem.samples or [])
    if not clean_samples and clean_md:
        clean_samples = extract_samples_from_md(clean_md)

    sols_sorted = sorted(problem.solutions or [], key=lambda s: int(s.sort_order or 0))
    pools = list(problem.usage_pools or ["practice_pool"])
    src_info = resolve_problem_source(
        source_series=problem.source_series,
        pid=problem.pid,
        slug=problem.slug,
        eval_spec=problem.eval_spec,
    )
    return {
        "id": problem.id,
        "pid": problem.pid,
        "slug": problem.slug,
        "title": problem.title,
        "competition": problem.competition,
        "kind": problem.kind,
        "phase": int(problem.node.phase or 0) if problem.node else 0,
        "node_id": problem.node_id,
        "node_code": problem.node.code if problem.node else "",
        "node_title": problem.node.title if problem.node else "",
        "difficulty": int(problem.difficulty or 2),
        "difficulty_rating": int(problem.difficulty_rating or 1000),
        "cognitive_level": problem.cognitive_level or "T2",
        "quality_tier": problem.quality_tier or "A",
        "source_key": src_info["source_key"],
        "source_label": src_info["source_label"],
        "source_series": src_info["source_series"],
        "source_uid": src_info["source_uid"],
        "source_url": src_info["source_url"],
        "usage_pools": pools,
        "is_exam_reserved": "exam_reserved" in pools,
        "copyright_status": problem.copyright_status or "clean",
        "audit_status": problem.audit_status or "unreviewed",
        "audit_notes": problem.audit_notes or "",
        "audited_at": problem.audited_at.isoformat() if problem.audited_at else None,
        "audited_by": problem.audited_by,
        "is_archived": bool(problem.is_archived),
        "has_testdata": bool(problem.testdata_path or (problem.eval_spec or {}).get("testcases")),
        "testdata_path": problem.testdata_path,
        "time_limit_ms": problem.time_limit_ms,
        "memory_limit_mb": problem.memory_limit_mb,
        "content_md": clean_md,
        "samples": clean_samples,
        "tags": problem.tags or [],
        "node_links": [
            {
                "node_id": lnk.node_id,
                "code": lnk.node.code if lnk.node else "",
                "title": lnk.node.title if lnk.node else "",
                "phase": int(lnk.node.phase or 0) if lnk.node else 0,
                "is_primary": bool(lnk.is_primary),
                "role": lnk.role,
                "drill_tier": lnk.drill_tier,
                "sort_order": int(lnk.sort_order or 0),
                "weight": float(lnk.weight or 1.0),
            }
            for lnk in (problem.node_links or [])
        ],
        "solution_count": len(sols_sorted),
        "verified_solution_count": sum(1 for s in sols_sorted if s.is_verified),
        "solutions": [
            {
                "id": s.id,
                "approach_name": s.approach_name,
                "time_complexity": s.time_complexity or "",
                "space_complexity": s.space_complexity or "",
                "target_stage": s.target_stage or "",
                "required_node_ids": list(s.required_node_ids or []),
                "required_node_titles": [
                    req_title_map[nid] for nid in (s.required_node_ids or []) if nid in req_title_map
                ],
                "six_part_analysis": normalize_six_part_analysis(s.six_part_analysis),
                "std_code": s.std_code or "",
                "is_verified": bool(s.is_verified),
                "sort_order": int(s.sort_order or 0),
            }
            for s in sols_sorted
        ],
    }


@router.patch("/teacher/problems/{problem_id}/pool")
async def update_teacher_problem_pool(
    problem_id: str,
    payload: TeacherProblemPoolUpdateRequest,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """V7 Teacher 1-click Problem Pool & Audit Status editor (exam_reserved toggle, quality_tier, audit_status)."""
    problem = (
        await db.execute(
            select(Problem).where(
                Problem.tenant_id == user.tenant_id,
                or_(Problem.id == problem_id, Problem.slug == problem_id),
            )
        )
    ).scalar_one_or_none()
    if problem is None:
        raise AppError(404, "未找到该题目", "NOT_FOUND")

    pools = list(problem.usage_pools or ["practice_pool"])
    if payload.usage_pools is not None:
        pools = list(dict.fromkeys(str(x).strip() for x in payload.usage_pools if str(x).strip()))
    if payload.is_exam_reserved is True:
        if "exam_reserved" not in pools:
            pools.append("exam_reserved")
    elif payload.is_exam_reserved is False:
        pools = [p for p in pools if p != "exam_reserved"]
        if not pools:
            pools = ["practice_pool"]
    problem.usage_pools = pools or ["practice_pool"]

    if payload.quality_tier is not None:
        problem.quality_tier = payload.quality_tier
    if payload.cognitive_level is not None:
        problem.cognitive_level = payload.cognitive_level
    if payload.difficulty_rating is not None:
        problem.difficulty_rating = int(payload.difficulty_rating)
    if payload.is_archived is not None:
        problem.is_archived = bool(payload.is_archived)

    now = datetime.now(timezone.utc)
    if payload.audit_status is not None:
        problem.audit_status = payload.audit_status
        problem.audited_at = now
        problem.audited_by = user.id
    if payload.audit_notes is not None:
        problem.audit_notes = payload.audit_notes
        problem.audited_at = now
        problem.audited_by = user.id

    await write_audit_log(
        db,
        actor=user,
        action="teacher_problem_pool_update",
        target_type="problem",
        target_id=problem.id,
        detail=payload.model_dump(exclude_none=True),
    )
    await db.commit()
    await cache.delete(f"problem_meta:{user.tenant_id}:{problem.id}")
    await invalidate_v3_curriculum_cache(user.tenant_id)
    await invalidate_track_cache(user.tenant_id)

    return {
        "id": problem.id,
        "pid": problem.pid,
        "slug": problem.slug,
        "title": problem.title,
        "usage_pools": list(problem.usage_pools or ["practice_pool"]),
        "is_exam_reserved": "exam_reserved" in (problem.usage_pools or []),
        "quality_tier": problem.quality_tier,
        "cognitive_level": problem.cognitive_level,
        "difficulty_rating": int(problem.difficulty_rating or 1000),
        "audit_status": problem.audit_status or "unreviewed",
        "audit_notes": problem.audit_notes or "",
        "audited_at": problem.audited_at.isoformat() if problem.audited_at else None,
        "audited_by": problem.audited_by,
        "is_archived": bool(problem.is_archived),
    }
