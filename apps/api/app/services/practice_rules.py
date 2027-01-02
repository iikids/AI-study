"""Shared OI admission criteria. Tenant and requested node are supplied by the caller."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import String, and_, cast, func, or_, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.models.entities import (
    AISession,
    ClassQuestion,
    ClassMember,
    ClassRoom,
    ExampleAttempt,
    Lesson,
    LessonCompletion,
    MistakeReflection,
    User,
    UserMastery,
    UserNodeOverride,
    Problem,
    ProblemKnowledgeNode,
    Submission,
)
from app.services.problem_sources import VERIFIED_AUDIT_STATUSES


NON_ATTEMPT_VERDICTS = ("SE", "SYSTEM_ERROR", "PENDING", "JUDGING", "CANCELLED", "SKIPPED", "UNANSWERED")


def judged_attempt(model: type[Submission] | type[ExampleAttempt] = Submission):
    """Keep infrastructure failures in history but do not count them as answered questions."""
    return and_(model.verdict.notin_(NON_ATTEMPT_VERDICTS), model.max_score > 0)


def student_practice_filters(*, include_reserved: bool = False) -> list[Any]:
    # JSON indexing works on SQLite JSON and Postgres JSONB. An empty array cannot be graded.
    return [
        Problem.competition == "oi",
        Problem.is_archived.is_(False),
        Problem.copyright_status == "clean",
        Problem.audit_status.in_(VERIFIED_AUDIT_STATUSES),
        *([] if include_reserved else [~cast(Problem.usage_pools, String).ilike('%"exam_reserved"%')]),
        or_(
            and_(
                Problem.kind == "oi_code",
                or_(
                    func.trim(Problem.testdata_path) != "",
                    Problem.eval_spec["testcases"][0].as_string().is_not(None),
                ),
            ),
            and_(Problem.kind == "oi_objective", Problem.eval_spec["questions"][0].as_string().is_not(None)),
        ),
    ]


def has_teacher_reply():
    # A student follow-up changes the state back to waiting, but earlier guidance still counts.
    return or_(
        ClassQuestion.state != "waiting",
        func.replace(cast(ClassQuestion.messages, String), " ", "").like('%"role":"coach"%'),
    )


def unseen_practice_filters(user_id: str) -> list[Any]:
    """For an independent check exclude worked examples, previous tries and problem-specific help."""
    return [
        *student_practice_filters(),
        ~cast(Problem.usage_pools, String).ilike('%"example"%'),
        ~Problem.node_links.any(ProblemKnowledgeNode.role == "example"),
        ~select(ClassQuestion.id)
        .where(
            ClassQuestion.student_id == user_id,
            ClassQuestion.problem_id == Problem.id,
            has_teacher_reply(),
        )
        .exists(),
        ~select(Submission.id)
        .where(
            Submission.user_id == user_id,
            Submission.problem_id == Problem.id,
            or_(judged_attempt(), Submission.details["solution_viewed"].as_boolean().is_(True)),
        )
        .exists(),
        ~select(ExampleAttempt.id)
        .where(
            ExampleAttempt.user_id == user_id,
            ExampleAttempt.problem_id == Problem.id,
            judged_attempt(ExampleAttempt),
        )
        .exists(),
        ~select(AISession.id)
        .where(AISession.user_id == user_id, AISession.problem_id == Problem.id)
        .exists(),
    ]


async def record_answer_check(db: AsyncSession, sub: Submission) -> None:
    """Finish the assigned follow-up, without mixing in another student's submission."""
    info = (sub.details or {}).get("learning")
    if not info or info["kind"] == "unverified":
        return
    checks = (
        await db.scalars(
            select(ClassQuestion)
            .join(ClassRoom, ClassRoom.id == ClassQuestion.class_id)
            .join(ClassMember, and_(ClassMember.class_id == ClassRoom.id, ClassMember.user_id == sub.user_id))
            .where(
                ClassQuestion.tenant_id == sub.tenant_id,
                ClassRoom.tenant_id == sub.tenant_id,
                ClassMember.tenant_id == sub.tenant_id,
                ClassQuestion.student_id == sub.user_id,
                ClassQuestion.check_id == sub.problem_id,
                ClassQuestion.state == "checking",
            )
            .with_for_update()
        )
    ).all()
    for check in checks:
        check.state = "verified" if info["independent"] else "retry"
        check.check_id = None


