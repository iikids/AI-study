from __future__ import annotations

import importlib.util
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from sqlalchemy import select

from app.core.database import ensure_v7_schema_columns, get_session_factory
from app.core.security import hash_password
from app.models.entities import (
    AIProvider,
    Exam,
    ExamAttempt,
    KnowledgeNode,
    Lesson,
    MistakeBook,
    MistakeReflection,
    Problem,
    ProblemKnowledgeNode,
    ProblemSolution,
    Submission,
    Tenant,
    User,
    UserMastery,
    UserNodeOverride,
)
from app.seed_v5_learn import _sync_v6_handout_media
from app.services.adaptive_engine import update_mastery_on_submission
from app.services.ai_gateway import call_openai_compatible
from app.services.cpp_error_translator import translate_cpp_error
from app.services.exam_score_estimator import estimate_student_exam_readiness
from app.services.judge_client import judge_client
from app.services.normalizers import grade_quick_checks, quick_check_pass_required
from app.services.smart_exam_service import select_problem_for_slot
from app.services.v3_helpers import TZ_SHANGHAI, build_curriculum_68
from tests.conftest import login_as


async def _create_user(
    username: str,
    *,
    role: str = "student",
    oi_rating: int = 800,
    assigned_track_code: str = "oi_csp_j",
) -> str:
    async with get_session_factory()() as db:
        tenant = (await db.execute(select(Tenant).where(Tenant.slug == "default"))).scalar_one()
        u = User(
            tenant_id=tenant.id,
            username=username,
            display_name=f"V7测试-{username}",
            password_hash=hash_password("Pass1234!"),
            role=role,
            assigned_track_code=assigned_track_code,
            target_track_code=assigned_track_code,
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


# ---------------------------------------------------------------------------
# 1. AI Tutor Overhaul: 4096 Truncation Retry + Auto-Router + 10-Turn Memory
#    + Highlight-to-Ask + Python3 & ASan/UBSan Error Translator
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_v7_ai_truncation_retry_and_auto_router(client: httpx.AsyncClient) -> None:
    uid_low = await _create_user("v7_tutor_low", oi_rating=760, assigned_track_code="oi_cpp_0")
    await _create_user("v7_tutor_high", oi_rating=1850, assigned_track_code="oi_noip")

    async with get_session_factory()() as db:
        tenant = (await db.execute(select(Tenant).where(Tenant.slug == "default"))).scalar_one()
        lesson = (
            await db.execute(select(Lesson).where(Lesson.tenant_id == tenant.id).limit(1))
        ).scalar_one()
        problem = (
            await db.execute(
                select(Problem)
                .where(Problem.tenant_id == tenant.id, Problem.kind == "oi_code")
                .limit(1)
            )
        ).scalar_one()

        # Seed a MistakeReflection so profile injection pulls top-2 pitfalls
        db.add(
            MistakeReflection(
                tenant_id=tenant.id,
                user_id=uid_low,
                problem_id=problem.id,
                tag="overflow_oob",
                note="int 溢出",
            )
        )

        # Configure mock OpenAI-compatible provider
        provider = AIProvider(
            tenant_id=tenant.id,
            name="v7-mock-deepseek",
            provider_type="openai_compatible",
            base_url="https://mock-v7-llm.local/v1",
            api_key="dummy-test-token",
            model_name="deepseek-flash",
            purpose="tutor",
            is_default=True,
            is_active=True,
            daily_token_limit_per_student=500000,
        )
        # Deactivate any other default provider for deterministic selection
        other_provs = (
            await db.execute(select(AIProvider).where(AIProvider.tenant_id == tenant.id))
        ).scalars().all()
        for op in other_provs:
            op.is_default = False
        db.add(provider)
        await db.commit()

    captured_payloads: list[dict[str, Any]] = []

    with respx.mock(assert_all_called=False) as mock_http:
        call_idx = {"n": 0}

        def _responder(request: httpx.Request) -> httpx.Response:
            import json as _json

            body = _json.loads(request.content.decode("utf-8"))
            captured_payloads.append(body)
            call_idx["n"] += 1
            if call_idx["n"] == 1:
                # Simulate deepseek-flash truncated reply (finish_reason == "length")
                return httpx.Response(
                    200,
                    json={
                        "choices": [
                            {
                                "finish_reason": "length",
                                "message": {"content": "首先我们来看状态转移方程 $dp[i]$"},
                            }
                        ],
                        "usage": {"prompt_tokens": 50, "completion_tokens": 100},
                    },
                )
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "finish_reason": "stop",
                            "message": {
                                "content": "完整讲解：设状态 $dp[i]$ 表示前 $i$ 项最优值，请检查边界 $i=0$。"
                            },
                        }
                    ],
                    "usage": {"prompt_tokens": 80, "completion_tokens": 60},
                },
            )

        mock_http.post("https://mock-v7-llm.local/v1/chat/completions").mock(side_effect=_responder)

        # 1a. Verify call_openai_compatible retries on finish_reason == "length"
        text, pt, ct = await call_openai_compatible(
            base_url="https://mock-v7-llm.local/v1",
            api_key="dummy-test-token",
            model_name="deepseek-flash",
            messages=[{"role": "user", "content": "讲一下 DP"}],
            max_tokens=1024,
        )
        assert "完整讲解" in text
        assert len(captured_payloads) == 2
        assert captured_payloads[0].get("thinking") == {"type": "disabled"}
        assert captured_payloads[1]["max_tokens"] >= 4096

        # 1b. Auto-router + Highlight-to-Ask + 10-turn memory via HTTP API
        hdr_low = await login_as(client, "v7_tutor_low", "Pass1234!")
        hdr_high = await login_as(client, "v7_tutor_high", "Pass1234!")

        # Highlight-to-Ask -> strategy_used="explain", strategy_label="详解"
        r1 = await client.post(
            "/api/v1/ai/tutor",
            headers=hdr_low,
            json={
                "lesson_id": lesson.id,
                "message": "帮我解释一下这句话",
                "selected_text": "数组下标从 0 开始，长度为 n 时合法范围是 [0, n-1]",
                "action_hint": "explain",
            },
        )
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["strategy_used"] == "explain"
        assert d1["strategy_label"] == "详解"
        sess_id = d1["session_id"]

        # A lesson follow-up on a problem keeps context but records help against that problem.
        r2 = await client.post(
            "/api/v1/ai/tutor",
            headers=hdr_low,
            json={
                "session_id": sess_id,
                "lesson_id": lesson.id,
                "problem_id": problem.id,
                "code": "int a[5]; cout << a[10];",
                "message": "我的代码 RE 报错了，帮我找错",
            },
        )
        assert r2.status_code == 200
        d2 = r2.json()
        assert d2["session_id"] != sess_id
        assert d2["strategy_used"] == "debug"
        assert d2["strategy_label"] == "找错"
        # Check previous turn was injected into LLM messages + profile pitfalls injected
        last_msgs = captured_payloads[-1]["messages"]
        assert any("帮我解释一下这句话" in m["content"] for m in last_msgs if m["role"] == "user")
        assert "忘开 long long" in last_msgs[-1]["content"] or "overflow_oob" in last_msgs[-1]["content"]

        # GET /ai/sessions?lesson_id=... returns the session
        rs = await client.get(
            f"/api/v1/ai/sessions?lesson_id={lesson.id}",
            headers=hdr_low,
        )
        assert rs.status_code == 200
        sessions = rs.json()["sessions"]
        assert any(s["id"] == sess_id and s["lesson_id"] == lesson.id for s in sessions)

        # High-rating student asking general question -> "hint" / "启发"
        r3 = await client.post(
            "/api/v1/ai/tutor",
            headers=hdr_high,
            json={
                "problem_id": problem.id,
                "message": "这道题状态怎么设计比较好？",
            },
        )
        assert r3.status_code == 200
        assert r3.json()["strategy_used"] == "hint"
        assert r3.json()["strategy_label"] == "启发"

        # Low-rating student asking general question -> "step_by_step" / "分步"
        r4 = await client.post(
            "/api/v1/ai/tutor",
            headers=hdr_low,
            json={
                "problem_id": problem.id,
                "message": "这题我完全没思路，怎么做？",
            },
        )
        assert r4.status_code == 200
        assert r4.json()["strategy_used"] == "step_by_step"
        assert r4.json()["strategy_label"] == "分步"

    # Cleanup mock provider
    async with get_session_factory()() as db:
        prov = (
            await db.execute(select(AIProvider).where(AIProvider.name == "v7-mock-deepseek"))
        ).scalar_one_or_none()
        if prov is not None:
            await db.delete(prov)
            await db.commit()


