"""Publish just OI handouts, checks and new V8 exercises. Defaults to a read-only comparison."""

import argparse
import asyncio
import json
from pathlib import Path

from datetime import datetime, timezone

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import close_engine, get_session_factory
from app.models.entities import DiagnosticSession, ExamAttempt, KnowledgeNode, Lesson, Problem, Tenant, Track
from app.services.lesson_practice import _bank
from app.services.normalizers import normalize_quick_checks_storage
from app.services.oi_curated import install_curated
from app.services.oi_foundations import seed_foundations
from app.services.oi_lessons import lesson_baseline, refresh_unedited_material


async def update(db: AsyncSession, slug: str, root: Path, *, apply: bool = False, curated: bool = False):
    def data(path):
        return json.loads((root / path).read_text(encoding="utf-8"))

    tenant = await db.scalar(select(Tenant).where(Tenant.slug == slug))
    if not tenant:
        raise ValueError("机构不存在。")
    tid = tenant.id
    if not tenant.is_active:
        raise ValueError("该机构已停用，未写入。")
    if apply and db.get_bind().dialect.name == "postgresql":
        await db.execute(text("SET LOCAL lock_timeout = '5s'"))
        await db.execute(select(Tenant.id).where(Tenant.id == tid).with_for_update(nowait=True))
    now = datetime.now(timezone.utc)
    in_progress = sum([
        int(await db.scalar(select(func.count()).select_from(model).where(
            model.tenant_id == tid, model.status == "in_progress", model.ends_at > now,
        )) or 0) for model in (DiagnosticSession, ExamAttempt)
    ])
    if apply and in_progress:
        raise ValueError("当前有未结束的模考或定级测评，请等交卷后重新预演。")
    texts = {entry["node_code"]: entry for entry in data("v4/courseware_68_human.json")["lessons"]}
    checks = data("v5/quick_checks_68_v5.json")["lessons"]
    batch = list(data("v8/oi_foundations.json")["problems"])
    if (root / "v8/oi_advanced.json").exists():
        batch.extend(data("v8/oi_advanced.json")["problems"])
    baseline = lesson_baseline(root)
    if len(texts) != 68 or set(texts) - (set(checks) & set(baseline)) or not batch:
        raise ValueError("标准讲义、原版记录、练习题或随堂题不完整。")
    review = _bank(root)
    spec = data("v8/lesson_practice.json")
    if (set(review) != set(texts) or any(
        len(review[k]) < 5 or set(spec[k]["after_miss"]) != {q["id"] for q in checks[k]}
        or not set(spec[k]["public_items"]) <= review[k].keys()
        or not set(spec[k]["after_miss"].values()) <= review[k].keys()
        for k in texts
    )):
        raise ValueError("加练题或审核清单不完整，未写入机构资料。")
    tracks = {t.code: t for t in await db.scalars(select(Track).where(
        Track.tenant_id == tid, Track.competition == "oi",
    ))}
    nodes = {n.code: n for n in await db.scalars(select(KnowledgeNode).where(
        KnowledgeNode.tenant_id == tid, KnowledgeNode.track_id.in_([t.id for t in tracks.values()]),
        KnowledgeNode.is_canonical.is_(True),
    ))}
    query = select(Lesson).where(
        Lesson.tenant_id == tid, Lesson.node_id.in_([n.id for n in nodes.values()]),
    ).order_by(Lesson.sort_order, Lesson.created_at, Lesson.id)
    by_id = {}
    for lesson in await db.scalars(query.with_for_update() if apply else query):
        by_id.setdefault(lesson.node_id, lesson)
    changes, preserved, missing = {}, {}, []
    for code, row in texts.items():
        current = by_id.get(nodes[code].id) if code in nodes else None
        if not current:
            missing.append(code)
            continue
        draft = Lesson(story_md=current.story_md, knowledge_md=current.knowledge_md,
                       content_md=current.content_md, quick_checks=current.quick_checks)
        targets = {"story_md": row["story_md"], "knowledge_md": row["knowledge_md"],
                   "quick_checks": normalize_quick_checks_storage(checks[code])}
        refresh_unedited_material(draft, baseline[code], intro=targets["story_md"],
                                  body=targets["knowledge_md"], checks=targets["quick_checks"])
        for key in (*targets, "content_md"):
            value = getattr(draft, key)
            if value != getattr(current, key):
                changes.setdefault(code, []).append(key)
                if apply:
                    setattr(current, key, value)
            elif key in targets and targets[key] != value:
                preserved.setdefault(code, []).append(key)
    records = (await db.execute(select(Problem.pid, Problem.slug).where(Problem.tenant_id == tid))).all()
    pids = {r.pid for r in records}
    slugs = {r.slug for r in records}
    new = sum(p["pid"] not in pids and p["slug"] not in slugs for p in batch)
    imported = {}
    if curated and not missing:
        imported = await install_curated(db, tid, nodes, root, apply=apply)
    if apply:
        if missing:
            raise ValueError("缺少主课，请先核实课程映射。")
        added = await seed_foundations(db, tid, tracks, nodes, root)
        if added != new:
            raise ValueError("题目归属与当前机构不匹配，未提交。")
        await db.commit()
    return {"tenant": slug, "applied": apply, "lessons": len(texts) - len(missing),
            "active_assessments": in_progress, "review_candidates": sum(map(len, review.values())),
            "curated": imported, "changes": changes, "preserved": preserved, "missing": missing, "new_exercises": new}


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--curated", action="store_true")
    args = parser.parse_args()
    try:
        async with get_session_factory()() as db:
            summary = await update(db, args.tenant, get_settings().resolved_shared_specs_dir, apply=args.apply, curated=args.curated)
            print(json.dumps(summary, ensure_ascii=False, indent=2))
    finally:
        await close_engine()


if __name__ == "__main__":
    asyncio.run(main())
