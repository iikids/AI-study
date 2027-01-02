"""A01, A02 and A08 regression checks against an isolated in-memory class."""

from types import SimpleNamespace
from itertools import product

import httpx
import pytest
from sqlalchemy import select

from app.core.database import get_session_factory
from app.models.entities import AISession, KnowledgeNode, User, UserMastery, UserNodeOverride
from app.routers.diagnostic_v3 import _placement_possible, diagnostic_quick_placement
from app.routers.exams import _has_exam_work
from app.routers.problems import DEFAULT_CPP_STARTER
from app.schemas.api import QuickPlacementRequest, SubmitProblemRequest
from app.services.exam_score_estimator import estimate_student_exam_readiness
from app.services.judge_client import judge_client
from tests.diagnosis_fixtures import add_assessment_problems
from tests.conftest import login_as


@pytest.mark.asyncio
async def test_only_choices_never_place_a_new_student() -> None:
    beginner = SimpleNamespace(assigned_track_code="oi_cpp_0", oi_rating=600)
    for choices in product("ABCD", repeat=5):
        result = await diagnostic_quick_placement(QuickPlacementRequest(), beginner)
        assert result["current_question"]["difficulty_tier"] == 1
        for letter in choices:
            qid = result["current_question"]["id"]
            history = [*result["history"], {"question_id": qid, "answer": letter}]
            result = await diagnostic_quick_placement(QuickPlacementRequest(action="answer", history=history), beginner)
        assert result["recommended_preset"] in ("beginner_45", "csp_j_90")
        assert result["placement_ready"] is False
        if len(set(choices)) == 1:
            assert result["recommended_preset"] == "beginner_45"
            assert result["correct_count"] <= 2


@pytest.mark.asyncio
async def test_blank_and_only_choices_do_not_change_progress(client: httpx.AsyncClient) -> None:
    hdr = await login_as(client, "student", "Student123!")
    before = (await client.get("/api/v1/student/home", headers=hdr)).json()
    for only_choices in (False, True):
        response = await client.post(
            "/api/v1/diagnostic/sessions/start", headers=hdr, json={"preset": "provincial_180", "resume": False}
        )
        assert response.status_code == 201, response.text
        sess = response.json()
        answers = {q["item_id"]: "B" for q in sess["objective_items"]} if only_choices else {}
        report = (await client.post(
            f"/api/v1/diagnostic/sessions/{sess['id']}/finish",
            headers=hdr,
            json={"objective_answers": answers},
        )).json()
        assert report["status"] == "submitted"
        assert not report["placement_ready"]
        assert report["exempted_nodes_count"] == 0
        assert report["updated_nodes"] == []
        assert report["recommended_start_node"] is None
        assert report["oi_rating"] == before["student"]["oi_rating"]
        assert report["stage_label"] == before["current_stage"]["title"]
        after = (await client.get("/api/v1/student/home", headers=hdr)).json()
        assert after["primary_cta"] == before["primary_cta"]
        assert after["needs_onboarding"] == before["needs_onboarding"]
        assert after["radar_5dim"] == before["radar_5dim"]


@pytest.mark.asyncio
async def test_override_alone_cannot_raise_exam_score(client: httpx.AsyncClient) -> None:
    async with get_session_factory()() as db:
        user = (await db.execute(select(User).where(User.username == "student"))).scalar_one()
        existing = set((await db.execute(
            select(UserMastery.node_id).where(UserMastery.user_id == user.id)
        )).scalars())
        node = (await db.execute(
            select(KnowledgeNode).where(
                KnowledgeNode.tenant_id == user.tenant_id, KnowledgeNode.is_canonical.is_(True),
                KnowledgeNode.phase == 0, KnowledgeNode.id.notin_(existing),
            ).order_by(KnowledgeNode.sort_order).limit(1)
        )).scalar_one()
        before = await estimate_student_exam_readiness(db, user)
        db.add(UserNodeOverride(
            user_id=user.id, tenant_id=user.tenant_id, node_id=node.id, override_type="diagnostic_exempt",
        ))
        await db.flush()
        after = await estimate_student_exam_readiness(db, user)
        assert before["exams"] == after["exams"]
        assert not after["exams"][-1]["estimate_ready"]


