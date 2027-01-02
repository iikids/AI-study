from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import String, and_, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.core.cache import cache
from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import get_current_user
from app.models.entities import (
    Exam,
    ExamAttempt,
    GoalTrackNode,
    KnowledgeNode,
    Problem,
    ProblemKnowledgeNode,
    ProblemSolution,
    Submission,
    Track,
    User,
    UserMastery,
)
from app.schemas.api import RunProblemRequest, StressTestRequest, SubmitProblemRequest
from app.services.adaptive_engine import update_mastery_on_submission
from app.services.ai_gateway import ensure_not_exam_locked, is_user_exam_locked
from app.services.cpp_error_translator import translate_cpp_error
from app.services.hydro_parser import (
    extract_samples_from_md,
    grade_objective,
    needs_legacy_html_cleanup,
    normalize_legacy_html_md,
    public_objective_schema,
)
from app.services.judge_client import judge_client
from app.services.llm_evaluator import evaluate_prompt_submission, run_prompt_preview
from app.services.normalizers import normalize_dimension_weights, normalize_six_part_analysis
from app.services.practice_rules import judged_attempt, record_answer_check, student_practice_filters
from app.services.v3_helpers import quality_tier_sort_expr, source_series_sort_expr
from app.services.ws_manager import ws_manager

router = APIRouter(tags=["problems"])

class PracticeSubmitRequest(SubmitProblemRequest):
    review_mistake_id: str | None = Field(default=None, max_length=36)


DEFAULT_CPP_STARTER = (
    "#include <iostream>\n"
    "#include <vector>\n"
    "#include <algorithm>\n"
    "using namespace std;\n\n"
    "int main() {\n"
    "    ios::sync_with_stdio(false);\n"
    "    cin.tie(nullptr);\n"
    "    // 在这里写你的代码\n"
    "    return 0;\n"
    "}\n"
)

DEFAULT_PY_STARTER = (
    "import sys\n\n"
    "def main():\n"
    "    data = sys.stdin.read().split()\n"
    "    # 在这里写你的代码\n\n"
    "if __name__ == '__main__':\n"
    "    main()\n"
)


def _public_prompt_spec(eval_spec: dict[str, Any]) -> dict[str, Any]:
    return {
        "scenario": eval_spec.get("scenario", ""),
        "constraints": eval_spec.get("constraints", []),
        "sample_inputs": eval_spec.get("sample_inputs", []),
        "rubric": [
            {
                "dimension": r.get("dimension", ""),
                "max_score": int(r.get("max_score", 20)),
                "criteria": r.get("criteria", ""),
            }
            for r in (eval_spec.get("rubric") or [])
        ],
        "starter_system_prompt": eval_spec.get("starter_system_prompt", ""),
        "starter_user_prompt": eval_spec.get("starter_user_prompt", "{{input}}"),
    }


