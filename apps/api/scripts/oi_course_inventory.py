"""Export one row per installed OI course, without reading any student records.

Run in the API container or from apps/api:
    python -m scripts.oi_course_inventory --tenant default --output oi-inventory.csv

From the infra directory, run against a server with the updated API image:
    docker compose exec -T api python -m scripts.oi_course_inventory --tenant default > oi-inventory.csv

The default output is UTF-8 with BOM on stdout. File output never overwrites a file.
See scripts/oi_course_inventory.md for the column definitions.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import io
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import String, and_, case, cast, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import close_engine, get_engine, get_session_factory
from app.models.entities import KnowledgeNode, Lesson, Problem, ProblemKnowledgeNode, Tenant, Track
from app.services.normalizers import public_quick_checks
from app.services.practice_rules import student_practice_filters
from app.services.problem_sources import BLOCKED_AUDIT_STATUSES, VERIFIED_AUDIT_STATUSES

POOL_COLUMNS = (
    "公开编程题", "公开客观卷", "编程例题", "客观例卷", "考试编程题", "考试客观卷",
    "已归档", "版权待核", "待修或退回", "待审核", "编程缺测试", "客观卷缺题目",
)
HEADERS = (
    "节点", "课程", "阶段", "课件状态", "随堂测总题数", "选择题", "找错题", "填空题", "其他题型",
    *POOL_COLUMNS, "题库记录合计", "机构标识", "盘点时间（北京时间）",
)


def _pool():
    """One mutually exclusive bucket per problem, based only on content metadata."""
    public = and_(*student_practice_filters())
    qualified = and_(*student_practice_filters(include_reserved=True))
    example = or_(
        cast(Problem.usage_pools, String).ilike('%"example"%'),
        Problem.node_links.any(ProblemKnowledgeNode.role == "example"),
    )
    coding = Problem.kind == "oi_code"
    return case(
        (Problem.is_archived.is_(True), "已归档"),
        (Problem.copyright_status != "clean", "版权待核"),
        (Problem.audit_status.in_(BLOCKED_AUDIT_STATUSES), "待修或退回"),
        (Problem.audit_status.not_in(VERIFIED_AUDIT_STATUSES), "待审核"),
        (public & example, case((coding, "编程例题"), else_="客观例卷")),
        (public, case((coding, "公开编程题"), else_="公开客观卷")),
        (qualified, case((coding, "考试编程题"), else_="考试客观卷")),
        else_=case((coding, "编程缺测试"), else_="客观卷缺题目"),
    )


async def inventory(db: AsyncSession, tenant: str) -> list[dict[str, str | int]]:
    tenant_id = await db.scalar(select(Tenant.id).where(Tenant.slug == tenant))
    if not tenant_id:
        raise ValueError("找不到这个机构。请核对机构标识。")
    nodes = (await db.execute(
        select(KnowledgeNode.id, KnowledgeNode.code, KnowledgeNode.title, KnowledgeNode.phase)
        .join(Track, Track.id == KnowledgeNode.track_id)
        .where(
            KnowledgeNode.tenant_id == tenant_id, KnowledgeNode.is_canonical.is_(True),
            Track.competition == "oi", Track.tenant_id == tenant_id,
        )
        .order_by(KnowledgeNode.phase, KnowledgeNode.sort_order, KnowledgeNode.code)
    )).all()
    if not nodes:
        raise ValueError("这个机构尚未导入信奥主课程。")
    node_ids = [node.id for node in nodes]
    # Match the course page: use the first lesson, never combine old and new versions.
    lessons = (await db.execute(
        select(Lesson.node_id, Lesson.quick_checks)
        .where(Lesson.tenant_id == tenant_id, Lesson.node_id.in_(node_ids))
        .order_by(Lesson.sort_order, Lesson.created_at, Lesson.id)
    )).all()
    checks = {}
    for nid, raw in lessons:
        if nid not in checks:
            checks[nid] = Counter(item["type"] for item in public_quick_checks(raw))

    # Group via a subquery. Multiple links never multiply the problem count.
    classified = select(Problem.node_id, _pool().label("bucket")).where(
        Problem.tenant_id == tenant_id, Problem.competition == "oi",
        Problem.kind.in_(("oi_code", "oi_objective")), Problem.node_id.in_(node_ids),
    ).subquery()
    counts = defaultdict(Counter)
    for nid, bucket, count in await db.execute(
        select(classified.c.node_id, classified.c.bucket, func.count())
        .group_by(classified.c.node_id, classified.c.bucket)
    ):
        counts[nid][bucket] = count

    ts = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")
    result = []
    for node in nodes:
        stock = counts[node.id]
        q = checks.get(node.id, Counter())
        choices = q["single_choice"] + q["select"] + q["multiselect"]
        blanks = q["fill_blank"] + q["input"]
        result.append({
            "节点": node.code,
            "课程": node.title,
            "阶段": int(node.phase or 0),
            "课件状态": "未导入" if node.id not in checks else ("已导入" if q else "无随堂测"),
            "随堂测总题数": q.total(),
            "选择题": choices,
            "找错题": q["code_bug_hunt"],
            "填空题": blanks,
            "其他题型": q.total() - choices - blanks - q["code_bug_hunt"],
            **{name: stock[name] for name in POOL_COLUMNS},
            "题库记录合计": stock.total(),
            "机构标识": tenant,
            "盘点时间（北京时间）": ts,
        })
    return result


def _safe_cell(value: str | int) -> str | int:
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def as_csv(rows: list[dict[str, str | int]]) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=HEADERS)
    writer.writeheader()
    for row in rows:
        writer.writerow({k: _safe_cell(v) for k, v in row.items()})
    return stream.getvalue().encode("utf-8-sig")


async def export(tenant: str, output: Path | None) -> None:
    async with get_session_factory()() as db:
        if db.get_bind().dialect.name == "postgresql":
            await db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        rows = await inventory(db, tenant)
    data = as_csv(rows)
    if output is None:
        sys.stdout.buffer.write(data)
    else:
        with output.open("xb") as stream:
            stream.write(data)
    print(f"已盘点 {len(rows)} 节课，随堂测共 {sum(int(r['随堂测总题数']) for r in rows)} 题。", file=sys.stderr)
    if len(rows) != 68:
        print("主课程数量与预期的 68 节不一致，请核对缺课或重复课程。", file=sys.stderr)


async def main() -> None:
    parser = argparse.ArgumentParser(description="只读盘点信奥课程与题库。")
    parser.add_argument("--tenant", required=True, help="机构标识，例如 default")
    parser.add_argument("--output", type=Path, help="新 CSV 文件名，省略时写入标准输出")
    args = parser.parse_args()
    try:
        get_engine().echo = False  # Keep SQL debug output out of the CSV stream.
        await export(args.tenant, args.output)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    finally:
        await close_engine()


if __name__ == "__main__":
    asyncio.run(main())
