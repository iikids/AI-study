from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.cache import cache
from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import get_current_user
from app.models.entities import Problem, Submission, Track, User
from app.schemas.api import RunProblemRequest, SubmitProblemRequest
from app.services.adaptive_engine import update_mastery_on_submission
from app.services.hydro_parser import grade_objective, public_objective_schema
from app.services.judge_client import judge_client
from app.services.llm_evaluator import evaluate_prompt_submission, run_prompt_preview
from app.services.ws_manager import ws_manager

router = APIRouter(tags=["problems"])

DEFAULT_CPP_STARTER = (
    "#include <iostream>\n"
    "#include <vector>\n"
    "#include <algorithm>\n"
    "using namespace std;\n\n"
    "int main() {\n"
    "    ios::sync_with_stdio(false);\n"
    "    cin.tie(nullptr);\n"
    "    // TODO: write your solution\n"
    "    return 0;\n"
    "}\n"
)

DEFAULT_PY_STARTER = (
    "import sys\n\n"
    "def main():\n"
    "    data = sys.stdin.read().split()\n"
    "    # TODO: write your solution\n\n"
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


async def _get_or_cache_problem_meta(tenant_id: str, problem: Problem) -> dict[str, Any]:
    cache_key = f"problem_meta:{tenant_id}:{problem.id}"
    meta = await cache.get_json(cache_key)
    if meta is not None:
        return meta

    eval_spec = problem.eval_spec or {}
    starter = dict(problem.starter_code or {})
    if problem.kind == "oi_code":
        starter.setdefault("cpp17", DEFAULT_CPP_STARTER)
        starter.setdefault("python3", DEFAULT_PY_STARTER)

    meta = {
        "id": problem.id,
        "slug": problem.slug,
        "pid": problem.pid,
        "title": problem.title,
        "competition": problem.competition,
        "kind": problem.kind,
        "difficulty": problem.difficulty,
        "track_code": problem.track.code if problem.track else "",
        "node_id": problem.node_id,
        "node_title": problem.node.title if problem.node else "",
        "content_md": problem.content_md,
        "tags": problem.tags or [],
        "time_limit_ms": problem.time_limit_ms,
        "memory_limit_mb": problem.memory_limit_mb,
        "samples": problem.samples or [],
        "languages": ["cpp17", "cpp20", "cpp14", "python3"] if problem.kind == "oi_code" else [],
        "starter_code": starter,
        "objective_schema": (
            public_objective_schema(eval_spec)
            if problem.kind in ("oi_objective", "llm_objective")
            else None
        ),
        "prompt_spec": _public_prompt_spec(eval_spec) if problem.kind == "llm_prompt" else None,
    }
    await cache.set_json(cache_key, meta, ttl=300)
    return meta


async def serialize_problem_detail(
    db: AsyncSession, user: User, problem: Problem
) -> dict[str, Any]:
    results = await serialize_problems_detail_batch(db, user, [problem])
    return results[0]


async def serialize_problems_detail_batch(
    db: AsyncSession, user: User, problems: list[Problem]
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
            .where(Submission.user_id == user.id, Submission.problem_id.in_(prob_ids))
            .group_by(Submission.problem_id)
        )
    ).all()
    stats_map: dict[str, tuple[int, int, int]] = {
        pid: (int(cnt or 0), int(bs or 0), int(ms or 100))
        for pid, cnt, bs, ms in agg_rows
    }

    output: list[dict[str, Any]] = []
    for p in problems:
        meta = await _get_or_cache_problem_meta(user.tenant_id, p)
        attempts, best_s, max_s = stats_map.get(p.id, (0, 0, 100))
        solved = attempts > 0 and max_s > 0 and best_s >= int(max_s * 0.8)
        output.append({**meta, "user_status": {"solved": solved, "best_score": best_s, "attempts": attempts}})
    return output


def serialize_submission(sub: Submission, problem_title: str = "", mastery_delta: int = 0, added_to_mistakes: bool = False) -> dict[str, Any]:
    return {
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
        "details": sub.details or {},
        "coach_comment": sub.coach_comment,
        "mastery_delta": mastery_delta,
        "added_to_mistakes": added_to_mistakes,
        "created_at": sub.created_at.isoformat(),
    }


async def execute_problem_submission(
    db: AsyncSession,
    *,
    user: User,
    problem: Problem,
    payload: SubmitProblemRequest,
    exam_attempt_id: str | None = None,
) -> tuple[Submission, int, bool]:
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
        sub.max_score = int(res.get("max_score", 100))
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

    mastery_delta, added_to_mistakes = await update_mastery_on_submission(
        db,
        user=user,
        problem=problem,
        score=sub.score,
        max_score=sub.max_score,
        verdict=sub.verdict,
        details=sub.details,
        submission_id=sub.id,
    )
    return sub, mastery_delta, added_to_mistakes


