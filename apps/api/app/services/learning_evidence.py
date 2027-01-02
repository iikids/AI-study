"""Evidence for OI progress, stored with the actual judged submission."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import (
    AISession,
    ClassQuestion,
    ExampleAttempt,
    MistakeBook,
    Problem,
    Submission,
    User,
)
from app.services.practice_rules import (
    has_teacher_reply,
    judged_attempt,
    student_practice_filters,
    past_origins,
    problem_origins,
)
from app.services.problem_sources import VERIFIED_AUDIT_STATUSES

SHANGHAI = timezone(timedelta(hours=8))


def _local_day(dt: datetime) -> date:
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(SHANGHAI).date()


def next_study_day(dt: datetime) -> datetime:
    tomorrow = _local_day(dt) + timedelta(days=1)
    return datetime.combine(tomorrow, datetime.min.time(), tzinfo=SHANGHAI).astimezone(timezone.utc)


async def independent_node_ids(db: AsyncSession, user: User) -> set[str]:
    """Access, examples and legacy percentages do not imply independent performance."""
    return set(
        (
            await db.scalars(
                select(Problem.node_id)
                .join(Submission, Submission.problem_id == Problem.id)
                .where(
                    Submission.tenant_id == user.tenant_id,
                    Submission.user_id == user.id,
                    Problem.competition == "oi",
                    Submission.details["learning"]["independent"].as_boolean().is_(True),
                )
                .distinct()
            )
        ).all()
    )


async def classify_attempt(
    db: AsyncSession,
    user: User,
    problem: Problem,
    submission: Submission | None,
    *,
    now: datetime,
    passed: bool,
    had_attempt: bool,
    solved: bool,
    example: bool,
) -> dict[str, Any]:
    def outcome(kind: str, message: str, independent: bool = False) -> dict[str, Any]:
        return {"kind": kind, "independent": independent, "message": message}

    if not passed:
        if submission and submission.verdict == "CE":
            return outcome("retry", "先看第一条报错。检查那一行和上一行的括号、分号和变量名。")
        if submission and submission.verdict == "TLE":
            return outcome("retry", "先用很小的输入试试。循环每一轮都会更接近结束吗？")
        if submission and submission.verdict == "PA":
            return outcome("retry", "有些情况已经通过了。换个最小值或刚好在边界上的数试试。")
        return outcome("retry", "先拿一个小例子算一遍，看看从哪一步开始和预想的不一样。")
    if solved:
        return outcome("repeat", "这道题以前做对过了。换一道没见过的题试试吧。")
    if not submission or problem.audit_status not in VERIFIED_AUDIT_STATUSES:
        return outcome("unverified", "这次保留练习结果，换一道核对过的题再检查。")

    if not submission.exam_attempt_id and "exam_reserved" in (problem.usage_pools or []):
        return outcome("repeat", "考后补题已记下。再换一道新题，看看能不能自己做出来。")

    # Classroom attempts, official answers and help cannot count as fresh independent evidence.
    if example or await db.scalar(
        select(ExampleAttempt.id)
        .where(
            ExampleAttempt.user_id == user.id,
            ExampleAttempt.problem_id == problem.id,
            judged_attempt(ExampleAttempt),
        )
        .limit(1)
    ):
        return outcome("assisted", "例题做对了。合上示例，再自己写一道同类题。")
    if await db.scalar(
        select(ClassQuestion.id)
        .where(
            ClassQuestion.tenant_id == user.tenant_id,
            ClassQuestion.student_id == user.id,
            ClassQuestion.problem_id == problem.id,
            has_teacher_reply(),
        )
        .limit(1)
    ):
        return outcome("assisted", "这次在老师的帮助下做对了。再换一道，看看能不能自己完成。")
    if await db.scalar(
        select(AISession.id)
        .where(
            AISession.user_id == user.id,
            AISession.problem_id == problem.id,
        )
        .limit(1)
    ):
        return outcome("assisted", "这次借了提示。下次换道新题，试着自己做。")
    viewed = await db.scalar(
        select(Submission.id)
        .where(
            Submission.user_id == user.id,
            Submission.problem_id == problem.id,
            Submission.details["solution_viewed"].as_boolean().is_(True),
        )
        .limit(1)
    )
    if viewed or (had_attempt and problem.kind == "oi_objective"):
        return outcome("assisted", "看过解析后改对了。换一道题，再自己试一次。")
    if had_attempt:
        return outcome("repeat", "这道题改对了。再找一道没做过的同类题试试。")
    if submission.verdict not in ("AC", "PASS") or submission.score < submission.max_score:
        return outcome("unverified", "已经拿到了部分分，看看还有哪些情况没考虑到。")

    if problem_origins(problem) & await past_origins(db, user, omit_id=problem.id):
        return outcome("repeat", "你做过这道题的另一个版本。换个没见过的问题试试。")

    # Never infer independence from old scores, examples, or an exemption.
    earliest = await db.scalar(
        select(Submission.created_at)
        .join(Problem, Submission.problem_id == Problem.id)
        .where(
            Submission.tenant_id == user.tenant_id,
            Submission.user_id == user.id,
            Submission.problem_id != problem.id,
            Problem.node_id == problem.node_id,
            Problem.kind == problem.kind,
            Submission.details["learning"]["independent"].as_boolean().is_(True),
        )
        .order_by(Submission.created_at.asc())
        .limit(1)
    )
    if earliest is None:
        return outcome("first_independent", "这道题是你自己做出来的。换一天，再试一道不同的题。", True)
    if _local_day(earliest) >= _local_day(now):
        return outcome("same_day", "今天已经独立做对了不同的题。明天不看提示再试一次。", True)
    return outcome("mastered", "换一天、换道题，你还是能独立做对。可以继续往下学了。", True)


async def record_variant_review(
    db: AsyncSession,
    user: User,
    problem: Problem,
    submission: Submission,
    *,
    mistake_id: str,
    learning: dict[str, Any],
    now: datetime,
) -> None:
    """A valid review links one previously unseen, same-node item to one student's open error."""
    original = await db.scalar(
        select(MistakeBook)
        .join(Problem, Problem.id == MistakeBook.problem_id)
        .where(
            MistakeBook.tenant_id == user.tenant_id,
            MistakeBook.user_id == user.id,
            MistakeBook.id == mistake_id,
            MistakeBook.status != "resolved",
            MistakeBook.node_id == problem.node_id,
            MistakeBook.problem_id != problem.id,
            Problem.kind == problem.kind,
        )
    )
    if original is None:
        return
    learning["review_resolved"] = False
    if not learning["independent"]:
        learning["message"] += " 原来的错题还留着，等下次独立做对新题再收起来。"
        return
    source = await db.get(Problem, original.problem_id)
    if not source or (problem_origins(source) & problem_origins(problem)):
        return
    if not await db.scalar(select(Problem.id).where(Problem.id == problem.id, *student_practice_filters())):
        return
    failed_at = original.created_at
    if original.last_submission_id:
        failed_at = (
            await db.scalar(
                select(Submission.created_at).where(
                    Submission.id == original.last_submission_id,
                    Submission.user_id == user.id,
                )
            )
            or failed_at
        )
    if _local_day(failed_at) >= _local_day(now):
        learning["message"] = "这道新题做对了。原来的错题先留着，明天再换一道试试。"
        return
    original.review_count += 1
    original.status = "resolved"
    original.updated_at = now
    original.wrong_detail = {**(original.wrong_detail or {}), "verified_by": submission.id}
    learning["review_resolved"] = True
    learning["message"] = "隔天换题也独立做对了，原来的错题已收好。"
