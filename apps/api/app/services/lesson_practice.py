"""Short OI follow-ups. Only the original quiz can update lesson completion."""

from __future__ import annotations

import json
import re
import secrets
from datetime import datetime, time, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import and_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.config import get_settings
from app.core.errors import AppError
from app.models.entities import (
    DiagnosticSession, KnowledgeNode, Lesson, LessonCompletion, LessonPractice, Problem,
    Submission, User,
)
from app.services.ai_gateway import is_user_exam_locked
from app.services.normalizers import normalize_quick_checks_storage
from app.services.practice_rules import student_practice_filters

SHANGHAI = timezone(timedelta(hours=8))
Data = dict[str, Any]


class PracticeAnswer(BaseModel):
    token: str = Field(min_length=1, max_length=80)
    choice: int = Field(strict=True, ge=0, le=7)


def _now() -> datetime:
    return datetime.now(timezone.utc)


@lru_cache(maxsize=2)
def _bank(root: Path) -> dict[str, dict[str, Data]]:
    """Resolve a hand-picked list of public individual items. Never load reading sets or reserved papers."""
    path = root / "v8" / "lesson_practice.json"
    if not path.is_file():
        return {}
    spec = json.loads(path.read_text("utf-8"))
    bank = {code: {item["id"]: item for item in pack["originals"]} for code, pack in spec.items()}
    refs = {qid: code for code, pack in spec.items() for qid in pack["public_items"]}
    for batch in (root / "v7" / "objective_batches").glob("*.json"):
        try:
            record = json.loads(batch.with_suffix(".reviewed.ok").read_text("utf-8-sig"))
            papers = json.loads(batch.read_text("utf-8-sig"))
        except (OSError, ValueError):
            continue
        if not isinstance(record, dict) or not isinstance(record.get("review"), dict):
            continue
        if record["review"].get("approved") is not True or not isinstance(record.get("codes"), list):
            continue
        for paper in papers:
            if paper.get("pid") not in record["codes"]:
                continue
            pools = paper.get("usage_pools") or []
            if paper.get("exam_reserved") or "exam_reserved" in pools or "practice_pool" not in pools:
                continue
            for item in paper.get("questions", []):
                qid = f"{paper['pid']}-{item['id']}"
                code = refs.get(qid)
                if code is None or item.get("node_code") != code:
                    continue
                if item["section"] not in ("true_false", "single_choice"):
                    continue
                choices = [opt["text"] for opt in item["options"]]
                if item.get("expected") not in ("A", "B", "C", "D") or not item.get("explanation"):
                    continue
                answer = ord(item["expected"]) - ord("A")
                if answer >= len(choices) or len(set(choices)) != len(choices):
                    continue
                bank[code][qid] = {
                    "id": qid, "pid": paper["pid"], "focus": spec[code]["focus"],
                    "prompt": item["prompt"], "choices": choices,
                    "answer": answer, "why": item["explanation"],
                }
    for code, pack in spec.items():
        for base_id, qid in pack["after_miss"].items():
            if qid in bank[code]:
                bank[code][qid].setdefault("for_mistakes", []).append(base_id)
    return bank


async def _available(db: AsyncSession, user: User, lesson: Lesson) -> dict[str, Data]:
    questions = _bank(get_settings().resolved_shared_specs_dir).get(lesson.node.code, {})
    pids = {q["pid"] for q in questions.values() if "pid" in q}
    if not pids:
        return questions
    # A locally withdrawn paper, a submitted paper, or a diagnostic item must not reappear.
    rows = (await db.execute(select(
        Problem.id, Problem.pid, and_(*student_practice_filters()),
        select(Submission.id).where(
            Submission.problem_id == Problem.id, Submission.user_id == user.id,
            Submission.tenant_id == user.tenant_id,
        ).exists(),
    ).where(Problem.tenant_id == user.tenant_id, Problem.pid.in_(pids)))).all()
    blocked = {pid for _, pid, allowed, attempted in rows if not allowed or attempted}
    seen = set()
    if rows:
        by_id = {key: pid for key, pid, *_ in rows}
        sessions = await db.scalars(select(DiagnosticSession.objective_items).where(
            DiagnosticSession.tenant_id == user.tenant_id, DiagnosticSession.user_id == user.id,
        ))
        for items in sessions:
            for item in items or []:
                if item.get("problem_id") in by_id:
                    seen.add(f"{by_id[item['problem_id']]}-{item['question_id']}")
    return {k: q for k, q in questions.items() if k not in seen and q.get("pid") not in blocked}


