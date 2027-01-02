"""Exercise the read-only inventory export on the isolated test database."""

from __future__ import annotations

import codecs
import csv
import io
from pathlib import Path

import httpx
import pytest
from sqlalchemy import event, select

from app.core.database import get_engine, get_session_factory
from app.models.entities import KnowledgeNode, Lesson, Problem, ProblemKnowledgeNode, Tenant
from scripts.oi_course_inventory import POOL_COLUMNS, as_csv, export, inventory


@pytest.mark.asyncio
async def test_course_csv_matches_primary_lesson_and_does_not_read_students(
    client: httpx.AsyncClient, tmp_path: Path
) -> None:
    sql = []

    def record(conn, cursor, statement, *args):
        sql.append(statement.strip().lower())

    engine = get_engine().sync_engine
    event.listen(engine, "before_cursor_execute", record)
    target = tmp_path / "盘点.csv"
    try:
        await export("default", target)
        with pytest.raises(FileExistsError):
            await export("default", target)
        with pytest.raises(ValueError, match="机构"):
            await export("does-not-exist", None)
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert all(statement.startswith("select") for statement in sql)
    assert all(
        name not in statement
        for name in ("users", "submissions", "student_id", "user_id", "user_mastery", "mistake_book")
        for statement in sql
    )
    data = target.read_bytes()
    assert data.startswith(codecs.BOM_UTF8)
    rows = list(csv.DictReader(io.StringIO(data.decode("utf-8-sig"))))
    assert len(rows) == len({r["节点"] for r in rows}) == 68
    assert all(r["机构标识"] == "default" for r in rows)
    assert rows[0]["课件状态"] == "已导入"
    assert rows[0]["随堂测总题数"] == "6"
    assert not any(int(row["其他题型"]) for row in rows)
    for row in rows:
        assert int(row["题库记录合计"]) == sum(int(row[col]) for col in POOL_COLUMNS)
        assert int(row["随堂测总题数"]) == sum(int(row[k]) for k in ("选择题", "找错题", "填空题", "其他题型"))
    assert "'=1+1" in as_csv([{"课程": "=1+1"}]).decode("utf-8-sig")


@pytest.mark.asyncio
async def test_inventory_counts_each_problem_once_and_separates_blocked_pools(
    client: httpx.AsyncClient,
) -> None:
    async with get_session_factory()() as db:
        tid = await db.scalar(select(Tenant.id).where(Tenant.slug == "default"))
        nodes = (await db.execute(
            select(KnowledgeNode).where(
                KnowledgeNode.tenant_id == tid,
                KnowledgeNode.code.in_(["p0_01_computer_env", "p0_02_var_types"]),
            ).order_by(KnowledgeNode.code)
        )).scalars().all()
        first, second = nodes
        before = {row["节点"]: row for row in await inventory(db, "default")}
        db.add(Lesson(tenant_id=tid, node_id=first.id, sort_order=998, title="备课稿", quick_checks=[]))

        def add(slug: str, *, objective=False, **changes):
            fields = {
                "tenant_id": tid, "node_id": first.id, "track_id": first.track_id, "title": slug,
                "slug": slug, "pid": slug, "competition": "oi", "audit_status": "verified",
                "kind": "oi_objective" if objective else "oi_code",
                "eval_spec": {"questions": [{"id": "1"}, {"id": "2"}]} if objective else {
                    "testcases": [{"input": "1", "output": "2"}],
                },
            }
            prob = Problem(**{**fields, **changes})
            db.add(prob)
            return prob

        add("stock-code")
        add("stock-obj", objective=True, audit_status="approved")
        ex = add("stock-linked-example")
        add("stock-objective-example", objective=True, usage_pools=["example"])
        add("stock-reserved", usage_pools=["example", "exam_reserved"])
        add("stock-reserved-obj", objective=True, usage_pools=["exam_reserved"])
        add("stock-archived", is_archived=True, audit_status="unreviewed")
        add("stock-copyright", copyright_status="review_required")
        add("stock-repair", audit_status="needs_fix")
        add("stock-pending", audit_status="unreviewed")
        add("stock-blank", eval_spec={"testcases": []}, testdata_path=" ")
        add("stock-q-empty", objective=True, eval_spec={"questions": []})
        add("stock-non-oi", competition="llm", kind="llm_prompt")
        await db.flush()
        for node in nodes:
            db.add(ProblemKnowledgeNode(
                problem_id=ex.id, tenant_id=tid, node_id=node.id, role="example",
            ))
        await db.flush()
        after = {row["节点"]: row for row in await inventory(db, "default")}
        for col in POOL_COLUMNS:
            assert after[first.code][col] - before[first.code][col] == 1, col
        assert before[first.code]["随堂测总题数"] == after[first.code]["随堂测总题数"]
        assert before[second.code]["题库记录合计"] == after[second.code]["题库记录合计"]
