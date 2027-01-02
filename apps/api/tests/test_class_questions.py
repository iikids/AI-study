"""Class help is private and is followed by a fresh, independently judged exercise."""

from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.core.cache import cache
from app.core.database import get_session_factory
from app.core.security import hash_password
from app.models.entities import (
    AISession,
    ClassMember,
    ClassQuestion,
    ClassRoom,
    KnowledgeNode,
    Lesson,
    Problem,
    User,
)
from app.services.judge_client import judge_client
from tests.conftest import login_as

ASK = "/api/v1/class-questions"


@pytest.fixture
async def classroom(client, monkeypatch):
    async def judge(**kwargs):
        verdict = kwargs["code"]
        return {"verdict": verdict, "score": 100 if verdict == "AC" else 0, "max_score": 100}

    monkeypatch.setattr(judge_client, "judge_submission", judge)
    async with get_session_factory()() as db:
        teacher = await db.scalar(select(User).where(User.username == "coach"))
        tid = teacher.tenant_id
        test_password = "ClassTest123!"
        password_hash = hash_password(test_password)
        people = {}
        for name, role in (("asker", "student"), ("peer", "student"), ("othercoach", "coach")):
            people[name] = User(
                tenant_id=tid,
                username=name,
                display_name=name,
                password_hash=password_hash,
                role=role,
                enabled_competitions=["oi"],
            )
            db.add(people[name])
        await db.flush()
        group = ClassRoom(tenant_id=tid, coach_id=teacher.id, name="循环练习班", track_code="oi_cpp_0")
        other = ClassRoom(
            tenant_id=tid, coach_id=people["othercoach"].id, name="另一班", track_code="oi_cpp_0"
        )
        db.add_all([group, other])
        await db.flush()
        for who in ("asker", "peer"):
            db.add(ClassMember(tenant_id=tid, class_id=group.id, user_id=people[who].id))
        source = await db.scalar(select(KnowledgeNode).where(KnowledgeNode.code == "p0_06_single_loop"))
        node = KnowledgeNode(
            tenant_id=tid, track_id=source.track_id, code="ask_test", title="练习计数", phase=0
        )
        db.add(node)
        await db.flush()
        lesson = Lesson(tenant_id=tid, node_id=node.id, title="什么时候加一")
        db.add(lesson)
        ids = {}
        # Ineligible rows are deliberately easier than either valid check.
        for index, key in enumerate(
            ("original", "reserved", "example", "pending", "empty", "hinted", "wrong_node", "first", "second")
        ):
            problem = Problem(
                tenant_id=tid,
                track_id=node.track_id,
                node_id=source.id if key == "wrong_node" else node.id,
                competition="oi",
                kind="oi_code",
                slug=f"ask-{key}",
                pid=f"ask-{key}",
                title=f"练习 {key}",
                audit_status="unreviewed" if key == "pending" else "verified",
                usage_pools=[{"reserved": "exam_reserved", "example": "example"}.get(key, "practice_pool")],
                eval_spec={} if key == "empty" else {"testcases": [{"input": "", "output": "1"}]},
                difficulty_rating=750 + index,
            )
            db.add(problem)
            await db.flush()
            ids[key] = problem.id
        uid = people["asker"].id
        db.add(AISession(tenant_id=tid, user_id=uid, problem_id=ids["hinted"], messages=[]))
        await db.commit()

    return SimpleNamespace(
        student=await login_as(client, "asker", test_password),
        peer=await login_as(client, "peer", test_password),
        coach=await login_as(client, "coach", "Coach123!"),
        other=await login_as(client, "othercoach", test_password),
        uid=uid,
        class_id=group.id,
        other_id=other.id,
        lesson=lesson.id,
        node=node.id,
        ids=ids,
    )


async def ask(client, room, **context):
    payload = {"class_id": room.class_id, "text": "为什么计数多了一次？", **context}
    response = await client.post(ASK, headers=room.student, json=payload)
    assert response.status_code == 201, response.text
    return response.json()["id"]


async def state(client, headers, qid):
    response = await client.get(ASK, headers=headers)
    assert response.status_code == 200, response.text
    return next(item for item in response.json()["items"] if item["id"] == qid)


async def reply(client, headers, qid, text):
    response = await client.post(f"{ASK}/{qid}/reply", headers=headers, json={"text": text})
    assert response.status_code == 200, response.text
    assert response.json()["id"] == qid


async def submit(client, headers, pid, verdict):
    response = await client.post(
        f"/api/v1/problems/{pid}/submit", headers=headers, json={"language": "cpp17", "code": verdict}
    )
    assert response.status_code == 200, response.text
    return response.json()["learning"]


@pytest.mark.asyncio
async def test_question_is_private_to_student_and_current_teacher(client, classroom):
    room = classroom
    inbox = (await client.get(ASK, headers=room.student)).json()
    assert [group["id"] for group in inbox["classes"]] == [room.class_id]
    text = "电话 13800000000，邮箱 student@example.test。为什么计数多了一次？"
    ctx = {"text": text, "problem_id": room.ids["original"]}
    qid = await ask(client, room, **ctx)
    assert await ask(client, room, **ctx) == qid
    item = await state(client, room.coach, qid)
    assert item["state"] == "waiting" and item["node_id"] == room.node
    assert len(item["messages"]) == 1
    note = item["messages"][0]
    assert set(note) == {"role", "text", "at"}
    assert "为什么计数多了一次" in note["text"]
    async with get_session_factory()() as db:
        stored = await db.get(ClassQuestion, qid)
        assert stored.messages == item["messages"]
        assert "13800000000" not in str(stored.messages)
        assert "student@example.test" not in str(stored.messages)

    for forbidden in (room.peer, room.other):
        assert (await client.get(ASK, headers=forbidden)).json()["items"] == []
        r = await client.post(f"{ASK}/{qid}/reply", headers=forbidden, json={"text": "测试"})
        assert r.status_code == 404
    r = await client.post(f"{ASK}/{qid}/practice", headers=room.peer)
    assert r.status_code == 404
    for fields, status in (
        ({"class_id": room.other_id}, 403),
        ({"problem_id": room.ids["reserved"]}, 400),
        ({"problem_id": room.ids["pending"]}, 400),
        ({"text": "   "}, 400),
    ):
        payload = {"class_id": room.class_id, "text": "问一个问题", **fields}
        r = await client.post(ASK, headers=room.student, json=payload)
        assert r.status_code == status
    assert (await state(client, room.student, qid))["messages"] == [note]


