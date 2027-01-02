"""Release checks use the SQLite fixture and local materials only."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zipfile import ZipFile

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.models.entities import DiagnosticSession, User
from app.services.oi_curated import _validate_cases
from scripts.oi_release import update


def test_production_entry_does_not_create_demo_data():
    spec = (Path(__file__).resolve().parents[1] / "Dockerfile").read_text(encoding="utf-8")
    command = json.loads(spec.split("\nCMD ")[-1].strip())[-1]
    assert "alembic upgrade head" in command
    assert "exec uvicorn" in command
    assert "app.seed" not in command


async def test_release_is_read_only_during_active_assessment(client):
    settings = get_settings()
    async with get_session_factory()() as db:
        user = await db.scalar(select(User).where(User.username == "student"))
        db.add(DiagnosticSession(
            tenant_id=user.tenant_id, user_id=user.id, ends_at=datetime.now(timezone.utc) + timedelta(hours=1),
        ))
        await db.commit()
        summary = await update(db, "default", settings.resolved_shared_specs_dir)
        assert summary["active_assessments"] > 0
        assert summary["review_candidates"] == 479
        with pytest.raises(ValueError, match="未结束"):
            await update(db, "default", settings.resolved_shared_specs_dir, apply=True)
        assert not db.new and not db.dirty


def test_preflight_rejects_bad_test_pairs(tmp_path):
    folder = tmp_path / "v5" / "hydro_zips"
    folder.mkdir(parents=True)
    with ZipFile(folder / "P1.zip", "w") as f:
        f.writestr("problem.yaml", "pid: P1\ntitle: test\n")
        f.writestr("problem_zh.md", "示例")
        f.writestr("testdata/config.yaml", "type: default\n")
        f.writestr("testdata/1.in", "1\n")
        f.writestr("testdata/2.out", "2\n")
    with pytest.raises(ValueError):
        _validate_cases(tmp_path, "P1")
    with pytest.raises(ValueError):
        _validate_cases(tmp_path, "../P1")



async def test_secondary_skill_links_do_not_turn_examples_into_independent_tasks(client):
    from app.models.entities import Problem, ProblemKnowledgeNode
    from tests.conftest import login_as

    h = await login_as(client, "student", "Student123!")
    async with get_session_factory()() as db:
        sample = await db.scalar(select(Problem).where(Problem.pid == "OI_START_01_1"))
        another = await db.scalar(select(Problem.node_id).where(Problem.node_id != sample.node_id,
                                                                 Problem.competition == "oi"))
        db.add(ProblemKnowledgeNode(tenant_id=sample.tenant_id, problem_id=sample.id,
                                    node_id=another, role="example"))
        await db.commit()
    params = {"role": "practice", "q": "OI_START_01_1", "competition": "oi"}
    student_list = (await client.get("/api/v1/problems", headers=h, params=params)).json()
    assert student_list["total"] == 0
    coach = await login_as(client, "coach", "Coach123!")
    staff_list = (await client.get("/api/v1/problems", headers=coach, params=params)).json()
    assert sample.id in {p["id"] for p in staff_list["items"]}