async def _get_or_cache_problem_meta(
    db: AsyncSession, tenant_id: str, problem: Problem
) -> dict[str, Any]:
    cache_key = f"problem_meta:{tenant_id}:{problem.id}"
    meta = await cache.get_json(cache_key)
    if meta is not None and "audit_status" in meta:
        if needs_legacy_html_cleanup(meta.get("content_md")):
            meta = dict(meta)
            meta["content_md"] = normalize_legacy_html_md(meta.get("content_md"))
            if not meta.get("samples") and meta["content_md"]:
                meta["samples"] = extract_samples_from_md(meta["content_md"])
        return meta

    eval_spec = problem.eval_spec or {}
    starter = dict(problem.starter_code or {})
    if problem.kind == "oi_code":
        starter.setdefault("cpp17", DEFAULT_CPP_STARTER)
        starter.setdefault("python3", DEFAULT_PY_STARTER)

    clean_content_md = (
        normalize_legacy_html_md(problem.content_md)
        if needs_legacy_html_cleanup(problem.content_md)
        else (problem.content_md or "")
    )
    clean_samples = list(problem.samples or [])
    if not clean_samples and clean_content_md:
        clean_samples = extract_samples_from_md(clean_content_md)

    links = (
        await db.execute(
            select(ProblemKnowledgeNode)
            .options(joinedload(ProblemKnowledgeNode.node))
            .where(ProblemKnowledgeNode.problem_id == problem.id)
        )
    ).scalars().all()
    sols = (
        await db.execute(
            select(ProblemSolution)
            .where(ProblemSolution.problem_id == problem.id)
            .order_by(ProblemSolution.sort_order)
        )
    ).scalars().all()

    meta = {
        "id": problem.id,
        "slug": problem.slug,
        "pid": problem.pid,
        "title": problem.title,
        "competition": problem.competition,
        "kind": problem.kind,
        "difficulty": problem.difficulty,
        "difficulty_rating": int(problem.difficulty_rating or 1000),
        "cognitive_level": problem.cognitive_level or "T2",
        "source_series": problem.source_series or "original",
        "quality_tier": problem.quality_tier or "A",
        "usage_pools": problem.usage_pools or ["practice_pool"],
        "is_exam_reserved": "exam_reserved" in (problem.usage_pools or []),
        "copyright_status": problem.copyright_status or "clean",
        "audit_status": problem.audit_status or "unreviewed",
        "audit_notes": problem.audit_notes or "",
        "audited_at": problem.audited_at.isoformat() if problem.audited_at else None,
        "is_archived": bool(problem.is_archived),
        "dimension_weights": normalize_dimension_weights(problem.dimension_weights),
        "track_code": problem.track.code if problem.track else "",
        "node_id": problem.node_id,
        "node_title": problem.node.title if problem.node else "",
        "node_links": [
            {
                "node_id": lnk.node_id,
                "code": lnk.node.code if lnk.node else "",
                "title": lnk.node.title if lnk.node else "",
                "is_primary": lnk.is_primary,
                "role": lnk.role,
                "weight": lnk.weight,
            }
            for lnk in links
        ],
        "content_md": clean_content_md,
        "tags": problem.tags or [],
        "time_limit_ms": problem.time_limit_ms,
        "memory_limit_mb": problem.memory_limit_mb,
        "samples": clean_samples,
        "languages": ["cpp17", "cpp20", "cpp14", "python3"] if problem.kind == "oi_code" else [],
        "starter_code": starter,
        "objective_schema": (
            public_objective_schema(eval_spec)
            if problem.kind in ("oi_objective", "llm_objective")
            else None
        ),
        "prompt_spec": _public_prompt_spec(eval_spec) if problem.kind == "llm_prompt" else None,
        "_solutions_full": [
            {
                "id": s.id,
                "approach_name": s.approach_name,
                "time_complexity": s.time_complexity,
                "space_complexity": s.space_complexity,
                "target_stage": s.target_stage,
                "required_node_ids": s.required_node_ids or [],
                "six_part_analysis": normalize_six_part_analysis(s.six_part_analysis),
                "std_code": s.std_code,
                "is_verified": s.is_verified,
            }
            for s in sols
        ],
    }
    await cache.set_json(cache_key, meta, ttl=300)
    return meta


def _filter_solutions_for_user(
    full_sols: list[dict[str, Any]], *, can_view_std: bool
) -> list[dict[str, Any]]:
    if can_view_std:
        return full_sols
    return [
        {
            "id": s["id"],
            "approach_name": s["approach_name"],
            "time_complexity": s["time_complexity"],
            "space_complexity": s["space_complexity"],
            "target_stage": s["target_stage"],
            "required_node_ids": s["required_node_ids"],
            "is_verified": s["is_verified"],
        }
        for s in full_sols
    ]


async def serialize_problem_detail(
    db: AsyncSession, user: User, problem: Problem
) -> dict[str, Any]:
    results = await serialize_problems_detail_batch(db, user, [problem])
    return results[0]