@pytest.mark.asyncio
async def test_exam_lock_blocks_inbox_asking_reply_and_practice(client, classroom):
    room = classroom
    qid = await ask(client, room, lesson_id=room.lesson)
    assert (await state(client, room.coach, qid))["topic"] == "练习计数"
    await reply(client, room.coach, qid, "你能指出第一次不该加一的地方吗？")
    await cache.set_exam_lock(room.uid, "exam", "attempt", 120)
    try:
        for method, path, payload in (
            ("GET", ASK, None),
            ("POST", ASK, {"class_id": room.class_id, "text": "想再问一句"}),
            ("POST", f"{ASK}/{qid}/reply", {"text": "我还有个问题"}),
            ("POST", f"{ASK}/{qid}/practice", None),
        ):
            result = await client.request(method, path, json=payload, headers=room.student)
            assert result.status_code == 403 and result.json()["code"] == "EXAM_LOCKED"
    finally:
        await cache.clear_exam_lock(room.uid)
    assert (await state(client, room.student, qid))["state"] == "answered"
    check = await client.post(f"{ASK}/{qid}/practice", headers=room.student)
    assert check.status_code == 200 and check.json()["problem_id"] == room.ids["original"]


@pytest.mark.asyncio
async def test_question_retry_verify_and_ask_again(client, classroom):
    room = classroom
    qid = await ask(client, room, problem_id=room.ids["original"])
    url = f"{ASK}/{qid}/practice"
    before = await client.post(url, headers=room.student)
    assert before.status_code == 400 and before.json()["code"] == "NOT_READY"
    await reply(client, room.coach, qid, "看看加一这句写在条件里面还是外面。")
    item = await state(client, room.student, qid)
    assert item["state"] == "answered" and item["messages"][-1]["role"] == "coach"

    # Reopening the check cannot silently replace a fresh problem.
    for _ in range(2):
        check = await client.post(url, headers=room.student)
        assert check.status_code == 200 and check.json()["problem_id"] == room.ids["first"]
    assert (await state(client, room.coach, qid))["state"] == "checking"
    # A classmate solving the same task, or solving the original with help,
    # cannot close the question. Nor may an unavailable judge mark a failed check.
    await submit(client, room.peer, room.ids["first"], "AC")
    assert not (await submit(client, room.student, room.ids["original"], "AC"))["independent"]
    await submit(client, room.student, room.ids["first"], "SE")
    assert (await state(client, room.coach, qid))["state"] == "checking"
    resumed = await client.post(url, headers=room.student)
    assert resumed.json()["problem_id"] == room.ids["first"]
    await submit(client, room.student, room.ids["first"], "WA")
    assert (await state(client, room.student, qid))["state"] == "retry"
    await reply(client, room.student, qid, "我改了条件，还是多一次。")
    assert (await state(client, room.coach, qid))["state"] == "waiting"
    await reply(client, room.coach, qid, "请再核对循环的上限。")
    check = await client.post(url, headers=room.student)
    assert check.json()["problem_id"] == room.ids["second"]
    assert (await submit(client, room.student, room.ids["second"], "AC"))["independent"]
    assert (await state(client, room.coach, qid))["state"] == "verified"
    await reply(client, room.student, qid, "上限为零时怎么验证？")
    reopened = await state(client, room.coach, qid)
    assert reopened["state"] == "waiting" and len(reopened["messages"]) == 5

    await reply(client, room.coach, qid, "试着写出第一次判断时的值。")
    empty = await client.post(url, headers=room.student)
    assert empty.status_code == 404 and empty.json()["code"] == "NO_EXERCISE"
    assert empty.json()["detail"]
    assert (await state(client, room.student, qid))["state"] == "answered"
    await reply(client, room.student, qid, "我写出来了，能帮我看看吗？")
    assert (await state(client, room.coach, qid))["state"] == "waiting"


@pytest.mark.asyncio
async def test_another_answer_or_a_second_question_cannot_claim_an_active_check(client, classroom):
    room = classroom
    thread1 = await ask(client, room, problem_id=room.ids["original"])
    thread2 = await ask(client, room, lesson_id=room.lesson)
    assert thread1 != thread2
    for qid in (thread1, thread2):
        await reply(client, room.coach, qid, "用最小的例子走一遍。")
    first = await client.post(f"{ASK}/{thread1}/practice", headers=room.student)
    second = await client.post(f"{ASK}/{thread2}/practice", headers=room.student)
    assert first.json()["problem_id"] == room.ids["first"]
    assert second.json()["problem_id"] == room.ids["second"]
    await reply(client, room.student, thread1, "我想再确认一下初始值。")
    await submit(client, room.student, room.ids["first"], "AC")
    assert (await state(client, room.coach, thread1))["state"] == "waiting"
    assert (await state(client, room.coach, thread2))["state"] == "checking"
    await submit(client, room.student, room.ids["second"], "AC")
    assert (await state(client, room.student, thread2))["state"] == "verified"