@router.get("/problems")
async def list_problems(
    competition: str | None = Query(default=None, pattern="^(oi|llm)$"),
    track_code: str | None = Query(default=None),
    node_id: str | None = Query(default=None),
    kind: str | None = Query(default=None),
    difficulty: int | None = Query(default=None, ge=1, le=5),
    q: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = (
        select(Problem)
        .options(joinedload(Problem.track), joinedload(Problem.node))
        .where(Problem.tenant_id == user.tenant_id)
    )
    count_stmt = select(func.count(Problem.id)).where(Problem.tenant_id == user.tenant_id)

    if competition:
        stmt = stmt.where(Problem.competition == competition)
        count_stmt = count_stmt.where(Problem.competition == competition)
    if track_code:
        track = (
            await db.execute(
                select(Track.id).where(Track.tenant_id == user.tenant_id, Track.code == track_code)
            )
        ).scalar_one_or_none()
        if track is None:
            return {"items": [], "total": 0, "page": page, "page_size": page_size}
        stmt = stmt.where(Problem.track_id == track)
        count_stmt = count_stmt.where(Problem.track_id == track)
    if node_id:
        stmt = stmt.where(Problem.node_id == node_id)
        count_stmt = count_stmt.where(Problem.node_id == node_id)
    if kind:
        stmt = stmt.where(Problem.kind == kind)
        count_stmt = count_stmt.where(Problem.kind == kind)
    if difficulty:
        stmt = stmt.where(Problem.difficulty == difficulty)
        count_stmt = count_stmt.where(Problem.difficulty == difficulty)
    if q and q.strip():
        like = f"%{q.strip()}%"
        cond = or_(Problem.title.ilike(like), Problem.pid.ilike(like), Problem.slug.ilike(like))
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)

    total = int((await db.execute(count_stmt)).scalar() or 0)
    problems = (
        await db.execute(
            stmt.order_by(Problem.difficulty, Problem.pid)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()

    prob_ids = [p.id for p in problems]
    best_map: dict[str, tuple[int, int]] = {}
    if prob_ids:
        sub_rows = (
            await db.execute(
                select(
                    Submission.problem_id,
                    func.max(Submission.score),
                    func.max(Submission.max_score),
                )
                .where(Submission.user_id == user.id, Submission.problem_id.in_(prob_ids))
                .group_by(Submission.problem_id)
            )
        ).all()
        best_map = {pid: (int(bs or 0), int(ms or 100)) for pid, bs, ms in sub_rows}

    return {
        "items": [
            {
                "id": p.id,
                "slug": p.slug,
                "pid": p.pid,
                "title": p.title,
                "competition": p.competition,
                "kind": p.kind,
                "difficulty": p.difficulty,
                "track_code": p.track.code if p.track else "",
                "node_id": p.node_id,
                "node_title": p.node.title if p.node else "",
                "tags": p.tags or [],
                "solved": (
                    p.id in best_map
                    and best_map[p.id][1] > 0
                    and best_map[p.id][0] >= int(best_map[p.id][1] * 0.8)
                ),
                "best_score": best_map[p.id][0] if p.id in best_map else 0,
            }
            for p in problems
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/problems/{problem_id}")
async def get_problem(
    problem_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    problem = (
        await db.execute(
            select(Problem)
            .options(joinedload(Problem.track), joinedload(Problem.node))
            .where(
                Problem.tenant_id == user.tenant_id,
                or_(Problem.id == problem_id, Problem.slug == problem_id),
            )
        )
    ).scalar_one_or_none()
    if problem is None:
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

    if problem.kind == "oi_code":
        if not payload.code or not payload.code.strip():
            raise AppError(422, "运行代码不能为空", "VALIDATION_ERROR")
        return await judge_client.run_code(
            language=payload.language or "cpp17",
            code=payload.code,
            stdin=payload.stdin,
            time_limit_ms=problem.time_limit_ms,
            memory_limit_mb=problem.memory_limit_mb,
        )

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


@router.post("/problems/{problem_id}/submit")
async def submit_problem(
    problem_id: str,
    payload: SubmitProblemRequest,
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

    sub, mastery_delta, added_to_mistakes = await execute_problem_submission(
        db, user=user, problem=problem, payload=payload
    )
    await db.commit()
    await db.refresh(sub)

    result = serialize_submission(sub, problem.title, mastery_delta, added_to_mistakes)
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
