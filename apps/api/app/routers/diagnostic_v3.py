from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import String, cast, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import get_current_user
from app.models.entities import (
    DiagnosticSession,
    KnowledgeNode,
    Lesson,
    Problem,
    Track,
    User,
    UserMastery,
    UserNodeOverride,
)
from app.routers.problems import (
    DEFAULT_CPP_STARTER,
    DEFAULT_PY_STARTER,
    execute_problem_submission,
)
from app.schemas.api import (
    DiagnosticFinishRequest,
    DiagnosticRunCodeRequest,
    DiagnosticStartRequest,
    DiagnosticSubmitCodeRequest,
    SubmitProblemRequest,
)
from app.services.adaptive_engine import (
    build_5dim_radar,
    mastery_status,
    stage_label_for_rating,
)
from app.services.cpp_error_translator import translate_cpp_error
from app.services.hydro_parser import (
    extract_samples_from_md,
    needs_legacy_html_cleanup,
    normalize_legacy_html_md,
    public_objective_schema,
)
from app.services.judge_client import judge_client
from app.services.normalizers import normalize_dimension_weights
from app.services.v3_helpers import as_utc, quality_tier_sort_expr, source_series_sort_expr

router = APIRouter(prefix="/diagnostic", tags=["diagnostic-v3"])

DIAGNOSTIC_PRESETS: dict[str, dict[str, Any]] = {
    "beginner_45": {
        "code": "beginner_45",
        "name": "入门语法综合测",
        "duration_minutes": 45,
        "objective_count": 8,
        "coding_count": 2,
        "objective_max_score": 40,
        "coding_max_score": 60,
        "coding_weights": [30, 30],
        "rating_targets": [680, 840],
        "target_phases": [0, 1],
        "rating_band": (650, 1000),
        "audience": "新生入班 / GESP 1–2 级定级",
        "description": "8 道语法/读程客观题（40分）+ 2 道 C++ 编程题（60分：分支循环 + 数组字符串）",
    },
    "csp_j_90": {
        "code": "csp_j_90",
        "name": "普及组综合定级测",
        "duration_minutes": 90,
        "objective_count": 10,
        "coding_count": 3,
        "objective_max_score": 40,
        "coding_max_score": 60,
        "coding_weights": [20, 20, 20],
        "rating_targets": [880, 1120, 1340],
        "target_phases": [0, 1, 2],
        "rating_band": (800, 1450),
        "audience": "GESP 3–6 级 / CSP-J 摸底定级",
        "description": "10 道初赛高频客观题（40分）+ 3 道阶梯 C++ 编程题（60分：模拟 + 贪心/二分 + 搜索/基础DP）",
    },
    "csp_s_120": {
        "code": "csp_s_120",
        "name": "提高组综合定级测",
        "duration_minutes": 120,
        "objective_count": 6,
        "coding_count": 3,
        "objective_max_score": 30,
        "coding_max_score": 70,
        "coding_weights": [20, 25, 25],
        "rating_targets": [1450, 1680, 1900],
        "target_phases": [2, 3, 4],
        "rating_band": (1200, 2050),
        "audience": "GESP 7–8 级 / CSP-S / NOIP 定级",
        "description": "6 道数据结构/图论/复杂度客观题（30分）+ 3 道提高 C++ 编程题（70分：数据结构 + 图论 + 进阶DP）",
    },
    "noip_150": {
        "code": "noip_150",
        "name": "NOIP 联赛综合定级测",
        "duration_minutes": 150,
        "objective_count": 4,
        "coding_count": 3,
        "objective_max_score": 20,
        "coding_max_score": 80,
        "coding_weights": [25, 25, 30],
        "rating_targets": [1680, 1920, 2120],
        "target_phases": [3, 4],
        "rating_band": (1500, 2250),
        "audience": "NOIP 省一冲刺 / Phase 3–4 联赛级选手",
        "description": "4 道高阶数据结构/复杂度客观题（20分）+ 3 道 NOIP 级 C++ 编程题（80分：进阶图论 + 线段树/树形DP + 综合优化）",
    },
    "provincial_180": {
        "code": "provincial_180",
        "name": "省选高阶定级测",
        "duration_minutes": 180,
        "objective_count": 2,
        "coding_count": 3,
        "objective_max_score": 10,
        "coding_max_score": 90,
        "coding_weights": [30, 30, 30],
        "rating_targets": [2050, 2250, 2450],
        "target_phases": [4, 5],
        "rating_band": (1850, 2550),
        "audience": "省选冲队 / Phase 4–5 顶尖选手",
        "description": "2 道省选数论/算法客观题（10分）+ 3 道省选级 C++ 压轴编程题（90分：高阶数据结构 + 网络流/图论 + 字符串/凸包优化）",
    },
    "unit_30": {
        "code": "unit_30",
        "name": "阶段查漏快测",
        "duration_minutes": 30,
        "objective_count": 4,
        "coding_count": 1,
        "objective_max_score": 40,
        "coding_max_score": 60,
        "coding_weights": [60],
        "rating_targets": [1000],
        "target_phases": [1, 2],
        "rating_band": (750, 1550),
        "audience": "每学完 3–4 节后的快速检验",
        "description": "4 道本阶段核心概念客观题（40分）+ 1 道核心 C++ 实战编程题（60分）",
    },
}

PRESET_EXEMPT_POLICY: dict[str, tuple[list[int], str]] = {
    "csp_j_90": ([0, 1], "oi_csp_j"),
    "csp_s_120": ([0, 1, 2], "oi_csp_s"),
    "noip_150": ([0, 1, 2, 3], "oi_noip"),
    "provincial_180": ([0, 1, 2, 3, 4], "oi_provincial"),
}