def test_v7_python3_and_asan_ubsan_error_translator() -> None:
    asan_err = translate_cpp_error(
        verdict="RE",
        compile_output="",
        stderr="==12==ERROR: AddressSanitizer: heap-buffer-overflow on address 0x6020 at main.cpp:14",
        code="vector<int> a(5); cout << a[10];",
        language="cpp17",
    )
    assert asan_err is not None
    blob_asan = f"{asan_err.get('headline', '')} {asan_err.get('detail', '')}"
    assert "越界" in blob_asan and "14" in blob_asan

    ubsan_err = translate_cpp_error(
        verdict="RE",
        compile_output="",
        stderr="main.cpp:9:12: runtime error: signed integer overflow: 2000000000 + 2000000000 cannot be represented in type 'int'",
        code="int x = 2e9 + 2e9;",
        language="cpp17",
    )
    assert ubsan_err is not None
    blob_ub = f"{ubsan_err.get('headline', '')} {ubsan_err.get('detail', '')} {ubsan_err.get('suggestion', '')}"
    assert "long long" in blob_ub

    ubsan_heap_oob = translate_cpp_error(
        verdict="RE",
        compile_output="",
        stderr="main.cpp:7:15: runtime error: load of address 0x602000000028 with insufficient space for an object of type 'int'",
        code="vector<int> v(3); cout << v[10];",
        language="cpp17",
    )
    assert ubsan_heap_oob is not None
    assert ubsan_heap_oob["category"] == "asan_oob"
    assert ubsan_heap_oob["line_no"] == 7
    assert "越界" in ubsan_heap_oob["headline"] and "堆内存" in ubsan_heap_oob["headline"]

    py_idx = translate_cpp_error(
        verdict="RE",
        compile_output="",
        stderr='Traceback (most recent call last):\n  File "main.py", line 6, in <module>\n    print(a[10])\nIndexError: list index out of range',
        code="a = [1, 2]\nprint(a[10])",
        language="python3",
    )
    assert py_idx is not None
    blob_py = f"{py_idx.get('headline', '')} {py_idx.get('detail', '')}"
    assert "Python" in blob_py and "越界" in blob_py

    py_indent = translate_cpp_error(
        verdict="CE",
        compile_output='File "main.py", line 3\n    print(x)\nIndentationError: unexpected indent',
        stderr="",
        code="x = 1\n  print(x)",
        language="python3",
    )
    assert py_indent is not None
    blob_ind = f"{py_indent.get('headline', '')} {py_indent.get('detail', '')}"
    assert "缩进" in blob_ind


# ---------------------------------------------------------------------------
# 2. 6 Audited Backend Flaws
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_v7_exam_reserved_sql_priority_and_wooden_barrel_cap(client: httpx.AsyncClient) -> None:
    uid = await _create_user("v7_estimator_stu", oi_rating=1150, assigned_track_code="oi_gesp")

    async with get_session_factory()() as db:
        tenant = (await db.execute(select(Tenant).where(Tenant.slug == "default"))).scalar_one()
        node = (
            await db.execute(
                select(KnowledgeNode)
                .where(KnowledgeNode.tenant_id == tenant.id, KnowledgeNode.is_canonical.is_(True))
                .order_by(KnowledgeNode.phase.asc(), KnowledgeNode.sort_order.asc())
                .limit(1)
            )
        ).scalar_one()

        # Insert an isolated exam_reserved problem at rating 1320 (same band as public problems)
        reserved_prob = Problem(
            tenant_id=tenant.id,
            track_id=node.track_id,
            node_id=node.id,
            slug="v7-exam-reserved-priority-test",
            pid="V7EXR01",
            title="V7 模考独占题测试",
            competition="oi",
            kind="oi_code",
            difficulty=3,
            difficulty_rating=1320,
            quality_tier="B",
            source_series="original",
            usage_pools=["exam_reserved"],
            copyright_status="clean",
            audit_status="verified",
            content_md="测试题面",
            eval_spec={"testcases": [{"input": "1\n", "expected_output": "1\n"}]},
        )
        db.add(reserved_prob)

        # Give student 100% mastery on all Phase 0 nodes so node_estimated for GESP 1 would be ~100
        p0_nodes = (
            await db.execute(
                select(KnowledgeNode).where(
                    KnowledgeNode.tenant_id == tenant.id,
                    KnowledgeNode.is_canonical.is_(True),
                    KnowledgeNode.phase == 0,
                )
            )
        ).scalars().all()
        for pn in p0_nodes:
            db.add(
                UserMastery(
                    tenant_id=tenant.id,
                    user_id=uid,
                    node_id=pn.id,
                    mastery_score=98.0,
                    confidence=1.0,
                    attempts_count=4,
                    correct_count=4,
                )
            )

        # Record a NON-ZERO failing GESP 1 mock (52/100 < pass_line 60!)
        # Before V7 fix: max(52 + 15, 59) = 67 -> FALSELY reported PASS!
        # After V7 fix: min(52 + 15, 59) = 59 -> STRICTLY < 60!
        exam = Exam(
            tenant_id=tenant.id,
            track_id=node.track_id,
            title="V7 GESP1 木桶测试卷",
            competition="oi",
            track_code="oi_gesp",
            exam_level="gesp_1",
            duration_minutes=120,
            problem_ids=[],
        )
        db.add(exam)
        await db.flush()
        now_utc = datetime.now(timezone.utc)
        db.add(
            ExamAttempt(
                tenant_id=tenant.id,
                exam_id=exam.id,
                user_id=uid,
                status="submitted",
                score=52,
                max_score=100,
                started_at=now_utc - timedelta(minutes=60),
                ends_at=now_utc + timedelta(minutes=60),
                submitted_at=now_utc,
            )
        )
        await db.commit()

        picked = await select_problem_for_slot(
            db,
            tenant_id=tenant.id,
            slot_kind="oi_code",
            target_rating_min=1310,
            target_rating_max=1330,
            exclude_ids=set(),
            preferred_node_ids={node.id},
            core_node_ids={node.id},
            randomize_top_k=1,
        )
        assert picked is not None
        assert picked.id == reserved_prob.id

        student = (await db.execute(select(User).where(User.id == uid))).scalar_one()
        readiness = await estimate_student_exam_readiness(db, student)
        gesp1 = next(e for e in readiness["exams"] if e["exam_code"] == "gesp_1")
        assert gesp1["calibrated_by_mock"] is True
        assert gesp1["estimated_score"] < 60.0, f"Non-zero failing mock must never pass: {gesp1}"

        # Phase 3-5 uncalibrated check: 1150 rating student should have very conservative NOIP estimate
        noip = next(e for e in readiness["exams"] if e["exam_code"] == "noip")
        assert noip["calibrated_by_mock"] is False
        assert noip["estimated_score"] < 60.0


@pytest.mark.asyncio
async def test_v7_first_ac_cap_58_all_phases_and_30d_needs_refresh(client: httpx.AsyncClient) -> None:
    uid = await _create_user("v7_cap58_stu", oi_rating=1800, assigned_track_code="oi_noip")

    async with get_session_factory()() as db:
        tenant = (await db.execute(select(Tenant).where(Tenant.slug == "default"))).scalar_one()
        user = (await db.execute(select(User).where(User.id == uid))).scalar_one()
        # Pick a Phase 3-5 canonical node (or highest available canonical node)
        p4_node = (
            await db.execute(
                select(KnowledgeNode)
                .where(KnowledgeNode.tenant_id == tenant.id, KnowledgeNode.is_canonical.is_(True))
                .order_by(KnowledgeNode.phase.desc(), KnowledgeNode.sort_order.asc())
                .limit(1)
            )
        ).scalar_one()
        stale_node = (
            await db.execute(
                select(KnowledgeNode)
                .where(
                    KnowledgeNode.tenant_id == tenant.id,
                    KnowledgeNode.is_canonical.is_(True),
                    KnowledgeNode.id != p4_node.id,
                )
                .limit(1)
            )
        ).scalar_one()

        # Two distinct T4 hard problems on p4_node
        t4_a = Problem(
            tenant_id=tenant.id,
            track_id=p4_node.track_id,
            node_id=p4_node.id,
            slug="v7-t4-cap-a",
            pid="V7T4A",
            title="V7 省选压轴 A",
            competition="oi",
            kind="oi_code",
            difficulty=5,
            difficulty_rating=2150,
            cognitive_level="T4",
            content_md="test",
        )
        t4_b = Problem(
            tenant_id=tenant.id,
            track_id=p4_node.track_id,
            node_id=p4_node.id,
            slug="v7-t4-cap-b",
            pid="V7T4B",
            title="V7 省选压轴 B",
            competition="oi",
            kind="oi_code",
            difficulty=5,
            difficulty_rating=2200,
            cognitive_level="T4",
            content_md="test",
        )
        for fixture in (t4_a, t4_b):
            fixture.audit_status = "verified"
            fixture.eval_spec = {"testcases": [{"input": "1", "expected_output": "1"}]}
        db.add_all([t4_a, t4_b])
        await db.flush()

        # 1st single-problem AC on T4 MUST cap at <= 58% (never jump straight to 80% green!)
        sub1 = Submission(
            tenant_id=tenant.id,
            user_id=user.id,
            problem_id=t4_a.id,
            kind="oi_code",
            language="cpp17",
            status="completed",
            verdict="AC",
            score=100,
            max_score=100,
        )
        db.add(sub1)
        await db.flush()
        await update_mastery_on_submission(
            db, user=user, problem=t4_a, score=100, max_score=100, verdict="AC", details={}, submission_id=sub1.id
        )
        m_after_1 = (
            await db.execute(
                select(UserMastery).where(UserMastery.user_id == user.id, UserMastery.node_id == p4_node.id)
            )
        ).scalar_one()
        assert m_after_1.mastery_score <= 58.0, f"Single T4 AC must cap <= 58%, got {m_after_1.mastery_score}"

        # A second problem on the same day is progress, not delayed retention.
        sub2 = Submission(
            tenant_id=tenant.id,
            user_id=user.id,
            problem_id=t4_b.id,
            kind="oi_code",
            language="cpp17",
            status="completed",
            verdict="AC",
            score=100,
            max_score=100,
        )
        db.add(sub2)
        await db.flush()
        await update_mastery_on_submission(
            db, user=user, problem=t4_b, score=100, max_score=100, verdict="AC", details={}, submission_id=sub2.id
        )
        m_after_2 = (
            await db.execute(
                select(UserMastery).where(UserMastery.user_id == user.id, UserMastery.node_id == p4_node.id)
            )
        ).scalar_one()
        assert 58.0 < m_after_2.mastery_score < 80.0
        assert sub2.details["learning"]["kind"] == "same_day"

        # Add a mastered node untouched for 35 days -> needs_refresh == True
        db.add(
            UserMastery(
                tenant_id=tenant.id,
                user_id=user.id,
                node_id=stale_node.id,
                mastery_score=90.0,
                confidence=0.9,
                attempts_count=3,
                correct_count=3,
                updated_at=datetime.now(timezone.utc) - timedelta(days=35),
            )
        )
        await db.commit()

        curr = await build_curriculum_68(db, tenant_id=tenant.id, user=user)
        flat = {nd["id"]: nd for ph in curr["phases"] for nd in ph["nodes"]}
        assert flat[stale_node.id]["needs_refresh"] is True
        assert flat[p4_node.id]["needs_refresh"] is False


