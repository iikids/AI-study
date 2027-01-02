from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.database import get_session_factory
from app.models.entities import (
    DiagnosticSession, KnowledgeNode, Lesson, LessonCompletion, LessonPractice, Problem,
    Submission, User, UserMastery,
)
from app.services import lesson_practice as lp
from tests.conftest import login_as

ROOT = Path(__file__).resolve().parents[3] / "packages/shared-specs"


def test_public_reviewed_standalone_questions_and_original_drills_cover_every_lesson():
    spec = json.loads((ROOT / "v8/lesson_practice.json").read_text("utf8"))
    base = json.loads((ROOT / "v5/quick_checks_68_v5.json").read_text("utf8"))["lessons"]
    bank = lp._bank(ROOT)
    assert len(bank) == 68
    assert set(bank) == set(base)
    ids = set()
    for node, pack in bank.items():
        assert len(pack) >= 5
        assert len(spec[node]["originals"]) >= 1
        assert set(spec[node]["public_items"]) <= pack.keys()
        links = spec[node]["after_miss"]
        assert set(links) == {q["id"] for q in base[node]}
        lesson = Lesson(quick_checks=base[node])
        for key, expected in links.items():
            picked = lp._pick(lesson, {"wrong_ids": [key], "repair": True}, pack, list(pack.values()))
            assert picked["id"] == expected
        originals = {item["prompt"] for item in base[node]}
        for qid, q in pack.items():
            assert qid not in ids and q["prompt"] not in originals, qid
            ids.add(qid)
            originals.add(q["prompt"])
            assert 2 <= len(set(q["choices"])) == len(q["choices"]) <= 4
            assert 0 <= q["answer"] < len(q["choices"]) and all(q["choices"])
            assert q["why"] and q["prompt"] and q["focus"]
            if node.startswith(("p0_", "p1_")) and q.get("pid"):
                assert q["pid"].startswith("V7G")


@pytest.mark.parametrize("approval, codes, reserved", [
    (False, ["P"], False), (True, ["OTHER"], False), (True, ["P"], True),
])
def test_unapproved_unlisted_or_reserved_paper_never_enters_practice(tmp_path, approval, codes, reserved):
    (tmp_path / "v8").mkdir()
    (tmp_path / "v8/lesson_practice.json").write_text(json.dumps({
        "node": {"originals": [], "focus": "skill", "after_miss": {}, "public_items": ["P-1"]},
    }), encoding="utf8")
    folder = tmp_path / "v7/objective_batches"
    folder.mkdir(parents=True)
    (folder / "batch.reviewed.ok").write_text(json.dumps({
        "review": {"approved": approval}, "codes": codes,
    }), encoding="utf8")
    (folder / "batch.json").write_text(json.dumps([{
        "pid": "P", "usage_pools": ["practice_pool"], "exam_reserved": reserved,
        "questions": [{
            "id": 1, "node_code": "node", "section": "single_choice",
            "prompt": "Question", "explanation": "Reason", "expected": "A",
            "options": [{"text": "One"}, {"text": "Two"}],
        }],
    }]), encoding="utf8")
    assert lp._bank(tmp_path) == {"node": {}}


def test_late_first_review_does_not_trigger_two_delayed_reviews_on_same_day():
    now = datetime(2026, 3, 20, tzinfo=timezone.utc)
    state = {
        "anchor": (now - timedelta(days=14)).isoformat(),
        "day1_done": True, "day1_at": now.isoformat(), "day7_done": False,
    }
    tomorrow = now + timedelta(hours=16)
    assert lp._plan(state, 1, now) == (None, tomorrow)
    assert lp._plan(state, 1, tomorrow) == ("day7", tomorrow)
    assert lp._plan(state, 0, tomorrow) == (None, None)