async def serialize_problems_detail_batch(
    db: AsyncSession,
    user: User,
    problems: list[Problem],
    *,
    hide_solutions: bool = False,
) -> list[dict[str, Any]]:
    """Batch-serialize multiple problem details with ONE SQL aggregation query (ZERO N+1)."""
    if not problems:
        return []
    prob_ids = [p.id for p in problems]
    agg_rows = (
        await db.execute(
            select(
                Submission.problem_id,
                func.count(Submission.id),
                func.max(Submission.score),
                func.max(Submission.max_score),
            )
            .where(Submission.user_id == user.id, Submission.problem_id.in_(prob_ids), judged_attempt())
            .group_by(Submission.problem_id)
        )
    ).all()
    stats_map: dict[str, tuple[int, int, int]] = {
        pid: (int(cnt or 0), int(bs or 0), int(ms or 100))
        for pid, cnt, bs, ms in agg_rows
    }

    is_staff = user.role in ("coach", "content_author", "super_admin")
    exam_locked = False
    if not is_staff and not hide_solutions:
        exam_locked, _ = await is_user_exam_locked(db, user)

    output: list[dict[str, Any]] = []
    for p in problems:
        meta = dict(await _get_or_cache_problem_meta(db, user.tenant_id, p))
        full_sols = meta.pop("_solutions_full", [])
        attempts, best_s, max_s = stats_map.get(p.id, (0, 0, 100))
        solved = attempts > 0 and max_s > 0 and best_s >= (max_s if p.competition == "oi" else int(max_s * 0.8))
        is_example = "example" in (meta.get("usage_pools") or [])
        can_view = (
            is_staff
            or (
                not hide_solutions
                and not exam_locked
                and (solved or attempts >= 1 or is_example)
            )
        )
        meta["solutions"] = _filter_solutions_for_user(full_sols, can_view_std=can_view)
        output.append({**meta, "user_status": {"solved": solved, "best_score": best_s, "attempts": attempts}})
    return output


def serialize_submission(
    sub: Submission,
    problem_title: str = "",
    mastery_delta: int = 0,
    added_to_mistakes: bool = False,
    rating_delta: int = 0,
    new_oi_rating: int | None = None,
    needs_reflection: bool = False,
) -> dict[str, Any]:
    raw_code = str((sub.payload or {}).get("code") or "")
    friendly_err = (
        translate_cpp_error(
            verdict=sub.verdict,
            compile_output=sub.compile_output or "",
            stderr=str((sub.details or {}).get("stderr") or ""),
            code=raw_code,
            language=sub.language or "cpp17",
        )
        if sub.kind == "oi_code"
        else None
    )
    out = {
        "id": sub.id,
        "problem_id": sub.problem_id,
        "problem_title": problem_title or (sub.problem.title if sub.problem else ""),
        "kind": sub.kind,
        "language": sub.language,
        "status": sub.status,
        "verdict": sub.verdict,
        "score": sub.score,
        "max_score": sub.max_score,
        "time_ms": sub.time_ms,
        "memory_kb": sub.memory_kb,
        "compile_output": sub.compile_output,
        "friendly_error": friendly_err,
        "details": sub.details or {},
        "coach_comment": sub.coach_comment,
        "mastery_delta": mastery_delta,
        "added_to_mistakes": added_to_mistakes,
        "rating_delta": rating_delta,
        "needs_reflection": needs_reflection,
        "created_at": sub.created_at.isoformat(),
    }
    if new_oi_rating is not None:
        out["new_oi_rating"] = new_oi_rating
    if (sub.details or {}).get("learning"):
        out["learning"] = sub.details["learning"]
    return out


