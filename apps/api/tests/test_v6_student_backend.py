from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from sqlalchemy import select

from app.core.database import get_session_factory
from app.core.security import hash_password
from app.models.entities import (
    AIProvider,
    AISession,
    Exam,
    ExamAttempt,
    ExampleAttempt,
    KnowledgeNode,
    Lesson,
    MistakeBook,
    Problem,
    ProblemKnowledgeNode,
    Submission,
    Tenant,
    Track,
    User,
    UserMastery,
    UserNodeOverride,
)
from app.services.adaptive_engine import (
    compute_stage_from_profile_and_mastery,
    recommend_next_problem,
    update_mastery_on_submission,
)
from app.services.ai_gateway import run_socratic_tutor
from app.services.ai_gateway import test_provider_connection as check_provider_connection
from app.services.cpp_error_translator import generate_targeted_example_hint
from app.services.exam_score_estimator import estimate_student_exam_readiness
from app.services.hydro_parser import (
    extract_samples_from_md,
    needs_legacy_html_cleanup,
    normalize_legacy_html_md,
)
from app.services.normalizers import grade_quick_checks
from app.services.smart_exam_service import (
    build_smart_exam_blueprint,
    recommend_exam_level_for_student,
)
from tests.conftest import login_as


async def _create_fresh_student(
    username: str,
    *,
    oi_rating: int = 800,
    assigned_track_code: str = "oi_csp_j",
) -> str:
    async with get_session_factory()() as db:
        tenant = (await db.execute(select(Tenant).where(Tenant.slug == "default"))).scalar_one()
        u = User(
            tenant_id=tenant.id,
            username=username,
            display_name=f"测试学员 {username}",
            password_hash=hash_password("Pass1234!"),
            role="student",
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


@pytest.mark.asyncio
async def test_v6_adaptive_mastery_srs_and_hint_scope(client: httpx.AsyncClient) -> None:
    uid = await _create_fresh_student("v6_adaptive_stu", oi_rating=800)

    async with get_session_factory()() as db:
        tenant = (await db.execute(select(Tenant).where(Tenant.slug == "default"))).scalar_one()
        user = (await db.execute(select(User).where(User.id == uid))).scalar_one()
        track = (await db.execute(select(Track).where(Track.code == "oi_cpp_0"))).scalar_one()
        p0_01 = (
            await db.execute(select(KnowledgeNode).where(KnowledgeNode.code == "p0_01_computer_env"))
        ).scalar_one()
        p0_02 = (
            await db.execute(select(KnowledgeNode).where(KnowledgeNode.code == "p0_02_var_types"))
        ).scalar_one()
        p2_12 = (
            await db.execute(select(KnowledgeNode).where(KnowledgeNode.code == "p2_12_linear_dp"))
        ).scalar_one()

        # Seed 3 clean problems on p0_01: 1 example + 1 English practice + 1 Chinese practice
        p_ex = Problem(
            tenant_id=tenant.id,
            track_id=track.id,
            node_id=p0_01.id,
            slug="v6-p01-example-only",
            pid="V6EX01",
            title="中文例题：打印问候",
            competition="oi",
            kind="oi_code",
            difficulty=1,
            difficulty_rating=800,
            cognitive_level="T1",
            quality_tier="S",
            usage_pools=["example"],
            copyright_status="clean",
            audit_status="verified",
            content_md="输出 Hello",
        )
        p_prac_en = Problem(
            tenant_id=tenant.id,
            track_id=track.id,
            node_id=p0_01.id,
            slug="v6-p01-prac-en",
            pid="V6PREN",
            title="Print Hello World",
            competition="oi",
            kind="oi_code",
            difficulty=1,
            difficulty_rating=800,
            cognitive_level="T1",
            quality_tier="S",
            usage_pools=["practice_pool"],
            copyright_status="clean",
            audit_status="verified",
            content_md="Print Hello World",
        )
        p_prac_zh1 = Problem(
            tenant_id=tenant.id,
            track_id=track.id,
            node_id=p0_01.id,
            slug="v6-p01-prac-zh1",
            pid="V6PRZH1",
            title="中文练习：输出数字台阶",
            competition="oi",
            kind="oi_code",
            difficulty=1,
            difficulty_rating=800,
            cognitive_level="T1",
            quality_tier="A",
            usage_pools=["practice_pool"],
            copyright_status="clean",
            audit_status="verified",
            content_md="输出数字台阶",
        )
        p_prac_zh2 = Problem(
            tenant_id=tenant.id,
            track_id=track.id,
            node_id=p0_01.id,
            slug="v6-p01-prac-zh2",
            pid="V6PRZH2",
            title="中文练习：输出小星星",
            competition="oi",
            kind="oi_code",
            difficulty=1,
            difficulty_rating=820,
            cognitive_level="T1",
            quality_tier="A",
            usage_pools=["practice_pool"],
            copyright_status="clean",
            audit_status="verified",
            content_md="输出小星星",
        )
        # Also a locked future problem on p2_12 with matching rating 800
        p_locked = Problem(
            tenant_id=tenant.id,
            track_id=track.id,
            node_id=p2_12.id,
            slug="v6-p212-locked-trap",
            pid="V6LOCKED",
            title="锁定节点诱饵题",
            competition="oi",
            kind="oi_code",
            difficulty=1,
            difficulty_rating=800,
            cognitive_level="T1",
            quality_tier="S",
            usage_pools=["practice_pool"],
            copyright_status="clean",
            audit_status="verified",
            content_md="locked",
        )
        for fixture in (p_ex, p_prac_en, p_prac_zh1, p_prac_zh2, p_locked):
            fixture.eval_spec = {"testcases": [{"input": "1", "expected_output": "1"}]}
        db.add_all([p_ex, p_prac_en, p_prac_zh1, p_prac_zh2, p_locked])
        await db.flush()
        db.add_all(
            [
                ProblemKnowledgeNode(tenant_id=tenant.id, problem_id=p_ex.id, node_id=p0_01.id, is_primary=True, role="example"),
                ProblemKnowledgeNode(tenant_id=tenant.id, problem_id=p_prac_en.id, node_id=p0_01.id, is_primary=True, role="practice"),
                ProblemKnowledgeNode(tenant_id=tenant.id, problem_id=p_prac_zh1.id, node_id=p0_01.id, is_primary=True, role="practice"),
                ProblemKnowledgeNode(tenant_id=tenant.id, problem_id=p_prac_zh2.id, node_id=p0_01.id, is_primary=True, role="practice"),
                ProblemKnowledgeNode(tenant_id=tenant.id, problem_id=p_locked.id, node_id=p2_12.id, is_primary=True, role="practice"),
            ]
        )
        await db.flush()

        # 1. Global recommend_next_problem (node_id=None): stays strictly on unlocked p0_01, excludes example, prefers Chinese title!
        rec_p, _, alts = await recommend_next_problem(db, user=user, node_id=None)
        assert rec_p is not None
        assert rec_p.node_id == p0_01.id
        assert rec_p.id != p_locked.id
        assert rec_p.id != p_ex.id
        assert any("\u4e00" <= ch <= "\u9fff" for ch in rec_p.title)

        # 2. ExampleAttempt passed merges into solved_ids so recommend_next_problem skips it even when explicitly targeting node
        lesson_p01 = (await db.execute(select(Lesson).where(Lesson.node_id == p0_01.id))).scalars().first()
        assert lesson_p01 is not None
        db.add(
            ExampleAttempt(
                tenant_id=tenant.id,
                user_id=user.id,
                lesson_id=lesson_p01.id,
                problem_id=p_prac_zh1.id,
                language="cpp17",
                code="int main(){}",
                verdict="AC",
                score=100,
                max_score=100,
            )
        )
        await db.flush()
        rec_p2, _, _ = await recommend_next_problem(db, user=user, node_id=p0_01.id)
        assert rec_p2 is not None and rec_p2.id != p_prac_zh1.id

        # 3. update_mastery_on_submission:
        #    (a) 1st simple T1 AC on p0_02 caps at <= 55% (no single-AC jump to 80% green!)
        p_n2_a = Problem(
            tenant_id=tenant.id, track_id=track.id, node_id=p0_02.id, slug="v6-n2-a", pid="V6N2A",
            title="变量测试A", competition="oi", kind="oi_code", difficulty=1, difficulty_rating=800,
            cognitive_level="T1", quality_tier="A", usage_pools=["practice_pool"], copyright_status="clean",
        )
        p_n2_b = Problem(
            tenant_id=tenant.id, track_id=track.id, node_id=p0_02.id, slug="v6-n2-b", pid="V6N2B",
            title="变量测试B", competition="oi", kind="oi_code", difficulty=1, difficulty_rating=800,
            cognitive_level="T1", quality_tier="A", usage_pools=["practice_pool"], copyright_status="clean",
        )
        for fixture in (p_n2_a, p_n2_b):
            fixture.audit_status = "verified"
            fixture.eval_spec = {"testcases": [{"input": "1", "expected_output": "1"}]}
        db.add_all([p_n2_a, p_n2_b])
        await db.flush()

        # Put an AI tutor session on a DIFFERENT problem (p_prac_en) -> must NOT penalize p_n2_a!
        db.add(AISession(tenant_id=tenant.id, user_id=user.id, problem_id=p_prac_en.id, messages=[]))
        sub1 = Submission(
            tenant_id=tenant.id, user_id=user.id, problem_id=p_n2_a.id, kind="oi_code",
            language="cpp17", payload={}, status="completed", verdict="AC", score=100, max_score=100,
        )
        db.add(sub1)
        await db.flush()
        m_delta1, _, r_delta1, _ = await update_mastery_on_submission(
            db, user=user, problem=p_n2_a, score=100, max_score=100, verdict="AC", details={}, submission_id=sub1.id
        )
        m_n2 = (
            await db.execute(select(UserMastery).where(UserMastery.user_id == user.id, UserMastery.node_id == p0_02.id))
        ).scalar_one()
        assert m_delta1 > 0
        assert m_n2.mastery_score <= 55.0, f"First simple AC must cap at 55%, got {m_n2.mastery_score}"
        assert r_delta1 >= 20  # Full K=42 ELO gain (not penalized by AI session on different problem!)

        #    (b) Duplicate AC resubmission on same problem -> 0 mastery delta, 0 rating delta!
        sub1_dup = Submission(
            tenant_id=tenant.id, user_id=user.id, problem_id=p_n2_a.id, kind="oi_code",
            language="cpp17", payload={}, status="completed", verdict="AC", score=100, max_score=100,
        )
        db.add(sub1_dup)
        await db.flush()
        m_delta_dup, _, r_delta_dup, _ = await update_mastery_on_submission(
            db, user=user, problem=p_n2_a, score=100, max_score=100, verdict="AC", details={}, submission_id=sub1_dup.id
        )
        assert m_delta_dup == 0
        assert r_delta_dup == 0

        #    (c) A second AC after problem-specific help is practice credit only.
        db.add(AISession(tenant_id=tenant.id, user_id=user.id, problem_id=p_n2_b.id, messages=[]))
        sub2 = Submission(
            tenant_id=tenant.id, user_id=user.id, problem_id=p_n2_b.id, kind="oi_code",
            language="cpp17", payload={}, status="completed", verdict="AC", score=100, max_score=100,
        )
        db.add(sub2)
        await db.flush()
        _, _, r_delta_hinted, _ = await update_mastery_on_submission(
            db, user=user, problem=p_n2_b, score=100, max_score=100, verdict="AC", details={}, submission_id=sub2.id
        )
        await db.flush()
        assert m_n2.mastery_score < 80.0
        assert sub2.details["learning"]["kind"] == "assisted"
        assert r_delta_hinted == 0

        #    (d) u_rating - p_rating > 300 -> cancels +6 minimum floor!
        user.oi_rating = 1800
        p_trivial = Problem(
            tenant_id=tenant.id, track_id=track.id, node_id=p0_02.id, slug="v6-trivial-600", pid="V6TRIV",
            title="超简单水题", competition="oi", kind="oi_code", difficulty=1, difficulty_rating=600,
            cognitive_level="T1", quality_tier="A", usage_pools=["practice_pool"], copyright_status="clean",
        )
        p_trivial.audit_status = "verified"
        p_trivial.eval_spec = {"testcases": [{"input": "", "expected_output": "1"}]}
        db.add(p_trivial)
        await db.flush()
        sub_triv = Submission(
            tenant_id=tenant.id, user_id=user.id, problem_id=p_trivial.id, kind="oi_code",
            language="cpp17", payload={}, status="completed", verdict="AC", score=100, max_score=100,
        )
        db.add(sub_triv)
        await db.flush()
        _, _, r_delta_triv, _ = await update_mastery_on_submission(
            db, user=user, problem=p_trivial, score=100, max_score=100, verdict="AC", details={}, submission_id=sub_triv.id
        )
        assert r_delta_triv == 0, f"Expected 0 rating gain for u-p=1200, got {r_delta_triv}"

        #    (e) Correcting the original problem is not a fresh independent review.
        p_mb = Problem(
            tenant_id=tenant.id, track_id=track.id, node_id=p0_02.id, slug="v6-mb-test", pid="V6MB01",
            title="错题同日测试", competition="oi", kind="oi_code", difficulty=2, difficulty_rating=900,
            cognitive_level="T2", quality_tier="A", usage_pools=["practice_pool"], copyright_status="clean",
        )
        p_mb.audit_status = "verified"
        p_mb.eval_spec = {"testcases": [{"input": "", "expected_output": "1"}]}
        db.add(p_mb)
        await db.flush()
        s_wa = Submission(
            tenant_id=tenant.id, user_id=user.id, problem_id=p_mb.id, kind="oi_code",
            language="cpp17", payload={}, status="completed", verdict="WA", score=0, max_score=100,
        )
        db.add(s_wa)
        await db.flush()
        await update_mastery_on_submission(db, user=user, problem=p_mb, score=0, max_score=100, verdict="WA", details={}, submission_id=s_wa.id)
        s_ac1 = Submission(
            tenant_id=tenant.id, user_id=user.id, problem_id=p_mb.id, kind="oi_code",
            language="cpp17", payload={}, status="completed", verdict="AC", score=100, max_score=100,
        )
        db.add(s_ac1)
        await db.flush()
        await update_mastery_on_submission(db, user=user, problem=p_mb, score=100, max_score=100, verdict="AC", details={}, submission_id=s_ac1.id)
        mb = (await db.execute(select(MistakeBook).where(MistakeBook.user_id == user.id, MistakeBook.problem_id == p_mb.id))).scalar_one()
        assert mb.review_count == 0 and mb.status == "reviewing"

        s_ac2 = Submission(
            tenant_id=tenant.id, user_id=user.id, problem_id=p_mb.id, kind="oi_code",
            language="cpp17", payload={}, status="completed", verdict="AC", score=100, max_score=100,
        )
        db.add(s_ac2)
        await db.flush()
        await update_mastery_on_submission(db, user=user, problem=p_mb, score=100, max_score=100, verdict="AC", details={}, submission_id=s_ac2.id)
        assert mb.review_count == 0 and mb.status == "reviewing"

        #    (f) SRS 40-sub dead bug fix: total_subs_count == 44 (44 % 5 == 4) triggers Ebbinghaus review!
        now_u = datetime.now(timezone.utc)
        db.add(UserMastery(
            tenant_id=tenant.id, user_id=user.id, node_id=p0_01.id, mastery_score=85.0,
            attempts_count=2, correct_count=2, confidence=0.8,
        ))
        fresh_check = Problem(
            tenant_id=tenant.id, track_id=track.id, node_id=p0_02.id, slug="v6-fresh", pid="V6FRESH",
            title="次日复习", competition="oi", kind="oi_code", difficulty=1, difficulty_rating=800,
            cognitive_level="T1", audit_status="verified",
            eval_spec={"testcases": [{"input": "1", "expected_output": "1"}]},
        )
        db.add(fresh_check)
        m_n2.mastery_score = 85.0  # fixture for the overdue-node scheduling check
        m_n2.next_review_at = now_u - timedelta(days=2)
        cur_cnt = len((await db.execute(select(Submission.id).where(Submission.user_id == user.id))).scalars().all())
        need = max(0, 44 - cur_cnt)
        for idx_s in range(need):
            db.add(
                Submission(
                    tenant_id=tenant.id, user_id=user.id, problem_id=p_n2_a.id, kind="oi_code",
                    language="cpp17", payload={}, status="completed", verdict="AC", score=100, max_score=100,
                    created_at=now_u - timedelta(minutes=idx_s + 5),
                )
            )
        await db.flush()
        check, rec_meta, _ = await recommend_next_problem(db, user=user, node_id=None)
        assert check is not None and check.id == fresh_check.id
        assert rec_meta["is_review"] is True, f"Expected SRS review at 44 subs, got {rec_meta}"

        #    (g) Being exempt allows access without fabricating mastered nodes.
        canon_nodes = (
            await db.execute(
                select(KnowledgeNode)
                .join(Track, Track.id == KnowledgeNode.track_id)
                .where(KnowledgeNode.tenant_id == tenant.id, KnowledgeNode.is_canonical.is_(True), Track.competition == "oi")
            )
        ).scalars().all()
        p01_ids = {n.id for n in canon_nodes if int(n.phase or 0) in (0, 1)}
        st_without = compute_stage_from_profile_and_mastery(1500, list(canon_nodes), {})
        st_with = compute_stage_from_profile_and_mastery(1500, list(canon_nodes), {}, override_nids=p01_ids)
        assert st_without["phase"] == 0
        assert st_with == st_without
        with_scores = compute_stage_from_profile_and_mastery(
            1500, list(canon_nodes), {nid: 85.0 for nid in p01_ids}
        )
        assert with_scores["phase"] >= 2


@pytest.mark.asyncio
async def test_v6_quick_check_80pct_lesson_example_mastery_and_unlock(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. grade_quick_checks >= 80% threshold (5/6 passes, 4/5 passes, 2/3 fails)
    six_qcs = [{"id": f"q{i}", "type": "single_choice", "prompt": f"Q{i}", "expected": "A"} for i in range(1, 7)]
    res_5_6 = grade_quick_checks(six_qcs, {"q1": "A", "q2": "A", "q3": "A", "q4": "A", "q5": "A", "q6": "B"})
    assert res_5_6["passed"] is True and res_5_6["correct_count"] == 5
    res_4_6 = grade_quick_checks(six_qcs, {"q1": "A", "q2": "A", "q3": "A", "q4": "A", "q5": "B", "q6": "B"})
    assert res_4_6["passed"] is False and res_4_6["correct_count"] == 4

    # Guided examples count towards practice activity but not independent mastery.
    await _create_fresh_student("v6_learn_stu", oi_rating=600, assigned_track_code="oi_cpp_0")
    headers = await login_as(client, "v6_learn_stu", "Pass1234!")

    async with get_session_factory()() as db:
        p0_01 = (await db.execute(select(KnowledgeNode).where(KnowledgeNode.code == "p0_01_computer_env"))).scalar_one()
        p0_02 = (await db.execute(select(KnowledgeNode).where(KnowledgeNode.code == "p0_02_var_types"))).scalar_one()
        ls1 = (await db.execute(select(Lesson).where(Lesson.node_id == p0_01.id))).scalars().first()
        assert ls1 is not None
        ls1_id = ls1.id
        p01_id, p02_id = p0_01.id, p0_02.id
        ls1.quick_checks = six_qcs
        prob = Problem(
            tenant_id=p0_01.tenant_id, track_id=p0_01.track_id, node_id=p0_01.id,
            slug="v6-ex-sync-p1", pid="V6EXS1", title="随堂例题测试",
            competition="oi", kind="oi_code", difficulty=1, difficulty_rating=650,
            quality_tier="S", copyright_status="clean", usage_pools=["example"],
            audit_status="verified", eval_spec={"testcases": [{"input": "", "output": ""}]},
        )
        db.add(prob)
        await db.commit()
        prob_id = prob.id

    async def _fake_judge(**kwargs: Any) -> dict[str, Any]:
        return {"verdict": "AC", "score": 100, "max_score": 100, "time_ms": 5, "memory_kb": 1024, "cases": [], "subtasks": []}

    async def _unavailable(**kwargs: Any) -> dict[str, Any]:
        return {"verdict": "SE", "score": 0, "max_score": 100}

    monkeypatch.setattr("app.routers.tracks.judge_client.judge_submission", _unavailable)
    broken = await client.post(
        f"/api/v1/lessons/{ls1_id}/examples/{prob_id}/submit", headers=headers,
        json={"language": "cpp17", "code": "int main() { return 0; }"},
    )
    assert broken.status_code == 503 and broken.json()["code"] == "JUDGE_UNAVAILABLE"
    detail = (await client.get(f"/api/v1/lessons/{ls1_id}", headers=headers)).json()
    failed_example = next(ex for ex in detail["examples"] if ex["id"] == prob_id)
    assert failed_example["attempts_count"] == 0 and not failed_example["solution_unlocked"]
    monkeypatch.setattr("app.routers.tracks.judge_client.judge_submission", _fake_judge)

    r_sub = await client.post(
        f"/api/v1/lessons/{ls1_id}/examples/{prob_id}/submit",
        headers=headers,
        json={"language": "cpp17", "code": "#include <iostream>\nint main(){return 0;}"},
    )
    assert r_sub.status_code == 200, r_sub.text
    sub_body = r_sub.json()
    assert sub_body["passed"] is True
    assert sub_body["mastery_delta"] == 0.0
    assert sub_body["mastery_score"] == 0.0

    # Today's solved_today reflects the passed ExampleAttempt immediately!
    r_home = await client.get("/api/v1/student/home", headers=headers)
    assert r_home.status_code == 200
    assert r_home.json()["today_progress"]["solved_today"] >= 1

    # Neither a blank submission nor a completed reading is evidence of a passed check.
    check_url = f"/api/v1/lessons/{ls1_id}/quick-check"
    for answers in ({}, {"q1": "A"}, {f"q{i}": "B" for i in range(1, 7)}):
        failed = (await client.post(check_url, headers=headers, json={"answers": answers})).json()
        assert not failed["passed"] and failed["mastery_score"] == 0
        lesson = (await client.get(f"/api/v1/lessons/{ls1_id}", headers=headers)).json()
        assert not lesson["completed"] and not lesson["quick_check_passed"]

    r_comp = await client.post(f"/api/v1/lessons/{ls1_id}/complete", headers=headers)
    assert r_comp.status_code == 200
    r_curr = await client.get("/api/v1/student/curriculum-68", headers=headers)
    assert r_curr.status_code == 200
    nodes_flat = [n for ph in r_curr.json()["phases"] for n in ph["nodes"]]
    n1 = next(n for n in nodes_flat if n["id"] == p01_id)
    n2 = next(n for n in nodes_flat if n["id"] == p02_id)
    assert n1["lesson_completed"] is True
    assert n1["quick_check_passed"] is False
    assert n2["unlocked"] is False
    valid = {f"q{i}": "A" for i in range(1, 7)}
    good = (await client.post(check_url, headers=headers, json={"answers": valid})).json()
    assert good["passed"] and good["unlocked_practice"]
    curr = (await client.get("/api/v1/student/curriculum-68", headers=headers)).json()
    assert next(n for ph in curr["phases"] for n in ph["nodes"] if n["id"] == p02_id)["unlocked"]
    async with get_session_factory()() as db:
        example = await db.get(Problem, prob_id)
        example.audit_status = "unreviewed"
        await db.commit()
    lesson = (await client.get(f"/api/v1/lessons/{ls1_id}", headers=headers)).json()
    assert all(p["id"] != prob_id for p in lesson["examples"] + lesson["linked_problems"])
    hidden = await client.post(
        f"/api/v1/lessons/{ls1_id}/examples/{prob_id}/hint", headers=headers, json={"code": ""}
    )
    assert hidden.status_code == 404


@pytest.mark.asyncio
async def test_v6_diagnostic_tiers_exempt_onboarding_and_practice_topics(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # 1. Onboarding on fresh student
    await _create_fresh_student("v6_newbie_stu", oi_rating=800, assigned_track_code="oi_csp_j")
    h_new = await login_as(client, "v6_newbie_stu", "Pass1234!")
    r_home0 = await client.get("/api/v1/student/home", headers=h_new)
    assert r_home0.status_code == 200
    assert r_home0.json()["needs_onboarding"] is True

    r_ob = await client.post("/api/v1/student/onboarding", headers=h_new, json={"mode": "zero_basis"})
    assert r_ob.status_code == 200, r_ob.text
    ob = r_ob.json()
    assert ob["assigned_track_code"] == "oi_cpp_0"
    assert ob["oi_rating"] == 600
    assert ob["recommended_route"] == "/student/learn"
    assert ob["first_node"]["code"] == "p0_01_computer_env"

    r_home1 = await client.get("/api/v1/student/home", headers=h_new)
    assert r_home1.json()["needs_onboarding"] is False

    # 2. Practice topics endpoint filtering + no exam_reserved leakage
    r_top = await client.get("/api/v1/student/practice/topics?phase=0&solved=unsolved&limit=10", headers=h_new)
    assert r_top.status_code == 200, r_top.text
    top_d = r_top.json()
    assert "items" in top_d and "total" in top_d
    for it in top_d["items"]:
        assert it["phase"] == 0
        assert it["solved"] is False

    # 3. Diagnostic presets include noip_150 & provincial_180, AND csp_s_120 >=70% coding auto-exempts Phases 0-2!
    uid_pro = await _create_fresh_student("v6_senior_stu", oi_rating=800, assigned_track_code="oi_csp_j")
    h_pro = await login_as(client, "v6_senior_stu", "Pass1234!")
    r_pre = await client.get("/api/v1/diagnostic/presets", headers=h_pro)
    assert r_pre.status_code == 200
    preset_codes = [p["code"] for p in r_pre.json()["presets"]]
    assert "noip_150" in preset_codes and "provincial_180" in preset_codes

    from tests.diagnosis_fixtures import add_assessment_problems

    await add_assessment_problems(uid_pro, 3, [1450, 1680, 1900])
    r_start = await client.post("/api/v1/diagnostic/sessions/start", headers=h_pro, json={"preset": "csp_s_120"})
    assert r_start.status_code == 201, r_start.text
    sess = r_start.json()
    assert len(sess["coding_problems"]) >= 1

    async def _fake_ac(**kwargs: Any) -> dict[str, Any]:
        return {"verdict": "AC", "score": 100, "max_score": 100, "time_ms": 12, "memory_kb": 2048, "cases": [], "subtasks": []}

    monkeypatch.setattr("app.routers.problems.judge_client.judge_submission", _fake_ac)

    for cp in sess["coding_problems"]:
        r_cs = await client.post(
            f"/api/v1/diagnostic/sessions/{sess['id']}/submit-code",
            headers=h_pro,
            json={"problem_id": cp["id"], "language": "cpp17", "code": "#include <iostream>\nint main(){return 0;}"},
        )
        assert r_cs.status_code == 200, r_cs.text

    r_fin = await client.post(
        f"/api/v1/diagnostic/sessions/{sess['id']}/finish",
        headers=h_pro,
        json={"objective_answers": {}},
    )
    assert r_fin.status_code == 200, r_fin.text
    rep = r_fin.json()
    assert rep["exempted_phases"] == [0, 1, 2]
    assert rep["exempted_nodes_count"] >= 30
    assert rep["assigned_track_code"] == "oi_csp_s"
    assert rep["oi_rating"] >= 1500  # No 0.4 * 800 drag!

    async with get_session_factory()() as db:
        ov_cnt = len(
            (
                await db.execute(
                    select(UserNodeOverride.id).where(
                        UserNodeOverride.user_id == uid_pro,
                        UserNodeOverride.override_type == "diagnostic_exempt",
                    )
                )
            ).scalars().all()
        )
        assert ov_cnt >= 30

    r_home_pro = await client.get("/api/v1/student/home", headers=h_pro)
    assert r_home_pro.status_code == 200
    # An access exemption can open advanced material without prior mastery.
    assert r_home_pro.json()["current_stage"]["title"] == rep["stage_label"]
    assert r_home_pro.json()["today_progress"]["mastered_nodes"] == 0
    assert rep["recommended_start_node"]["code"].startswith("p3_")


@pytest.mark.asyncio
async def test_v6_exam_readiness_calibration_smart_exam_and_unanswered_loop(
    client: httpx.AsyncClient,
) -> None:
    uid = await _create_fresh_student("v6_exam_stu", oi_rating=800, assigned_track_code="oi_csp_j")
    headers = await login_as(client, "v6_exam_stu", "Pass1234!")

    async with get_session_factory()() as db:
        student = (await db.execute(select(User).where(User.id == uid))).scalar_one()
        # 1. Smart exam default for new student (rating 800) is gesp_1, not gesp_2!
        assert recommend_exam_level_for_student(student) == "gesp_1"

        # 2. Day-1 freshman top_boost_nodes starts strictly with unlocked p0_01 (never locked Lesson 9!)
        rd0 = await estimate_student_exam_readiness(db, student)
        assert rd0["top_boost_nodes"]
        assert rd0["top_boost_nodes"][0]["node_code"] == "p0_01_computer_env"
        prov_item = next(e for e in rd0["exams"] if e["exam_code"] == "provincial")
        assert prov_item["full_score"] == 600

        # 3. Low-rating student with artificially high Phase 4-5 mastery gets scaled down (never 449/600!)
        p45_nodes = (
            await db.execute(
                select(KnowledgeNode).where(
                    KnowledgeNode.tenant_id == student.tenant_id,
                    KnowledgeNode.is_canonical.is_(True),
                    KnowledgeNode.phase.in_([4, 5]),
                )
            )
        ).scalars().all()
        for nd in p45_nodes:
            db.add(
                UserMastery(
                    tenant_id=student.tenant_id, user_id=student.id, node_id=nd.id,
                    mastery_score=90.0, confidence=0.9, attempts_count=3, correct_count=3,
                )
            )
        await db.flush()
        rd_scaled = await estimate_student_exam_readiness(db, student)
        prov_scaled = next(e for e in rd_scaled["exams"] if e["exam_code"] == "provincial")
        assert prov_scaled["estimated_score"] < 180.0, f"Low-rating provincial estimate inflated: {prov_scaled['estimated_score']}"

        # 4. Recent 0-score mock exam caps gesp_1 below pass_line (wooden-barrel cap!)
        g1_nodes = (
            await db.execute(
                select(KnowledgeNode).where(
                    KnowledgeNode.tenant_id == student.tenant_id,
                    KnowledgeNode.code.in_(["p0_01_computer_env", "p0_02_var_types", "p0_03_seq_io", "p0_04_operators", "p0_05_branching", "p0_06_single_loop"]),
                )
            )
        ).scalars().all()
        for nd in g1_nodes:
            db.add(
                UserMastery(
                    tenant_id=student.tenant_id, user_id=student.id, node_id=nd.id,
                    mastery_score=95.0, confidence=0.95, attempts_count=4, correct_count=4,
                )
            )
        tr = (await db.execute(select(Track).where(Track.code == "oi_gesp"))).scalar_one()
        ex_g1 = Exam(
            tenant_id=student.tenant_id, track_id=tr.id, created_by_id=student.id,
            title="V6 0分木桶测试卷", competition="oi", track_code="oi_gesp", duration_minutes=60,
            problem_ids=[], source_type="smart_personal", exam_level="gesp_1", status="published", owner_student_id=student.id,
        )
        db.add(ex_g1)
        await db.flush()
        now_u = datetime.now(timezone.utc)
        db.add(
            ExamAttempt(
                tenant_id=student.tenant_id, exam_id=ex_g1.id, user_id=student.id,
                status="submitted", started_at=now_u - timedelta(minutes=30), ends_at=now_u,
                submitted_at=now_u, score=0, max_score=100,
            )
        )
        await db.commit()
        rd_cap = await estimate_student_exam_readiness(db, student)
        g1_cap = next(e for e in rd_cap["exams"] if e["exam_code"] == "gesp_1")
        assert g1_cap["estimated_score"] < 60.0 and g1_cap["status_level"] == "building"

        # 5. Smart exam blueprint deduplicates coding slot primary nodes
        _, bp, _ = await build_smart_exam_blueprint(
            db, tenant_id=student.tenant_id, exam_level="csp_j_final", exclude_problem_ids=set(), weak_node_ids=set()
        )
        if len(bp) >= 2:
            bp_pids = [s["problem_id"] for s in bp]
            bp_probs = (await db.execute(select(Problem).where(Problem.id.in_(bp_pids)))).scalars().all()
            nids = [p.node_id for p in bp_probs]
            assert len(set(nids)) >= min(2, len(nids))

    # 6. A blank paper receives zero without fabricating mistakes or adjusting mastery.
    r_gen = await client.post("/api/v1/exams/smart-generate", headers=headers, json={"exam_level": "gesp_1"})
    assert r_gen.status_code == 201, r_gen.text
    ex_id = r_gen.json()["id"]

    r_st = await client.post(f"/api/v1/exams/{ex_id}/start", headers=headers)
    assert r_st.status_code == 200, r_st.text
    att_id = r_st.json()["attempt_id"]
    # Verify exam start hides std_code!
    for p_item in r_st.json()["problems"]:
        for sol in p_item.get("solutions") or []:
            assert "std_code" not in sol

    r_sub = await client.post(
        f"/api/v1/exams/{ex_id}/submit",
        headers=headers,
        json={"attempt_id": att_id, "answers": {}},
    )
    assert r_sub.status_code == 200, r_sub.text
    rep = r_sub.json()
    assert rep["item_results"]
    for item in rep["item_results"]:
        assert item["verdict"] == "UNANSWERED"
        assert "subtasks" in item and isinstance(item["subtasks"], list)
        assert "submission_id" in item

    async with get_session_factory()() as db:
        unans_mb = (
            await db.execute(
                select(MistakeBook).where(MistakeBook.user_id == uid, MistakeBook.error_tag == "UNANSWERED")
            )
        ).scalars().all()
        assert unans_mb == []
        assert rep["weak_nodes"] == []
        assert rep["score"] == 0 and rep["max_score"] > 0
        assert rep["unanswered_count"] == len(rep["item_results"])
        refreshed = (await db.execute(
            select(UserMastery).where(UserMastery.user_id == uid)
        )).scalars().all()
        assert len(refreshed) == len(g1_nodes) + len(p45_nodes)
        assert all(m.mastery_score in (90, 95) for m in refreshed)


@pytest.mark.asyncio
async def test_v6_ai_tutor_reasoning_max_tokens_lesson_context_and_phase_tone(
    client: httpx.AsyncClient,
) -> None:
    uid_kid = await _create_fresh_student("v6_kid_ai", oi_rating=650, assigned_track_code="oi_cpp_0")
    uid_pro = await _create_fresh_student("v6_pro_ai", oi_rating=1900, assigned_track_code="oi_noip")

    captured_payloads: list[dict[str, Any]] = []

    def _mock_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_payloads.append(body)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "reasoning_content": "先思考一下学生的困惑...",
                            "content": "OK，我们来一步一步看这个变量盒子的变化！",
                        }
                    }
                ],
                "usage": {"prompt_tokens": 50, "completion_tokens": 30},
            },
        )

    async with get_session_factory()() as db:
        tenant = (await db.execute(select(Tenant).where(Tenant.slug == "default"))).scalar_one()
        kid = (await db.execute(select(User).where(User.id == uid_kid))).scalar_one()
        pro = (await db.execute(select(User).where(User.id == uid_pro))).scalar_one()
        p0_02 = (await db.execute(select(KnowledgeNode).where(KnowledgeNode.code == "p0_02_var_types"))).scalar_one()
        ls_p0 = (await db.execute(select(Lesson).where(Lesson.node_id == p0_02.id))).scalars().first()
        assert ls_p0 is not None
        p_any = (await db.execute(select(Problem).where(Problem.kind == "oi_code"))).scalars().first()
        assert p_any is not None

        # 1. Offline Phase 0-1 fallback: ZERO banned algorithm jargon!
        off_res = await run_socratic_tutor(
            db, user=kid, level="L1", message="这题怎么做呀？", lesson_id=ls_p0.id
        )
        for banned in ("时间复杂度", "空间复杂度", "循环不变量", "状态转移"):
            assert banned not in off_res["reply"]

        # 2. Online reasoning-model mock: verify max_tokens = 1000 / 600 / 128 + lesson injection + 4000-char code for P3-5!
        prov = AIProvider(
            tenant_id=tenant.id,
            name="DeepSeek Flash Mock",
            provider_type="openai_compatible",
            base_url="https://mock-deepseek.local/v1",
            api_key="sk-test-v6-mock-only",
            model_name="deepseek-flash",
            purpose="tutor",
            daily_token_limit_per_student=50000,
            is_active=True,
            is_default=True,
        )
        db.add(prov)
        await db.flush()

        with respx.mock(assert_all_called=False) as respx_mock:
            respx_mock.post("https://mock-deepseek.local/v1/chat/completions").mock(side_effect=_mock_handler)

            # (a) test_provider_connection -> max_tokens == 128
            t_res = await check_provider_connection(prov)
            assert t_res["ok"] is True
            assert captured_payloads[-1]["max_tokens"] == 128

            # (b) run_socratic_tutor with lesson_id (Phase 0) -> V7 max_tokens == 4096, lesson title & knowledge_md injected
            await run_socratic_tutor(
                db, user=kid, level="L1", message="变量是什么意思？", lesson_id=ls_p0.id
            )
            p_kid = captured_payloads[-1]
            assert p_kid["max_tokens"] == 4096
            assert "严禁" in p_kid["messages"][0]["content"] or "绝对不要使用" in p_kid["messages"][0]["content"]
            assert ls_p0.title in p_kid["messages"][1]["content"]

            # (c) run_socratic_tutor Phase 3-5 -> allows > 2500-char code (up to 4000) & 450-char reply instruction
            long_code = "// " + ("x" * 3200) + "\nint main(){return 0;}"
            await run_socratic_tutor(
                db, user=pro, level="L2", message="为什么 TLE？", code=long_code, last_verdict="TLE"
            )
            p_pro = captured_payloads[-1]
            assert p_pro["max_tokens"] == 4096
            assert "520" in p_pro["messages"][0]["content"] or "450" in p_pro["messages"][0]["content"]
            assert len(p_pro["messages"][1]["content"]) > 3000

            # (d) generate_targeted_example_hint -> V7 max_tokens == 1200
            await generate_targeted_example_hint(
                db, user=kid, problem=p_any, code="int main(){}", verdict="WA",
                compile_output="", friendly_error=None, std_code="int main(){return 0;}",
            )
            assert captured_payloads[-1]["max_tokens"] == 1200


