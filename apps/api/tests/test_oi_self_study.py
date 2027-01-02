"""Regression cases for student-facing lesson, reading and timing decisions."""

import json
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.database import get_session_factory
from app.models.entities import KnowledgeNode, Lesson, User, UserMastery
from app.services.oi_lessons import _fingerprint, refresh_unedited_material
from app.services.ai_gateway import _build_local_socratic_reply
from app.services.normalizers import grade_quick_checks
from tests.conftest import login_as


def test_handout_update_preserves_class_edits():
    old = {
        "intro": _fingerprint("第一个例子"),
        "text": _fingerprint("旧讲义"),
        "checks": [_fingerprint([{"id": "previous"}])],
    }
    lesson = Lesson(
        story_md="第一个例子", content_md="旧讲义", knowledge_md="旧讲义", quick_checks=[{"id": "teacher"}]
    )
    changes = dict(intro="新例子", body="新版讲义", checks=[{"id": "new"}])
    refresh_unedited_material(lesson, old, **changes)
    assert lesson.story_md == "新例子" and lesson.knowledge_md == lesson.content_md == "新版讲义"
    assert lesson.quick_checks == [{"id": "teacher"}]
    lesson.knowledge_md = "老师备课"
    lesson.quick_checks = [{"id": "previous"}]
    refresh_unedited_material(lesson, old, **changes)
    assert lesson.quick_checks == [{"id": "new"}] and lesson.knowledge_md == "老师备课"


@pytest.mark.asyncio
async def test_all_reading_goals_and_seeded_quizzes_are_aligned(client):
    root = Path(__file__).resolve().parents[3]
    goals = json.loads((root / "apps/web/src/lib/studyGoals.json").read_text(encoding="utf8"))
    async with get_session_factory()() as db:
        rows = (
            await db.execute(
                select(KnowledgeNode.code, Lesson)
                .join(Lesson, Lesson.node_id == KnowledgeNode.id)
                .where(KnowledgeNode.is_canonical.is_(True))
            )
        ).all()
        assert set(goals) == {code for code, _ in rows}
        assert len(rows) == 68 and sum(len(lesson.quick_checks) for _, lesson in rows) == 316
        for key, lesson in rows:
            assert goals[key]["steps"] and goals[key]["tryNext"]
            assert lesson.story_md and lesson.knowledge_md
            answers = {q["id"]: q["expected"] for q in lesson.quick_checks}
            assert grade_quick_checks(lesson.quick_checks, answers)["passed"]


@pytest.mark.asyncio
async def test_no_reset_on_repeated_intro_and_no_loop_after_all_courses(client):
    h = await login_as(client, "student", "Student123!")
    async with get_session_factory()() as db:
        student = await db.scalar(select(User).where(User.username == "student"))
        original = student.oi_rating
        nodes = (await db.scalars(select(KnowledgeNode).where(KnowledgeNode.is_canonical.is_(True)))).all()
        known = {
            m.node_id: m
            for m in (await db.scalars(select(UserMastery).where(UserMastery.user_id == student.id))).all()
        }
        for node in nodes:
            existing = known.get(node.id)
            if existing:
                existing.mastery_score = 91
            else:
                db.add(
                    UserMastery(
                        tenant_id=student.tenant_id,
                        node_id=node.id,
                        user_id=student.id,
                        mastery_score=91,
                        attempts_count=4,
                    )
                )
        from app.models.entities import MistakeBook

        for mistake in await db.scalars(select(MistakeBook).where(MistakeBook.user_id == student.id)):
            mistake.status = "resolved"
        await db.commit()
    result = await client.post("/api/v1/student/onboarding", headers=h, json={"mode": "zero_basis"})
    assert result.status_code == 200 and result.json()["oi_rating"] == original
    home = (await client.get("/api/v1/student/home", headers=h)).json()
    assert home["primary_cta"]["step"] == "考"
    assert home["primary_cta"]["node_id"] is None


def test_offline_help_explains_what_happens_to_unsaved_work():
    from types import SimpleNamespace

    responses = []
    for pace in ("primary", "junior", "senior"):
        response = _build_local_socratic_reply(
            level="L1",
            message="内存和硬盘有什么区别？",
            code=None,
            prompt_draft=None,
            last_verdict=None,
            lesson=SimpleNamespace(title="认识电脑", node=SimpleNamespace(code="p0_01_computer_env")),
            problem=None,
            asked_full_solution=False,
            pace=pace,
        )
        assert "保存" in response and "硬盘" in response and "内存" in response
        responses.append(response)
    assert len(set(responses)) == 3