def _recommended_preset_for_user(user: User) -> str:
    track = (user.assigned_track_code or user.target_track_code or "").lower()
    rating = int(user.oi_rating or 800)
    if track == "oi_provincial" or rating >= 2050:
        return "provincial_180"
    if track == "oi_noip" or rating >= 1750:
        return "noip_150"
    if track == "oi_csp_s" or rating >= 1400:
        return "csp_s_120"
    if track == "oi_cpp_0" or rating < 850:
        return "beginner_45"
    return "csp_j_90"


def _extract_subquestion_stem(content_md: str, q_id: str, fallback_prompt: str) -> str:
    """Extract clean readable stem for Hydro objective subquestion q_id."""
    if fallback_prompt and len(fallback_prompt.strip()) >= 12:
        return fallback_prompt.strip()
    md = (content_md or "").strip()
    if not md:
        return fallback_prompt or f"第 {q_id} 题"
    # Try locating {{ select(q_id) }} / {{ multiselect(q_id) }} / {{ input(q_id) }}
    pat = re.compile(rf"\{{\{{\s*(?:select|multiselect|input)\(\s*{re.escape(str(q_id))}\s*\)\s*\}}\}}")
    m = pat.search(md)
    if m:
        # Take the preceding paragraph/block up to the previous placeholder or heading
        before = md[: m.start()]
        prev_ph = list(re.finditer(r"\{\{\s*(?:select|multiselect|input)\(\s*\d+\s*\)\s*\}\}", before))
        start_idx = prev_ph[-1].end() if prev_ph else max(0, len(before) - 900)
        snippet = before[start_idx:].strip()
        # Include options right after if present (until next placeholder)
        after = md[m.end() :]
        nxt = re.search(r"\{\{\s*(?:select|multiselect|input)\(", after)
        tail = after[: nxt.start()].strip() if nxt else after[:400].strip()
        combined = f"{snippet}\n\n{tail}".strip() if tail and not snippet.endswith(tail) else snippet
        if combined:
            return combined[:1800]
    return (fallback_prompt or md[:1200]).strip()


def _distribute_points(total_points: int, count: int) -> list[int]:
    if count <= 0:
        return []
    base, rem = divmod(total_points, count)
    return [base + (1 if i < rem else 0) for i in range(count)]


def _normalize_obj_answer(val: Any) -> Any:
    if isinstance(val, list):
        return sorted(str(x).strip().upper() for x in val if str(x).strip())
    if isinstance(val, str):
        return val.strip().upper()
    return str(val).strip().upper() if val is not None else ""


def _grade_single_obj_item(item: dict[str, Any], user_val: Any) -> bool:
    qtype = item.get("type", "single")
    expected = item.get("_answer")
    if expected is None:
        return False
    if qtype == "multi":
        exp_list = expected if isinstance(expected, list) else [str(expected)]
        u_list = user_val if isinstance(user_val, list) else [x for x in re.split(r"[,，\s]+", str(user_val or "")) if x]
        return _normalize_obj_answer(u_list) == _normalize_obj_answer(exp_list)
    if qtype == "blank":
        u_str = str(user_val or "").strip().lower()
        if not u_str:
            return False
        if isinstance(expected, list):
            return any(u_str == str(x).strip().lower() for x in expected)
        return u_str == str(expected).strip().lower()
    # single choice
    exp_s = str(expected[0] if isinstance(expected, list) and expected else expected).strip().upper()
    u_s = str(user_val[0] if isinstance(user_val, list) and user_val else (user_val or "")).strip().upper()
    return bool(u_s) and u_s == exp_s


def _public_objective_items(raw_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "item_id": it["item_id"],
            "problem_id": it["problem_id"],
            "question_id": it["question_id"],
            "node_id": it["node_id"],
            "node_title": it["node_title"],
            "title": it["title"],
            "prompt_md": it["prompt_md"],
            "type": it["type"],
            "options": it.get("options") or [],
            "points": int(it.get("points", 5)),
        }
        for it in raw_items
    ]