@pytest.mark.asyncio
async def test_v6_legacy_html_normalizer_and_cleanup_script(
    client: httpx.AsyncClient,
) -> None:
    raw_html = (
        "<h2>题目描述</h2>\n"
        "<p>农夫约翰有 <strong>N</strong> 头牛，满足 1 &lt;= N &lt;= 100&nbsp;。<br />"
        "请按要求输出所有安全方案。</p>\n"
        "<ul><li>每行一个结果</li><li>按字典序输出</li></ul>\n"
        "<h2>样例输入 1</h2>\n"
        '<pre><code class="language-input1">3 4\n1 2 3\n</code></pre>\n'
        "<h2>样例输出 1</h2>\n"
        '<pre><code class="language-output1">6\n</code></pre>\n'
        "```language\n#include <iostream>\nint main() { return 0; }\n```"
    )
    assert needs_legacy_html_cleanup(raw_html) is True
    norm1 = normalize_legacy_html_md(raw_html)
    norm2 = normalize_legacy_html_md(norm1)
    assert norm1 == norm2, "normalize_legacy_html_md must be strictly idempotent!"
    assert "## 题目描述" in norm1
    assert "**N**" in norm1
    assert "1 <= N <= 100" in norm1
    assert "<h2>" not in norm1 and "<br" not in norm1 and "&lt;" not in norm1
    assert "```input1\n3 4\n1 2 3\n```" in norm1
    assert "```output1\n6\n```" in norm1
    assert "```language" not in norm1
    assert "#include <iostream>" in norm1
    samples = extract_samples_from_md(norm1)
    assert samples == [{"input": "3 4\n1 2 3\n", "output": "6\n"}]

    # Nested placeholders (inline backtick inside LaTeX $...$ / $$...$$) + stray NUL byte guard for PostgreSQL UTF-8
    nested_raw = (
        "<p>公式 $\\quad`a_1`\\quad`a_2`\\quad$ 与 <code>a_3</code> 和\x00测试</p>\n"
        "$$`x` + `y`$$"
    )
    nested_out = normalize_legacy_html_md(nested_raw)
    assert "\x00" not in nested_out
    assert "V6PH" not in nested_out
    assert "\uE000" not in nested_out
    assert "`a_1`" in nested_out and "`a_2`" in nested_out and "`a_3`" in nested_out
    assert normalize_legacy_html_md(nested_out) == nested_out

    # Run scripts/clean_v6_problems_db.py idempotently against dirty HTML + early P0 CSPJ0201 + duplicate PID
    repo_root = Path(__file__).resolve().parents[3]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    from scripts.clean_v6_problems_db import run_v6_problems_cleanup

    async with get_session_factory()() as db:
        tenant = (await db.execute(select(Tenant).where(Tenant.slug == "default"))).scalar_one()
        tr = (await db.execute(select(Track).where(Track.code == "oi_cpp_0"))).scalar_one()
        p0_01 = (await db.execute(select(KnowledgeNode).where(KnowledgeNode.code == "p0_01_computer_env"))).scalar_one()
        p2_14 = (await db.execute(select(KnowledgeNode).where(KnowledgeNode.code == "p2_14_cspj_prelim_exam_craft"))).scalar_one()

        p_html = Problem(
            tenant_id=tenant.id, track_id=tr.id, node_id=p0_01.id, slug="v6-trsan169-test", pid="TRSAN169T",
            title="谷仓的安保（测试）", competition="oi", kind="oi_code", difficulty=2, difficulty_rating=1000,
            content_md=raw_html, samples=[], copyright_status="clean",
        )
        p_cspj = Problem(
            tenant_id=tenant.id, track_id=tr.id, node_id=p0_01.id, slug="v6-cspj0201-test", pid="CSPJ0201",
            title="CSP-J 初赛综合模拟（含栈与for循环）", competition="oi", kind="oi_objective",
            difficulty=2, difficulty_rating=1100, content_md="阅读程序：for(int i=0;i<n;i++) 使用栈模拟",
            copyright_status="clean",
        )
        p_dup1 = Problem(
            tenant_id=tenant.id, track_id=tr.id, node_id=p0_01.id, slug="v6-dup-pid-1", pid="V6DUP99",
            title="重复题保留版", competition="oi", kind="oi_code", difficulty=1, difficulty_rating=800,
            quality_tier="S", copyright_status="clean",
        )
        p_dup2 = Problem(
            tenant_id=tenant.id, track_id=tr.id, node_id=p0_01.id, slug="v6-dup-pid-2", pid="V6DUP99",
            title="重复题归档版", competition="oi", kind="oi_code", difficulty=1, difficulty_rating=800,
            quality_tier="B", copyright_status="clean",
        )
        db.add_all([p_html, p_cspj, p_dup1, p_dup2])
        await db.flush()
        db.add(ProblemKnowledgeNode(tenant_id=tenant.id, problem_id=p_cspj.id, node_id=p0_01.id, is_primary=True, role="practice"))
        await db.commit()

        rep1 = await run_v6_problems_cleanup(db)
        assert rep1["ok"] is True
        assert rep1["html_cleaned"] >= 1
        assert rep1["samples_backfilled"] >= 1
        assert rep1["early_p0_objectives_remapped"] >= 1
        assert rep1["duplicate_pids_archived"] >= 1

        p_html_after = (await db.execute(select(Problem).where(Problem.slug == "v6-trsan169-test"))).scalar_one()
        assert "<h2>" not in p_html_after.content_md and len(p_html_after.samples) == 1
        p_cspj_after = (await db.execute(select(Problem).where(Problem.slug == "v6-cspj0201-test"))).scalar_one()
        assert p_cspj_after.node_id == p2_14.id
        p_dup2_after = (await db.execute(select(Problem).where(Problem.slug == "v6-dup-pid-2"))).scalar_one()
        assert p_dup2_after.is_archived is True

        # Idempotent 2nd run: 0 redundant changes!
        rep2 = await run_v6_problems_cleanup(db)
        assert rep2["html_cleaned"] == 0
        assert rep2["early_p0_objectives_remapped"] == 0
        assert rep2["duplicate_pids_archived"] == 0
