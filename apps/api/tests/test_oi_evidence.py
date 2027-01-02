"""Backend contracts for independent practice and mistake reviews, with a local fake judge."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.core.database import get_session_factory
from app.models.entities import (
    AISession,
    ClassQuestion,
    ClassRoom,
    Exam,
    ExamAttempt,
    KnowledgeNode,
    MistakeBook,
    Problem,
    Submission,
    User,
)
from app.services import adaptive_engine
from app.services.judge_client import judge_client
from tests.conftest import login_as


@pytest.fixture
async def oi_lab(client, monkeypatch):
    headers = await login_as(client, "student", "Student123!")
    now = [datetime.now(timezone.utc)]

    async def judge(**kwargs):
        verdict = kwargs["code"]
        return {"verdict": verdict, "score": {"AC": 100, "PA": 80}.get(verdict, 0), "max_score": 100}

    monkeypatch.setattr(judge_client, "judge_submission", judge)
    monkeypatch.setattr(adaptive_engine, "_utcnow", lambda: now[0])
    async with get_session_factory()() as db:
        student = await db.scalar(select(User).where(User.username == "student"))
        node = await db.scalar(select(KnowledgeNode).where(KnowledgeNode.code == "p5_03_network_flow"))
        ids = {}
        for key in [
            "new1",
            "new2",
            "new3",
            "new4",
            "new5",
            "empty",
            "exam",
            "blocked",
            "unchecked",
            "example",
            "hinted",
        ]:
            p = Problem(
                tenant_id=student.tenant_id,
                track_id=node.track_id,
                node_id=node.id,
                pid="lab-" + key,
                slug="lab-" + key,
                competition="oi",
                title="练习 " + key,
                kind="oi_code",
                audit_status={"blocked": "needs_fix", "unchecked": "unreviewed"}.get(key, "verified"),
                usage_pools=[{"exam": "exam_reserved", "example": "example"}.get(key, "practice_pool")],
                eval_spec={} if key == "empty" else {"testcases": [{"input": "", "expected_output": key}]},
                difficulty_rating=1300,
            )
            db.add(p)
            await db.flush()
            ids[key] = p.id
        db.add(
            AISession(tenant_id=student.tenant_id, user_id=student.id, problem_id=ids["hinted"], messages=[])
        )
        await db.commit()

    async def submit(key, verdict="AC", review=None):
        payload = {"language": "cpp17", "code": verdict}
        if review:
            payload["review_mistake_id"] = review
        r = await client.post(f"/api/v1/problems/{ids[key]}/submit", json=payload, headers=headers)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["learning"] == body["details"]["learning"]
        return body

    return headers, submit, ids, now


@pytest.mark.asyncio
async def test_help_or_retry_cannot_become_delayed_evidence(client, oi_lab):
    headers, submit, ids, now = oi_lab
    for key in ("example", "hinted"):
        out = await submit(key)
        assert out["learning"]["kind"] == "assisted"
        assert not out["learning"]["independent"] and out["rating_delta"] == 0
    await submit("new1", "WA")
    viewed = await client.post(f"/api/v1/problems/{ids['new1']}/view-solution", headers=headers)
    assert viewed.status_code == 200
    assert (await submit("new1"))["learning"]["kind"] == "assisted"
    now[0] += timedelta(days=2)
    first = await submit("new2")
    assert first["learning"]["kind"] == "first_independent" and not first["node_mastered_now"]
    # Keep stored timestamps aligned with the simulated local clock.
    async with get_session_factory()() as db:
        s = await db.get(Submission, first["id"])
        s.created_at = now[0]
        await db.commit()
    assert (await submit("new2"))["mastery_delta"] == 0
    same = await submit("new3")
    assert same["learning"]["kind"] == "same_day" and same["new_node_mastery"] < 80
    now[0] += timedelta(days=1)
    other_day = await submit("new4")
    assert other_day["node_mastered_now"] and other_day["learning"]["kind"] == "mastered"


@pytest.mark.asyncio
async def test_only_a_fresh_cross_day_variant_closes_mistake(client, oi_lab):
    headers, submit, ids, now = oi_lab
    await submit("new1", "WA")
    async with get_session_factory()() as db:
        m = await db.scalar(select(MistakeBook).where(MistakeBook.problem_id == ids["new1"]))
        mid = m.id
    url = f"/api/v1/mistakes/{mid}"
    q = await client.post(url + "/resolve", json={"note": "我想再试一道。"}, headers=headers)
    assert q.status_code == 200
    assert q.json()["status"] == "open" and q.json()["review_count"] == 0
    items = (await client.get(url + "/variants", headers=headers)).json()["variants"]
    assert len(items) > 0
    assert {p["id"] for p in items} <= {ids["new" + str(i)] for i in range(2, 6)}
    assert not (await submit("new2", review=mid))["learning"]["review_resolved"]
    now[0] += timedelta(days=1)
    assert not (await submit("hinted", review=mid))["learning"]["review_resolved"]
    assert not (await submit("new2", review=mid))["learning"]["review_resolved"]
    assert (await submit("new3", review=mid))["learning"]["review_resolved"]
    async with get_session_factory()() as db:
        old = await db.get(MistakeBook, mid)
        assert old.status == "resolved" and old.review_count == 1
        assert old.wrong_detail["verified_by"]


@pytest.mark.asyncio
async def test_oi_quality_gate_never_falls_back_to_unverified(client, oi_lab):
    headers, submit, ids, now = oi_lab
    query = "/api/v1/problems?competition=oi&q=lab-"
    rows = (await client.get(query, headers=headers)).json()["items"]
    seen = {r["id"] for r in rows}
    assert ids["new1"] in seen
    assert not seen.intersection(ids[k] for k in ["unchecked", "empty", "exam", "blocked"])
    for key in ["unchecked", "empty", "exam", "blocked"]:
        url = f"/api/v1/problems/{ids[key]}"
        assert (await client.get(url, headers=headers)).status_code == 404
        assert (await client.post(url + "/submit", headers=headers, json={"code": "AC"})).status_code == 404
    out = await submit("new1", "SE")
    assert out["learning"]["kind"] == "unverified"
    assert out["rating_delta"] == out["mastery_delta"] == 0
    assert not out["added_to_mistakes"]
    unchanged = (await client.get(f"/api/v1/problems/{ids['new1']}", headers=headers)).json()
    assert unchanged["user_status"]["attempts"] == 0
    assert (await submit("new1"))["learning"]["independent"] is True


@pytest.mark.asyncio
async def test_teacher_reply_is_problem_specific_help(client, oi_lab):
    _, submit, ids, _ = oi_lab
    async with get_session_factory()() as db:
        user = await db.scalar(select(User).where(User.username == "student"))
        classroom = await db.scalar(select(ClassRoom).where(ClassRoom.tenant_id == user.tenant_id))
        for key, state in [("new1", "answered"), ("new2", "waiting"), ("new3", "waiting")]:
            db.add(
                ClassQuestion(
                    tenant_id=user.tenant_id,
                    student_id=user.id,
                    class_id=classroom.id,
                    problem_id=ids[key],
                    state=state,
                    messages=[{"role": "coach", "text": "请核对端点。"}] if key == "new3" else [],
                )
            )
        await db.commit()
    assert (await submit("new1"))["learning"]["kind"] == "assisted"
    assert (await submit("new2"))["learning"]["kind"] == "first_independent"
    assert (await submit("new3"))["learning"]["kind"] == "assisted"


@pytest.mark.asyncio
async def test_next_day_prioritizes_an_unseen_verified_problem(client, oi_lab):
    from app.services.learning_evidence import independent_node_ids, next_study_day

    headers, submit, ids, now = oi_lab
    assert next_study_day(datetime(2026, 3, 1, 15, 59, tzinfo=timezone.utc)) == datetime(
        2026, 3, 1, 16, 0, tzinfo=timezone.utc
    )
    await submit("new1")
    async with get_session_factory()() as db:
        user = await db.scalar(select(User).where(User.username == "student"))
        node = (await db.get(Problem, ids["new1"])).node_id
        assert node in await independent_node_ids(db, user)
    now[0] = next_study_day(now[0])
    res = await client.get("/api/v1/adaptive/next-problem", headers=headers, params={"node_id": node})
    body = res.json()
    assert body["recommendation"]["is_review"] is True
    assert body["problem"]["id"] in {ids["new" + str(i)] for i in range(2, 6)}


@pytest.mark.asyncio
async def test_partial_score_and_later_correction_are_not_a_fresh_success(client, oi_lab):
    headers, submit, ids, _ = oi_lab
    out = await submit("new1", "PA")
    assert out["added_to_mistakes"] and not out["learning"]["independent"]
    detail = await client.get(f"/api/v1/problems/{ids['new1']}", headers=headers)
    assert detail.json()["user_status"]["solved"] is False
    fixed = await submit("new1", "AC")
    assert fixed["learning"]["kind"] == "repeat"
    assert fixed["learning"]["independent"] is False


@pytest.mark.asyncio
async def test_reserved_problem_allows_run_only_in_own_paper_then_upsolve(client, oi_lab, monkeypatch):
    headers, submit, ids, now = oi_lab

    async def run(**kwargs):
        return {"status": "OK", "stdout": "1", "stderr": ""}

    monkeypatch.setattr(judge_client, "run_code", run)
    async with get_session_factory()() as db:
        u = await db.scalar(select(User).where(User.username == "student"))
        p = await db.get(Problem, ids["exam"])
        paper = Exam(
            tenant_id=u.tenant_id,
            track_id=p.track_id,
            track_code="oi_csp_j",
            competition="oi",
            title="复核",
            problem_ids=[p.id],
        )
        db.add(paper)
        await db.flush()
        attempt = ExamAttempt(
            user_id=u.id,
            tenant_id=u.tenant_id,
            exam_id=paper.id,
            ends_at=now[0] + timedelta(minutes=10),
        )
        db.add(attempt)
        await db.commit()
    url = f"/api/v1/problems/{ids['exam']}"
    assert (
        await client.post(url + "/run", headers=headers, json={"language": "cpp17", "code": "ok"})
    ).status_code == 200
    assert (await client.post(url + "/submit", headers=headers, json={"code": "AC"})).status_code == 404
    async with get_session_factory()() as db:
        att = await db.get(ExamAttempt, attempt.id)
        att.status = "submitted"
        att.report = {"item_results": [{"problem_id": ids["exam"]}]}
        await db.commit()
    assert (await client.get(url, headers=headers)).status_code == 200
    assert (await submit("exam"))["learning"]["kind"] == "repeat"


@pytest.mark.asyncio
async def test_retry_after_judge_failure_keeps_the_delayed_check(client, oi_lab):
    headers, submit, ids, now = oi_lab
    await submit("new1")
    async with get_session_factory()() as db:
        node = (await db.get(Problem, ids["new1"])).node_id
    now[0] += timedelta(days=1)

    async def recommend():
        r = await client.get(
            "/api/v1/adaptive/next-problem",
            headers=headers,
            params={"node_id": node, "exclude_ids": ",".join(ids[k] for k in ("new3", "new4", "new5"))},
        )
        return r.json()["problem"]["id"]

    assert await recommend() == ids["new2"]
    out = await submit("new2", "SE")
    assert out["learning"]["kind"] == "unverified"
    assert await recommend() == ids["new2"]
    retry = await submit("new2")
    assert retry["learning"]["kind"] == "mastered"
    assert retry["learning"]["independent"]