@pytest.mark.asyncio
async def test_v7_quick_check_threshold_and_lesson_response(client: httpx.AsyncClient) -> None:
    assert quick_check_pass_required(4) == 3
    assert quick_check_pass_required(5) == 4
    assert quick_check_pass_required(6) == 5

    qcs_4 = [
        {"id": f"q{i}", "type": "single_choice", "prompt": f"Q{i}", "choices": ["A", "B"], "expected": "A"}
        for i in range(1, 5)
    ]
    res_3_of_4 = grade_quick_checks(qcs_4, {"q1": "A", "q2": "A", "q3": "A", "q4": "B"})
    assert res_3_of_4["passed"] is True
    assert res_3_of_4["quick_check_pass_required"] == 3
    assert res_3_of_4["quick_check_total"] == 4

    qcs_6 = [
        {"id": f"q{i}", "type": "single_choice", "prompt": f"Q{i}", "choices": ["A", "B"], "expected": "A"}
        for i in range(1, 7)
    ]
    assert grade_quick_checks(qcs_6, {"q1": "A", "q2": "A", "q3": "A", "q4": "A", "q5": "B", "q6": "B"})["passed"] is False
    res_5_of_6 = grade_quick_checks(qcs_6, {"q1": "A", "q2": "A", "q3": "A", "q4": "A", "q5": "A", "q6": "B"})
    assert res_5_of_6["passed"] is True
    assert res_5_of_6["quick_check_pass_required"] == 5

    # Verify HTTP endpoints expose quick_check_pass_required & quick_check_total
    hdr = await login_as(client, "student", "Student123!")
    async with get_session_factory()() as db:
        lesson = (await db.execute(select(Lesson).limit(1))).scalar_one()
        orig_qc = lesson.quick_checks
        lesson.quick_checks = qcs_4
        await db.commit()
        lid = lesson.id

    try:
        r_get = await client.get(f"/api/v1/lessons/{lid}", headers=hdr)
        assert r_get.status_code == 200
        assert r_get.json()["quick_check_total"] == 4
        assert r_get.json()["quick_check_pass_required"] == 3

        r_sub = await client.post(
            f"/api/v1/lessons/{lid}/quick-check",
            headers=hdr,
            json={"answers": {"q1": "A", "q2": "A", "q3": "A", "q4": "B"}},
        )
        assert r_sub.status_code == 200
        assert r_sub.json()["passed"] is True
        assert r_sub.json()["quick_check_pass_required"] == 3
        assert r_sub.json()["quick_check_total"] == 4
    finally:
        async with get_session_factory()() as db:
            lesson = (await db.execute(select(Lesson).where(Lesson.id == lid))).scalar_one()
            lesson.quick_checks = orig_qc
            await db.commit()


