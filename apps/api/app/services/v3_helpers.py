from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.oi_lessons import student_title

from app.core.cache import cache
from app.core.config import get_settings
from app.models.entities import (
    AuditLog,
    Campus,
    KnowledgeEdge,
    KnowledgeNode,
    Lesson,
    LessonCompletion,
    Problem,
    ProblemKnowledgeNode,
    Track,
    User,
    UserMastery,
    UserNodeOverride,
)
from app.services.adaptive_engine import mastery_status
from app.services.learning_evidence import independent_node_ids
from app.services.practice_rules import student_practice_filters
from app.services.exam_score_estimator import get_node_exam_value_meta, get_phase_benchmarks

TZ_SHANGHAI = timezone(timedelta(hours=8))

PHASE_META: dict[int, tuple[str, str]] = {
    0: ("Phase 0 · C++ 编程启蒙", "GESP 1–2 级"),
    1: ("Phase 1 · 思维与基础建模", "GESP 3–4 级"),
    2: ("Phase 2 · 普及核心算法", "GESP 5–6 级 / CSP-J"),
    3: ("Phase 3 · 提高核心算法", "GESP 7–8 级 / CSP-S"),
    4: ("Phase 4 · NOIP 联赛拔高", "NOIP 一等"),
    5: ("Phase 5 · 省选高阶专题", "省选拔高"),
}

SOURCE_SERIES_ORDER: dict[str, int] = {
    "ccf_gesp": 1,
    "ccf_csp_j": 2,
    "ccf_csp_s": 3,
    "ccf_noip": 4,
    "atcoder_abc": 5,
    "atcoder_edpc": 6,
    "cses": 7,
    "usaco": 8,
    "codeforces": 9,
    "joi": 10,
    "classic_original": 11,
    "mock_exam": 12,
    "original": 13,
}


def compute_season_expiry(
    years: int = 1,
    *,
    now: datetime | None = None,
    base_expires_at: datetime | None = None,
    custom_end_year: int | None = None,
) -> datetime:
    """
    Competition season-year expiry rule (stored as UTC instant corresponding to YYYY-12-31 23:59:59+08:00):
    - Explicit custom_end_year overrides years calculation.
    - Renewing an existing active student (base_expires_at > now) extends to (base.year + years)-12-31.
    - New / expired student: end_year = now.year + years (e.g. 2026 + 1 -> 2027-12-31).
    """
    now_sh = (now or datetime.now(TZ_SHANGHAI)).astimezone(TZ_SHANGHAI)
    if custom_end_year is not None:
        yr = max(2020, min(2099, int(custom_end_year)))
        return datetime(yr, 12, 31, 23, 59, 59, tzinfo=TZ_SHANGHAI).astimezone(timezone.utc)

    yrs = max(1, min(10, int(years)))
    if base_expires_at is not None:
        base_utc = base_expires_at if base_expires_at.tzinfo else base_expires_at.replace(tzinfo=timezone.utc)
        base_sh = base_utc.astimezone(TZ_SHANGHAI)
        if base_sh > now_sh:
            return datetime(base_sh.year + yrs, 12, 31, 23, 59, 59, tzinfo=TZ_SHANGHAI).astimezone(timezone.utc)

    return datetime(now_sh.year + yrs, 12, 31, 23, 59, 59, tzinfo=TZ_SHANGHAI).astimezone(timezone.utc)