# Priority signals. A reflection is stronger than a guess based on a verdict.
CAUSE_WORDS = {
    "idea_stuck": ("建模", "模拟", "读题", "枚举", "分类", "转化"),
    "boundary_bug": ("边界", "端点", "区间", "下标", "重复", "空串", "等号", "临界", "首尾"),
    "overflow_oob": ("溢出", "越界", "long long", "整型", "数据类型", "下标"),
    "complexity_tle": ("复杂度", "提速", "优化", "剪枝", "预处理", "前缀", "二分"),
    "syntax": ("编译", "输入", "输出", "符号", "语法", "格式"),
}
CAUSE_PROMPTS = {
    "idea_stuck": "先写下已知的数，再说说最后要算什么。用一组小数试一遍。",
    "boundary_bug": "先试刚好等于分界值的情况，再看它前后各一个数。",
    "overflow_oob": "先估算最大的中间结果，再列出你会用到的最大下标。",
    "complexity_tle": "先拿一组小数据数数最里面那一步做了几次。输入变大后呢？",
    "syntax": "先输入最小的一组数据。看清要输出的内容，再核对空格、换行和英文标点。",
}


def trouble_tag(reflection: str | None, verdict: str | None) -> str | None:
    if reflection in CAUSE_WORDS:
        return reflection
    return {"CE": "syntax", "TLE": "complexity_tle", "RE": "overflow_oob"}.get(verdict or "")


def addresses(p: Problem, tag: str | None) -> bool:
    if not tag:
        return False
    labels = {str(t).casefold() for t in (p.tags or [])}
    return tag in labels or any(word in label for label in labels for word in CAUSE_WORDS.get(tag, ()))


def problem_origins(problem: Problem) -> set[str]:
    """A shared skill, algorithm or title alone is insufficient to identify a duplicate."""
    return _origin_keys(problem.pid, problem.content_md, problem.eval_spec)


def _origin_keys(pid: str | None, content_md: str | None, spec: dict | None) -> set[str]:
    spec = spec if isinstance(spec, dict) else {}
    meta = spec.get("source_meta") or {}
    if not isinstance(meta, dict):
        meta = {}
    tokens = set()
    for label, value in [
        ("pid", pid),
        ("source", meta.get("source_uid") or spec.get("source_uid")),
        ("family", meta.get("family_id") or spec.get("family_id")),
    ]:
        if value and str(value).strip():
            tokens.add(label + ":" + str(value).strip().casefold())
    url = str(meta.get("source_url") or "").strip()
    if url:
        try:
            parts = urlsplit(url)
            if parts.hostname and parts.path.strip("/"):
                query = "?" + parts.query if parts.query else ""
                tokens.add("url:" + parts.hostname.lower() + parts.path.rstrip("/") + query)
        except ValueError:
            pass
    # Ignore trivial fixture texts and headers, preserve operator boundaries and literal spaces.
    body = re.sub(r"^#\s+[^\n]+\n", "", content_md or "").strip()
    if len(body) >= 40:
        tokens.add("text:" + re.sub(r"[\r\n]+", "\n", body))
    return tokens


async def past_origins(db: AsyncSession, user: User, *, omit_id: str | None = None) -> set[str]:
    """Batch previous exposure, including guided work. Never count an infrastructure failure."""
    # Look up the student's attempts first rather than probing four tables per problem in the tenant.
    experienced = union_all(
        select(Submission.problem_id).where(
            Submission.user_id == user.id,
            or_(judged_attempt(), Submission.details["solution_viewed"].as_boolean().is_(True)),
        ),
        select(ExampleAttempt.problem_id).where(
            ExampleAttempt.user_id == user.id,
            judged_attempt(ExampleAttempt),
        ),
        select(AISession.problem_id).where(AISession.user_id == user.id),
        select(ClassQuestion.problem_id).where(ClassQuestion.student_id == user.id, has_teacher_reply()),
    )
    stmt = select(
        Problem.pid,
        Problem.content_md,
        Problem.eval_spec["source_meta"].label("source_meta"),
        Problem.eval_spec["source_uid"].as_string().label("uid"),
        Problem.eval_spec["family_id"].as_string().label("family"),
    ).where(Problem.tenant_id == user.tenant_id, Problem.competition == "oi", Problem.id.in_(experienced))
    if omit_id:
        stmt = stmt.where(Problem.id != omit_id)
    keys = set()
    for row in await db.execute(stmt):
        keys.update(
            _origin_keys(
                row.pid,
                row.content_md,
                {"source_meta": row.source_meta, "source_uid": row.uid, "family_id": row.family},
            )
        )
    return keys