@pytest.mark.asyncio
async def test_missed_skill_feedback_resuming_no_repeat_and_delayed_reviews(client, monkeypatch):
    headers = await login_as(client, "student", "Student123!")
    coach = await login_as(client, "coach", "Coach123!")
    code = "p0_07_storage_flowchart"
    bank = lp._bank(ROOT)[code]
    now = datetime(2026, 5, 1, 15, 55, tzinfo=timezone.utc)
    monkeypatch.setattr(lp, "_now", lambda: now)
    async with get_session_factory()() as db:
        node = await db.scalar(select(KnowledgeNode).where(KnowledgeNode.code == code))
        lesson = await db.scalar(select(Lesson).where(Lesson.node_id == node.id))
        lesson.quick_checks = json.loads(
            (ROOT / "v5/quick_checks_68_v5.json").read_text("utf8")
        )["lessons"][code]
        student = await db.scalar(select(User).where(User.username == "student"))
        lesson_id = lesson.id
        replies = {q["id"]: q["expected"] for q in lesson.quick_checks}
        mastery_query = select(UserMastery.mastery_score).where(
            UserMastery.user_id == student.id, UserMastery.node_id == node.id,
        )
        completion_query = select(LessonCompletion.quick_check_passed).where(
            LessonCompletion.user_id == student.id, LessonCompletion.lesson_id == lesson_id,
        )
        mastery = await db.scalar(mastery_query)
        before = await db.scalar(completion_query)
        assert not before
        await db.commit()

    url = f"/api/v1/lessons/{lesson_id}"
    review = url + "/practice"

    async def post(path, payload=None):
        response = await client.post(path, headers=headers, json=payload)
        assert response.status_code == 200, response.text
        return response.json()

    async def status():
        response = await client.get(review, headers=headers)
        assert response.status_code == 200, response.text
        return response.json()

    assert (await client.get(review, headers=coach)).status_code == 403
    assert (await client.post(review + "/start", headers=headers)).status_code == 409
    await post(url + "/quick-check", {"answers": {"qc1": "A"}})
    assert not (await status())["ready"]
    missed = {**replies, "qc1": "A", "qc2": "A"}
    assert not (await post(url + "/quick-check", {"answers": missed}))["passed"]
    assert (await status())["mode"] == "repair"
    prompts = set()

    async def take(mode, correct):
        question = (await post(review + "/start"))["active"]
        assert question["mode"] == mode
        assert "answer" not in question and "why" not in question and "id" not in question
        assert question["prompt"] not in prompts
        prompts.add(question["prompt"])
        assert (await status())["active"] == question
        assert (await post(review + "/start"))["active"] == question
        q = next(q for q in bank.values() if q["prompt"] == question["prompt"])
        choice = question["choices"].index(q["choices"][q["answer"]])
        payload = {"token": question["token"], "choice": choice if correct else (choice + 1) % len(q["choices"])}
        response = await post(review + "/answer", payload)
        assert response["last"]["correct"] == correct and response["last"]["why"] == q["why"]
        assert response["last"]["answer"] == choice
        assert response["attempts"] == len(prompts)
        assert (await post(review + "/answer", payload))["attempts"] == len(prompts)
        assert (await status())["last"] == response["last"]
        stale = {**payload, "choice": (payload["choice"] + 1) % len(q["choices"])}
        assert (await client.post(review + "/answer", headers=headers, json=stale)).status_code == 409
        return response

    first = await take("repair", False)
    assert first["fail_streak"] == 1 and first["last"]["focus"] in {"存储单位", "流程图"}
    assert (await take("repair", True))["fail_streak"] == 0
    await take("extra", True)
    second = await take("extra", True)
    assert second["mode"] is None
    assert second["next_review_at"] == "2026-05-01T16:00:00+00:00"
    assert not (await post(review + "/start"))["active"]
    async with get_session_factory()() as db:
        assert await db.scalar(mastery_query) == mastery
        assert await db.scalar(completion_query) == before
    now += timedelta(minutes=6)
    assert (await post(url + "/quick-check", {"answers": replies}))["passed"]
    delayed = await status()
    assert delayed["mode"] == "day1" and delayed["last"] is None
    assert (await take("day1", True))["next_review_at"] == "2026-05-07T16:00:00+00:00"
    now += timedelta(days=6)
    final = await take("day7", True)
    assert final["next_review_at"] is None and not final["mode"]
    async with get_session_factory()() as db:
        row = await db.scalar(select(LessonPractice).where(LessonPractice.lesson_id == lesson_id))
        assert row.state["day1_done"] and row.state["day7_done"]
        assert row.state["base_passed"] and not row.state["wrong_ids"]
        assert row.next_review_at is None

    async def lock(*args):
        return True, None

    monkeypatch.setattr(lp, "is_user_exam_locked", lock)
    assert (await client.get(review, headers=headers)).status_code == 403
    assert (await client.post(review + "/start", headers=headers)).status_code == 403
    assert (await client.post(url + "/quick-check", headers=headers, json={"answers": replies})).status_code == 403


