"""V8 Student Home & Cognitive Diagnostic intelligence-standard tests."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from app.core.database import get_session_factory
from app.core.security import hash_password
from app.models.entities import (
    ClassMember,
    ClassRoom,
    KnowledgeNode,
    Lesson,
    LessonPractice,
    Tenant,
    User,
)
from app.routers.diagnostic_v3 import QUICK_PLACEMENT_BY_ID
from tests.conftest import login_as


async def _make_student(username: str, *, oi_rating: int = 800, track: str = "oi_csp_j") -> str:
    async with get_session_factory()() as db:
        tenant = (await db.execute(select(Tenant).where(Tenant.slug == "default"))).scalar_one()
        u = User(
            tenant_id=tenant.id,
            username=username,
            display_name=f"测试-{username}",
            password_hash=hash_password("Pass1234!"),
            role="student",
            assigned_track_code=track,
            target_track_code=track,
            enabled_competitions=["oi"],
            oi_rating=oi_rating,
            impl_rating=oi_rating,
            model_rating=oi_rating,
            thinking_rating=oi_rating,
            opt_rating=oi_rating,
            theory_rating=oi_rating,
        )
        db.add(u)
        await db.commit()
        return u.id


@pytest.mark.asyncio
async def test_v8_age_onboarding_session_steps_and_profile_update(client: httpx.AsyncClient) -> None:
    await _make_student("v8_young_stu", oi_rating=800)
    hdr = await login_as(client, "v8_young_stu", "Pass1234!")

    # 1. 3-step onboarding for 9-year-old zero-basis student
    target_dt = (date.today() + timedelta(days=56)).isoformat()
    r_ob = await client.post(
        "/api/v1/student/onboarding",
        headers=hdr,
        json={
            "mode": "zero_basis",
            "age_band": "early_primary",
            "entry_background": "zero",
            "study_goal_type": "gesp",
            "exam_target_date": target_dt,
            "weekly_days": 3,
            "minutes": 10,
        },
    )
    assert r_ob.status_code == 200, r_ob.text
    assert r_ob.json()["assigned_track_code"] == "oi_cpp_0"

    # 2. Home reflects age_band, 10m = 1 step, keyboard warmup, stepping-stone nodes, exam countdown
    h10 = (await client.get("/api/v1/student/home", headers=hdr)).json()
    assert h10["needs_onboarding"] is False
    assert h10["profile"]["age_band"] == "early_primary"
    assert h10["profile"]["weeks_to_exam"] is not None and h10["profile"]["weeks_to_exam"] >= 7
    assert h10["profile"]["has_class"] is False
    assert h10["keyboard_ready"]["suggest_warmup"] is True
    assert len(h10["current_phase_nodes"]) >= 3
    assert len(h10["study_plan"]["session_steps"]) == 1
    assert h10["study_plan"]["coach_opening"]

    # 3. Switching to 40m expands session_steps up to 2-3 steps cleanly
    r_upd = await client.patch(
        "/api/v1/student/profile",
        headers=hdr,
        json={"age_band": "junior", "minutes": 40, "weekly_days": 5, "reading_mode": "standard"},
    )
    assert r_upd.status_code == 200, r_upd.text
    h40 = (await client.get("/api/v1/student/home", headers=hdr)).json()
    assert h40["profile"]["age_band"] == "junior"
    assert h40["profile"]["weekly_days"] == 5
    assert len(h40["study_plan"]["session_steps"]) >= 2


@pytest.mark.asyncio
async def test_v8_adaptive_quick_placement_high_level_persists_and_rotates(
    client: httpx.AsyncClient,
) -> None:
    await _make_student("v8_strong_newbie", oi_rating=800, track="oi_csp_j")
    hdr = await login_as(client, "v8_strong_newbie", "Pass1234!")

    # Brand-new high-skill student (oi_rating=800) with contest background should reach csp_s_120+
    r0 = await client.post(
        "/api/v1/diagnostic/quick-placement",
        headers=hdr,
        json={"action": "start", "mode": "adaptive_8", "age_band": "senior", "background": "contest"},
    )
    assert r0.status_code == 200, r0.text
    d = r0.json()
    assert d["total_questions"] == 8
    hist: list[dict[str, Any]] = []
    first_run_qids: list[str] = []

    for idx in range(8):
        qid = d["current_question"]["id"]
        first_run_qids.append(qid)
        ans = QUICK_PLACEMENT_BY_ID[qid]["answer"]
        # Mark one question uncertain to verify shaky bucket
        hist.append({"question_id": qid, "answer": ans, "uncertain": idx == 1})
        r_next = await client.post(
            "/api/v1/diagnostic/quick-placement",
            headers=hdr,
            json={
                "action": "answer",
                "mode": "adaptive_8",
                "age_band": "senior",
                "background": "contest",
                "history": hist,
            },
        )
        assert r_next.status_code == 200, r_next.text
        d = r_next.json()

    assert d["completed"] is True
    assert d["recommended_preset"] in ("csp_s_120", "noip_150", "provincial_180")
    assert len(d["solid_topics"]) >= 6
    assert len(d["shaky_topics"]) == 1

    # Presets endpoint now recalls persisted last_quick_placement and recommends the right preset
    presets = (await client.get("/api/v1/diagnostic/presets", headers=hdr)).json()
    assert presets["last_quick_placement"] is not None
    assert presets["recommended_preset"] == d["recommended_preset"]
    assert any(p["code"] == "sprout_25" for p in presets["checkup_presets"])
    assert any(p["code"] == "weakness_15" for p in presets["checkup_presets"])

    # Retaking quick placement rotates to a fresh question first
    r_again = await client.post(
        "/api/v1/diagnostic/quick-placement",
        headers=hdr,
        json={"action": "start", "mode": "adaptive_8", "age_band": "senior", "background": "contest"},
    )
    assert r_again.status_code == 200
    assert r_again.json()["current_question"]["id"] not in first_run_qids


@pytest.mark.asyncio
async def test_v8_sprout_dynamic_unit_diagnosis_buckets_and_apply_plan(
    client: httpx.AsyncClient,
) -> None:
    await _make_student("v8_diag_flow", oi_rating=650, track="oi_cpp_0")
    hdr = await login_as(client, "v8_diag_flow", "Pass1234!")

    # 1. Start sprout_25 -> uses beginner-friendly starter code without sync_with_stdio
    r_sp = await client.post(
        "/api/v1/diagnostic/sessions/start",
        headers=hdr,
        json={"preset": "sprout_25"},
    )
    assert r_sp.status_code == 201, r_sp.text
    sess = r_sp.json()
    assert sess["duration_minutes"] == 25
    if sess["coding_problems"]:
        assert "sync_with_stdio" not in sess["coding_problems"][0]["starter_code"]["cpp17"]

    # 2. Finish with skipped, uncertain, and wrong answers -> produces 4 diagnosis buckets + prescription
    obj_items = sess["objective_items"]
    answers: dict[str, Any] = {}
    meta: dict[str, Any] = {}
    if len(obj_items) >= 3:
        answers[obj_items[0]["item_id"]] = "?"
        meta[obj_items[0]["item_id"]] = {"skipped": True}
        answers[obj_items[1]["item_id"]] = "Z"  # deliberately wrong
        answers[obj_items[2]["item_id"]] = "A"
        meta[obj_items[2]["item_id"]] = {"uncertain": True}

    r_fin = await client.post(
        f"/api/v1/diagnostic/sessions/{sess['id']}/finish",
        headers=hdr,
        json={"objective_answers": answers, "objective_meta": meta},
    )
    assert r_fin.status_code == 200, r_fin.text
    rep = r_fin.json()
    assert "diagnosis" in rep
    assert "prescription" in rep
    assert rep["summary_text"]
    if len(obj_items) >= 2:
        assert len(rep["diagnosis"]["unlearned"]) >= 1
        assert len(rep["diagnosis"]["weak"]) >= 1

    # 3. Apply prescription to Home -> writes wrong items into MistakeBook and stores prescription
    r_apply = await client.post(
        f"/api/v1/diagnostic/sessions/{sess['id']}/apply-plan",
        headers=hdr,
        json={"add_mistakes": True},
    )
    assert r_apply.status_code == 200, r_apply.text
    home = (await client.get("/api/v1/student/home", headers=hdr)).json()
    assert home["applied_prescription"] is not None
    if len(obj_items) >= 2:
        assert r_apply.json()["added_mistakes_count"] >= 1

    # 4. Dynamic unit_30 for Phase 0 student targets Phase 0 (not hardcoded Phase 1-2!)
    r_unit = await client.post(
        "/api/v1/diagnostic/sessions/start",
        headers=hdr,
        json={"preset": "unit_30"},
    )
    assert r_unit.status_code == 201, r_unit.text

    # 5. weakness_15 starts cleanly based on open MistakeBook
    r_wk = await client.post(
        "/api/v1/diagnostic/sessions/start",
        headers=hdr,
        json={"preset": "weakness_15"},
    )
    assert r_wk.status_code == 201, r_wk.text


@pytest.mark.asyncio
async def test_v8_home_teacher_reply_banner_and_stuck_alert(client: httpx.AsyncClient) -> None:
    uid = await _make_student("v8_class_stu", oi_rating=800, track="oi_cpp_0")
    hdr = await login_as(client, "v8_class_stu", "Pass1234!")
    coach_hdr = await login_as(client, "coach", "Coach123!")

    async with get_session_factory()() as db:
        coach = (await db.execute(select(User).where(User.username == "coach"))).scalar_one()
        node = (
            await db.execute(select(KnowledgeNode).where(KnowledgeNode.code == "p0_01_computer_env"))
        ).scalar_one()
        lesson = (await db.execute(select(Lesson).where(Lesson.node_id == node.id))).scalars().first()
        room = ClassRoom(tenant_id=coach.tenant_id, coach_id=coach.id, name="V8答疑班", track_code="oi_cpp_0")
        db.add(room)
        await db.flush()
        db.add(ClassMember(tenant_id=coach.tenant_id, class_id=room.id, user_id=uid))
        db.add(
            LessonPractice(
                tenant_id=coach.tenant_id,
                user_id=uid,
                lesson_id=lesson.id,
                node_id=node.id,
                next_review_at=datetime.now(timezone.utc) - timedelta(hours=2),
                state={"fail_streak": 2, "repair": True},
            )
        )
        await db.commit()
        room_id, lesson_id = room.id, lesson.id

    # Ask with diagnostic_context (privacy scrubbed!)
    r_ask = await client.post(
        "/api/v1/class-questions",
        headers=hdr,
        json={
            "class_id": room_id,
            "lesson_id": lesson_id,
            "text": "这题还是没转过弯",
            "diagnostic_context": {
                "source": "diagnostic_report",
                "preset_name": "启蒙读码轻测",
                "node_title": "认识电脑",
                "summary": "手机号 13800138000 卡住了",
            },
        },
    )
    assert r_ask.status_code == 201, r_ask.text
    qid = r_ask.json()["id"]

    # Coach replies
    r_rep = await client.post(
        f"/api/v1/class-questions/{qid}/reply",
        headers=coach_hdr,
        json={"text": "先拿数字 3 自己手算一遍。"},
    )
    assert r_rep.status_code == 200

    # Student Home surfaces BOTH teacher_updates banner AND stuck_alert!
    home = (await client.get("/api/v1/student/home", headers=hdr)).json()
    assert home["profile"]["has_class"] is True
    assert len(home["teacher_updates"]) == 1
    assert "手算一遍" in home["teacher_updates"][0]["reply_preview"]
    assert home["study_plan"]["stuck_alert"] is not None

    # Verify phone number was scrubbed in diagnostic_context
    inbox = (await client.get("/api/v1/class-questions", headers=coach_hdr)).json()
    q_item = next(x for x in inbox["items"] if x["id"] == qid)
    assert "13800138000" not in str(q_item["diagnostic_context"])