async def _student_row(db: AsyncSession, user: User, lesson: Lesson, *, lock: bool) -> LessonPractice | None:
    if lock:
        # Lock the parent too. There may not yet be a practice row on the first submission.
        await db.scalar(select(User.id).where(User.id == user.id).with_for_update())
    return await db.scalar(select(LessonPractice).where(
        LessonPractice.tenant_id == user.tenant_id,
        LessonPractice.user_id == user.id, LessonPractice.lesson_id == lesson.id,
    ))


def _initial(now: datetime) -> Data:
    return {
        "anchor": now.isoformat(), "day1_done": False, "day7_done": False,
        "attempts": 0, "correct": 0, "fail_streak": 0, "seen": [], "wrong_ids": [],
        "base_passed": False, "base_correct": 0, "total": 0,
    }


async def _passed(db: AsyncSession, user: User, lesson_id: str) -> bool:
    return bool(await db.scalar(select(LessonCompletion.quick_check_passed).where(
        LessonCompletion.tenant_id == user.tenant_id, LessonCompletion.user_id == user.id,
        LessonCompletion.lesson_id == lesson_id,
    )))


def _new(db: AsyncSession, user: User, lesson: Lesson, now: datetime) -> LessonPractice:
    row = LessonPractice(
        tenant_id=user.tenant_id, user_id=user.id, node_id=lesson.node_id, lesson_id=lesson.id,
        state=_initial(now),
    )
    db.add(row)
    return row


def _on_day(start: str, days: int) -> datetime:
    date = datetime.fromisoformat(start).astimezone(SHANGHAI).date() + timedelta(days=days)
    return datetime.combine(date, time.min, SHANGHAI).astimezone(timezone.utc)


def _plan(state: Data, remaining: int, now: datetime) -> tuple[str | None, datetime | None]:
    """Protect at least one unseen item per future check, even after multiple retries."""
    if remaining <= 0:
        return None, None
    slots = 0
    due = None
    if not state["day1_done"]:
        slots, due = 2, _on_day(state["anchor"], 1)
        if due <= now:
            return "day1", due
    elif not state["day7_done"]:
        slots = 1
        due = max(_on_day(state["anchor"], 7), _on_day(state.get("day1_at", state["anchor"]), 1))
        if due <= now:
            return "day7", due
    # Only schedule the extra checks after a missed delayed question. Preserve the seventh-day item.
    if (not state["day7_done"] and state.get("day1_correct") is False
            and not state.get("day3_done") and remaining >= 2):
        interim = max(_on_day(state["anchor"], 3), _on_day(state["day1_at"], 1))
        if due and interim < due:
            slots, due = 2, interim
            if due <= now:
                return "day3", due
    if (state["day7_done"] and not state.get("day14_done")
            and (state.get("day7_correct") is False or state.get("day3_correct") is False)):
        slots = 1
        due = max(_on_day(state["anchor"], 14), _on_day(state["day7_at"], 1))
        if due <= now:
            return "day14", due
    if remaining <= slots:
        return None, due
    if state.get("repair"):
        return "repair", datetime.fromisoformat(state["repair_at"]) if state.get("repair_at") else now
    return "extra", due