def test_mock_exam_does_not_withdraw_points_for_blank_controls() -> None:
    code = SimpleNamespace(kind="oi_code", starter_code={"cpp17": "// starter"})
    obj = SimpleNamespace(kind="oi_objective", eval_spec={"questions": [{"id": "1"}]})
    for starter in (None, "", "  ", "// starter", DEFAULT_CPP_STARTER):
        assert not _has_exam_work(code, SubmitProblemRequest(code=starter))
    for answer in ({}, {"1": []}, {"1": " "}, {"1": None}, {"other": "A"}):
        assert not _has_exam_work(obj, SubmitProblemRequest(answers=answer))
    assert _has_exam_work(code, SubmitProblemRequest(code="int main(){}"))
    assert _has_exam_work(obj, SubmitProblemRequest(answers={"1": "A"}))

@pytest.mark.asyncio
async def test_beginner_can_skip_every_question_without_being_pushed_into_algorithms() -> None:
    beginner = SimpleNamespace(assigned_track_code="oi_cpp_0", oi_rating=600)
    result = await diagnostic_quick_placement(QuickPlacementRequest(), beginner)
    for _ in range(5):
        item = result["current_question"]
        assert item["difficulty_tier"] == 1
        history = [*result["history"], {"question_id": item["id"], "answer": "?"}]
        result = await diagnostic_quick_placement(QuickPlacementRequest(action="answer", history=history), beginner)
    assert result["completed"] and not result["placement_ready"]
    assert result["items"][0]["prompt_md"] and result["items"][0]["explanation"]


@pytest.mark.asyncio
async def test_assisted_perfect_score_never_skips_courses(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    hdr = await login_as(client, "student", "Student123!")
    home = (await client.get("/api/v1/student/home", headers=hdr)).json()
    uid = home["student"]["id"]
    await add_assessment_problems(uid, 0, [680, 840])
    response = await client.post(
        "/api/v1/diagnostic/sessions/start", headers=hdr, json={"preset": "beginner_45", "resume": False}
    )
    sess = response.json()
    assert not sess["practice_only"]
    async with get_session_factory()() as db:
        student = await db.get(User, uid)
        for p in sess["coding_problems"]:
            db.add(AISession(tenant_id=student.tenant_id, user_id=uid, problem_id=p["id"]))
        await db.commit()

    async def fake_ac(**kwargs):
        return {"verdict": "AC", "score": 100, "max_score": 100}

    monkeypatch.setattr(judge_client, "judge_submission", fake_ac)
    base = f"/api/v1/diagnostic/sessions/{sess['id']}"
    for task in sess["coding_problems"]:
        r = await client.post(
            f"{base}/submit-code", headers=hdr, json={"problem_id": task["id"], "code": "int main(){}"}
        )
        assert r.status_code == 200
    response = await client.post(f"{base}/finish", headers=hdr, json={})
    assert response.status_code == 200
    report = response.json()
    assert report["coding_score"] == report["coding_max_score"] == 60
    assert not report["placement_ready"] and report["exempted_nodes_count"] == 0
    assert report["oi_rating"] == home["student"]["oi_rating"]
    assert (await client.post(f"{base}/finish", headers=hdr, json={})).json() == report

def test_assisted_points_do_not_count_toward_skip_threshold() -> None:
    assert _placement_possible("csp_s_120", [25, 25], 70)
    assert not _placement_possible("csp_s_120", [20, 25], 70)
    assert not _placement_possible("beginner_45", [50], 50)
    assert not _placement_possible("unit_30", [30, 30], 60)