@pytest.mark.asyncio
async def test_v7_diagnostic_old_mastery_snapshot_beginner45_exempt_and_quick_placement(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = await _create_user("v7_diag_stu", oi_rating=800, assigned_track_code="oi_cpp_0")
    hdr = await login_as(client, "v7_diag_stu", "Pass1234!")

    # 1. Test POST /diagnostic/quick-placement (5 adaptive steps)
    r_start = await client.post(
        "/api/v1/diagnostic/quick-placement",
        headers=hdr,
        json={"action": "start"},
    )
    assert r_start.status_code == 200
    d0 = r_start.json()
    assert d0["status"] == "in_progress"
    assert d0["completed"] is False
    assert d0["question_index"] == 0
    assert d0["total_questions"] == 5
    assert d0["step"] == 1
    assert d0["total_steps"] == 5
    assert d0["history"] == []
    cq0 = d0["current_question"]
    assert cq0["id"] == d0["question"]["question_id"]
    assert isinstance(cq0["phase"], int)
    assert isinstance(cq0["difficulty_tier"], int)
    assert len(cq0["options"]) >= 2

    # Even five correct choices only recommend a coding assessment for this beginner.
    from app.routers.diagnostic_v3 import QUICK_PLACEMENT_BY_ID

    hist: list[dict[str, str]] = []
    cur_q = d0["current_question"]
    final_res: dict[str, Any] = {}
    for step_idx in range(5):
        ans = QUICK_PLACEMENT_BY_ID[cur_q["id"]]["answer"]
        hist.append({"question_id": cur_q["id"], "answer": ans})
        r_step = await client.post(
            "/api/v1/diagnostic/quick-placement",
            headers=hdr,
            json={"action": "answer", "history": hist},
        )
        assert r_step.status_code == 200
        body = r_step.json()
        if body["status"] == "completed":
            final_res = body
            break
        assert body["question_index"] == step_idx + 1
        assert len(body["history"]) == step_idx + 1
        cur_q = body["current_question"]
    assert final_res["status"] == "completed"
    assert final_res["completed"] is True
    assert final_res["current_question"] is None
    assert final_res["question_index"] == 5
    assert final_res["total_questions"] == 5
    assert len(final_res["history"]) == 5
    assert len(final_res["items"]) == 5
    assert final_res["estimated_phase"] == final_res["recommended_phase"]
    assert final_res["recommended_route"] == "/student/learn"
    assert final_res["correct_count"] == 5
    assert final_res["recommended_preset"] == "csp_j_90"
    assert not final_res["placement_ready"]
    assert "estimated_rating" not in final_res

    # 2. A successful coding assessment grants exemptions, not unearned mastery.
    async def _fake_judge(**kwargs: Any) -> dict[str, Any]:
        return {"verdict": "AC", "score": 100, "max_score": 100, "time_ms": 12, "memory_kb": 1024}

    monkeypatch.setattr(judge_client, "judge_submission", _fake_judge)

    from tests.diagnosis_fixtures import add_assessment_problems

    await add_assessment_problems(uid, 0, [680, 840])
    r_ds = await client.post(
        "/api/v1/diagnostic/sessions/start",
        headers=hdr,
        json={"preset": "beginner_45", "resume": False},
    )
    assert r_ds.status_code == 201
    sess = r_ds.json()
    sess_id = sess["id"]
    for cp in sess["coding_problems"]:
        r_code = await client.post(
            f"/api/v1/diagnostic/sessions/{sess_id}/submit-code",
            headers=hdr,
            json={"problem_id": cp["id"], "language": "cpp17", "code": "int main(){}"},
        )
        assert r_code.status_code == 200

    r_fin = await client.post(
        f"/api/v1/diagnostic/sessions/{sess_id}/finish",
        headers=hdr,
        json={"objective_answers": {}},
    )
    assert r_fin.status_code == 200
    rep = r_fin.json()
    assert rep["exempted_nodes_count"] >= 1
    coded = {item["node_id"] for item in rep["coding_results"]}
    assert rep["placement_ready"]
    assert {u["node_id"] for u in rep["updated_nodes"]} == coded
    assert all(u["old_mastery"] == 0 and u["new_mastery"] < 80 for u in rep["updated_nodes"])

    async with get_session_factory()() as db:
        ovs = (
            await db.execute(
                select(UserNodeOverride).where(
                    UserNodeOverride.user_id == uid,
                    UserNodeOverride.override_type == "diagnostic_exempt",
                )
            )
        ).scalars().all()
        assert len(ovs) >= 1


@pytest.mark.asyncio
async def test_v7_student_home_utc8_and_review_cta_and_topic_filters(client: httpx.AsyncClient) -> None:
    uid = await _create_user("v7_home_stu", oi_rating=1050, assigned_track_code="oi_csp_j")
    hdr = await login_as(client, "v7_home_stu", "Pass1234!")

    async with get_session_factory()() as db:
        tenant = (await db.execute(select(Tenant).where(Tenant.slug == "default"))).scalar_one()
        node = (
            await db.execute(
                select(KnowledgeNode)
                .where(KnowledgeNode.tenant_id == tenant.id, KnowledgeNode.is_canonical.is_(True))
                .limit(1)
            )
        ).scalar_one()

        # Give student mastery so needs_onboarding is False
        db.add(
            UserMastery(
                tenant_id=tenant.id,
                user_id=uid,
                node_id=node.id,
                mastery_score=50.0,
                confidence=0.5,
                attempts_count=1,
                correct_count=1,
            )
        )

        # Create 2 distinct problems: one Chinese multi-solution approved, one English-only unreviewed
        p_cn = Problem(
            tenant_id=tenant.id,
            track_id=node.track_id,
            node_id=node.id,
            slug="v7-filter-cn-multi",
            pid="V7CN01",
            title="V7 中文多解测试题",
            competition="oi",
            kind="oi_code",
            difficulty=3,
            difficulty_rating=1250,
            cognitive_level="T3",
            quality_tier="S",
            source_series="csp_j",
            audit_status="approved",
            usage_pools=["practice_pool"],
            copyright_status="clean",
            content_md="这是一道中文题面",
        )
        p_en = Problem(
            tenant_id=tenant.id,
            track_id=node.track_id,
            node_id=node.id,
            slug="v7-filter-en-only",
            pid="V7EN01",
            title="English Only Graph Query",
            competition="oi",
            kind="oi_code",
            difficulty=3,
            difficulty_rating=1250,
            cognitive_level="T2",
            quality_tier="B",
            source_series="codeforces",
            audit_status="unreviewed",
            usage_pools=["practice_pool"],
            copyright_status="clean",
            content_md="Given an undirected graph, compute the shortest path.",
        )
        for fixture in (p_cn, p_en):
            fixture.eval_spec = {"testcases": [{"input": "1", "expected_output": "1"}]}
        db.add_all([p_cn, p_en])
        await db.flush()

        db.add_all(
            [
                ProblemSolution(
                    tenant_id=tenant.id,
                    problem_id=p_cn.id,
                    approach_name="解法一：暴力",
                    std_code="int main(){}",
                    is_verified=True,
                    sort_order=0,
                ),
                ProblemSolution(
                    tenant_id=tenant.id,
                    problem_id=p_cn.id,
                    approach_name="解法二：优化",
                    std_code="int main(){}",
                    is_verified=True,
                    sort_order=1,
                ),
            ]
        )

        # UTC+8 natural day test: 1 submission BEFORE today 00:00+08:00 (must NOT count), 1 submission NOW (MUST count)
        now_utc = datetime.now(timezone.utc)
        today_midnight_utc = (
            now_utc.astimezone(TZ_SHANGHAI)
            .replace(hour=0, minute=0, second=0, microsecond=0)
            .astimezone(timezone.utc)
        )
        db.add_all(
            [
                Submission(
                    tenant_id=tenant.id,
                    user_id=uid,
                    problem_id=p_en.id,
                    kind="oi_code",
                    language="cpp17",
                    status="completed",
                    verdict="AC",
                    score=100,
                    max_score=100,
                    created_at=today_midnight_utc - timedelta(minutes=15),
                ),
                Submission(
                    tenant_id=tenant.id,
                    user_id=uid,
                    problem_id=p_cn.id,
                    kind="oi_code",
                    language="cpp17",
                    status="completed",
                    verdict="AC",
                    score=100,
                    max_score=100,
                    created_at=now_utc,
                ),
                # Due MistakeBook item -> primary_cta.step MUST be "复刷"!
                MistakeBook(
                    tenant_id=tenant.id,
                    user_id=uid,
                    problem_id=p_en.id,
                    node_id=node.id,
                    status="active",
                    next_review_at=now_utc - timedelta(hours=2),
                ),
            ]
        )
        await db.commit()

    r_home = await client.get("/api/v1/student/home", headers=hdr)
    assert r_home.status_code == 200
    hd = r_home.json()
    assert hd["today_progress"]["solved_today"] == 1
    assert hd["today_progress"]["due_reviews"] >= 1
    assert hd["primary_cta"]["step"] == "复刷"
    assert hd["primary_cta"]["route"] == "/student/practice?tab=mistakes"

    # Topic filters
    r_filt = await client.get(
        "/api/v1/student/practice/topics",
        headers=hdr,
        params={
            "chinese_only": "true",
            "source_series": "csp_j",
            "quality_tier": "S",
            "cognitive_level": "T3",
            "multi_solution_only": "true",
            "audit_status": "approved",
            "q": "V7CN01",
        },
    )
    assert r_filt.status_code == 200
    items = r_filt.json()["items"]
    assert len(items) == 1
    assert items[0]["pid"] == "V7CN01"
    assert items[0]["solution_count"] == 2
    assert items[0]["audit_status"] == "approved"

    # English-only problem must be excluded by chinese_only=true
    r_en = await client.get(
        "/api/v1/student/practice/topics",
        headers=hdr,
        params={"chinese_only": "true", "q": "V7EN01"},
    )
    assert r_en.status_code == 200
    assert r_en.json()["total"] == 0


@pytest.mark.asyncio
async def test_v7_fix_phase1_monsters_and_handout_media_sync(
    client: httpx.AsyncClient, tmp_path: Path
) -> None:
    repo_root = Path(__file__).resolve().parents[3]
    script_path = repo_root / "scripts" / "v7_fix_phase1_monsters.py"
    spec = importlib.util.spec_from_file_location("v7_fix_phase1_monsters", script_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    async with get_session_factory()() as db:
        tenant = (await db.execute(select(Tenant).where(Tenant.slug == "default"))).scalar_one()
        p1_node = (
            await db.execute(
                select(KnowledgeNode)
                .where(
                    KnowledgeNode.tenant_id == tenant.id,
                    KnowledgeNode.is_canonical.is_(True),
                    KnowledgeNode.phase == 1,
                )
                .limit(1)
            )
        ).scalar_one()
        monster = Problem(
            tenant_id=tenant.id,
            track_id=p1_node.track_id,
            node_id=p1_node.id,
            slug="v7-monster-csp2026d4t6",
            pid="CSP2026D4T6",
            title="CSP2026D4T6 线段树合并与斜率优化",
            competition="oi",
            kind="oi_code",
            difficulty=2,
            difficulty_rating=950,
            cognitive_level="T2",
            content_md="给定树上查询，使用线段树合并维护。",
        )
        db.add(monster)
        await db.flush()
        db.add(
            ProblemKnowledgeNode(
                tenant_id=tenant.id,
                problem_id=monster.id,
                node_id=p1_node.id,
                is_primary=True,
                role="example",
            )
        )
        await db.commit()

        res1 = await mod.fix_phase1_monsters(db)
        assert res1["ok"] is True
        assert any(it["pid"] == "CSP2026D4T6" and it["to_phase"] >= 4 for it in res1["items"])

        # Re-run MUST be idempotent (0 relocated for CSP2026D4T6)
        res2 = await mod.fix_phase1_monsters(db)
        assert not any(it["pid"] == "CSP2026D4T6" for it in res2["items"])

    # Verify _sync_v6_handout_media idempotency
    fake_v5 = tmp_path / "specs" / "v5"
    fake_v6_media = tmp_path / "specs" / "v6" / "handout_media"
    fake_v5.mkdir(parents=True)
    fake_v6_media.mkdir(parents=True)
    (fake_v6_media / "diagram_01.svg").write_text("<svg/>", encoding="utf-8")
    fake_uploads = tmp_path / "uploads"

    c1 = _sync_v6_handout_media(fake_v5, fake_uploads)
    assert c1 == 1
    assert (fake_uploads / "images" / "handouts" / "diagram_01.svg").exists()
    c2 = _sync_v6_handout_media(fake_v5, fake_uploads)
    assert c2 == 0


# ---------------------------------------------------------------------------
# 3. Hardcore Workbench: ASan Debug + Online Stress Tester + Exam Lock 403
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_v7_asan_run_and_stress_test_with_exam_lock(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    uid = await _create_user("v7_stress_stu", oi_rating=1500)
    hdr = await login_as(client, "v7_stress_stu", "Pass1234!")

    async with get_session_factory()() as db:
        tenant = (await db.execute(select(Tenant).where(Tenant.slug == "default"))).scalar_one()
        prob = (
            await db.execute(
                select(Problem)
                .where(
                    Problem.tenant_id == tenant.id,
                    Problem.kind == "oi_code",
                    Problem.is_archived.is_(False),
                    Problem.copyright_status == "clean",
                )
                .limit(1)
            )
        ).scalar_one()
        pid = prob.id
        track_id = prob.track_id

    seen_run: dict[str, Any] = {}

    async def _fake_run_code(**kwargs: Any) -> dict[str, Any]:
        seen_run.update(kwargs)
        return {
            "status": "RE",
            "stdout": "",
            "stderr": "==1==ERROR: AddressSanitizer: stack-buffer-overflow on address 0x7ff at main.cpp:8",
            "compile_output": "",
            "time_ms": 15,
            "memory_kb": 4096,
            "exit_code": 1,
        }

    async def _fake_stress(**kwargs: Any) -> dict[str, Any]:
        return {
            "status": "MISMATCH",
            "rounds_run": 3,
            "total_rounds": kwargs["rounds"],
            "elapsed_ms": 240,
            "failed_round": 3,
            "failing_input": "5 10\n",
            "brute_output": "15\n",
            "sol_output": "14\n",
            "compile_output": "",
            "message": "第 3 组抓到反例",
        }

    monkeypatch.setattr(judge_client, "run_code", _fake_run_code)
    monkeypatch.setattr(judge_client, "stress_test", _fake_stress)

    r_asan = await client.post(
        f"/api/v1/problems/{pid}/run",
        headers=hdr,
        json={"language": "cpp17", "code": "int main(){ int a[3]; return a[9]; }", "stdin": "", "debug_asan": True},
    )
    assert r_asan.status_code == 200
    assert seen_run.get("debug_asan") is True
    fe = r_asan.json().get("friendly_error") or {}
    assert "越界" in f"{fe.get('headline', '')} {fe.get('detail', '')}"

    r_st = await client.post(
        f"/api/v1/problems/{pid}/stress-test",
        headers=hdr,
        json={
            "brute_code": "int main(){}",
            "sol_code": "int main(){}",
            "gen_code": "print(1, 2)",
            "gen_lang": "python3",
            "rounds": 10,
            "language": "cpp17",
        },
    )
    assert r_st.status_code == 200
    st_body = r_st.json()
    assert st_body["status"] == "MISMATCH"
    assert st_body["matched"] is False
    assert st_body["round"] == 3
    assert st_body["failed_round"] == 3
    assert st_body["input"] == "5 10\n"
    assert st_body["failing_input"] == "5 10\n"

    # Also verify MATCHED case sets matched=True, round=None, input=""
    async def _fake_stress_matched(**kwargs: Any) -> dict[str, Any]:
        return {
            "status": "MATCHED",
            "rounds_run": kwargs["rounds"],
            "total_rounds": kwargs["rounds"],
            "elapsed_ms": 110,
            "failed_round": None,
            "failing_input": "",
            "brute_output": "",
            "sol_output": "",
            "compile_output": "",
            "message": "全部一致",
        }

    monkeypatch.setattr(judge_client, "stress_test", _fake_stress_matched)
    r_st_ok = await client.post(
        f"/api/v1/problems/{pid}/stress-test",
        headers=hdr,
        json={
            "brute_code": "int main(){}",
            "sol_code": "int main(){}",
            "gen_code": "print(1, 2)",
            "gen_lang": "python3",
            "rounds": 5,
            "language": "cpp17",
        },
    )
    assert r_st_ok.status_code == 200
    st_ok = r_st_ok.json()
    assert st_ok["status"] == "MATCHED"
    assert st_ok["matched"] is True
    assert st_ok["round"] is None
    assert st_ok["input"] == ""

    # Activate an ongoing exam attempt -> stress-test MUST return 403 EXAM_LOCKED!
    async with get_session_factory()() as db:
        tenant = (await db.execute(select(Tenant).where(Tenant.slug == "default"))).scalar_one()
        ex = Exam(
            tenant_id=tenant.id,
            track_id=track_id,
            title="V7 对拍锁考测试",
            competition="oi",
            track_code="oi_csp_j",
            duration_minutes=60,
            problem_ids=[pid],
        )
        db.add(ex)
        await db.flush()
        db.add(
            ExamAttempt(
                tenant_id=tenant.id,
                exam_id=ex.id,
                user_id=uid,
                status="in_progress",
                started_at=datetime.now(timezone.utc),
                ends_at=datetime.now(timezone.utc) + timedelta(minutes=60),
            )
        )
        await db.commit()

    r_locked = await client.post(
        f"/api/v1/problems/{pid}/stress-test",
        headers=hdr,
        json={
            "brute_code": "int main(){}",
            "sol_code": "int main(){}",
            "gen_code": "print(1, 2)",
            "gen_lang": "python3",
            "rounds": 5,
            "language": "cpp17",
        },
    )
    assert r_locked.status_code == 403
    assert r_locked.json()["code"] == "EXAM_LOCKED"


@pytest.mark.asyncio
async def test_v7_hydro_judge_asan_and_stress_service_unit() -> None:
    """Directly unit-test services/hydro-judge HydroJudgeService ASan & stress_test logic in isolated process."""
    repo_root = Path(__file__).resolve().parents[3]
    hj_dir = repo_root / "services" / "hydro-judge"
    script = """
import asyncio
from typing import Any
from app.config import Settings as HJSettings
from app.go_judge_client import CompileResult, ExecResult
from app.judge_service import HydroJudgeService
from app.models import RunRequest, StressTestRequest

class _FakeGoJudge:
    def __init__(self) -> None:
        self.compile_calls: list[dict[str, Any]] = []
        self.exec_calls: list[dict[str, Any]] = []
        self.deleted_ids: list[str] = []
        self._fid = 0

    async def compile_source(self, spec: Any, code: str, **kwargs: Any) -> CompileResult:
        self._fid += 1
        self.compile_calls.append({"spec": spec.canonical, "code": code, **kwargs})
        return CompileResult(ok=True, file_id=f"bin_{self._fid}" if spec.compiled else None)

    async def execute(self, spec: Any, **kwargs: Any) -> ExecResult:
        self.exec_calls.append({"spec": spec.canonical, **kwargs})
        stdin_val = str(kwargs.get("stdin", "")).strip()
        fid = kwargs.get("binary_file_id")
        if fid == "bin_2" and stdin_val == "2":
            return ExecResult(status="OK", stdout="999\\n", time_ms=5, memory_kb=512)
        return ExecResult(status="OK", stdout=f"{stdin_val}\\n", time_ms=5, memory_kb=512)

    async def run_python_script(self, script_code: str, **kwargs: Any) -> ExecResult:
        seed = (kwargs.get("cli_args") or ["1"])[0]
        return ExecResult(status="OK", stdout=f"{seed}\\n", time_ms=10, memory_kb=1024)

    async def delete_file(self, file_id: str | None) -> None:
        if file_id:
            self.deleted_ids.append(file_id)

async def _run() -> None:
    fake_gj = _FakeGoJudge()
    svc = HydroJudgeService(settings=HJSettings(), client=fake_gj)  # type: ignore[arg-type]
    run_res = await svc.run_custom(
        RunRequest(language="cpp17", code="int main(){return 0;}", stdin="1\\n", debug_asan=True)
    )
    assert run_res.status == "OK"
    c_args = fake_gj.compile_calls[0]["compile_args_override"]
    assert "-fsanitize=address,undefined" in c_args
    assert "-O1" in c_args and "-g" in c_args
    assert any("detect_leaks=0" in e for e in (fake_gj.exec_calls[0]["extra_env"] or []))

    fake_gj2 = _FakeGoJudge()
    svc2 = HydroJudgeService(settings=HJSettings(), client=fake_gj2)  # type: ignore[arg-type]
    st_res = await svc2.stress_test(
        StressTestRequest(
            brute_code="int main(){}",
            sol_code="int main(){}",
            gen_code="import sys; print(sys.argv[1])",
            gen_lang="python3",
            rounds=10,
            language="cpp17",
        )
    )
    assert st_res.status == "MISMATCH"
    assert st_res.failed_round == 2
    assert st_res.rounds_run == 2
    assert st_res.brute_output.strip() == "2"
    assert st_res.sol_output.strip() == "999"
    assert set(fake_gj2.deleted_ids) == {"bin_1", "bin_2"}
    print("HYDRO_JUDGE_UNIT_OK")

asyncio.run(_run())
"""
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(hj_dir),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"hydro-judge unit failed: {proc.stdout}\n{proc.stderr}"
    assert "HYDRO_JUDGE_UNIT_OK" in proc.stdout


# ---------------------------------------------------------------------------
# 4. Teacher Problem Bank, Solution Inspection & Pool/Audit Management + Schema
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_v7_teacher_problem_bank_and_pool_management(client: httpx.AsyncClient) -> None:
    # Ensure idempotent startup schema column helper succeeds cleanly
    await ensure_v7_schema_columns()

    hdr_stu = await login_as(client, "student", "Student123!")
    hdr_coach = await login_as(client, "coach", "Coach123!")

    # RBAC: students forbidden
    r_forbid = await client.get("/api/v1/teacher/problems", headers=hdr_stu)
    assert r_forbid.status_code == 403

    # Create a problem with 2 solutions referencing a canonical node
    async with get_session_factory()() as db:
        tenant = (await db.execute(select(Tenant).where(Tenant.slug == "default"))).scalar_one()
        node = (
            await db.execute(
                select(KnowledgeNode)
                .where(KnowledgeNode.tenant_id == tenant.id, KnowledgeNode.is_canonical.is_(True))
                .limit(1)
            )
        ).scalar_one()
        prob = Problem(
            tenant_id=tenant.id,
            track_id=node.track_id,
            node_id=node.id,
            slug="v7-teacher-bank-prob",
            pid="V7TB01",
            title="V7 教师题库审核测试题",
            competition="oi",
            kind="oi_code",
            difficulty=3,
            difficulty_rating=1400,
            cognitive_level="T2",
            quality_tier="A",
            source_series="gesp",
            usage_pools=["practice_pool"],
            audit_status="unreviewed",
            content_md="题目内容",
        )
        db.add(prob)
        await db.flush()
        db.add_all(
            [
                ProblemSolution(
                    tenant_id=tenant.id,
                    problem_id=prob.id,
                    approach_name="朴素枚举",
                    time_complexity="O(N^2)",
                    space_complexity="O(N)",
                    target_stage="Phase 1",
                    required_node_ids=[node.id],
                    six_part_analysis={"problem_breakdown": "拆解题意", "pattern_mantra": "暴力先行"},
                    std_code="int main(){return 0;}",
                    is_verified=True,
                    sort_order=0,
                ),
                ProblemSolution(
                    tenant_id=tenant.id,
                    problem_id=prob.id,
                    approach_name="二分优化",
                    time_complexity="O(N log N)",
                    space_complexity="O(N)",
                    target_stage="Phase 2",
                    required_node_ids=[node.id],
                    six_part_analysis={"problem_breakdown": "单调性二分"},
                    std_code="int main(){return 0;}",
                    is_verified=False,
                    sort_order=1,
                ),
            ]
        )
        await db.commit()
        pid = prob.id
        node_title = node.title

    # List teacher problems
    r_list = await client.get(
        "/api/v1/teacher/problems",
        headers=hdr_coach,
        params={"q": "V7TB01", "min_solutions": 2},
    )
    assert r_list.status_code == 200
    list_body = r_list.json()
    items = list_body["items"]
    assert len(items) == 1
    assert items[0]["solution_count"] == 2
    assert items[0]["verified_solution_count"] == 1
    assert items[0]["is_exam_reserved"] is False
    assert items[0]["audit_status"] == "unreviewed"
    assert items[0]["source_key"] == "ccf_gesp"
    assert items[0]["source_label"] == "CCF / GESP 真题"
    assert items[0]["source_series"] == "gesp"
    assert items[0]["source_url"] is None
    summary1 = list_body["summary"]
    assert set(summary1.keys()) == {
        "total",
        "verified",
        "unreviewed",
        "needs_fix",
        "exam_reserved",
        "multi_solution",
        "source_breakdown",
    }
    assert summary1["total"] >= 1
    assert summary1["unreviewed"] >= 1
    assert summary1["multi_solution"] >= 1
    assert isinstance(summary1["source_breakdown"], list)
    assert sum(b["count"] for b in summary1["source_breakdown"]) == summary1["total"]

    # Detail endpoint exposes full solutions + required_node_titles + source metadata
    r_det = await client.get(
        f"/api/v1/teacher/problems/{pid}",
        headers=hdr_coach,
    )
    assert r_det.status_code == 200
    det = r_det.json()
    assert det["source_key"] == "ccf_gesp"
    assert det["source_label"] == "CCF / GESP 真题"
    assert det["source_series"] == "gesp"
    assert det["source_url"] is None
    assert len(det["solutions"]) == 2
    assert node_title in det["solutions"][0]["required_node_titles"]
    assert det["solutions"][0]["std_code"] == "int main(){return 0;}"
    assert det["solutions"][0]["six_part_analysis"]["pattern_mantra"] == "暴力先行"

    # PATCH /teacher/problems/{id}/pool -> toggle exam_reserved + verify audit
    r_patch = await client.patch(
        f"/api/v1/teacher/problems/{pid}/pool",
        headers=hdr_coach,
        json={
            "is_exam_reserved": True,
            "quality_tier": "S",
            "audit_status": "verified",
            "audit_notes": "样例与双解法核验通过",
        },
    )
    assert r_patch.status_code == 200
    pd = r_patch.json()
    assert pd["is_exam_reserved"] is True
    assert "exam_reserved" in pd["usage_pools"]
    assert pd["quality_tier"] == "S"
    assert pd["audit_status"] == "verified"
    assert pd["audit_notes"] == "样例与双解法核验通过"
    assert pd["audited_at"] is not None
    assert pd["audited_by"] is not None

    # Confirm exam_reserved_only=true & audit_status=verified filter finds it and summary updates accurately
    r_list2 = await client.get(
        "/api/v1/teacher/problems",
        headers=hdr_coach,
        params={"q": "V7TB01", "exam_reserved_only": "true", "audit_status": "verified"},
    )
    assert r_list2.status_code == 200
    list_body2 = r_list2.json()
    assert list_body2["total"] == 1
    summary2 = list_body2["summary"]
    assert summary2["verified"] == summary1["verified"] + 1
    assert summary2["unreviewed"] == summary1["unreviewed"] - 1
    assert summary2["exam_reserved"] == summary1["exam_reserved"] + 1


@pytest.mark.asyncio
async def test_v7_teacher_problem_sources_filter_breakdown_and_redaction(
    client: httpx.AsyncClient,
) -> None:
    """Verify teacher source_key/source_label/source_uid/source_url, SQL filter parity & internal redaction."""
    hdr_coach = await login_as(client, "coach", "Coach123!")
    hdr_stu = await login_as(client, "student", "Student123!")

    created_ids: dict[str, str] = {}
    async with get_session_factory()() as db:
        tenant = (await db.execute(select(Tenant).where(Tenant.slug == "default"))).scalar_one()
        node = (
            await db.execute(
                select(KnowledgeNode)
                .where(KnowledgeNode.tenant_id == tenant.id, KnowledgeNode.is_canonical.is_(True))
                .limit(1)
            )
        ).scalar_one()

        fixtures = [
            # 1. AtCoder with missing/original source_series (inferred via pid prefix AT_)
            dict(
                slug="v7-src-at-abc133-e",
                pid="AT_ABC133_E",
                title="树上染色方案数",
                source_series="original",
                eval_spec={},
            ),
            # 2. Codeforces
            dict(
                slug="v7-src-cf1700c",
                pid="CF1700C",
                title="帮帮农夫差分",
                source_series="codeforces",
                eval_spec={},
            ),
            # 3. USACO with explicit source_meta
            dict(
                slug="v7-src-usaco-dec18-g2",
                pid="USACO_DEC18_G2_862",
                title="奶牛口味兼容性",
                source_series="international_oi_usaco",
                eval_spec={
                    "source_meta": {
                        "source": "international_oi_usaco",
                        "sub_source": "usaco_gold",
                        "source_uid": "usaco:862",
                        "source_url": "https://usaco.org/index.php?page=viewproblem2&cpid=862",
                    }
                },
            ),
            # 4. LOJ & CSES
            dict(
                slug="v7-src-loj41190",
                pid="LOJ41190",
                title="经典线段树合并",
                source_series="cses_classic",
                eval_spec={},
            ),
            dict(
                slug="v7-src-cses-2164",
                pid="CSES_2164",
                title="约瑟夫问题查询",
                source_series="original",
                eval_spec={},
            ),
            # 5. CCF / GESP + LEG_GESP override
            dict(
                slug="v7-src-gesp-2406",
                pid="GESP240602T1",
                title="平方之和",
                source_series="ccf_gesp",
                eval_spec={},
            ),
            dict(
                slug="v7-src-leg-gesp310",
                pid="LEG_GESP310",
                title="GESP 三级模拟",
                source_series="original",
                eval_spec={"source_meta": {"source_uid": "leg:truing:GESP:GESP310"}},
            ),
            # 6. OI Mock + SQL underscore escape guard (ATM_901 must NOT match AT_!)
            dict(
                slug="v7-src-v7exm-037",
                pid="V7EXM_P0_037",
                title="社团招新配额",
                source_series="oi_elite_mock",
                eval_spec={},
            ),
            dict(
                slug="v7-src-atm-901",
                pid="ATM_901",
                title="下划线转义回归验证",
                source_series="original",
                eval_spec={},
            ),
            # 7. Legacy bank with hostile internal handles / IPs that MUST be redacted
            dict(
                slug="qy-tr118-9999",
                pid="LEG_TR118",
                title="经典存量题测试",
                source_series="cses_classic",
                eval_spec={
                    "source_meta": {
                        "source_uid": "leg:truing:ybttg:TR118",
                        "source_url": "http://198.51.100.10/p/TR118",
                    }
                },
            ),
            dict(
                slug="qy-qy5158-5158",
                pid="QY5158",
                title="树状数组模板",
                source_series="qycode_internal",
                eval_spec={
                    "source_meta": {
                        "source_uid": "qycode:5158",
                        "source_url": "https://192.168.1.50/p/5158",
                    }
                },
            ),
        ]
        for fx in fixtures:
            p = Problem(
                tenant_id=tenant.id,
                track_id=node.track_id,
                node_id=node.id,
                competition="oi",
                kind="oi_code",
                difficulty=3,
                difficulty_rating=1500,
                cognitive_level="T2",
                quality_tier="A",
                usage_pools=["practice_pool"],
                audit_status="verified",
                content_md="题目内容",
                **fx,
            )
            db.add(p)
            await db.flush()
            created_ids[fx["pid"]] = p.id
        await db.commit()

    # Fetch full list & verify source_breakdown sum == total
    r_all = await client.get(
        "/api/v1/teacher/problems",
        headers=hdr_coach,
        params={"page_size": 100},
    )
    assert r_all.status_code == 200
    body_all = r_all.json()
    summary = body_all["summary"]
    breakdown = summary["source_breakdown"]
    assert len(breakdown) >= 7
    assert sum(b["count"] for b in breakdown) == summary["total"]

    # Verify 100% SQL <-> Python parity for EVERY source_key in breakdown!
    for bucket in breakdown:
        skey = bucket["key"]
        r_flt = await client.get(
            "/api/v1/teacher/problems",
            headers=hdr_coach,
            params={"source": skey, "page_size": 100},
        )
        assert r_flt.status_code == 200
        fb = r_flt.json()
        assert fb["total"] == bucket["count"], f"SQL/Python mismatch for {skey}: {fb['total']} != {bucket['count']}"
        assert all(it["source_key"] == skey and it["source_label"] == bucket["label"] for it in fb["items"])

    # Alias filtering & unknown filter
    r_cf_alias = await client.get("/api/v1/teacher/problems", headers=hdr_coach, params={"source": "cf", "page_size": 100})
    assert r_cf_alias.status_code == 200
    assert any(it["pid"] == "CF1700C" for it in r_cf_alias.json()["items"])

    r_unknown = await client.get("/api/v1/teacher/problems", headers=hdr_coach, params={"source": "nonexistent_src"})
    assert r_unknown.status_code == 200
    assert r_unknown.json()["total"] == 0

    # Verify exact item fields across all fixture rows
    by_pid = {it["pid"]: it for it in body_all["items"] if it["pid"] in created_ids}
    assert by_pid["AT_ABC133_E"]["source_key"] == "atcoder"
    assert by_pid["AT_ABC133_E"]["source_label"] == "AtCoder"
    assert by_pid["AT_ABC133_E"]["source_uid"] == "ABC133_E"
    assert by_pid["AT_ABC133_E"]["source_url"] == "https://atcoder.jp/contests/abc133/tasks/abc133_e"

    assert by_pid["CF1700C"]["source_key"] == "codeforces"
    assert by_pid["CF1700C"]["source_uid"] == "CF1700C"
    assert by_pid["CF1700C"]["source_url"] == "https://codeforces.com/problemset/problem/1700/C"

    assert by_pid["USACO_DEC18_G2_862"]["source_key"] == "usaco_intl"
    assert by_pid["USACO_DEC18_G2_862"]["source_uid"] == "USACO_DEC18_G2_862"
    assert by_pid["USACO_DEC18_G2_862"]["source_url"] == "https://usaco.org/index.php?page=viewproblem2&cpid=862"

    assert by_pid["LOJ41190"]["source_key"] == "loj_cses"
    assert by_pid["LOJ41190"]["source_uid"] == "LOJ41190"
    assert by_pid["LOJ41190"]["source_url"] == "https://loj.ac/p/41190"

    assert by_pid["CSES_2164"]["source_key"] == "loj_cses"
    assert by_pid["CSES_2164"]["source_uid"] == "CSES_2164"
    assert by_pid["CSES_2164"]["source_url"] == "https://cses.fi/problemset/task/2164"

    assert by_pid["GESP240602T1"]["source_key"] == "ccf_gesp"
    assert by_pid["GESP240602T1"]["source_uid"] == "GESP240602T1"
    assert by_pid["GESP240602T1"]["source_url"] is None

    assert by_pid["LEG_GESP310"]["source_key"] == "ccf_gesp"
    assert by_pid["LEG_GESP310"]["source_uid"] == "GESP310"

    assert by_pid["V7EXM_P0_037"]["source_key"] == "oi_mock"
    assert by_pid["V7EXM_P0_037"]["source_uid"] == "V7EXM_P0_037"

    # Underscore autoescape check: ATM_901 must stay oi_mock, NOT atcoder!
    assert by_pid["ATM_901"]["source_key"] == "oi_mock"

    # Legacy redaction check: ZERO leaks of qycode/truing/ybttg/IPs!
    for legacy_pid in ("LEG_TR118", "QY5158"):
        row = by_pid[legacy_pid]
        assert row["source_key"] == "legacy_bank"
        assert row["source_label"] == "存量题库精选"
        assert row["source_uid"] is None
        assert row["source_url"] is None
        blob = f"{row['source_key']} {row['source_label']} {row['source_series']}".lower()
        for forbidden in ("qycode", "truing", "ybttg", "198.51", "192.168"):
            assert forbidden not in blob

    # Detail drawer consistency + RBAC check
    r_det_at = await client.get(f"/api/v1/teacher/problems/{created_ids['AT_ABC133_E']}", headers=hdr_coach)
    assert r_det_at.status_code == 200
    d_at = r_det_at.json()
    assert d_at["source_key"] == "atcoder"
    assert d_at["source_label"] == "AtCoder"
    assert d_at["source_uid"] == "ABC133_E"
    assert d_at["source_url"] == "https://atcoder.jp/contests/abc133/tasks/abc133_e"

    r_det_leg = await client.get(f"/api/v1/teacher/problems/{created_ids['LEG_TR118']}", headers=hdr_coach)
    assert r_det_leg.status_code == 200
    d_leg = r_det_leg.json()
    assert d_leg["source_key"] == "legacy_bank"
    assert d_leg["source_uid"] is None
    assert d_leg["source_url"] is None

    r_stu_forbid = await client.get(f"/api/v1/teacher/problems/{created_ids['AT_ABC133_E']}", headers=hdr_stu)
    assert r_stu_forbid.status_code == 403


@pytest.mark.asyncio
async def test_v71_student_quality_gate_end_to_end(client: httpx.AsyncClient) -> None:
    """V7.1 Student Quality Gate: strict verified gate across adaptive, practice topics, smart exam & bootcamp; teacher bank unaffected."""
    from app.models.entities import Bootcamp, BootcampMember
    from app.services.adaptive_engine import recommend_next_problem
    from app.services.bootcamp_service import generate_member_schedule

    uid_stu = await _create_user("v71_qgate_stu", oi_rating=1200, assigned_track_code="oi_csp_j")
    hdr_stu = await login_as(client, "v71_qgate_stu", "Pass1234!")
    hdr_coach = await login_as(client, "coach", "Coach123!")

    async with get_session_factory()() as db:
        tenant = (await db.execute(select(Tenant).where(Tenant.slug == "default"))).scalar_one()
        student = (await db.execute(select(User).where(User.id == uid_stu))).scalar_one()
        nodes = (
            await db.execute(
                select(KnowledgeNode)
                .where(KnowledgeNode.tenant_id == tenant.id, KnowledgeNode.is_canonical.is_(True))
                .order_by(KnowledgeNode.phase.desc(), KnowledgeNode.sort_order.desc())
                .limit(2)
            )
        ).scalars().all()
        assert len(nodes) == 2
        main_node = KnowledgeNode(
            tenant_id=tenant.id,
            track_id=nodes[0].track_id,
            code="v71_qgate_node_main",
            title="V7.1 质量门禁主测节点",
            category="算法",
            phase=2,
            difficulty=2,
            is_canonical=True,
        )
        cold_node = KnowledgeNode(
            tenant_id=tenant.id,
            track_id=nodes[0].track_id,
            code="v71_qgate_node_cold",
            title="V7.1 质量门禁冷门兜底节点",
            category="算法",
            phase=2,
            difficulty=2,
            is_canonical=True,
        )
        db.add_all([main_node, cold_node])
        await db.flush()

        # --- Main node fixtures (same rating 1240, same cognitive T2) ---
        p_nf = Problem(
            tenant_id=tenant.id,
            track_id=main_node.track_id,
            node_id=main_node.id,
            slug="v71-qg-needs-fix",
            pid="V71NF01",
            title="需修复问题（绝不推送）",
            competition="oi",
            kind="oi_code",
            difficulty=3,
            difficulty_rating=1240,
            cognitive_level="T2",
            quality_tier="S",
            usage_pools=["practice_pool"],
            copyright_status="clean",
            audit_status="needs_fix",
            content_md="needs fix",
            eval_spec={"testcases": [{"input": "1\n", "expected_output": "1\n"}, {"input": "2\n", "expected_output": "2\n"}]},
        )
        p_unrev_nosol = Problem(
            tenant_id=tenant.id,
            track_id=main_node.track_id,
            node_id=main_node.id,
            slug="v71-qg-unrev-nosol",
            pid="V71UN01",
            title="未核验无标程老题（绝不推送）",
            competition="oi",
            kind="oi_code",
            difficulty=3,
            difficulty_rating=1240,
            cognitive_level="T2",
            quality_tier="S",
            usage_pools=["practice_pool"],
            copyright_status="clean",
            audit_status="unreviewed",
            content_md="unreviewed no sol",
        )
        p_exam_res = Problem(
            tenant_id=tenant.id,
            track_id=main_node.track_id,
            node_id=main_node.id,
            slug="v71-qg-exam-res",
            pid="V71EX01",
            title="模考隔离题（日常绝不推送）",
            competition="oi",
            kind="oi_code",
            difficulty=3,
            difficulty_rating=1240,
            cognitive_level="T2",
            quality_tier="S",
            usage_pools=["exam_reserved"],
            copyright_status="clean",
            audit_status="verified",
            content_md="exam reserved",
            eval_spec={"testcases": [{"input": "1\n", "expected_output": "1\n"}, {"input": "2\n", "expected_output": "2\n"}]},
        )
        p_ver_1sol = Problem(
            tenant_id=tenant.id,
            track_id=main_node.track_id,
            node_id=main_node.id,
            slug="v71-qg-ver-1sol",
            pid="V71V101",
            title="已核验单解S题",
            competition="oi",
            kind="oi_code",
            difficulty=3,
            difficulty_rating=1240,
            cognitive_level="T2",
            quality_tier="S",
            usage_pools=["practice_pool"],
            copyright_status="clean",
            audit_status="verified",
            content_md="verified 1 sol",
            eval_spec={"testcases": [{"input": "1\n", "expected_output": "1\n"}, {"input": "2\n", "expected_output": "2\n"}]},
        )
        p_ver_3sol = Problem(
            tenant_id=tenant.id,
            track_id=main_node.track_id,
            node_id=main_node.id,
            slug="v71-qg-ver-3sol",
            pid="V71V301",
            title="已核验三解精题A级",
            competition="oi",
            kind="oi_code",
            difficulty=3,
            difficulty_rating=1240,
            cognitive_level="T2",
            quality_tier="A",
            usage_pools=["practice_pool"],
            copyright_status="clean",
            audit_status="verified",
            content_md="verified 3 sols",
            eval_spec={"testcases": [{"input": "1\n", "expected_output": "1\n"}, {"input": "2\n", "expected_output": "2\n"}]},
        )
        # --- Cold-node fixtures (ZERO verified problems) ---
        p_cold_nf = Problem(
            tenant_id=tenant.id,
            track_id=cold_node.track_id,
            node_id=cold_node.id,
            slug="v71-qg-cold-nf",
            pid="V71CNF1",
            title="冷门节点需修复题",
            competition="oi",
            kind="oi_code",
            difficulty=3,
            difficulty_rating=1240,
            cognitive_level="T2",
            quality_tier="S",
            usage_pools=["practice_pool"],
            copyright_status="clean",
            audit_status="needs_fix",
            content_md="cold needs_fix",
            eval_spec={"testcases": [{"input": "1\n", "expected_output": "1\n"}, {"input": "2\n", "expected_output": "2\n"}]},
        )
        p_cold_nosol = Problem(
            tenant_id=tenant.id,
            track_id=cold_node.track_id,
            node_id=cold_node.id,
            slug="v71-qg-cold-nosol",
            pid="V71CN01",
            title="冷门节点无标程老题",
            competition="oi",
            kind="oi_code",
            difficulty=3,
            difficulty_rating=1240,
            cognitive_level="T2",
            quality_tier="S",
            usage_pools=["practice_pool"],
            copyright_status="clean",
            audit_status="unreviewed",
            content_md="cold no sol",
            eval_spec={"testcases": [{"input": "1\n", "expected_output": "1\n"}, {"input": "2\n", "expected_output": "2\n"}]},
        )
        p_cold_weak = Problem(
            tenant_id=tenant.id,
            track_id=cold_node.track_id,
            node_id=cold_node.id,
            slug="v71-qg-cold-weak",
            pid="V71CW01",
            title="冷门节点1点弱数据题",
            competition="oi",
            kind="oi_code",
            difficulty=3,
            difficulty_rating=1240,
            cognitive_level="T2",
            quality_tier="S",
            usage_pools=["practice_pool"],
            copyright_status="clean",
            audit_status="unreviewed",
            content_md="cold 1-case weak",
            eval_spec={"testcases": [{"input": "1\n", "expected_output": "1\n"}]},
        )
        p_cold_ok = Problem(
            tenant_id=tenant.id,
            track_id=cold_node.track_id,
            node_id=cold_node.id,
            slug="v71-qg-cold-ok",
            pid="V71COK1",
            title="冷门节点有标程兜底题",
            competition="oi",
            kind="oi_code",
            difficulty=3,
            difficulty_rating=1240,
            cognitive_level="T2",
            quality_tier="A",
            usage_pools=["practice_pool"],
            copyright_status="clean",
            audit_status="unreviewed",
            content_md="cold fallback with sol + 2 cases",
            eval_spec={"testcases": [{"input": "1\n", "expected_output": "1\n"}, {"input": "2\n", "expected_output": "2\n"}]},
        )
        # --- Smart exam dedicated band 2710..2740 fixtures ---
        p_se_nf = Problem(
            tenant_id=tenant.id,
            track_id=main_node.track_id,
            node_id=main_node.id,
            slug="v71-se-nf",
            pid="V71SENF",
            title="模考需修复题",
            competition="oi",
            kind="oi_code",
            difficulty=5,
            difficulty_rating=2725,
            cognitive_level="T4",
            quality_tier="S",
            usage_pools=["exam_reserved"],
            copyright_status="clean",
            audit_status="needs_fix",
            content_md="se nf",
            eval_spec={"testcases": [{"input": "1\n", "expected_output": "1\n"}]},
        )
        p_se_unrev = Problem(
            tenant_id=tenant.id,
            track_id=main_node.track_id,
            node_id=main_node.id,
            slug="v71-se-unrev",
            pid="V71SEUN",
            title="模考未核验题",
            competition="oi",
            kind="oi_code",
            difficulty=5,
            difficulty_rating=2725,
            cognitive_level="T4",
            quality_tier="S",
            usage_pools=["exam_reserved"],
            copyright_status="clean",
            audit_status="unreviewed",
            content_md="se unrev",
            eval_spec={"testcases": [{"input": "1\n", "expected_output": "1\n"}]},
        )
        p_se_pub_ver = Problem(
            tenant_id=tenant.id,
            track_id=main_node.track_id,
            node_id=main_node.id,
            slug="v71-se-pub-ver",
            pid="V71SEPV",
            title="模考公开已核验题",
            competition="oi",
            kind="oi_code",
            difficulty=5,
            difficulty_rating=2725,
            cognitive_level="T4",
            quality_tier="S",
            usage_pools=["practice_pool"],
            copyright_status="clean",
            audit_status="verified",
            content_md="se pub ver",
            eval_spec={"testcases": [{"input": "1\n", "expected_output": "1\n"}]},
        )
        p_se_ex_ver = Problem(
            tenant_id=tenant.id,
            track_id=main_node.track_id,
            node_id=main_node.id,
            slug="v71-se-ex-ver",
            pid="V71SEEV",
            title="模考独占已核验题",
            competition="oi",
            kind="oi_code",
            difficulty=5,
            difficulty_rating=2725,
            cognitive_level="T4",
            quality_tier="A",
            usage_pools=["exam_reserved"],
            copyright_status="clean",
            audit_status="verified",
            content_md="se ex ver",
            eval_spec={"testcases": [{"input": "1\n", "expected_output": "1\n"}]},
        )

        db.add_all(
            [
                p_nf, p_unrev_nosol, p_exam_res, p_ver_1sol, p_ver_3sol,
                p_cold_nf, p_cold_nosol, p_cold_weak, p_cold_ok,
                p_se_nf, p_se_unrev, p_se_pub_ver, p_se_ex_ver,
            ]
        )
        await db.flush()

        # Solutions: 3 verified on p_ver_3sol, 1 verified on p_ver_1sol, 3 on p_nf, 1 on cold_nf/cold_weak/cold_ok
        sols = [
            ProblemSolution(tenant_id=tenant.id, problem_id=p_ver_3sol.id, approach_name=f"解法{i}", std_code="int main(){}", is_verified=True, sort_order=i)
            for i in range(3)
        ] + [
            ProblemSolution(tenant_id=tenant.id, problem_id=p_nf.id, approach_name=f"坏题解法{i}", std_code="int main(){}", is_verified=True, sort_order=i)
            for i in range(3)
        ] + [
            ProblemSolution(tenant_id=tenant.id, problem_id=p_ver_1sol.id, approach_name="单解", std_code="int main(){}", is_verified=True, sort_order=0),
            ProblemSolution(tenant_id=tenant.id, problem_id=p_cold_nf.id, approach_name="冷门坏解", std_code="int main(){}", is_verified=False, sort_order=0),
            ProblemSolution(tenant_id=tenant.id, problem_id=p_cold_weak.id, approach_name="弱数据解", std_code="int main(){}", is_verified=False, sort_order=0),
            ProblemSolution(tenant_id=tenant.id, problem_id=p_cold_ok.id, approach_name="冷门兜底解", std_code="int main(){}", is_verified=False, sort_order=0),
        ]
        db.add_all(sols)
        await db.commit()

        # 1a. Adaptive recommend on main_node: >=3 verified multi-solution A-tier beats 1-sol S-tier; excludes needs_fix/unreviewed/exam_reserved
        rec1, _, alts1 = await recommend_next_problem(db, user=student, node_id=main_node.id)
        assert rec1 is not None
        assert rec1.id == p_ver_3sol.id, f"Expected 3-solution verified problem first, got {rec1.pid}"
        alt_ids = {a.id for a in alts1}
        assert p_nf.id not in alt_ids and p_unrev_nosol.id not in alt_ids and p_exam_res.id not in alt_ids
        assert p_ver_1sol.id in alt_ids

        # 1b. A solution and two test cases do not replace content review.
        rec_cold, _, alts_cold = await recommend_next_problem(db, user=student, node_id=cold_node.id)
        assert rec_cold is None
        assert not alts_cold
        p_cold_ok.audit_status = "approved"
        await db.flush()
        approved, _, _ = await recommend_next_problem(db, user=student, node_id=cold_node.id)
        assert approved is not None and approved.id == p_cold_ok.id
        p_cold_ok.audit_status = "unreviewed"
        await db.flush()
        rec_cold_empty, _, _ = await recommend_next_problem(
            db, user=student, node_id=cold_node.id, exclude_ids={p_cold_ok.id}
        )
        assert rec_cold_empty is None

        # 2. Smart exam slot selection: exam_reserved & verified > public & verified; never unreviewed when verified exists; never needs_fix
        pick1 = await select_problem_for_slot(
            db,
            tenant_id=tenant.id,
            slot_kind="oi_code",
            target_rating_min=2710,
            target_rating_max=2740,
            exclude_ids=set(),
            preferred_node_ids={main_node.id},
            core_node_ids={main_node.id},
            randomize_top_k=1,
        )
        assert pick1 is not None and pick1.id == p_se_ex_ver.id

        pick2 = await select_problem_for_slot(
            db,
            tenant_id=tenant.id,
            slot_kind="oi_code",
            target_rating_min=2710,
            target_rating_max=2740,
            exclude_ids={p_se_ex_ver.id},
            preferred_node_ids={main_node.id},
            core_node_ids={main_node.id},
            randomize_top_k=1,
        )
        assert pick2 is not None and pick2.id == p_se_pub_ver.id

        # 3. Bootcamp schedule generation: verified only on main_node (3-sol first), safe fallback on cold_node; zero needs_fix/nosol/exam_reserved
        coach = (await db.execute(select(User).where(User.username == "coach"))).scalar_one()
        camp = Bootcamp(
            tenant_id=tenant.id,
            coach_id=coach.id,
            name="V7.1 质量门禁测试营",
            target_award="csp_j_1",
            province_tier="normal",
            days=3,
            daily_hours=4.0,
        )
        db.add(camp)
        await db.flush()
        member = BootcampMember(
            tenant_id=tenant.id,
            bootcamp_id=camp.id,
            user_id=student.id,
            tier="B",
        )
        db.add(member)
        await db.flush()
        plans = await generate_member_schedule(
            db,
            bootcamp=camp,
            member=member,
            target_nodes=[main_node, cold_node],
            mastery_map={main_node.id: 30.0, cold_node.id: 30.0},
        )
        scheduled_pids: list[str] = []
        for pl in plans:
            for blk in pl.blocks or []:
                for t in blk.get("tasks") or []:
                    if t.get("type") == "problem" and t.get("pid"):
                        scheduled_pids.append(t["pid"])
        assert "V71V301" in scheduled_pids
        assert scheduled_pids.index("V71V301") < scheduled_pids.index("V71V101")
        assert "V71NF01" not in scheduled_pids
        assert "V71UN01" not in scheduled_pids
        assert "V71EX01" not in scheduled_pids
        assert "V71COK1" not in scheduled_pids
        assert "V71CNF1" not in scheduled_pids
        assert "V71CN01" not in scheduled_pids

        main_node_id = main_node.id

    # 4. Student practice topics API: strictly verified & non-exam_reserved (zero bypass via query params)
    r_stu_list = await client.get(
        "/api/v1/student/practice/topics",
        headers=hdr_stu,
        params={"node_id": main_node_id, "limit": 50},
    )
    assert r_stu_list.status_code == 200
    stu_pids = {it["pid"] for it in r_stu_list.json()["items"]}
    assert {"V71V301", "V71V101"}.issubset(stu_pids)
    assert "V71NF01" not in stu_pids
    assert "V71UN01" not in stu_pids
    assert "V71EX01" not in stu_pids

    r_stu_bypass = await client.get(
        "/api/v1/student/practice/topics",
        headers=hdr_stu,
        params={"node_id": main_node_id, "audit_status": "unreviewed"},
    )
    assert r_stu_bypass.status_code == 200
    assert r_stu_bypass.json()["total"] == 0

    # 5. Teacher problem bank remains 100% unfiltered (sees verified + unreviewed + needs_fix + exam_reserved)
    r_tch_list = await client.get(
        "/api/v1/teacher/problems",
        headers=hdr_coach,
        params={"node_id": main_node_id, "page_size": 50},
    )
    assert r_tch_list.status_code == 200
    tch_body = r_tch_list.json()
    tch_pids = {it["pid"] for it in tch_body["items"]}
    assert {"V71NF01", "V71UN01", "V71EX01", "V71V101", "V71V301"}.issubset(tch_pids)
    assert tch_body["summary"]["needs_fix"] >= 1
    assert tch_body["summary"]["unreviewed"] >= 1
    assert sum(b["count"] for b in tch_body["summary"]["source_breakdown"]) == tch_body["summary"]["total"]