def _terms(text: str) -> set[str]:
    tokens = set(re.findall(r"[a-zA-Z_]{2,}|==|!=|>=|<=|&&|\|\||%|<<|>>", text.lower()))
    for word in re.findall(r"[\u4e00-\u9fff]{2,}", text):
        tokens.update(word[i:i + 2] for i in range(len(word) - 1))
    return tokens - {"程序", "下列", "可以", "其中", "一个", "执行", "正确", "错误", "以下", "int"}


def _pick(lesson: Lesson, state: Data, pool: dict[str, Data], fresh: list[Data]) -> Data:
    # Restrict to this lesson first. Prefer overlapping code and concepts over a random sibling.
    last = state.get("last_result") or {}
    missed = pool.get(last.get("id")) if last.get("correct") is False else None
    targets = [missed] if missed else [
        q for q in normalize_quick_checks_storage(lesson.quick_checks) if q["id"] in state["wrong_ids"]
    ]
    hints = [
        _terms(q["prompt"] + " " + q.get("code_snippet", "") + " " + q.get("explanation", q.get("why", "")))
        for q in targets
    ]

    def rank(q: Data) -> tuple[int, int, int]:
        concept = _terms(q["prompt"] + " " + q["why"])
        overlap = max((len(hint & concept) for hint in hints), default=0)
        linked = not missed and any(key in state["wrong_ids"] for key in q.get("for_mistakes", []))
        return int(linked), overlap, -len(q["prompt"]) if state.get("repair") else 0

    best = max(map(rank, fresh))
    return secrets.choice([q for q in fresh if rank(q) == best])


async def check_exam(db: AsyncSession, user: User) -> None:
    if (await is_user_exam_locked(db, user))[0]:
        raise AppError(403, "考试结束后再来做随堂测。", "EXAM_LOCKED")


async def record_quiz(db: AsyncSession, user: User, lesson: Lesson, graded: Data) -> None:
    if graded["needs_review"] or not graded["total_count"] or graded["answered_count"] != graded["total_count"]:
        return
    pool = await _available(db, user, lesson)
    if not pool:
        return
    now = _now()
    row = await _student_row(db, user, lesson, lock=True) or _new(db, user, lesson, now)
    state = {**_initial(now), **row.state}
    wrong = [q["id"] for q in graded["items"] if not q["correct"]]
    if wrong and not state.get("repair"):
        state["repair_at"] = now.isoformat()
    state.update(
        base_passed=state["base_passed"] or graded["passed"] or await _passed(db, user, lesson.id),
        base_correct=graded["correct_count"], total=graded["total_count"], wrong_ids=wrong,
        repair=bool(wrong) or (state.get("last_result") or {}).get("correct") is False,
    )
    fresh = [q for q in pool.values() if q["id"] not in state["seen"]]
    if wrong and fresh:
        state["focus"] = _pick(lesson, state, pool, fresh)["focus"]
    elif not state.get("focus"):
        state["focus"] = lesson.node.title
    row.state = state
    _, row.next_review_at = _plan(state, len(fresh), now)


def _view(entry: Data, pool: dict[str, Data], *, feedback: bool) -> Data | None:
    question = pool.get(entry.get("id"))
    if not question:
        return None
    order = entry["order"]
    view = {
        "token": entry["token"], "mode": entry["mode"], "focus": question["focus"],
        "prompt": question["prompt"], "choices": [question["choices"][i] for i in order],
    }
    if feedback:
        view.update(
            correct=entry["correct"], choice=entry["choice"], answer=order.index(question["answer"]),
            why=question["why"],
        )
    return view