async def _serialize_session(
    db: AsyncSession, session: DiagnosticSession
) -> dict[str, Any]:
    preset_cfg = DIAGNOSTIC_PRESETS.get(session.preset, DIAGNOSTIC_PRESETS["csp_j_90"])
    coding_ids = list(session.coding_problem_ids or [])
    probs_map: dict[str, Problem] = {}
    if coding_ids:
        probs = (
            await db.execute(
                select(Problem)
                .options(joinedload(Problem.node))
                .where(Problem.id.in_(coding_ids))
            )
        ).scalars().all()
        probs_map = {p.id: p for p in probs}

    sub_state = session.coding_submission_ids or {}
    coding_weights = _distribute_points(
        int(preset_cfg["coding_max_score"]), len(coding_ids)
    ) if len(coding_ids) != len(preset_cfg["coding_weights"]) else list(preset_cfg["coding_weights"])

    coding_out: list[dict[str, Any]] = []
    for idx, pid in enumerate(coding_ids):
        p = probs_map.get(pid)
        if p is None:
            continue
        sp = coding_weights[idx] if idx < len(coding_weights) else 20
        st = sub_state.get(pid) or {}
        starter = dict(p.starter_code or {})
        starter.setdefault("cpp17", DEFAULT_CPP_STARTER)
        starter.setdefault("python3", DEFAULT_PY_STARTER)
        clean_md = (
            normalize_legacy_html_md(p.content_md)
            if needs_legacy_html_cleanup(p.content_md)
            else (p.content_md or "")
        )
        clean_samples = list(p.samples or [])
        if not clean_samples and clean_md:
            clean_samples = extract_samples_from_md(clean_md)
        coding_out.append(
            {
                "id": p.id,
                "pid": p.pid,
                "slug": p.slug,
                "title": p.title,
                "node_id": p.node_id,
                "node_title": p.node.title if p.node else "",
                "difficulty_rating": int(p.difficulty_rating or 1000),
                "source_series": p.source_series or "original",
                "quality_tier": p.quality_tier or "A",
                "content_md": clean_md,
                "samples": clean_samples,
                "time_limit_ms": p.time_limit_ms,
                "memory_limit_mb": p.memory_limit_mb,
                "languages": ["cpp17", "cpp20", "cpp14", "python3"],
                "starter_code": starter,
                "session_points": int(st.get("session_points", sp)),
                "best_verdict": st.get("verdict"),
                "best_raw_score": int(st.get("raw_score", 0)),
                "best_scaled_score": int(st.get("scaled_score", 0)),
                "last_submission_id": st.get("submission_id"),
            }
        )

    obj_max = sum(int(it.get("points", 0)) for it in (session.objective_items or []))
    code_max = sum(int(c["session_points"]) for c in coding_out)
    return {
        "id": session.id,
        "preset": session.preset,
        "preset_name": preset_cfg["name"],
        "duration_minutes": session.duration_minutes,
        "status": session.status,
        "started_at": session.started_at.isoformat(),
        "ends_at": session.ends_at.isoformat(),
        "submitted_at": session.submitted_at.isoformat() if session.submitted_at else None,
        "objective_max_score": obj_max,
        "coding_max_score": code_max,
        "max_score": session.max_score or (obj_max + code_max) or 100,
        "objective_score": session.objective_score,
        "coding_score": session.coding_score,
        "total_score": session.total_score,
        "objective_items": _public_objective_items(session.objective_items or []),
        "coding_problems": coding_out,
        "saved_objective_answers": session.objective_answers or {},
        "report": session.report if session.status == "submitted" else None,
    }