async def execute_problem_submission(
    db: AsyncSession,
    *,
    user: User,
    problem: Problem,
    payload: SubmitProblemRequest,
    exam_attempt_id: str | None = None,
    placement: bool = False,
) -> tuple[Submission, int, bool, int, bool]:
    sub = Submission(
        tenant_id=user.tenant_id,
        user_id=user.id,
        problem_id=problem.id,
        exam_attempt_id=exam_attempt_id,
        kind=problem.kind,
        language=payload.language,
        payload=payload.model_dump(exclude_none=True),
        status="judging",
        verdict="PENDING",
    )
    db.add(sub)
    await db.flush()

    if problem.kind in ("oi_objective", "llm_objective"):
        res = grade_objective(problem.eval_spec or {}, payload.answers or {})
        sub.verdict = res["verdict"]
        sub.score = int(res["score"])
        sub.max_score = int(res["max_score"])
        sub.details = res["details"]
        sub.status = "completed"

    elif problem.kind == "oi_code":
        if not payload.code or not payload.code.strip():
            raise AppError(422, "提交代码不能为空", "VALIDATION_ERROR")
        lang = payload.language or "cpp17"
        sub.language = lang
        eval_spec = problem.eval_spec or {}
        res = await judge_client.judge_submission(
            submission_id=sub.id,
            language=lang,
            code=payload.code,
            time_limit_ms=problem.time_limit_ms,
            memory_limit_mb=problem.memory_limit_mb,
            testdata_dir=problem.testdata_path,
            config_yaml=problem.config_yaml,
            testcases=eval_spec.get("testcases") or None,
        )
        sub.verdict = str(res.get("verdict", "SE"))
        sub.score = int(res.get("score", 0))
        sub.max_score = int(res.get("max_score", 100) or 0)
        sub.time_ms = int(res.get("time_ms", 0))
        sub.memory_kb = int(res.get("memory_kb", 0))
        sub.compile_output = str(res.get("compile_output", ""))
        sub.details = {
            "subtasks": res.get("subtasks") or [],
            "cases": res.get("cases") or res.get("testcases") or [],
            "summary": f"{sub.verdict} · {sub.score}/{sub.max_score} 分 ({sub.time_ms}ms)",
        }
        sub.status = "completed"

    elif problem.kind == "llm_prompt":
        sys_p = (payload.system_prompt or "").strip()
        usr_p = (payload.user_prompt or "").strip()
        if not sys_p and not usr_p:
            raise AppError(422, "System Prompt 与 User Prompt 不能同时为空", "VALIDATION_ERROR")
        res = await evaluate_prompt_submission(
            db,
            user=user,
            problem=problem,
            system_prompt=sys_p,
            user_prompt=usr_p,
        )
        sub.verdict = res["verdict"]
        sub.score = int(res["score"])
        sub.max_score = int(res["max_score"])
        sub.details = res["details"]
        sub.status = "completed"

    else:
        raise AppError(400, f"暂不支持的题目类型: {problem.kind}", "VALIDATION_ERROR")

    if placement:
        sub.details = {**sub.details, "learning": {
            "kind": "placement", "independent": False, "message": "这次只用来选择起点。"
        }}
        await db.flush()
        return sub, 0, False, 0, False

    mastery_delta, added_to_mistakes, rating_delta, needs_reflection = await update_mastery_on_submission(
        db,
        user=user,
        problem=problem,
        score=sub.score,
        max_score=sub.max_score,
        verdict=sub.verdict,
        details=sub.details,
        submission_id=sub.id,
        review_mistake_id=getattr(payload, "review_mistake_id", None),
    )
    return sub, mastery_delta, added_to_mistakes, rating_delta, needs_reflection


