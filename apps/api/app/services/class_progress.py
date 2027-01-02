"""Only aggregate learning signals from the coach's current OI class."""

from collections import Counter
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models.entities import (
    ClassMember, ClassQuestion, ClassRoom, GoalCheck, KnowledgeNode, Lesson, LessonCompletion, LessonPractice,
    MistakeBook, Problem, StudentPlan, Submission, Track, User, UserMastery,
)
from app.services.practice_rules import judged_attempt


def utc(dt):
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


async def class_progress(db: AsyncSession, teacher: User, class_id: str):
    room = await db.scalar(select(ClassRoom.id).where(
        ClassRoom.id == class_id, ClassRoom.tenant_id == teacher.tenant_id,
        ClassRoom.coach_id == teacher.id, ClassRoom.track_code.startswith("oi"),
    ))
    if not room:
        raise AppError(404, "请从自己带的信奥班级进入。", "NO_CLASS")
    tenant = teacher.tenant_id
    now = datetime.now(timezone.utc)
    week = now - timedelta(days=7)
    rows = await db.execute(
        select(User.id, User.display_name, ClassMember.joined_at)
        .join(ClassMember, ClassMember.user_id == User.id)
        .where(ClassMember.class_id == room, ClassMember.tenant_id == tenant,
               User.tenant_id == tenant, User.role == "student", User.is_active.is_(True))
    )
    members = {r.id: {
        "id": r.id, "name": r.display_name, "joined": utc(r.joined_at), "recent": None, "topic": None,
        "mastered": 0, "independent": 0, "assisted": 0, "pending": 0, "question_id": None,
        "recheck": 0, "verified": 0, "due": 0, "late": 0, "stuck": None, "flags": [],
    } for r in rows}
    ids = list(members)
    if not ids:
        return {"total": 0, "students": [], "counts": {}}

    def touch(uid, when, topic):
        item = members[uid]
        at = utc(when)
        if item["recent"] is None or at > item["recent"]:
            item["recent"] = at
            item["topic"] = topic

    titles = dict((await db.execute(
        select(KnowledgeNode.id, KnowledgeNode.title)
        .join(Track, Track.id == KnowledgeNode.track_id)
        .where(KnowledgeNode.tenant_id == tenant, Track.competition == "oi", Track.tenant_id == tenant)
    )).all())

    def scope(cls):
        return cls.tenant_id == tenant, cls.user_id.in_(ids), cls.node_id.in_(list(titles))

    for uid, nid, score, at in await db.execute(select(
        UserMastery.user_id, UserMastery.node_id, UserMastery.mastery_score, UserMastery.updated_at,
    ).where(*scope(UserMastery))):
        members[uid]["mastered"] += int(score >= 80)
        touch(uid, at, titles[nid])
    for uid, nid, at in await db.execute(select(
        LessonCompletion.user_id, Lesson.node_id, LessonCompletion.completed_at,
    ).join(Lesson, Lesson.id == LessonCompletion.lesson_id).where(
        LessonCompletion.tenant_id == tenant, LessonCompletion.user_id.in_(ids),
        Lesson.tenant_id == tenant, Lesson.node_id.in_(list(titles)),
    )):
        touch(uid, at, titles[nid])
    for uid, nid, at in await db.execute(select(
        StudentPlan.user_id, StudentPlan.node_id, StudentPlan.updated_at,
    ).where(*scope(StudentPlan))):
        touch(uid, at, titles[nid])
    for uid, nid, at, due, form, correct in await db.execute(select(
        GoalCheck.user_id, Lesson.node_id, GoalCheck.created_at, GoalCheck.due_at, GoalCheck.form, GoalCheck.correct,
    ).join(Lesson, Lesson.id == GoalCheck.lesson_id).where(
        GoalCheck.tenant_id == tenant, GoalCheck.user_id.in_(ids),
        Lesson.tenant_id == tenant, Lesson.node_id.in_(list(titles)),
    )):
        touch(uid, at, titles[nid])
        item = members[uid]
        if due and utc(due) <= now:
            item["due"] += 1
            item["late"] += int(utc(due) <= now - timedelta(days=2))
        if form == "B" and not all(correct) and utc(at) >= week:
            item["stuck"] = titles[nid] + "的小题换了条件后仍有疑问"
    for uid, nid, at, due, state in await db.execute(select(
        LessonPractice.user_id, LessonPractice.node_id, LessonPractice.updated_at,
        LessonPractice.next_review_at, LessonPractice.state,
    ).where(*scope(LessonPractice)).order_by(LessonPractice.updated_at)):
        touch(uid, at, titles[nid])
        item = members[uid]
        if due and utc(due) <= now:
            item["due"] += 1
            item["late"] += int(utc(due) <= now - timedelta(days=2))
        if state.get("fail_streak", 0) >= 2 and utc(at) >= week:
            item["stuck"] = titles[nid] + "的随堂题连续两次没做对"
    for uid, due in await db.execute(select(
        MistakeBook.user_id, MistakeBook.next_review_at,
    ).where(*scope(MistakeBook), MistakeBook.status != "resolved", MistakeBook.next_review_at <= now)):
        members[uid]["due"] += 1
        members[uid]["late"] += int(utc(due) <= now - timedelta(days=2))

    for uid, qid, state in await db.execute(select(
        ClassQuestion.student_id, ClassQuestion.id, ClassQuestion.state,
    ).where(ClassQuestion.tenant_id == tenant, ClassQuestion.class_id == room,
            ClassQuestion.student_id.in_(ids)).order_by(ClassQuestion.updated_at, ClassQuestion.id)):
        item = members[uid]
        if state == "waiting":
            item["pending"] += 1
            item["question_id"] = item["question_id"] or qid
        elif state == "verified":
            item["verified"] += 1
        elif state in ("retry", "checking", "answered"):
            item["recheck"] += 1

    activity = select(
        Submission.user_id, Problem.node_id, Submission.problem_id, Submission.created_at,
        Submission.details["learning"]["kind"].as_string(),
        Submission.details["learning"]["independent"].as_boolean(),
    ).join(Problem, Problem.id == Submission.problem_id).where(
        Submission.tenant_id == tenant, Submission.user_id.in_(ids), Problem.tenant_id == tenant,
        Problem.node_id.in_(list(titles)), Submission.created_at >= week, judged_attempt(),
    ).order_by(Submission.created_at.desc(), Submission.id)
    attempts = Counter()
    for uid, nid, pid, at, kind, independent in await db.execute(activity):
        touch(uid, at, titles[nid])
        item = members[uid]
        item["independent"] += int(bool(independent))
        item["assisted"] += int(kind == "assisted")
        pair = (uid, pid)
        if kind != "retry":
            attempts[pair] = -1
        elif attempts[pair] >= 0:
            attempts[pair] += 1
            if attempts[pair] == 2 and not item["stuck"]:
                item["stuck"] = titles[nid] + "的同一道题连续两次没通过"

    counts = Counter()
    for item in members.values():
        flags = item["flags"]
        joined = item.pop("joined")
        recent = item.pop("recent")
        item["days"] = (now - recent).days if recent else None
        if item["pending"]:
            flags.append("question")
        if item["stuck"]:
            flags.append("stuck")
        if item["late"]:
            flags.append("late")
        if item["assisted"] >= 3 and not item["independent"]:
            flags.append("support")
        if week >= max(joined, recent or joined):
            flags.append("quiet" if recent else "new")
        if item["recheck"]:
            flags.append("recheck")
        counts.update(flags)
    order = ["question", "stuck", "late", "support", "quiet", "new", "recheck"]
    students = sorted(members.values(), key=lambda x: (
        order.index(x["flags"][0]) if x["flags"] else len(order), -x["pending"], x["name"], x["id"],
    ))
    return {"total": len(ids), "students": students, "counts": counts}