def first_accessible_solution(p: Problem, known: set[str], target: str) -> str | None:
    """One workable approach is enough. Never force every alternative's prerequisites."""
    acquired = known | {target}
    for solution in p.solutions:
        if set(solution.required_node_ids or []) <= acquired:
            return solution.approach_name
    if not p.solutions and all(link.node_id in acquired for link in p.node_links):
        return "标准解法"
    return None


async def known_skills(db: AsyncSession, user: User) -> set[str]:
    from app.services.learning_evidence import independent_node_ids

    independent = await independent_node_ids(db, user)
    scores = await db.execute(
        select(UserMastery.node_id, UserMastery.mastery_score).where(
            UserMastery.user_id == user.id,
            UserMastery.tenant_id == user.tenant_id,
        )
    )
    known = {nid for nid, value in scores if value >= (55 if nid in independent else 80)}
    known.update(
        await db.scalars(
            select(UserNodeOverride.node_id).where(
                UserNodeOverride.user_id == user.id,
                UserNodeOverride.tenant_id == user.tenant_id,
            )
        )
    )
    known.update(
        await db.scalars(
            select(Lesson.node_id)
            .join(
                LessonCompletion,
                LessonCompletion.lesson_id == Lesson.id,
            )
            .where(LessonCompletion.user_id == user.id, LessonCompletion.quick_check_passed.is_(True))
        )
    )
    return known


async def choose_followup(
    db: AsyncSession,
    user: User,
    *,
    node_id: str,
    original: Problem | None = None,
    exclude_ids: set[str] | None = None,
    reflection: str | None = None,
    verdict: str | None = None,
    limit: int = 4,
) -> list[Problem]:
    """Use the same eligibility for a mistake review and an exercise after a teacher reply."""
    if limit <= 0 or (original and original.tenant_id != user.tenant_id):
        return []
    target = int((original.difficulty_rating if original else user.oi_rating) or 800)
    filters = [
        Problem.tenant_id == user.tenant_id,
        Problem.node_id == node_id,
        *unseen_practice_filters(user.id),
    ]
    if exclude_ids:
        filters.append(Problem.id.notin_(exclude_ids))
    if original:
        filters.extend([Problem.kind == original.kind, Problem.id != original.id])
        reflection = reflection or await db.scalar(
            select(MistakeReflection.tag)
            .where(
                MistakeReflection.user_id == user.id,
                MistakeReflection.tenant_id == user.tenant_id,
                MistakeReflection.problem_id == original.id,
            )
            .order_by(MistakeReflection.created_at.desc())
            .limit(1)
        )
        recent = list(
            await db.scalars(
                select(Submission.verdict)
                .where(
                    Submission.user_id == user.id,
                    Submission.problem_id == original.id,
                    judged_attempt(),
                )
                .order_by(Submission.created_at.desc())
                .limit(3)
            )
        )
        if not verdict and recent:
            verdict = recent[0]
        if len(recent) >= 2 and not {"AC", "PASS"}.intersection(recent[:2]):
            target = max(600, min(target, user.oi_rating or 800) - 100)
    else:
        # Without an original item, offer an approachable single coding exercise first.
        target = max(600, target - 150)
    tag = trouble_tag(reflection, verdict)
    known = await known_skills(db, user)
    used = await past_origins(db, user)
    if original:
        used.update(problem_origins(original))
    original_tags = set(original.tags or []) if original else set()
    options = await db.scalars(
        select(Problem)
        .options(
            joinedload(Problem.track),
            joinedload(Problem.node),
            selectinload(Problem.solutions),
            selectinload(Problem.node_links),
        )
        .where(*filters)
        .order_by(func.abs(Problem.difficulty_rating - target), Problem.id)
        .limit(150)
    )

    def priority(p: Problem):
        dist = abs(p.difficulty_rating - target)
        return (
            1 if not original and p.kind == "oi_objective" else 0,
            dist // 200,
            not addresses(p, tag),
            -len(original_tags.intersection(p.tags or [])),
            dist,
            p.id,
        )

    chosen = []
    for problem in sorted(options, key=priority):
        if first_accessible_solution(problem, known, node_id) is None:
            continue
        keys = problem_origins(problem)
        if keys.intersection(used):
            continue
        chosen.append(problem)
        used.update(keys)
        if len(chosen) == limit:
            break
    return chosen