async def practice(
    db: AsyncSession, user: User, lesson_id: str, *, start: bool = False, answer: PracticeAnswer | None = None,
) -> Data:
    if user.role != "student":
        raise AppError(403, "请用学生账号做题。", "STUDENT_ONLY")
    await check_exam(db, user)
    lesson = await db.scalar(select(Lesson).where(
        Lesson.id == lesson_id, Lesson.tenant_id == user.tenant_id,
    ).options(joinedload(Lesson.node).joinedload(KnowledgeNode.track)))
    if not lesson or lesson.node.track.competition != "oi":
        raise AppError(404, "找不到这节信奥课。", "NOT_FOUND")
    now = _now()
    row = await _student_row(db, user, lesson, lock=start or answer is not None)
    if row is None:
        # Students who passed before this feature shipped may start without resitting the quiz.
        if not await _passed(db, user, lesson.id):
            if start or answer:
                raise AppError(409, "先做完这节课的随堂测吧。", "QUIZ_REQUIRED")
            return {"ready": False}
    pool = await _available(db, user, lesson)
    if not row and not pool:
        return {"ready": False}
    if row is None and not start and not answer:
        return {"ready": True, "mode": "extra", "base_passed": True}
    legacy_start = row is None
    if row is None:
        row = _new(db, user, lesson, now)
        row.state["base_passed"] = True
    state = {**_initial(now), **row.state}
    active = state.get("active") or {}
    last = state.get("last_result") or {}
    fresh = [q for q in pool.values() if q["id"] not in state["seen"]]
    mode, due = _plan(state, len(fresh), now)
    if legacy_start:
        mode = "extra"
    if active and active["id"] not in pool:
        active = {}
        state.pop("active")
    if answer:
        if answer.token == last.get("token") and answer.choice == last["choice"]:
            pass  # A retry after a lost response must not count twice.
        elif answer.token != active.get("token") or answer.choice >= len(active["order"]):
            raise AppError(409, "这道题已更新。请重新打开，看看现在要做哪道题。", "PRACTICE_CHANGED")
        else:
            q = pool[active["id"]]
            correct = active["order"][answer.choice] == q["answer"]
            last = {**active, "at": now.isoformat(), "choice": answer.choice, "correct": correct, "focus": q["focus"]}
            state.update(
                last_result=last, seen=[*state["seen"], active["id"]],
                attempts=state["attempts"] + 1, correct=state["correct"] + int(correct),
                fail_streak=0 if correct else state["fail_streak"] + 1, focus=q["focus"], repair=not correct,
            )
            if not correct:
                state["repair_at"] = now.isoformat()
            if active["mode"] in ("day1", "day3", "day7", "day14"):
                state[active["mode"] + "_correct"] = correct
                state[active["mode"] + "_done"] = True
                state[active["mode"] + "_at"] = now.isoformat()
            state.pop("active")
            active = {}
            mode, due = _plan(state, len(fresh) - 1, now)
    if start and not active and mode and fresh:
        q = _pick(lesson, state, pool, fresh)
        order = list(range(len(q["choices"])))
        if not q.get("pid"):  # Only the original drills are guaranteed independent of letter order.
            secrets.SystemRandom().shuffle(order)
        active = {"id": q["id"], "order": order, "mode": mode, "token": secrets.token_urlsafe(20)}
        state.update(active=active, focus=q["focus"])
    if not start and not answer and not fresh and row.next_review_at is not None:
        # Another activity may have used the remaining items since the last visit.
        # Only retire that exact reminder, without marking a page view as a new attempt.
        await db.execute(update(LessonPractice).where(
            LessonPractice.id == row.id, LessonPractice.updated_at == row.updated_at,
        ).values(next_review_at=None, updated_at=LessonPractice.updated_at))
        await db.commit()
    if start or answer:
        row.state = state
        row.next_review_at = due
        await db.commit()
    # Don't prime delayed recall with the preceding answer. A just-graded question,
    # including one left open overnight, should still display its explanation.
    hide_previous = not answer and mode in ("day1", "day3", "day7", "day14")
    return {
        "ready": True, "mode": mode, "base_passed": state["base_passed"],
        "next_review_at": due.isoformat() if due else None,
        "active": _view(active, pool, feedback=False),
        "last": None if active or hide_previous else _view(last, pool, feedback=True),
        "attempts": state["attempts"], "correct": state["correct"], "fail_streak": state["fail_streak"],
    }