@pytest.mark.asyncio
async def test_unseen_only_public_items_and_existing_completion(client):
    headers = await login_as(client, "student", "Student123!")
    code = "p0_06_single_loop"
    async with get_session_factory()() as db:
        user = await db.scalar(select(User).where(User.username == "student"))
        node = await db.scalar(select(KnowledgeNode).where(KnowledgeNode.code == code))
        lesson = await db.scalar(select(Lesson).where(Lesson.node_id == node.id))
        lesson.node = node
        lesson_id = lesson.id
        db.add(LessonCompletion(tenant_id=user.tenant_id, user_id=user.id, lesson_id=lesson_id, quick_check_passed=True))
        pool = await lp._available(db, user, lesson)
        sample = next(item for item in pool.values() if item.get("pid"))
        pid = sample["pid"]
        paper = await db.scalar(select(Problem).where(Problem.pid == pid))
        if not paper:
            paper = Problem(
                tenant_id=user.tenant_id, track_id=node.track_id, node_id=node.id,
                slug="lesson-public", pid=pid, title="随堂题", competition="oi", kind="oi_objective",
                eval_spec={"questions": [{"id": "1"}]}, audit_status="verified",
            )
            db.add(paper)
            await db.flush()
        db.add(DiagnosticSession(
            tenant_id=user.tenant_id, user_id=user.id, ends_at=datetime.now(timezone.utc),
            objective_items=[{"problem_id": paper.id, "question_id": sample["id"].split("-")[-1]}],
        ))
        await db.flush()
        assert sample["id"] not in await lp._available(db, user, lesson)
        db.add(Submission(
            tenant_id=user.tenant_id, user_id=user.id, problem_id=paper.id, kind=paper.kind, verdict="AC",
        ))
        await db.flush()
        assert all(item.get("pid") != pid for item in (await lp._available(db, user, lesson)).values())
        await db.commit()

    url = f"/api/v1/lessons/{lesson_id}/practice"
    assert (await client.get(url, headers=headers)).json()["ready"]
    assert (await client.post(url + "/start", headers=headers)).json()["active"]


def test_wrong_delayed_answer_invites_a_third_day_and_fourteenth_day_check_when_possible():
    t = datetime(2026, 4, 5, 9, tzinfo=timezone.utc)
    state = lp._initial(t)
    state.update(day1_done=True, day1_correct=False, day1_at=(t + timedelta(days=1)).isoformat())
    assert lp._plan(state, 2, t + timedelta(days=3))[0] == "day3"
    assert lp._plan(state, 1, t + timedelta(days=3))[0] is None
    assert lp._plan(state, 1, t + timedelta(days=7))[0] == "day7"
    state.update(day3_done=True, day3_correct=False, day7_at=(t + timedelta(days=7)).isoformat(),
                 day7_done=True, day7_correct=True)
    assert lp._plan(state, 1, t + timedelta(days=14))[0] == "day14"
    state.update(day14_done=True)
    assert lp._plan(state, 0, t + timedelta(days=14)) == (None, None)
