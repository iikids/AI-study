from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.models.entities import GoalCheck, KnowledgeNode, Lesson, User, UserMastery
from app.routers.goal_checks import bank, normalized
from app.services.oi_lessons import demonstrations
from tests.conftest import login_as


def test_all_pilot_forms_and_demonstrations():
    root = get_settings().resolved_shared_specs_dir
    forms = bank(root)
    assert len(forms) == 3
    ids = set()
    for goals in forms.values():
        assert len(goals) == 4
        for goal in goals:
            assert len(goal["A"]) == len(goal["B"]) == 2 and len(goal["C"]) == 1
            for q in goal["A"] + goal["B"] + goal["C"]:
                assert q["prompt"] and q["why"] and q["answer"]
                if q["choices"]:
                    assert q["choices"].count(q["answer"]) == 1 and len(set(q["choices"])) == 3
                else:
                    assert all(str(int(d)) == d for d in q["answer"].split())
                ids.add(q["id"])
    assert len(ids) == 60
    assert normalized(" １０、 ７， 4, 1 ") == "10 7 4 1"
    examples = demonstrations(root)
    assert len(examples) == 16
    assert all(len(s["walkthrough"]) == 3 and s["change"] and "main(" in s["code"] for s in examples.values())


async def test_transfer_first_observation_is_isolated_and_delayed(client):
    h = await login_as(client, "student", "Student123!")
    peer = await login_as(client, "student2", "Student123!")
    coach = await login_as(client, "coach", "Coach123!")
    async with get_session_factory()() as db:
        lesson = await db.scalar(select(Lesson).join(KnowledgeNode).where(KnowledgeNode.code == "p0_06_single_loop"))
        uid = await db.scalar(select(User.id).where(User.username == "student"))
        before = await db.scalar(select(func.sum(UserMastery.mastery_score)).where(UserMastery.user_id == uid))
    path = f"/api/v1/lessons/{lesson.id}/goals"
    async def send(form, values):
        return await client.post(path, headers=h, json={"goal": 0, "form": form, "answers": values})

    assert (await client.get(path, headers=coach)).status_code == 403
    first = (await client.get(path, headers=h)).json()["groups"][0]
    assert first["form"] == "A" and first["last"] is None
    assert all("answer" not in q and "why" not in q for q in first["questions"])
    assert (await send("C", ["2 6 10 14"])).status_code == 409
    assert (await send("A", ["1"])).status_code == 400
    result = (await send("A", ["1,3,5", "9"])).json()["groups"][0]
    assert result["last"]["correct"] == [False, True] and result["form"] == "B"
    assert (await send("A", ["1 3 5 7", "9"])).json()["groups"][0]["last"]["correct"] == [False, True]
    result = (await send("B", ["10、7、4、1", "−2"])).json()["groups"][0]
    assert all(result["last"]["correct"]) and result["due"] and result["form"] is None
    assert (await send("C", ["2 6 10 14"])).status_code == 409
    assert (await client.get(path, headers=peer)).json()["groups"][0]["form"] == "A"
    async with get_session_factory()() as db:
        item = await db.scalar(select(GoalCheck).where(GoalCheck.user_id == uid, GoalCheck.form == "B"))
        item.due_at = datetime.now(timezone.utc) - timedelta(days=1)
        await db.commit()
    result = (await client.get(path, headers=h)).json()["groups"][0]
    assert result["last"] is None and result["form"] == "C"
    result = (await send("C", ["2 6 10 14"])).json()["groups"][0]
    assert result["last"]["correct"] == [True] and result["due"] is None
    async with get_session_factory()() as db:
        assert await db.scalar(select(func.sum(UserMastery.mastery_score)).where(UserMastery.user_id == uid)) == before
        assert len((await db.scalars(select(GoalCheck).where(GoalCheck.user_id == uid))).all()) == 3