@router.get("/presets")
async def get_diagnostic_presets(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    rec = _recommended_preset_for_user(user)

    # First canonical node for "零基础？直接从第 1 节开始学" shortcut
    first_node_row = (
        await db.execute(
            select(KnowledgeNode)
            .join(Track, Track.id == KnowledgeNode.track_id)
            .where(
                KnowledgeNode.tenant_id == user.tenant_id,
                KnowledgeNode.is_canonical.is_(True),
                Track.competition == "oi",
            )
            .order_by(KnowledgeNode.phase.asc(), KnowledgeNode.sort_order.asc())
            .limit(1)
        )
    ).scalar_one_or_none()
    first_lesson_id: str | None = None
    if first_node_row is not None:
        first_lesson_id = (
            await db.execute(
                select(Lesson.id)
                .where(Lesson.node_id == first_node_row.id)
                .order_by(Lesson.sort_order.asc())
                .limit(1)
            )
        ).scalar_one_or_none()

    active_sess = (
        await db.execute(
            select(DiagnosticSession)
            .where(
                DiagnosticSession.tenant_id == user.tenant_id,
                DiagnosticSession.user_id == user.id,
                DiagnosticSession.status == "in_progress",
            )
            .order_by(DiagnosticSession.started_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    active_out = None
    if active_sess is not None:
        ends_u = as_utc(active_sess.ends_at)
        if ends_u and ends_u > now:
            active_out = {
                "id": active_sess.id,
                "preset": active_sess.preset,
                "preset_name": DIAGNOSTIC_PRESETS.get(active_sess.preset, {}).get("name", active_sess.preset),
                "duration_minutes": active_sess.duration_minutes,
                "started_at": active_sess.started_at.isoformat(),
                "ends_at": active_sess.ends_at.isoformat(),
            }

    recent = (
        await db.execute(
            select(DiagnosticSession)
            .where(
                DiagnosticSession.tenant_id == user.tenant_id,
                DiagnosticSession.user_id == user.id,
                DiagnosticSession.status == "submitted",
            )
            .order_by(DiagnosticSession.submitted_at.desc())
            .limit(5)
        )
    ).scalars().all()

    return {
        "recommended_preset": rec,
        "presets": [
            {
                "code": cfg["code"],
                "name": cfg["name"],
                "duration_minutes": cfg["duration_minutes"],
                "objective_count": cfg["objective_count"],
                "coding_count": cfg["coding_count"],
                "objective_max_score": cfg["objective_max_score"],
                "coding_max_score": cfg["coding_max_score"],
                "target_phases": cfg["target_phases"],
                "audience": cfg["audience"],
                "description": cfg["description"],
                "is_recommended": cfg["code"] == rec,
            }
            for cfg in DIAGNOSTIC_PRESETS.values()
        ],
        "zero_basis_entry": (
            {
                "node_id": first_node_row.id,
                "node_code": first_node_row.code,
                "node_title": first_node_row.title,
                "lesson_id": first_lesson_id,
                "route": "/student/learn",
            }
            if first_node_row
            else None
        ),
        "active_session": active_out,
        "recent_sessions": [
            {
                "id": s.id,
                "preset": s.preset,
                "preset_name": DIAGNOSTIC_PRESETS.get(s.preset, {}).get("name", s.preset),
                "objective_score": s.objective_score,
                "coding_score": s.coding_score,
                "total_score": s.total_score,
                "max_score": s.max_score,
                "submitted_at": s.submitted_at.isoformat() if s.submitted_at else None,
            }
            for s in recent
        ],
    }


@router.post("/sessions/start", status_code=201)
async def start_diagnostic_session(
    payload: DiagnosticStartRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    cfg = DIAGNOSTIC_PRESETS[payload.preset]

    if payload.resume:
        existing = (
            await db.execute(
                select(DiagnosticSession)
                .where(
                    DiagnosticSession.tenant_id == user.tenant_id,
                    DiagnosticSession.user_id == user.id,
                    DiagnosticSession.preset == payload.preset,
                    DiagnosticSession.status == "in_progress",
                )
                .order_by(DiagnosticSession.started_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if existing is not None:
            ends_u = as_utc(existing.ends_at)
            if ends_u and ends_u > now:
                return await _serialize_session(db, existing)

    target_phases = [payload.phase] if payload.phase is not None else list(cfg["target_phases"])

    # 1. Pick real clean non-archived, non-exam_reserved objective items
    obj_candidates = (
        await db.execute(
            select(Problem)
            .options(joinedload(Problem.node))
            .where(
                Problem.tenant_id == user.tenant_id,
                Problem.competition == "oi",
                Problem.kind == "oi_objective",
                Problem.is_archived.is_(False),
                Problem.copyright_status == "clean",
                ~cast(Problem.usage_pools, String).ilike('%"exam_reserved"%'),
            )
            .order_by(
                quality_tier_sort_expr(),
                source_series_sort_expr(),
                Problem.difficulty_rating.asc(),
            )
            .limit(40)
        )
    ).scalars().all()

    # Prefer objective problems in target_phases first, then others
    in_phase_obj = [p for p in obj_candidates if p.node and int(p.node.phase or 0) in target_phases]
    other_obj = [p for p in obj_candidates if p not in in_phase_obj]
    ordered_obj_probs = [*in_phase_obj, *other_obj]

    # Round-robin subquestion sampling across distinct objective problems for broad topic coverage
    per_prob_qs: list[tuple[Problem, list[dict[str, Any]]]] = []
    for p in ordered_obj_probs:
        eval_spec = p.eval_spec or {}
        raw_qs = list(eval_spec.get("questions") or [])
        pub_qs = public_objective_schema(eval_spec)
        pub_by_id = {str(q.get("id")): q for q in pub_qs if isinstance(q, dict)}
        enriched: list[dict[str, Any]] = []
        for idx_q, rq in enumerate(raw_qs):
            qid = str(rq.get("id") or (idx_q + 1))
            pq = pub_by_id.get(qid, {})
            ans_val = rq.get("expected") if rq.get("expected") is not None else rq.get("answer")
            if ans_val is None or ans_val == "":
                continue
            raw_type = str(pq.get("type") or rq.get("type") or "select").lower()
            norm_type = (
                "multi"
                if raw_type in ("multiselect", "multi")
                else ("blank" if raw_type in ("input", "blank") else "single")
            )
            prompt_md = _extract_subquestion_stem(
                p.content_md, qid, str(rq.get("prompt") or "")
            )
            raw_opts = rq.get("options")
            if isinstance(raw_opts, list) and raw_opts and isinstance(raw_opts[0], dict):
                options = [
                    {"key": str(o.get("key") or o.get("label") or ""), "text": str(o.get("text") or o.get("label") or "")}
                    for o in raw_opts
                ]
            else:
                choices = pq.get("choices") or rq.get("choices") or ([] if norm_type == "blank" else ["A", "B", "C", "D"])
                # Parse inline option descriptions like "- A. xxx" from prompt_md when present
                parsed_desc: dict[str, str] = {}
                for ln in prompt_md.splitlines():
                    m_opt = re.match(r"^\s*[-*]?\s*([A-F])[.、:：)\s]+(.+)$", ln.strip())
                    if m_opt:
                        parsed_desc[m_opt.group(1).upper()] = m_opt.group(2).strip()
                options = [
                    {"key": str(c).strip().upper(), "text": parsed_desc.get(str(c).strip().upper(), str(c).strip())}
                    for c in choices
                ]
            enriched.append(
                {
                    "question_id": qid,
                    "type": norm_type,
                    "options": options,
                    "prompt_md": prompt_md,
                    "_answer": ans_val,
                    "_explanation": str(rq.get("explanation") or ""),
                }
            )
        if enriched:
            per_prob_qs.append((p, enriched))

    picked_obj: list[dict[str, Any]] = []
    need_obj = int(cfg["objective_count"])
    round_idx = 0
    while len(picked_obj) < need_obj and per_prob_qs:
        progressed = False
        for p, qlist in per_prob_qs:
            if round_idx < len(qlist) and len(picked_obj) < need_obj:
                qdata = qlist[round_idx]
                picked_obj.append(
                    {
                        "item_id": f"obj_{len(picked_obj) + 1}",
                        "problem_id": p.id,
                        "question_id": qdata["question_id"],
                        "node_id": p.node_id,
                        "node_title": p.node.title if p.node else "",
                        "title": p.title,
                        "prompt_md": qdata["prompt_md"],
                        "type": qdata["type"],
                        "options": qdata["options"],
                        "_answer": qdata["_answer"],
                        "_explanation": qdata["_explanation"],
                    }
                )
                progressed = True
        if not progressed:
            break
        round_idx += 1

    obj_pts = _distribute_points(int(cfg["objective_max_score"]), len(picked_obj))
    for it, pt in zip(picked_obj, obj_pts):
        it["points"] = pt

    # 2. Pick real C++ coding problems matching tiered rating targets (clean, non-archived, non-exam_reserved)
    code_candidates = (
        await db.execute(
            select(Problem)
            .options(joinedload(Problem.node))
            .where(
                Problem.tenant_id == user.tenant_id,
                Problem.competition == "oi",
                Problem.kind == "oi_code",
                Problem.is_archived.is_(False),
                Problem.copyright_status == "clean",
                ~cast(Problem.usage_pools, String).ilike('%"exam_reserved"%'),
            )
            .order_by(
                (Problem.testdata_path.isnot(None)).desc(),
                quality_tier_sort_expr(),
                source_series_sort_expr(),
                Problem.difficulty_rating.asc(),
            )
            .limit(120)
        )
    ).scalars().all()

    rating_targets = list(cfg["rating_targets"])
    if payload.preset == "unit_30":
        rating_targets = [max(700, min(2000, int(user.oi_rating or 950)))]

    chosen_coding: list[Problem] = []
    chosen_ids: set[str] = set()
    for tgt_r in rating_targets:
        best_p: Problem | None = None
        best_key: tuple[int, int, int, int] | None = None
        for p in code_candidates:
            if p.id in chosen_ids:
                continue
            has_data = 0 if (p.testdata_path or (p.eval_spec or {}).get("testcases")) else 1
            in_ph = 0 if (p.node and int(p.node.phase or 0) in target_phases) else 1
            tier_rank = {"S": 0, "A": 1, "B": 2}.get(p.quality_tier or "B", 2)
            r_diff = abs(int(p.difficulty_rating or 1000) - tgt_r)
            k = (has_data, in_ph, r_diff // 80, tier_rank)
            if best_key is None or k < best_key:
                best_key = k
                best_p = p
        if best_p is not None:
            chosen_coding.append(best_p)
            chosen_ids.add(best_p.id)

    coding_weights = (
        list(cfg["coding_weights"])
        if len(chosen_coding) == len(cfg["coding_weights"])
        else _distribute_points(int(cfg["coding_max_score"]), len(chosen_coding))
    )
    coding_state = {
        p.id: {
            "submission_id": None,
            "verdict": None,
            "raw_score": 0,
            "raw_max_score": 100,
            "scaled_score": 0,
            "session_points": coding_weights[i],
        }
        for i, p in enumerate(chosen_coding)
    }

    max_score = sum(obj_pts) + sum(coding_weights)
    ends_at = now + timedelta(minutes=int(cfg["duration_minutes"]))
    session = DiagnosticSession(
        tenant_id=user.tenant_id,
        user_id=user.id,
        preset=payload.preset,
        duration_minutes=int(cfg["duration_minutes"]),
        status="in_progress",
        objective_items=picked_obj,
        coding_problem_ids=[p.id for p in chosen_coding],
        objective_answers={},
        coding_submission_ids=coding_state,
        objective_score=0,
        coding_score=0,
        total_score=0,
        max_score=max_score or 100,
        started_at=now,
        ends_at=ends_at,
        report={},
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return await _serialize_session(db, session)


@router.get("/sessions/{session_id}")
async def get_diagnostic_session(
    session_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(DiagnosticSession).where(
        DiagnosticSession.id == session_id,
        DiagnosticSession.tenant_id == user.tenant_id,
    )
    if user.role == "student":
        stmt = stmt.where(DiagnosticSession.user_id == user.id)
    session = (await db.execute(stmt)).scalar_one_or_none()
    if session is None:
        raise AppError(404, "未找到该测评记录", "NOT_FOUND")
    return await _serialize_session(db, session)


@router.post("/sessions/{session_id}/run-code")
async def diagnostic_run_code(
    session_id: str,
    payload: DiagnosticRunCodeRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    session = (
        await db.execute(
            select(DiagnosticSession).where(
                DiagnosticSession.id == session_id,
                DiagnosticSession.tenant_id == user.tenant_id,
                DiagnosticSession.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if session is None:
        raise AppError(404, "未找到该测评场次", "NOT_FOUND")
    if payload.problem_id not in (session.coding_problem_ids or []):
        raise AppError(400, "该编程题不属于本次测评", "VALIDATION_ERROR")

    problem = (
        await db.execute(
            select(Problem).where(
                Problem.id == payload.problem_id, Problem.tenant_id == user.tenant_id
            )
        )
    ).scalar_one_or_none()
    if problem is None:
        raise AppError(404, "未找到该题目", "NOT_FOUND")

    res = await judge_client.run_code(
        language=payload.language or "cpp17",
        code=payload.code,
        stdin=payload.stdin,
        time_limit_ms=problem.time_limit_ms,
        memory_limit_mb=problem.memory_limit_mb,
    )
    res["friendly_error"] = translate_cpp_error(
        verdict=str(res.get("status") or ""),
        compile_output=str(res.get("compile_output") or ""),
        stderr=str(res.get("stderr") or ""),
        code=payload.code,
    )
    return res


@router.post("/sessions/{session_id}/submit-code")
async def diagnostic_submit_code(
    session_id: str,
    payload: DiagnosticSubmitCodeRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    session = (
        await db.execute(
            select(DiagnosticSession).where(
                DiagnosticSession.id == session_id,
                DiagnosticSession.tenant_id == user.tenant_id,
                DiagnosticSession.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if session is None:
        raise AppError(404, "未找到该测评场次", "NOT_FOUND")
    if session.status != "in_progress":
        raise AppError(409, "该测评已交卷，无法继续提交代码", "CONFLICT")
    if payload.problem_id not in (session.coding_problem_ids or []):
        raise AppError(400, "该编程题不属于本次测评", "VALIDATION_ERROR")

    problem = (
        await db.execute(
            select(Problem)
            .options(joinedload(Problem.node))
            .where(Problem.id == payload.problem_id, Problem.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if problem is None:
        raise AppError(404, "未找到该题目", "NOT_FOUND")

    sub, *_ = await execute_problem_submission(
        db,
        user=user,
        problem=problem,
        payload=SubmitProblemRequest(language=payload.language or "cpp17", code=payload.code),
    )

    state = dict(session.coding_submission_ids or {})
    prev = dict(state.get(problem.id) or {})
    sp = int(prev.get("session_points", 20))
    raw_max = int(sub.max_score or 100)
    scaled = int(round((sub.score / raw_max) * sp)) if raw_max > 0 else 0

    if scaled >= int(prev.get("scaled_score", 0)) or not prev.get("submission_id"):
        state[problem.id] = {
            "submission_id": sub.id,
            "verdict": sub.verdict,
            "raw_score": int(sub.score),
            "raw_max_score": raw_max,
            "scaled_score": scaled,
            "session_points": sp,
            "time_ms": int(sub.time_ms or 0),
            "memory_kb": int(sub.memory_kb or 0),
        }

    session.coding_submission_ids = state
    session.coding_score = sum(int(v.get("scaled_score", 0)) for v in state.values())
    session.total_score = int(session.objective_score or 0) + int(session.coding_score or 0)
    await db.commit()
    await db.refresh(sub)

    cur_st = state[problem.id]
    coding_max = sum(int(v.get("session_points", 0)) for v in state.values())
    return {
        "submission": {
            "id": sub.id,
            "problem_id": sub.problem_id,
            "verdict": sub.verdict,
            "score": sub.score,
            "max_score": sub.max_score,
            "time_ms": sub.time_ms,
            "memory_kb": sub.memory_kb,
            "compile_output": sub.compile_output,
            "friendly_error": translate_cpp_error(
                verdict=sub.verdict,
                compile_output=sub.compile_output or "",
                stderr="",
                code=payload.code,
            ),
            "details": sub.details or {},
        },
        "session_problem_status": {
            "problem_id": problem.id,
            "best_verdict": cur_st["verdict"],
            "best_raw_score": cur_st["raw_score"],
            "best_scaled_score": cur_st["scaled_score"],
            "session_points": cur_st["session_points"],
            "last_submission_id": cur_st["submission_id"],
        },
        "coding_score": session.coding_score,
        "coding_max_score": coding_max,
    }


@router.post("/sessions/{session_id}/finish")
async def finish_diagnostic_session(
    session_id: str,
    payload: DiagnosticFinishRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    session = (
        await db.execute(
            select(DiagnosticSession).where(
                DiagnosticSession.id == session_id,
                DiagnosticSession.tenant_id == user.tenant_id,
                DiagnosticSession.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if session is None:
        raise AppError(404, "未找到该测评场次", "NOT_FOUND")
    if session.status == "submitted" and session.report:
        return session.report

    cfg = DIAGNOSTIC_PRESETS.get(session.preset, DIAGNOSTIC_PRESETS["csp_j_90"])
    submitted_obj = dict(payload.objective_answers or payload.answers or {})
    session.objective_answers = submitted_obj

    # 1. Grade all objective items
    obj_results: list[dict[str, Any]] = []
    obj_score = 0
    obj_max = 0
    node_scores: dict[str, list[float]] = defaultdict(list)

    for it in session.objective_items or []:
        pts = int(it.get("points", 5))
        obj_max += pts
        u_ans = submitted_obj.get(it["item_id"])
        ok = _grade_single_obj_item(it, u_ans)
        earned = pts if ok else 0
        obj_score += earned
        node_scores[it["node_id"]].append(100.0 if ok else 20.0)
        obj_results.append(
            {
                "item_id": it["item_id"],
                "problem_id": it["problem_id"],
                "node_id": it["node_id"],
                "node_title": it["node_title"],
                "correct": ok,
                "user_answer": u_ans,
                "correct_answer": it.get("_answer"),
                "points": pts,
                "earned": earned,
                "explanation": it.get("_explanation", ""),
            }
        )

    # 2. Aggregate real Hydro coding scores
    coding_ids = list(session.coding_problem_ids or [])
    coding_probs = (
        await db.execute(
            select(Problem)
            .options(joinedload(Problem.node))
            .where(Problem.id.in_(coding_ids))
        )
    ).scalars().all() if coding_ids else []
    cprob_by_id = {p.id: p for p in coding_probs}

    sub_state = session.coding_submission_ids or {}
    coding_results: list[dict[str, Any]] = []
    coding_score = 0
    coding_max = 0
    dim_weighted_sum: dict[str, float] = defaultdict(float)
    dim_weight_total: dict[str, float] = defaultdict(float)

    for pid in coding_ids:
        p = cprob_by_id.get(pid)
        st = sub_state.get(pid) or {}
        sp = int(st.get("session_points", 20))
        scaled = int(st.get("scaled_score", 0))
        raw_s = int(st.get("raw_score", 0))
        coding_score += scaled
        coding_max += sp
        if p is not None:
            pct = (scaled / sp * 100.0) if sp > 0 else 0.0
            node_scores[p.node_id].append(pct)
            weights = normalize_dimension_weights(p.dimension_weights)
            for dim_k, w in weights.items():
                if dim_k != "theory" and w > 0:
                    dim_weighted_sum[dim_k] += pct * w
                    dim_weight_total[dim_k] += w
        coding_results.append(
            {
                "problem_id": pid,
                "pid": p.pid if p else "",
                "title": p.title if p else "",
                "node_id": p.node_id if p else "",
                "node_title": p.node.title if p and p.node else "",
                "verdict": st.get("verdict") or "UNSUBMITTED",
                "raw_score": raw_s,
                "scaled_score": scaled,
                "session_points": sp,
                "submission_id": st.get("submission_id"),
            }
        )

    total_score = obj_score + coding_score
    max_score = (obj_max + coding_max) or 100
    accuracy = round((total_score / max_score) * 100.0, 1)
    obj_pct = (obj_score / obj_max * 100.0) if obj_max > 0 else accuracy
    code_pct = (coding_score / coding_max * 100.0) if coding_max > 0 else accuracy

    # 3. Update 68-node UserMastery (direct hits + gentle target-phase initialization + prior-phase auto-exempt!)
    now = datetime.now(timezone.utc)
    had_prior_diag = bool(
        (
            await db.execute(
                select(DiagnosticSession.id)
                .where(
                    DiagnosticSession.user_id == user.id,
                    DiagnosticSession.status == "submitted",
                    DiagnosticSession.id != session.id,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
    )
    had_prior_mastery = bool(
        (
            await db.execute(
                select(UserMastery.id).where(UserMastery.user_id == user.id).limit(1)
            )
        ).scalar_one_or_none()
    )
    is_fresh_account = (not had_prior_diag) and (not had_prior_mastery)

    canon_nodes = (
        await db.execute(
            select(KnowledgeNode)
            .join(Track, Track.id == KnowledgeNode.track_id)
            .where(
                KnowledgeNode.tenant_id == user.tenant_id,
                KnowledgeNode.is_canonical.is_(True),
                Track.competition == "oi",
            )
            .order_by(KnowledgeNode.phase.asc(), KnowledgeNode.sort_order.asc())
        )
    ).scalars().all()
    target_phases = set(cfg["target_phases"])

    # V6: Auto-exempt prior Phases when coding score >= 70% on CSP-J/S / NOIP / Provincial diagnostics!
    exempted_phases: list[int] = []
    exempted_nodes_count = 0
    exempt_policy = PRESET_EXEMPT_POLICY.get(session.preset)
    exempt_node_objs: list[KnowledgeNode] = []
    assigned_track_upgrade: str | None = None
    if exempt_policy and coding_max > 0 and code_pct >= 70.0:
        ex_phases, new_track = exempt_policy
        exempted_phases = sorted(ex_phases)
        assigned_track_upgrade = new_track
        exempt_node_objs = [n for n in canon_nodes if int(n.phase or 0) in exempted_phases]

    touched_ids = (
        set(node_scores.keys())
        | {n.id for n in canon_nodes if int(n.phase or 0) in target_phases}
        | {n.id for n in exempt_node_objs}
    )

    existing_m = (
        await db.execute(
            select(UserMastery).where(
                UserMastery.user_id == user.id,
                UserMastery.node_id.in_(list(touched_ids)),
            )
        )
    ).scalars().all() if touched_ids else []
    m_map = {m.node_id: m for m in existing_m}
    node_by_id = {n.id: n for n in canon_nodes}

    exempt_nids = {n.id for n in exempt_node_objs}
    if exempt_nids:
        existing_ovs = set(
            (
                await db.execute(
                    select(UserNodeOverride.node_id).where(
                        UserNodeOverride.user_id == user.id,
                        UserNodeOverride.node_id.in_(list(exempt_nids)),
                    )
                )
            ).scalars().all()
        )
        for nd in exempt_node_objs:
            if nd.id not in existing_ovs:
                db.add(
                    UserNodeOverride(
                        tenant_id=user.tenant_id,
                        user_id=user.id,
                        node_id=nd.id,
                        override_type="diagnostic_exempt",
                        reason=f"{cfg['name']} 编程得分 {code_pct:.0f}% 自动免修前置 Phase {nd.phase}",
                    )
                )
            em = m_map.get(nd.id)
            if em is None:
                em = UserMastery(
                    tenant_id=user.tenant_id,
                    user_id=user.id,
                    node_id=nd.id,
                    mastery_score=85.0,
                    confidence=0.75,
                    attempts_count=1,
                    correct_count=1,
                    next_review_at=now + timedelta(days=30),
                    updated_at=now,
                )
                db.add(em)
                m_map[nd.id] = em
            else:
                em.mastery_score = max(float(em.mastery_score or 0.0), 85.0)
                em.confidence = max(float(em.confidence or 0.0), 0.75)
                em.attempts_count = max(int(em.attempts_count or 0), 1)
                em.correct_count = max(int(em.correct_count or 0), 1)
                em.updated_at = now
            exempted_nodes_count += 1

    updated_nodes: list[dict[str, Any]] = []
    for nid in touched_ids:
        nd = node_by_id.get(nid)
        if nd is None:
            continue
        direct = node_scores.get(nid)
        m = m_map.get(nid)
        old_s = round(float(m.mastery_score), 1) if m else 0.0

        if nid in exempt_nids and not direct:
            updated_nodes.append(
                {
                    "node_id": nd.id,
                    "node_code": nd.code,
                    "node_title": nd.title,
                    "phase": int(nd.phase or 0),
                    "old_mastery": old_s,
                    "new_mastery": round(float(m.mastery_score), 1) if m else 85.0,
                    "status": "mastered",
                }
            )
            continue

        if direct:
            direct_avg = round(sum(direct) / len(direct), 1)
            new_s = round(max(old_s * 0.4 + direct_avg * 0.6, direct_avg if old_s == 0 else old_s * 0.4 + direct_avg * 0.6), 1)
            if m is None:
                m = UserMastery(
                    tenant_id=user.tenant_id,
                    user_id=user.id,
                    node_id=nid,
                    mastery_score=new_s,
                    confidence=0.65,
                    attempts_count=1,
                    correct_count=1 if direct_avg >= 80 else 0,
                    next_review_at=now + timedelta(days=7 if new_s >= 80 else 2),
                    updated_at=now,
                )
                db.add(m)
                m_map[nid] = m
            else:
                m.mastery_score = max(old_s, new_s) if old_s >= 80 else new_s
                m.attempts_count += 1
                if direct_avg >= 80:
                    m.correct_count += 1
                m.updated_at = now
        elif m is None:
            # Gentle baseline initialization for untested nodes in target phases
            inferred = round(max(15.0, min(72.0, accuracy * (0.85 - max(0, nd.difficulty - 1) * 0.06))), 1)
            m = UserMastery(
                tenant_id=user.tenant_id,
                user_id=user.id,
                node_id=nid,
                mastery_score=inferred,
                confidence=0.2,
                attempts_count=1,
                correct_count=0,
                next_review_at=now + timedelta(days=3),
                updated_at=now,
            )
            db.add(m)
            m_map[nid] = m
        else:
            continue

        updated_nodes.append(
            {
                "node_id": nd.id,
                "node_code": nd.code,
                "node_title": nd.title,
                "phase": int(nd.phase or 0),
                "old_mastery": old_s,
                "new_mastery": round(float(m.mastery_score), 1),
                "status": mastery_status(float(m.mastery_score), m.attempts_count),
            }
        )

    # 4. Calibrate 5-dim ratings & OI Rating (V6: cancel 0.4 * old_rating drag on fresh accounts or upward scores!)
    r_lo, r_hi = cfg["rating_band"]
    est_overall = int(round(r_lo + (accuracy / 100.0) * (r_hi - r_lo)))
    est_theory = int(round(r_lo + (obj_pct / 100.0) * (r_hi - r_lo)))
    est_code = int(round(r_lo + (code_pct / 100.0) * (r_hi - r_lo)))
    target_oi = int(round(est_overall * 0.55 + est_code * 0.45))

    def _calibrate_rating(old_val: int, target_val: int) -> int:
        if is_fresh_account or target_val >= old_val:
            return max(600, min(2600, target_val))
        return max(600, min(2600, int(round(old_val * 0.45 + target_val * 0.55))))

    floor_5dim = r_lo if assigned_track_upgrade else 600
    user.theory_rating = max(floor_5dim, _calibrate_rating(int(user.theory_rating or 800), est_theory))
    for dim_k, attr in (
        ("impl", "impl_rating"),
        ("model", "model_rating"),
        ("thinking", "thinking_rating"),
        ("opt", "opt_rating"),
    ):
        dim_pct = (dim_weighted_sum[dim_k] / dim_weight_total[dim_k]) if dim_weight_total[dim_k] > 0 else code_pct
        dim_est = int(round(r_lo + (dim_pct / 100.0) * (r_hi - r_lo)))
        cur_val = int(getattr(user, attr) or 800)
        setattr(user, attr, max(floor_5dim, _calibrate_rating(cur_val, dim_est)))

    user.oi_rating = max(floor_5dim, _calibrate_rating(int(user.oi_rating or 800), target_oi))
    if assigned_track_upgrade:
        user.assigned_track_code = assigned_track_upgrade
        user.target_track_code = assigned_track_upgrade

    # Pick weakest non-exempt node in target phases as recommended start node
    phase_nodes = [
        n for n in canon_nodes if int(n.phase or 0) in target_phases and n.id not in exempt_nids
    ] or [n for n in canon_nodes if int(n.phase or 0) in target_phases] or list(canon_nodes)
    rec_node = None
    if phase_nodes:
        weakest = sorted(
            phase_nodes,
            key=lambda n: (float(m_map[n.id].mastery_score) if n.id in m_map else 0.0, n.phase, n.sort_order),
        )[0]
        rec_node = {
            "id": weakest.id,
            "code": weakest.code,
            "title": weakest.title,
            "mastery_score": round(float(m_map[weakest.id].mastery_score), 1) if weakest.id in m_map else 0.0,
        }

    report = {
        "session_id": session.id,
        "preset": session.preset,
        "preset_name": cfg["name"],
        "status": "submitted",
        "objective_score": obj_score,
        "objective_max_score": obj_max,
        "coding_score": coding_score,
        "coding_max_score": coding_max,
        "total_score": total_score,
        "max_score": max_score,
        "accuracy": accuracy,
        "oi_rating": int(user.oi_rating),
        "stage_label": stage_label_for_rating(int(user.oi_rating)),
        "assigned_track_code": user.assigned_track_code or user.target_track_code or "oi_csp_j",
        "exempted_phases": exempted_phases,
        "exempted_nodes_count": exempted_nodes_count,
        "radar_5dim": build_5dim_radar(user),
        "objective_results": obj_results,
        "coding_results": coding_results,
        "updated_nodes": sorted(updated_nodes, key=lambda x: (x["phase"], x["new_mastery"]))[:24],
        "recommended_start_node": rec_node,
    }

    session.objective_score = obj_score
    session.coding_score = coding_score
    session.total_score = total_score
    session.max_score = max_score
    session.status = "submitted"
    session.submitted_at = now
    session.report = report

    await db.commit()
    return report
