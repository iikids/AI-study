from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.core.database import get_session_factory
from app.models.entities import (
    ClassMember, KnowledgeNode, Lesson, LessonCompletion, LessonPractice, User, UserMastery,
)
from app.services.ai_gateway import _lesson_example, _worked_questions
from app.core.config import get_settings
from tests.test_class_questions import ask, classroom as classroom, reply

PATH = "/api/v1/student/study-plan"
HOME = "/api/v1/student/home"


async def test_choice_never_promotes_or_crosses_accounts(client, classroom):
    room = classroom
    async with get_session_factory()() as db:
        user = await db.get(User, room.uid)
        user.assigned_track_code = "oi_cpp_0"
        user.learning_pace = "primary"
        foreign = await db.scalar(select(KnowledgeNode.id).where(KnowledgeNode.code == "p5_03_network_flow"))
        await db.commit()

    async def save(**fields):
        return await client.patch(PATH, headers=room.student, json=fields)

    home = (await client.get(HOME, headers=room.student)).json()
    assert home["study_plan"]["reading_mode"] == "early" and home["study_plan"]["minutes"] == 10
    first = home["first_node"]["id"]
    assert (await save(minutes=30)).status_code == 422
    assert (await save(checkpoint=-1)).status_code == 422
    assert (await save(user_id=room.uid)).status_code == 422
    assert (await save(node_id=foreign, step="lecture")).status_code == 403
    assert (await save(node_id="bad", step="lecture")).status_code == 403
    assert (await client.get(PATH, headers=room.coach)).status_code == 403
    result = await save(node_id=first, step="lecture", checkpoint=2, reading_mode="contest", minutes=40)
    assert result.status_code == 200, result.text
    resumed = (await client.get(HOME, headers=room.student)).json()
    assert resumed["primary_cta"]["step"] == "续读" and "第 3 段" in resumed["primary_cta"]["subtitle"]
    assert resumed["study_plan"]["minutes"] == 40
    assert (await client.get(PATH, headers=room.peer)).json()["node_id"] is None
    await save(goal="practice")
    assert (await client.get(HOME, headers=room.student)).json()["primary_cta"]["route"].endswith("tab=drill")
    async with get_session_factory()() as db:
        user = await db.get(User, room.uid)
        assert user.learning_pace == "primary"
        assert not await db.scalar(select(func.count()).select_from(UserMastery).where(UserMastery.user_id == user.id))
        assert not await db.scalar(select(func.count()).select_from(LessonCompletion).where(LessonCompletion.user_id == user.id))


async def test_due_review_overrides_reading_but_does_not_block_new_lesson(client, classroom):
    room = classroom
    now = datetime.now(timezone.utc)
    async with get_session_factory()() as db:
        user = await db.get(User, room.uid)
        user.assigned_track_code = "oi_cpp_0"
        first = await db.scalar(select(KnowledgeNode).where(KnowledgeNode.code == "p0_01_computer_env"))
        lesson = await db.scalar(select(Lesson).where(Lesson.node_id == first.id))
        record = LessonPractice(
            tenant_id=user.tenant_id, user_id=user.id, lesson_id=lesson.id, node_id=first.id,
            next_review_at=now - timedelta(days=3), state={"fail_streak": 2, "repair": True},
        )
        db.add(record)
        await db.commit()
        key = record.id
    result = (await client.get(HOME, headers=room.student)).json()
    assert result["primary_cta"]["route"] == f"/student/learn?node={first.id}&tab=drill"
    assert len(result["study_plan"]["reviews"]) == 1
    assert result["study_plan"]["alternative"]["step"] == "学"
    assert not (await client.get(HOME, headers=room.peer)).json()["study_plan"]["reviews"]
    async with get_session_factory()() as db:
        record = await db.get(LessonPractice, key)
        record.next_review_at = now + timedelta(days=1)
        await db.commit()
    assert (await client.get(HOME, headers=room.student)).json()["primary_cta"]["step"] == "学"


async def test_only_current_coach_sees_attention_no_private_payload(client, classroom):
    room = classroom
    url = f"/api/v1/coach/classes/{room.class_id}/attention"
    assert (await client.get(url, headers=room.peer)).status_code == 403
    assert (await client.get(url, headers=room.other)).status_code == 404
    qid = await ask(client, room, lesson_id=room.lesson)
    async with get_session_factory()() as db:
        entry = await db.get(User, room.uid)
        db.add(LessonPractice(
            tenant_id=entry.tenant_id, user_id=room.uid, node_id=room.node, lesson_id=room.lesson,
            state={"fail_streak": 2, "active": {"token": "private-token"}},
            next_review_at=datetime.now(timezone.utc) - timedelta(days=4),
        ))
        await db.commit()
    report = await client.get(url, headers=room.coach)
    assert report.status_code == 200, report.text
    data = report.json()
    assert data["counts"] == {"question": 1, "stuck": 1, "late": 1}
    assert data["students"][0]["question_id"] == qid
    assert "private-token" not in report.text and "计数多了" not in report.text
    await reply(client, room.coach, qid, "先检查等号。")
    assert (await client.get(url, headers=room.coach)).json()["counts"].get("recheck") == 1
    async with get_session_factory()() as db:
        member = await db.scalar(select(ClassMember).where(ClassMember.user_id == room.uid))
        await db.delete(member)
        await db.commit()
    result = (await client.get(url, headers=room.coach)).json()
    assert result["total"] == 1 and result["counts"] == {}


def test_specific_local_examples_across_all_lessons():
    data = _worked_questions(get_settings().resolved_shared_specs_dir)
    assert len(data) == 68
    for code, questions in data.items():
        assert questions[0]["question"] in _lesson_example(code, "举个例子", 0)
        assert questions[0]["answer"] in _lesson_example(code, "还是没懂", 2)
    assert not _lesson_example("unknown", "举个例子", 0)


async def test_release_is_idempotent_and_preserves_edits(client):
    from scripts.oi_release import update

    async with get_session_factory()() as db:
        root = get_settings().resolved_shared_specs_dir
        first = await db.scalar(select(Lesson).join(KnowledgeNode).where(
            KnowledgeNode.code == "p0_01_computer_env",
        ))
        first.knowledge_md = "课堂补充"
        first.quick_checks = [{"id": "mine"}]
        slides = first.slides_md
        await db.commit()
        plan = await update(db, "default", root)
        assert not db.dirty and not db.new
        assert plan["preserved"]["p0_01_computer_env"] == ["knowledge_md", "quick_checks"]
        applied = await update(db, "default", root, apply=True)
        assert applied["new_exercises"] == 0 and not applied["changes"]
        await db.refresh(first)
        assert first.knowledge_md == "课堂补充" and first.quick_checks == [{"id": "mine"}]
        assert first.slides_md == slides