def as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def format_expiry_shanghai(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    u = as_utc(dt)
    assert u is not None
    return u.astimezone(TZ_SHANGHAI).isoformat()


def compute_days_until_expiry(dt: datetime | None, now: datetime | None = None) -> int | None:
    if dt is None:
        return None
    now_u = as_utc(now or datetime.now(timezone.utc))
    exp_u = as_utc(dt)
    assert now_u is not None and exp_u is not None
    delta_secs = (exp_u - now_u).total_seconds()
    if delta_secs < 0:
        return int(delta_secs // 86400)
    return int(delta_secs // 86400)


def is_student_expired(user: User, now: datetime | None = None) -> bool:
    if user.role != "student" or user.expires_at is None:
        return False
    now_u = as_utc(now or datetime.now(timezone.utc))
    exp_u = as_utc(user.expires_at)
    assert now_u is not None and exp_u is not None
    return exp_u < now_u


def default_portal_for_role(role: str) -> str:
    if role == "super_admin":
        return "/console"
    if role in ("coach", "content_author"):
        return "/teacher"
    return "/student"


def normalize_enabled_competitions(raw: Any) -> list[str]:
    if not raw or not isinstance(raw, list):
        return ["oi"]
    cleaned = [str(x).strip().lower() for x in raw if str(x).strip().lower() in ("oi", "llm")]
    dedup = list(dict.fromkeys(cleaned))
    return dedup or ["oi"]


def count_slides_md(slides_md: str | None) -> int:
    raw = (slides_md or "").strip()
    if not raw:
        return 0
    if raw.startswith("---"):
        parts = raw.split("---", 2)
        if len(parts) == 3 and ("marp:" in parts[1].lower() or "theme:" in parts[1].lower()):
            raw = parts[2].strip()
    if not raw:
        return 0
    chunks = [c.strip() for c in re.split(r"\n\s*---\s*\n", raw) if c.strip()]
    return len(chunks)


def quality_tier_sort_expr():
    return case(
        (Problem.quality_tier == "S", 0),
        (Problem.quality_tier == "A", 1),
        (Problem.quality_tier == "B", 2),
        else_=3,
    )


def source_series_sort_expr():
    lower_col = func.lower(Problem.source_series)
    return case(
        *((lower_col == k, v) for k, v in SOURCE_SERIES_ORDER.items()),
        else_=20,
    )


async def ensure_default_campus(db: AsyncSession, tenant_id: str) -> Campus:
    campus = (
        await db.execute(
            select(Campus).where(Campus.tenant_id == tenant_id, Campus.code == "main").limit(1)
        )
    ).scalars().first()
    if campus is None:
        campus = Campus(tenant_id=tenant_id, name="总校区", code="main", address="", is_active=True)
        db.add(campus)
        await db.flush()
    return campus


async def write_audit_log(
    db: AsyncSession,
    *,
    actor: User,
    action: str,
    target_type: str = "",
    target_id: str | None = None,
    detail: dict[str, Any] | None = None,
) -> AuditLog:
    row = AuditLog(
        tenant_id=actor.tenant_id,
        actor_id=actor.id,
        actor_username=actor.username,
        action=action,
        target_type=target_type,
        target_id=target_id,
        detail=detail or {},
    )
    db.add(row)
    return row


async def invalidate_v3_curriculum_cache(tenant_id: str) -> None:
    await cache.delete(f"curriculum68_static:{tenant_id}")
    await cache.delete(f"curriculum68_static_v5:{tenant_id}")


async def _load_curriculum_68_static(db: AsyncSession, tenant_id: str) -> list[dict[str, Any]]:
    cache_key = f"curriculum68_static_v5:{tenant_id}"
    cached = await cache.get_json(cache_key)
    if cached is not None:
        return cached

    nodes = (
        await db.execute(
            select(KnowledgeNode)
            .join(Track, Track.id == KnowledgeNode.track_id)
            .where(
                KnowledgeNode.tenant_id == tenant_id,
                KnowledgeNode.is_canonical.is_(True),
                Track.competition == "oi",
            )
            .order_by(KnowledgeNode.phase.asc(), KnowledgeNode.sort_order.asc(), KnowledgeNode.code.asc())
        )
    ).scalars().all()
    node_ids = [n.id for n in nodes]
    if not node_ids:
        return []

    # Primary lesson per node (1 query)
    lessons = (
        await db.execute(
            select(Lesson)
            .where(Lesson.tenant_id == tenant_id, Lesson.node_id.in_(node_ids))
            .order_by(Lesson.sort_order.asc(), Lesson.created_at.asc())
        )
    ).scalars().all()
    lesson_by_node: dict[str, Lesson] = {}
    for ls in lessons:
        lesson_by_node.setdefault(ls.node_id, ls)

    # Prerequisite edges (1 query)
    edge_rows = (
        await db.execute(
            select(KnowledgeEdge.source_node_id, KnowledgeEdge.target_node_id).where(
                KnowledgeEdge.tenant_id == tenant_id,
                KnowledgeEdge.target_node_id.in_(node_ids),
            )
        )
    ).all()
    prereqs_by_node: dict[str, list[str]] = defaultdict(list)
    for src, tgt in edge_rows:
        prereqs_by_node[tgt].append(src)

    # Batched active problem counts per node via ProblemKnowledgeNode (ZERO N+1!)
    pkn_rows = (
        await db.execute(
            select(
                ProblemKnowledgeNode.node_id,
                ProblemKnowledgeNode.role,
                Problem.quality_tier,
                func.count(func.distinct(Problem.id)),
            )
            .join(Problem, Problem.id == ProblemKnowledgeNode.problem_id)
            .where(
                ProblemKnowledgeNode.tenant_id == tenant_id,
                ProblemKnowledgeNode.node_id.in_(node_ids),
                *student_practice_filters(),
            )
            .group_by(ProblemKnowledgeNode.node_id, ProblemKnowledgeNode.role, Problem.quality_tier)
        )
    ).all()
    ex_counts: dict[str, int] = defaultdict(int)
    prac_counts: dict[str, int] = defaultdict(int)
    s_counts: dict[str, int] = defaultdict(int)
    for nid, role, tier, cnt in pkn_rows:
        c = int(cnt or 0)
        if role == "example":
            ex_counts[nid] += c
        else:
            prac_counts[nid] += c
        if tier == "S":
            s_counts[nid] += c

    upload_root = Path(get_settings().UPLOAD_ROOT).resolve()
    items: list[dict[str, Any]] = []
    for n in nodes:
        ls = lesson_by_node.get(n.id)
        has_rich_slides = bool(ls and isinstance(ls.slides_json, dict) and ls.slides_json.get("slides"))
        has_vibe_video = bool(ls and isinstance(ls.vibe_script_json, dict) and ls.vibe_script_json.get("scenes"))
        slides_cnt = (
            len(ls.slides_json.get("slides") or [])
            if has_rich_slides and ls and isinstance(ls.slides_json, dict)
            else (count_slides_md(ls.slides_md) if ls else 0)
        )
        pptx_prebuilt = False
        code_pptx = (upload_root / "pptx" / f"{n.code}.pptx").resolve()
        if code_pptx.exists() and code_pptx.is_file():
            pptx_prebuilt = True
        elif ls and ls.pptx_path:
            try:
                p = Path(ls.pptx_path).resolve()
                p.relative_to(upload_root)
                pptx_prebuilt = p.exists() and p.is_file()
            except Exception:
                pptx_prebuilt = False
        has_pptx = pptx_prebuilt or has_rich_slides or (slides_cnt > 0)
        exam_value_meta = get_node_exam_value_meta(
            n.code,
            phase=int(n.phase or 0),
            gesp_level=n.gesp_level,
            exam_weight=int(n.exam_weight or 75),
            db_override=ls.exam_value_meta if ls else None,
        )
        items.append(
            {
                "id": n.id,
                "code": n.code,
                "title": n.title,
                "category": n.category,
                "phase": int(n.phase or 0),
                "gesp_level": n.gesp_level,
                "difficulty": int(n.difficulty or 2),
                "estimated_hours": float(n.estimated_hours or 2.5),
                "summary": n.summary or "",
                "prereq_ids": prereqs_by_node.get(n.id, []),
                "lesson_id": ls.id if ls else None,
                "lesson_title": ls.title if ls else n.title,
                "slides_count": slides_cnt,
                "has_pptx": has_pptx,
                "pptx_prebuilt": pptx_prebuilt,
                "has_rich_slides": has_rich_slides,
                "has_vibe_video": has_vibe_video,
                "vibe_duration_ms": int(ls.vibe_duration_ms or 0) if ls else 0,
                "vibe_audio_url": ls.vibe_audio_url if ls else None,
                "exam_value_meta": exam_value_meta,
                "pptx_download_url": f"/api/v1/lessons/{ls.id}/pptx" if ls and has_pptx else None,
                "knowledge_len": len((ls.knowledge_md or ls.content_md or "") if ls else ""),
                "updated_at": ls.updated_at.isoformat() if ls and ls.updated_at else None,
                "example_count": ex_counts.get(n.id, 0),
                "practice_count": prac_counts.get(n.id, 0),
                "s_count": s_counts.get(n.id, 0),
            }
        )

    await cache.set_json(cache_key, items, ttl=120)
    return items


async def build_curriculum_68(
    db: AsyncSession,
    *,
    tenant_id: str,
    user: User | None = None,
    include_teacher_meta: bool = False,
) -> dict[str, Any]:
    """Build the OI syllabus and select the next accessible, unfinished lesson."""
    static_nodes = await _load_curriculum_68_static(db, tenant_id)
    node_ids = [n["id"] for n in static_nodes]
    lesson_ids = [n["lesson_id"] for n in static_nodes if n["lesson_id"]]

    mastery_map: dict[str, tuple[float, int, datetime | None]] = {}
    comp_map: dict[str, bool] = {}
    quick_passed_map: dict[str, bool] = {}
    override_ids: set[str] = set()

    independent = await independent_node_ids(db, user) if user else set()
    due = {}
    if user is not None and node_ids:
        m_rows = (
            await db.execute(
                select(
                    UserMastery.node_id,
                    UserMastery.mastery_score,
                    UserMastery.attempts_count,
                    UserMastery.updated_at,
                    UserMastery.next_review_at,
                ).where(
                    UserMastery.user_id == user.id,
                    UserMastery.node_id.in_(node_ids),
                )
            )
        ).all()
        mastery_map = {nid: (float(sc or 0.0), int(att or 0), upd) for nid, sc, att, upd, _ in m_rows}
        due = {nid: as_utc(date) for nid, _, _, _, date in m_rows if date}

        if lesson_ids:
            c_rows = (
                await db.execute(
                    select(LessonCompletion.lesson_id, LessonCompletion.quick_check_passed).where(
                        LessonCompletion.user_id == user.id,
                        LessonCompletion.lesson_id.in_(lesson_ids),
                    )
                )
            ).all()
            for lid, qcp in c_rows:
                comp_map[lid] = True
                quick_passed_map[lid] = bool(qcp)

        ov_rows = (
            await db.execute(
                select(UserNodeOverride.node_id).where(
                    UserNodeOverride.user_id == user.id,
                    UserNodeOverride.node_id.in_(node_ids),
                )
            )
        ).scalars().all()
        override_ids = set(ov_rows)

    lid_by_nid = {item["id"]: item["lesson_id"] for item in static_nodes}

    def _prereq_satisfied(pid: str) -> bool:
        if pid in override_ids:
            return True
        if mastery_map.get(pid, (0.0, 0, None))[0] >= (55.0 if pid in independent else 80.0):
            return True
        p_lid = lid_by_nid.get(pid)
        return bool(p_lid and quick_passed_map.get(p_lid, False))

    phases_bucket: dict[int, list[dict[str, Any]]] = defaultdict(list)
    mastered_total = 0
    learning_total = 0
    current_node_id: str | None = None
    now_utc = datetime.now(timezone.utc)

    for item in static_nodes:
        nid = item["id"]
        lid = item["lesson_id"]
        score, attempts, m_updated = mastery_map.get(nid, (0.0, 0, None))
        score_r = round(score, 1)
        st = mastery_status(score_r, attempts)
        m_updated_utc = as_utc(m_updated)
        # V7: Mastered nodes untouched for > 30 days are flagged for gentle SRS refresh
        needs_refresh = bool(
            st == "mastered"
            and m_updated_utc is not None
            and (now_utc - m_updated_utc) > timedelta(days=30)
        )
        if st == "mastered":
            mastered_total += 1
        elif st == "learning":
            learning_total += 1

        prereqs = item["prereq_ids"]
        unlocked = (
            (user is None)
            or (nid in override_ids)
            or (not prereqs)
            or all(_prereq_satisfied(pid) for pid in prereqs)
        )
        practiced = nid in independent and score_r >= 55
        if current_node_id is None and unlocked and score_r < 80 and not practiced and nid not in override_ids:
            current_node_id = nid

        entry: dict[str, Any] = {
            "id": nid,
            "code": item["code"],
            "title": student_title(item["title"]),
            "category": item["category"],
            "phase": item["phase"],
            "gesp_level": item["gesp_level"],
            "difficulty": item["difficulty"],
            "estimated_hours": item["estimated_hours"],
            "summary": item["summary"],
            "mastery_score": score_r,
            "status": st,
            "needs_refresh": needs_refresh,
            "unlocked": unlocked,
            "auto_skipped": score_r >= 80.0 or nid in override_ids,
            "exempt": nid in override_ids,
            "independent": practiced,
            "review_due": bool(practiced and nid in due and due[nid] <= now_utc),
            "missing_prereqs": [pid for pid in prereqs if not _prereq_satisfied(pid)] if not unlocked else [],
            "lesson_id": lid,
            "lesson_title": student_title(item["lesson_title"]),
            "lesson_completed": bool(lid and comp_map.get(lid, False)),
            "quick_check_passed": bool(lid and quick_passed_map.get(lid, False)),
            "slides_count": item["slides_count"],
            "has_pptx": item["has_pptx"],
            "pptx_prebuilt": item["pptx_prebuilt"],
            "has_rich_slides": item.get("has_rich_slides", False),
            "has_vibe_video": item.get("has_vibe_video", False),
            "vibe_duration_ms": item.get("vibe_duration_ms", 0),
            "vibe_audio_url": item.get("vibe_audio_url"),
            "exam_value_meta": item.get("exam_value_meta"),
            "example_count": item["example_count"],
            "practice_count": item["practice_count"],
        }
        if include_teacher_meta:
            entry["pptx_download_url"] = item["pptx_download_url"]
            entry["knowledge_len"] = item["knowledge_len"]
            entry["s_count"] = item["s_count"]
            entry["updated_at"] = item["updated_at"]

        phases_bucket[item["phase"]].append(entry)

    phase_benchmarks = get_phase_benchmarks()
    phases_out: list[dict[str, Any]] = []
    for ph in range(6):
        p_nodes = phases_bucket.get(ph, [])
        if not p_nodes:
            continue
        p_title, p_sub = PHASE_META.get(ph, (f"Phase {ph}", ""))
        m_cnt = sum(1 for x in p_nodes if x["status"] == "mastered")
        l_cnt = sum(1 for x in p_nodes if x["status"] == "learning")
        avg_m = round(sum(float(x["mastery_score"]) for x in p_nodes) / len(p_nodes), 1)
        phases_out.append(
            {
                "phase": ph,
                "title": p_title,
                "subtitle": p_sub,
                "stage_benchmark": phase_benchmarks.get(ph),
                "total_nodes": len(p_nodes),
                "mastered_nodes": m_cnt,
                "learning_nodes": l_cnt,
                "avg_mastery": avg_m,
                "nodes": p_nodes,
            }
        )

    return {
        "total_nodes": len(static_nodes),
        "mastered_count": mastered_total,
        "learning_count": learning_total,
        "current_node_id": current_node_id,
        "phases": phases_out,
    }
