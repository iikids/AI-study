"""Freshness, reflection-guided follow-ups and new exercise integration."""

import json
from collections import Counter
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.database import get_session_factory
from app.models.entities import MistakeReflection, Problem, ProblemSolution, User
from app.services.adaptive_engine import recommend_next_problem
from app.services.practice_rules import choose_followup, trouble_tag
from tests.test_oi_evidence import oi_lab as oi_lab


@pytest.mark.asyncio
async def test_one_source_counts_only_once_even_if_slug_and_title_differ(oi_lab):
    _, submit, ids, _ = oi_lab
    async with get_session_factory()() as db:
        for key in ("new1", "new2"):
            item = await db.get(Problem, ids[key])
            item.eval_spec = {**item.eval_spec, "source_meta": {"source_uid": "sample:one"}}
        await db.commit()
    assert (await submit("new1"))["learning"]["independent"]
    repeat = await submit("new2")
    assert repeat["learning"]["kind"] == "repeat"
    assert repeat["rating_delta"] == 0 and not repeat["learning"]["independent"]


@pytest.mark.asyncio
async def test_followup_respects_reflection_prerequisites_and_failed_judge(oi_lab):
    _, submit, ids, _ = oi_lab
    await submit("new1", "WA")
    await submit("new4", "SE")
    async with get_session_factory()() as db:
        user = await db.scalar(select(User).where(User.username == "student"))
        orig = await db.get(Problem, ids["new1"])
        for key in ("new1", "new2"):
            item = await db.get(Problem, ids[key])
            item.eval_spec = {**item.eval_spec, "family_id": "same-task"}
        db.add(
            ProblemSolution(
                problem_id=ids["new3"],
                tenant_id=user.tenant_id,
                approach_name="另一节课的方法",
                required_node_ids=["locked"],
            )
        )
        target = await db.get(Problem, ids["new4"])
        target.tags = ["端点"]
        db.add(
            MistakeReflection(
                user_id=user.id, tenant_id=user.tenant_id, problem_id=orig.id, tag="boundary_bug"
            )
        )
        await db.flush()
        selected = await choose_followup(db, user, node_id=orig.node_id, original=orig)
        assert [row.id for row in selected] == [ids["new4"], ids["new5"]]
        best, meta, others = await recommend_next_problem(db, user=user, node_id=orig.node_id)
        assert best.id == target.id and "分界值" in meta["reason"]
        assert not {ids["new1"], ids["new2"], ids["new3"]}.intersection(p.id for p in others)
        assert trouble_tag(None, "WA") is None
        assert trouble_tag("boundary_bug", "TLE") == "boundary_bug"


@pytest.mark.asyncio
async def test_new_exercises_in_seed_have_graded_cases_and_correct_track(client):
    assets = Path(__file__).resolve().parents[3] / "packages/shared-specs/v8"
    expected = {
        item["pid"]: item
        for name in ("oi_foundations.json", "oi_advanced.json")
        for item in json.loads((assets / name).read_text(encoding="utf-8-sig"))["problems"]
    }
    assert len(expected) >= 174
    assert sum(len(p["testcases"]) for p in expected.values()) >= 972
    async with get_session_factory()() as db:
        tasks = list(
            await db.scalars(
                select(Problem)
                .where(Problem.pid.in_(expected))
                .options(
                    selectinload(Problem.node_links),
                    selectinload(Problem.solutions),
                    selectinload(Problem.track),
                    selectinload(Problem.node),
                )
            )
        )
        assert len(tasks) == len(expected)
        assert Counter(p.node.code for p in tasks) == Counter(
            item["primary_node_code"] for item in expected.values()
        )
        for p in tasks:
            assert len(p.eval_spec["testcases"]) == len(expected[p.pid]["testcases"]) > 0
            assert (
                p.track.code
                == ["oi_cpp_0", "oi_gesp", "oi_csp_j", "oi_csp_s", "oi_noip", "oi_provincial"][p.node.phase]
            )
            assert p.solutions[0].target_stage == f"Phase {p.node.phase}"
            assert p.usage_pools == ["practice_pool"] and p.node_links[0].role == "practice"
            assert p.solutions[0].is_verified and p.solutions[0].required_node_ids == [p.node_id]
            assert sum(c["score"] for c in p.eval_spec["testcases"]) == 100
            assert p.eval_spec["testcases"][0]["expected_output"] == p.samples[0]["output"]