@router.get("/problems")
async def list_problems(
    competition: str | None = Query(default=None, pattern="^(oi|llm)$"),
    track_code: str | None = Query(default=None),
    node_id: str | None = Query(default=None),
    kind: str | None = Query(default=None),
    difficulty: int | None = Query(default=None, ge=1, le=5),
    source_series: str | None = Query(default=None),
    quality_tier: str | None = Query(default=None, pattern="^(S|A|B)$"),
    cognitive_level: str | None = Query(default=None, pattern="^(T1|T2|T3|T4)$"),
    min_rating: int | None = Query(default=None, ge=0, le=4000),
    max_rating: int | None = Query(default=None, ge=0, le=4000),
    usage_pool: str | None = Query(default=None),
    role: str | None = Query(default=None, pattern="^(example|practice)$"),
    copyright_status: str | None = Query(default=None, pattern="^(clean|review_required)$"),
    include_review_required: bool = Query(default=False),
    include_archived: bool = Query(default=False),
    q: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """High-performance paginated problem list (lean column projection, clean authoritative sorting)."""
    is_staff = user.role in ("coach", "content_author", "super_admin")
    filters = [Problem.tenant_id == user.tenant_id]

    if not is_staff or not include_archived:
        filters.append(Problem.is_archived.is_(False))

    if competition:
        filters.append(Problem.competition == competition)
    # Strict copyright quarantine: students ALWAYS see clean problems only!
    if not is_staff:
        filters.append(or_(Problem.competition != "oi", and_(*student_practice_filters())))
        filters.append(Problem.copyright_status == "clean")
        filters.append(~cast(Problem.usage_pools, String).ilike('%"exam_reserved"%'))
    elif copyright_status:
        filters.append(Problem.copyright_status == copyright_status)
    elif not include_review_required:
        filters.append(Problem.copyright_status == "clean")

    if usage_pool:
        clean_pool = usage_pool.strip().replace('"', "").replace("%", "")
        if clean_pool:
            filters.append(cast(Problem.usage_pools, String).ilike(f'%"{clean_pool}"%'))

    if not is_staff and role == "practice":
        # An example can also carry secondary skill tags marked "practice".
        # Only a distinct practice problem belongs in an independent task list.
        filters.append(or_(
            Problem.competition != "oi",
            and_(~cast(Problem.usage_pools, String).ilike('%"example"%'),
                 ~Problem.node_links.any(ProblemKnowledgeNode.role == "example")),
        ))
    if role:
        role_stmt = select(ProblemKnowledgeNode.problem_id).where(
            ProblemKnowledgeNode.tenant_id == user.tenant_id,
            ProblemKnowledgeNode.role == role,
        )
        if node_id:
            role_stmt = role_stmt.where(ProblemKnowledgeNode.node_id == node_id)
        role_pids = (await db.execute(role_stmt)).scalars().all()
        if not role_pids:
            return {"items": [], "total": 0, "page": page, "page_size": page_size}
        filters.append(Problem.id.in_(role_pids))

    if track_code:
        track = (
            await db.execute(
                select(Track.id).where(Track.tenant_id == user.tenant_id, Track.code == track_code)
            )
        ).scalar_one_or_none()
        if track is None:
            return {"items": [], "total": 0, "page": page, "page_size": page_size}
        gtn_nids = (
            await db.execute(select(GoalTrackNode.node_id).where(GoalTrackNode.track_id == track))
        ).scalars().all()
        if gtn_nids:
            filters.append(or_(Problem.track_id == track, Problem.node_id.in_(gtn_nids)))
        else:
            filters.append(Problem.track_id == track)

    if node_id:
        pkn_pids = (
            await db.execute(
                select(ProblemKnowledgeNode.problem_id).where(
                    ProblemKnowledgeNode.tenant_id == user.tenant_id,
                    ProblemKnowledgeNode.node_id == node_id,
                )
            )
        ).scalars().all()
        if pkn_pids:
            filters.append(or_(Problem.node_id == node_id, Problem.id.in_(pkn_pids)))
        else:
            filters.append(Problem.node_id == node_id)

    if kind:
        filters.append(Problem.kind == kind)
    if difficulty:
        filters.append(Problem.difficulty == difficulty)
    if source_series:
        filters.append(func.lower(Problem.source_series) == source_series.strip().lower())
    if quality_tier:
        filters.append(Problem.quality_tier == quality_tier)
    if cognitive_level:
        filters.append(Problem.cognitive_level == cognitive_level)
    if min_rating is not None:
        filters.append(Problem.difficulty_rating >= min_rating)
    if max_rating is not None:
        filters.append(Problem.difficulty_rating <= max_rating)
    if q and q.strip():
        like = f"%{q.strip()}%"
        filters.append(or_(Problem.title.ilike(like), Problem.pid.ilike(like), Problem.slug.ilike(like)))

    # Lean projection avoids pulling huge content_md / eval_spec blobs across thousands of rows!
    base_cols = (
        Problem.id,
        Problem.slug,
        Problem.pid,
        Problem.title,
        Problem.competition,
        Problem.kind,
        Problem.difficulty,
        Problem.difficulty_rating,
        Problem.cognitive_level,
        Problem.source_series,
        Problem.quality_tier,
        Problem.usage_pools,
        Problem.copyright_status,
        Problem.audit_status,
        Problem.is_archived,
        Problem.dimension_weights,
        Problem.node_id,
        Problem.tags,
        Track.code.label("track_code"),
        KnowledgeNode.title.label("node_title"),
    )

    total = int((await db.execute(select(func.count(Problem.id)).where(*filters))).scalar() or 0)
    rows = (
        await db.execute(
            select(*base_cols)
            .join(Track, Track.id == Problem.track_id)
            .join(KnowledgeNode, KnowledgeNode.id == Problem.node_id)
            .where(*filters)
            .order_by(
                quality_tier_sort_expr(),
                source_series_sort_expr(),
                Problem.difficulty_rating.asc(),
                Problem.pid,
            )
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()

    prob_ids = [r.id for r in rows]
    best_map: dict[str, tuple[int, int]] = {}
    sol_counts: dict[str, int] = {}
    node_ids_map: dict[str, list[str]] = defaultdict(list)

    if prob_ids:
        sub_rows = (
            await db.execute(
                select(
                    Submission.problem_id,
                    func.max(Submission.score),
                    func.max(Submission.max_score),
                )
                .where(Submission.user_id == user.id, Submission.problem_id.in_(prob_ids), judged_attempt())
                .group_by(Submission.problem_id)
            )
        ).all()
        best_map = {pid: (int(bs or 0), int(ms or 100)) for pid, bs, ms in sub_rows}

        sc_rows = (
            await db.execute(
                select(ProblemSolution.problem_id, func.count(ProblemSolution.id))
                .where(ProblemSolution.problem_id.in_(prob_ids))
                .group_by(ProblemSolution.problem_id)
            )
        ).all()
        sol_counts = {pid: int(cnt) for pid, cnt in sc_rows}

        pkn_rows = (
            await db.execute(
                select(ProblemKnowledgeNode.problem_id, ProblemKnowledgeNode.node_id).where(
                    ProblemKnowledgeNode.problem_id.in_(prob_ids)
                )
            )
        ).all()
        for pid, nid in pkn_rows:
            node_ids_map[pid].append(nid)

    return {
        "items": [
            {
                "id": r.id,
                "slug": r.slug,
                "pid": r.pid,
                "title": r.title,
                "competition": r.competition,
                "kind": r.kind,
                "difficulty": r.difficulty,
                "difficulty_rating": int(r.difficulty_rating or 1000),
                "cognitive_level": r.cognitive_level or "T2",
                "source_series": r.source_series or "original",
                "quality_tier": r.quality_tier or "A",
                "usage_pools": r.usage_pools or ["practice_pool"],
                "is_exam_reserved": "exam_reserved" in (r.usage_pools or []),
                "copyright_status": r.copyright_status or "clean",
                "audit_status": r.audit_status or "unreviewed",
                "is_archived": bool(r.is_archived),
                "dimension_weights": normalize_dimension_weights(r.dimension_weights),
                "track_code": r.track_code,
                "node_id": r.node_id,
                "node_title": r.node_title,
                "node_ids": node_ids_map.get(r.id) or [r.node_id],
                "tags": r.tags or [],
                "solution_count": sol_counts.get(r.id, 0),
                "solved": (
                    r.id in best_map
                    and best_map[r.id][1] > 0
                    and best_map[r.id][0] >= (best_map[r.id][1] if r.competition == "oi" else int(best_map[r.id][1] * 0.8))
                ),
                "best_score": best_map[r.id][0] if r.id in best_map else 0,
            }
            for r in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


async def _ensure_student_problem(
    db: AsyncSession, user: User, problem: Problem, *, run_only: bool = False,
) -> None:
    if user.role != "student" or problem.competition != "oi":
        return
    eligible = await db.scalar(
        select(Problem.id).where(Problem.id == problem.id, *student_practice_filters(include_reserved=True))
    )
    if not eligible:
        raise AppError(404, "这道题暂时不能练习，请换一道题。", "NOT_FOUND")
    if not any(str(item).lower() == "exam_reserved" for item in (problem.usage_pools or [])):
        return
    # The mock exam also uses the run endpoint for self-tests, without displaying a solution.
    if run_only:
        active_papers = await db.scalars(
            select(Exam.problem_ids)
            .join(ExamAttempt, Exam.id == ExamAttempt.exam_id)
            .where(
                ExamAttempt.user_id == user.id, ExamAttempt.tenant_id == user.tenant_id,
                ExamAttempt.status == "in_progress", ExamAttempt.ends_at > datetime.now(timezone.utc),
            )
        )
        if any(problem.id in (ids or []) for ids in active_papers):
            return
    # A student may revisit a reserved item only as feedback on their own completed paper.
    reports = await db.scalars(select(ExamAttempt.report).where(
        ExamAttempt.tenant_id == user.tenant_id, ExamAttempt.user_id == user.id,
        ExamAttempt.status == "submitted",
    ))
    if not any(
        item.get("problem_id") == problem.id
        for report in reports for item in ((report or {}).get("item_results") or [])
    ):
        raise AppError(404, "这道题暂时不能练习，请换一道题。", "NOT_FOUND")
    await ensure_not_exam_locked(db, user)


@router.post("/problems/{problem_id}/view-solution")
async def mark_solution_viewed(
    problem_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, bool]:
    """Record actual viewing, not background detail prefetch, as help for the next submission."""
    if user.role != "student":
        return {"ok": True}
    await ensure_not_exam_locked(db, user)
    sub = await db.scalar(
        select(Submission)
        .join(Problem, Problem.id == Submission.problem_id)
        .where(
            Submission.user_id == user.id, Submission.tenant_id == user.tenant_id,
            judged_attempt(), Problem.competition == "oi", Problem.tenant_id == user.tenant_id,
            or_(Problem.id == problem_id, Problem.slug == problem_id),
        )
        .order_by(Submission.created_at.desc()).limit(1)
    )
    if sub and not (sub.details or {}).get("solution_viewed"):
        sub.details = {**(sub.details or {}), "solution_viewed": True}
        await db.commit()
    return {"ok": True}


@router.get("/problems/{problem_id}")
async def get_problem(
    problem_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    problem = (
        await db.execute(
            select(Problem)
            .options(joinedload(Problem.track), joinedload(Problem.node), selectinload(Problem.solutions))
            .where(
                Problem.tenant_id == user.tenant_id,
                or_(Problem.id == problem_id, Problem.slug == problem_id),
            )
        )
    ).scalar_one_or_none()
    if problem is None:
        raise AppError(404, "未找到该题目", "NOT_FOUND")
    await _ensure_student_problem(db, user, problem)
    if user.role == "student" and (problem.copyright_status != "clean" or problem.is_archived):
        raise AppError(404, "未找到该题目", "NOT_FOUND")
    return await serialize_problem_detail(db, user, problem)


@router.post("/problems/{problem_id}/run")
async def run_problem_dry(
    problem_id: str,
    payload: RunProblemRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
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
    await _ensure_student_problem(db, user, problem, run_only=True)

    if problem.kind == "oi_code":
        if not payload.code or not payload.code.strip():
            raise AppError(422, "运行代码不能为空", "VALIDATION_ERROR")
        lang = payload.language or "cpp17"
        res = await judge_client.run_code(
            language=lang,
            code=payload.code,
            stdin=payload.stdin,
            time_limit_ms=problem.time_limit_ms,
            memory_limit_mb=problem.memory_limit_mb,
            debug_asan=bool(payload.debug_asan),
        )
        res["friendly_error"] = translate_cpp_error(
            verdict=str(res.get("status") or ""),
            compile_output=str(res.get("compile_output") or ""),
            stderr=str(res.get("stderr") or ""),
            code=payload.code,
            language=lang,
        )
        return res

    if problem.kind == "llm_prompt":
        res = await run_prompt_preview(
            db,
            user=user,
            problem=problem,
            system_prompt=payload.system_prompt or "",
            user_prompt=payload.user_prompt or "",
            test_input=payload.test_input,
        )
        await db.commit()
        return res

    raise AppError(400, "该题型不支持试运行，请直接提交", "VALIDATION_ERROR")


@router.post("/problems/{problem_id}/stress-test")
async def stress_test_problem(
    problem_id: str,
    payload: StressTestRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """V7 Online OI Stress Tester (对拍器): brute vs solution vs generator, up to 30 rounds / 12s cap. Blocked during active exams."""
    await ensure_not_exam_locked(db, user)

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
    await _ensure_student_problem(db, user, problem)
    if user.role == "student" and (problem.copyright_status != "clean" or problem.is_archived):
        raise AppError(404, "未找到该题目", "NOT_FOUND")
    if problem.kind != "oi_code":
        raise AppError(400, "仅 C++/Python OI 编程题支持在线对拍", "VALIDATION_ERROR")

    res = await judge_client.stress_test(
        brute_code=payload.brute_code,
        sol_code=payload.sol_code,
        gen_code=payload.gen_code,
        gen_lang=payload.gen_lang,
        rounds=payload.rounds,
        language=payload.language or "cpp17",
        time_limit_ms=min(int(problem.time_limit_ms or 1000), 1500),
        memory_limit_mb=min(int(problem.memory_limit_mb or 256), 512),
    )
    st = str(res.get("status") or "")
    res["matched"] = st == "MATCHED"
    res["round"] = res.get("failed_round")
    res["input"] = res.get("failing_input") or ""
    if st in ("CE_BRUTE", "CE_SOL", "CE_GEN"):
        code_ref = (
            payload.brute_code
            if st == "CE_BRUTE"
            else (payload.sol_code if st == "CE_SOL" else payload.gen_code)
        )
        lang_ref = payload.gen_lang if st == "CE_GEN" else (payload.language or "cpp17")
        res["friendly_error"] = translate_cpp_error(
            verdict="CE",
            compile_output=str(res.get("compile_output") or ""),
            stderr="",
            code=code_ref,
            language=lang_ref,
        )
    return res


@router.post("/problems/{problem_id}/submit")
async def submit_problem(
    problem_id: str,
    payload: PracticeSubmitRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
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
    await _ensure_student_problem(db, user, problem)

    sub, mastery_delta, added_to_mistakes, rating_delta, needs_reflection = await execute_problem_submission(
        db, user=user, problem=problem, payload=payload
    )
    if problem.competition == "oi" and user.role == "student":
        await record_answer_check(db, sub)
    await db.commit()
    await db.refresh(sub)

    result = serialize_submission(
        sub,
        problem.title,
        mastery_delta,
        added_to_mistakes,
        rating_delta=rating_delta,
        new_oi_rating=int(user.oi_rating or 800),
        needs_reflection=needs_reflection,
    )

    # V3 positive feedback: live node mastery, AC streak & next unlocked node
    node_m = (
        await db.execute(
            select(UserMastery.mastery_score).where(
                UserMastery.user_id == user.id, UserMastery.node_id == problem.node_id
            )
        )
    ).scalar_one_or_none()
    new_node_mastery = round(float(node_m or 0.0), 1)
    recent_verdicts = (
        await db.execute(
            select(Submission.verdict)
            .where(Submission.user_id == user.id, Submission.tenant_id == user.tenant_id)
            .order_by(Submission.created_at.desc())
            .limit(15)
        )
    ).scalars().all()
    ac_streak = 0
    for v in recent_verdicts:
        if v in ("AC", "PASS"):
            ac_streak += 1
        else:
            break

    next_node_info = None
    if problem.competition == "oi" and new_node_mastery >= 80:
        from app.services.v3_helpers import build_curriculum_68
        curriculum = await build_curriculum_68(db, tenant_id=user.tenant_id, user=user)
        nodes = [n for phase in curriculum["phases"] for n in phase["nodes"]]
        current = next((i for i, node in enumerate(nodes) if node["id"] == problem.node_id), None)
        if current is not None:
            next_node = next((n for n in nodes[current + 1:] if n["unlocked"] and not n["exempt"]
                              and n["status"] != "mastered" and not n["independent"]), None)
            if next_node:
                next_node_info = {key: next_node[key] for key in ("id", "code", "title", "lesson_id")}

    result["new_node_mastery"] = new_node_mastery
    result["node_mastered_now"] = new_node_mastery >= 80.0 and (
        problem.competition != "oi" or (result.get("learning") or {}).get("kind") == "mastered"
    )
    result["ac_streak"] = ac_streak
    result["next_node"] = next_node_info

    await ws_manager.broadcast(sub.id, {"type": "result", "submission": result})
    return result


@router.get("/submissions")
async def list_submissions(
    problem_id: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = (
        select(Submission)
        .options(joinedload(Submission.problem))
        .where(Submission.tenant_id == user.tenant_id, Submission.user_id == user.id)
        .order_by(Submission.created_at.desc())
        .limit(limit)
    )
    if problem_id:
        stmt = stmt.where(Submission.problem_id == problem_id)
    subs = (await db.execute(stmt)).scalars().all()
    return [
        {
            "id": s.id,
            "problem_id": s.problem_id,
            "problem_title": s.problem.title if s.problem else "",
            "kind": s.kind,
            "language": s.language,
            "status": s.status,
            "verdict": s.verdict,
            "score": s.score,
            "max_score": s.max_score,
            "time_ms": s.time_ms,
            "memory_kb": s.memory_kb,
            "created_at": s.created_at.isoformat(),
        }
        for s in subs
    ]


@router.get("/submissions/{submission_id}")
async def get_submission(
    submission_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = (
        select(Submission)
        .options(joinedload(Submission.problem))
        .where(Submission.id == submission_id, Submission.tenant_id == user.tenant_id)
    )
    if user.role == "student":
        stmt = stmt.where(Submission.user_id == user.id)
    sub = (await db.execute(stmt)).scalar_one_or_none()
    if sub is None:
        raise AppError(404, "未找到该提交记录", "NOT_FOUND")
    return serialize_submission(sub)
