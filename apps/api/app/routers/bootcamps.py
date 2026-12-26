from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import get_current_user, require_coach
from app.models.entities import (
    Bootcamp,
    BootcampDailyPlan,
    BootcampMember,
    ClassMember,
    ClassRoom,
    MistakeBook,
    Problem,
    Submission,
    User,
    UserMastery,
)
from app.routers.problems import (
    execute_problem_submission,
    serialize_problems_detail_batch,
)
from app.schemas.api import (
    BootcampCreateRequest,
    BootcampEnrollRequest,
    BootcampPlacementSubmitRequest,
    BootcampTierOverrideRequest,
    SubmitProblemRequest,
)
from app.services.bootcamp_service import (
    classify_feasibility_and_tier,
    compute_award_readiness,
    evaluate_promotion_suggestion,
    generate_member_schedule,
    get_benchmark,
    get_target_nodes_for_bootcamp,
)
from app.services.hydro_parser import grade_objective
from app.services.normalizers import normalize_target_award
from app.services.v3_helpers import quality_tier_sort_expr

router = APIRouter(prefix="/bootcamps", tags=["bootcamps"])


def _serialize_camp(camp: Bootcamp, member_count: int = 0, my_member: BootcampMember | None = None) -> dict[str, Any]:
    bench = get_benchmark(camp.target_award, camp.province_tier)
    out: dict[str, Any] = {
        "id": camp.id,
        "name": camp.name,
        "class_id": camp.class_id,
        "days": camp.days,
        "daily_hours": camp.daily_hours,
        "total_hours": round(camp.days * camp.daily_hours, 1),
        "target_award": bench["code"],
        "target_award_name": bench["name"],
        "province_tier": camp.province_tier,
        "start_date": camp.start_date.isoformat() if camp.start_date else None,
        "status": camp.status,
        "member_count": member_count,
        "benchmark": bench,
        "created_at": camp.created_at.isoformat(),
    }
    if my_member is not None:
        out["my_membership"] = {
            "tier": my_member.tier,
            "feasibility": my_member.feasibility,
            "sub_goal": my_member.sub_goal,
            "placement_completed": my_member.placement_completed,
            "placement_score": my_member.placement_score,
            "award_readiness": round(float(my_member.award_readiness or 0.0), 1),
            "promotion_suggestion": my_member.promotion_suggestion,
        }
    return out


@router.post("", status_code=201)
async def create_bootcamp(
    payload: BootcampCreateRequest,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    norm_award = normalize_target_award(payload.target_award)
    if payload.class_id:
        cls = (
            await db.execute(
                select(ClassRoom).where(
                    ClassRoom.id == payload.class_id, ClassRoom.tenant_id == user.tenant_id
                )
            )
        ).scalar_one_or_none()
        if cls is None:
            raise AppError(404, "未找到关联班级", "NOT_FOUND")
        if user.role == "coach" and cls.coach_id != user.id:
            raise AppError(403, "无权为其他教练的班级开营", "FORBIDDEN")

    camp = Bootcamp(
        tenant_id=user.tenant_id,
        campus_id=user.campus_id,
        class_id=payload.class_id,
        coach_id=user.id,
        name=payload.name.strip(),
        days=payload.days,
        daily_hours=payload.daily_hours,
        target_award=norm_award,
        province_tier=payload.province_tier,
        start_date=payload.start_date or date.today(),
    )
    db.add(camp)
    await db.flush()

    enroll_ids = set(payload.student_ids or [])
    if payload.class_id:
        cm_uids = (
            await db.execute(select(ClassMember.user_id).where(ClassMember.class_id == payload.class_id))
        ).scalars().all()
        enroll_ids.update(cm_uids)

    if enroll_ids:
        valid_students = (
            await db.execute(
                select(User.id).where(
                    User.tenant_id == user.tenant_id,
                    User.id.in_(list(enroll_ids)),
                    User.role == "student",
                )
            )
        ).scalars().all()
        for uid in valid_students:
            db.add(BootcampMember(tenant_id=user.tenant_id, bootcamp_id=camp.id, user_id=uid))

    await db.commit()
    await db.refresh(camp)
    cnt = int(
        (
            await db.execute(select(func.count(BootcampMember.id)).where(BootcampMember.bootcamp_id == camp.id))
        ).scalar()
        or 0
    )
    return _serialize_camp(camp, member_count=cnt)


@router.get("")
async def list_bootcamps(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    stmt = select(Bootcamp).where(Bootcamp.tenant_id == user.tenant_id).order_by(Bootcamp.created_at.desc())
    if user.role == "coach":
        stmt = stmt.where(Bootcamp.coach_id == user.id)
    camps = (await db.execute(stmt)).scalars().all()
    camp_ids = [c.id for c in camps]

    counts: dict[str, int] = {}
    my_members: dict[str, BootcampMember] = {}
    if camp_ids:
        c_rows = (
            await db.execute(
                select(BootcampMember.bootcamp_id, func.count(BootcampMember.id))
                .where(BootcampMember.bootcamp_id.in_(camp_ids))
                .group_by(BootcampMember.bootcamp_id)
            )
        ).all()
        counts = {cid: int(cnt) for cid, cnt in c_rows}

        if user.role == "student":
            m_rows = (
                await db.execute(
                    select(BootcampMember).where(
                        BootcampMember.bootcamp_id.in_(camp_ids),
                        BootcampMember.user_id == user.id,
                    )
                )
            ).scalars().all()
            my_members = {m.bootcamp_id: m for m in m_rows}

    return [_serialize_camp(c, counts.get(c.id, 0), my_members.get(c.id)) for c in camps]


@router.get("/{bootcamp_id}")
async def get_bootcamp_detail(
    bootcamp_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    camp = (
        await db.execute(
            select(Bootcamp).where(Bootcamp.id == bootcamp_id, Bootcamp.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if camp is None:
        raise AppError(404, "未找到该集训营", "NOT_FOUND")
    if user.role == "coach" and camp.coach_id != user.id:
        raise AppError(403, "无权访问其他教练的集训营", "FORBIDDEN")

    members = (
        await db.execute(
            select(BootcampMember)
            .options(joinedload(BootcampMember.user))
            .where(BootcampMember.bootcamp_id == camp.id)
            .order_by(BootcampMember.tier.asc(), BootcampMember.award_readiness.desc())
        )
    ).scalars().all()

    my_m = next((m for m in members if m.user_id == user.id), None)
    base = _serialize_camp(camp, member_count=len(members), my_member=my_m)
    if user.role == "student":
        base["members"] = []
        return base

    base["members"] = [
        {
            "user_id": m.user_id,
            "username": m.user.username if m.user else "",
            "display_name": m.user.display_name if m.user else "",
            "oi_rating": int(m.user.oi_rating or 800) if m.user else 800,
            "tier": m.tier,
            "feasibility": m.feasibility,
            "sub_goal": m.sub_goal,
            "placement_completed": m.placement_completed,
            "placement_score": m.placement_score,
            "gap_hours": round(float(m.gap_hours or 0.0), 1),
            "award_readiness": round(float(m.award_readiness or 0.0), 1),
            "promotion_suggestion": m.promotion_suggestion,
        }
        for m in members
    ]
    return base


@router.post("/{bootcamp_id}/enroll")
async def enroll_bootcamp(
    bootcamp_id: str,
    payload: BootcampEnrollRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    camp = (
        await db.execute(
            select(Bootcamp).where(Bootcamp.id == bootcamp_id, Bootcamp.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if camp is None:
        raise AppError(404, "未找到该集训营", "NOT_FOUND")

    if user.role == "student":
        target_ids = [user.id]
    else:
        if user.role == "coach" and camp.coach_id != user.id:
            raise AppError(403, "无权操作其他教练的集训营", "FORBIDDEN")
        target_ids = list(dict.fromkeys(payload.student_ids))

    added = 0
    if target_ids:
        existing = set(
            (
                await db.execute(
                    select(BootcampMember.user_id).where(
                        BootcampMember.bootcamp_id == camp.id,
                        BootcampMember.user_id.in_(target_ids),
                    )
                )
            ).scalars().all()
        )
        valid_users = (
            await db.execute(
                select(User.id).where(User.tenant_id == user.tenant_id, User.id.in_(target_ids))
            )
        ).scalars().all()
        for uid in valid_users:
            if uid not in existing:
                db.add(BootcampMember(tenant_id=user.tenant_id, bootcamp_id=camp.id, user_id=uid))
                added += 1
    await db.commit()
    return {"ok": True, "enrolled_count": added}


@router.post("/{bootcamp_id}/enroll-batch")
async def enroll_bootcamp_batch(
    bootcamp_id: str,
    payload: BootcampEnrollRequest,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    camp = (
        await db.execute(
            select(Bootcamp).where(Bootcamp.id == bootcamp_id, Bootcamp.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if camp is None:
        raise AppError(404, "未找到该集训营", "NOT_FOUND")
    if user.role == "coach" and camp.coach_id != user.id:
        raise AppError(403, "无权操作其他教练的集训营", "FORBIDDEN")

    target_ids = list(dict.fromkeys(x.strip() for x in (payload.student_ids or []) if x and x.strip()))
    added = 0
    if target_ids:
        existing = set(
            (
                await db.execute(
                    select(BootcampMember.user_id).where(
                        BootcampMember.bootcamp_id == camp.id,
                        BootcampMember.user_id.in_(target_ids),
                    )
                )
            ).scalars().all()
        )
        valid_students = (
            await db.execute(
                select(User.id).where(
                    User.tenant_id == user.tenant_id,
                    User.role == "student",
                    User.id.in_(target_ids),
                )
            )
        ).scalars().all()
        for uid in valid_students:
            if uid not in existing:
                db.add(BootcampMember(tenant_id=user.tenant_id, bootcamp_id=camp.id, user_id=uid))
                added += 1
    await db.commit()
    total_cnt = int(
        (
            await db.execute(
                select(func.count(BootcampMember.id)).where(BootcampMember.bootcamp_id == camp.id)
            )
        ).scalar()
        or 0
    )
    return {"ok": True, "enrolled_count": added, "total_members": total_cnt}


@router.post("/{bootcamp_id}/placement/start")
async def start_bootcamp_placement(
    bootcamp_id: str,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    camp = (
        await db.execute(
            select(Bootcamp).where(Bootcamp.id == bootcamp_id, Bootcamp.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if camp is None:
        raise AppError(404, "未找到该集训营", "NOT_FOUND")

    # Auto-enroll student if not yet a member
    member = (
        await db.execute(
            select(BootcampMember).where(
                BootcampMember.bootcamp_id == camp.id, BootcampMember.user_id == user.id
            )
        )
    ).scalar_one_or_none()
    if member is None:
        member = BootcampMember(tenant_id=user.tenant_id, bootcamp_id=camp.id, user_id=user.id)
        db.add(member)
        await db.commit()

    bench = get_benchmark(camp.target_award, camp.province_tier)
    # Pick 1 objective quick screen + up to 3 tiered coding problems near target rating
    obj_probs = (
        await db.execute(
            select(Problem)
            .options(joinedload(Problem.track), joinedload(Problem.node))
            .where(
                Problem.tenant_id == user.tenant_id,
                Problem.competition == "oi",
                Problem.kind == "oi_objective",
                Problem.is_archived.is_(False),
                Problem.copyright_status == "clean",
            )
            .order_by(Problem.is_diagnostic.desc(), Problem.difficulty.asc())
            .limit(1)
        )
    ).scalars().all()

    code_probs = (
        await db.execute(
            select(Problem)
            .options(joinedload(Problem.track), joinedload(Problem.node))
            .where(
                Problem.tenant_id == user.tenant_id,
                Problem.competition == "oi",
                Problem.kind == "oi_code",
                Problem.is_archived.is_(False),
                Problem.copyright_status == "clean",
            )
            .order_by(func.abs(Problem.difficulty_rating - bench["target_rating"]), quality_tier_sort_expr())
            .limit(8)
        )
    ).scalars().all()
    clean_code = [p for p in code_probs if "exam_reserved" not in (p.usage_pools or [])][:3]
    selected = [*obj_probs, *clean_code]
    serialized = await serialize_problems_detail_batch(db, user, selected)

    return {
        "bootcamp_id": camp.id,
        "bootcamp_name": camp.name,
        "duration_minutes": 45,
        "questions": serialized,
    }


@router.post("/{bootcamp_id}/placement/submit")
async def submit_bootcamp_placement(
    bootcamp_id: str,
    payload: BootcampPlacementSubmitRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    camp = (
        await db.execute(
            select(Bootcamp).where(Bootcamp.id == bootcamp_id, Bootcamp.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if camp is None:
        raise AppError(404, "未找到该集训营", "NOT_FOUND")

    member = (
        await db.execute(
            select(BootcampMember).where(
                BootcampMember.bootcamp_id == camp.id, BootcampMember.user_id == user.id
            )
        )
    ).scalar_one_or_none()
    if member is None:
        member = BootcampMember(tenant_id=user.tenant_id, bootcamp_id=camp.id, user_id=user.id)
        db.add(member)
        await db.flush()

    prob_ids = list(payload.answers.keys())
    problems = (
        await db.execute(
            select(Problem).where(Problem.tenant_id == user.tenant_id, Problem.id.in_(prob_ids))
        )
    ).scalars().all() if prob_ids else []
    prob_by_id = {p.id: p for p in problems}

    total_score = 0
    total_max = 0
    for pid, raw_ans in payload.answers.items():
        prob = prob_by_id.get(pid)
        if prob is None:
            continue
        if prob.kind in ("oi_objective", "llm_objective"):
            ans_dict = raw_ans.get("answers", raw_ans) if isinstance(raw_ans, dict) else {}
            graded = grade_objective(prob.eval_spec or {}, ans_dict)
            total_score += int(graded["score"])
            total_max += int(graded["max_score"])
        elif prob.kind == "oi_code":
            code_str = (raw_ans.get("code") if isinstance(raw_ans, dict) else "") or ""
            if not code_str.strip():
                total_max += 100
                continue
            sub_req = SubmitProblemRequest(**raw_ans)
            sub, *_ = await execute_problem_submission(db, user=user, problem=prob, payload=sub_req)
            total_score += int(sub.score)
            total_max += int(sub.max_score)

    placement_pct = int(round((total_score / total_max) * 100)) if total_max > 0 else 50
    target_nodes = await get_target_nodes_for_bootcamp(db, user.tenant_id, camp)
    mastery_rows = (
        await db.execute(
            select(UserMastery.node_id, UserMastery.mastery_score).where(
                UserMastery.user_id == user.id,
                UserMastery.node_id.in_([n.id for n in target_nodes]),
            )
        )
    ).all() if target_nodes else []
    mastery_map = {nid: float(sc) for nid, sc in mastery_rows}

    bench = get_benchmark(camp.target_award, camp.province_tier)
    readiness, breakdown, gap_hours = await compute_award_readiness(
        db, user=user, bootcamp=camp, target_nodes=target_nodes, mastery_map=mastery_map
    )
    total_hours = round(camp.days * camp.daily_hours, 1)
    feasibility, sub_goal, tier = classify_feasibility_and_tier(
        gap_hours=gap_hours,
        total_hours=total_hours,
        placement_score=placement_pct,
        readiness=readiness,
        bench=bench,
    )

    member.placement_completed = True
    member.placement_score = placement_pct
    member.gap_hours = gap_hours
    member.award_readiness = readiness
    member.feasibility = feasibility
    member.sub_goal = sub_goal
    member.tier = tier
    member.promotion_suggestion = await evaluate_promotion_suggestion(db, member, user, bench)
    member.updated_at = datetime.now(timezone.utc)

    plans = await generate_member_schedule(
        db, bootcamp=camp, member=member, target_nodes=target_nodes, mastery_map=mastery_map
    )
    await db.commit()

    day1 = plans[0] if plans else None
    return {
        "bootcamp_id": camp.id,
        "placement_score": placement_pct,
        "max_score": 100,
        "gap_hours": gap_hours,
        "total_hours": total_hours,
        "feasibility": feasibility,
        "sub_goal": sub_goal,
        "tier": tier,
        "award_readiness": readiness,
        "readiness_breakdown": breakdown,
        "day1_plan": (
            {
                "day_index": day1.day_index,
                "day_type": day1.day_type,
                "theme": day1.theme,
                "blocks": day1.blocks,
            }
            if day1
            else None
        ),
    }


@router.get("/{bootcamp_id}/schedule")
async def get_bootcamp_schedule(
    bootcamp_id: str,
    day_index: int | None = Query(default=None, ge=1, le=60),
    student_id: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    camp = (
        await db.execute(
            select(Bootcamp).where(Bootcamp.id == bootcamp_id, Bootcamp.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if camp is None:
        raise AppError(404, "未找到该集训营", "NOT_FOUND")

    target_uid = user.id
    if student_id and user.role in ("coach", "content_author", "super_admin"):
        if user.role == "coach" and camp.coach_id != user.id:
            raise AppError(403, "无权访问其他教练的集训营", "FORBIDDEN")
        target_uid = student_id

    target_user = (
        await db.execute(select(User).where(User.id == target_uid, User.tenant_id == user.tenant_id))
    ).scalar_one_or_none()
    if target_user is None:
        raise AppError(404, "未找到目标学员", "NOT_FOUND")

    member = (
        await db.execute(
            select(BootcampMember).where(
                BootcampMember.bootcamp_id == camp.id, BootcampMember.user_id == target_uid
            )
        )
    ).scalar_one_or_none()
    if member is None:
        raise AppError(404, "尚未加入该集训营", "NOT_FOUND")

    # Recompute live Award Readiness cleanly
    target_nodes = await get_target_nodes_for_bootcamp(db, user.tenant_id, camp)
    mastery_rows = (
        await db.execute(
            select(UserMastery.node_id, UserMastery.mastery_score).where(
                UserMastery.user_id == target_uid,
                UserMastery.node_id.in_([n.id for n in target_nodes]),
            )
        )
    ).all() if target_nodes else []
    mastery_map = {nid: float(sc) for nid, sc in mastery_rows}
    bench = get_benchmark(camp.target_award, camp.province_tier)
    readiness, breakdown, gap_hours = await compute_award_readiness(
        db, user=target_user, bootcamp=camp, target_nodes=target_nodes, mastery_map=mastery_map
    )
    member.award_readiness = readiness
    member.gap_hours = gap_hours
    member.promotion_suggestion = await evaluate_promotion_suggestion(db, member, target_user, bench)

    stmt = (
        select(BootcampDailyPlan)
        .where(
            BootcampDailyPlan.bootcamp_id == camp.id,
            BootcampDailyPlan.user_id == target_uid,
        )
        .order_by(BootcampDailyPlan.day_index.asc())
    )
    if day_index is not None:
        stmt = stmt.where(BootcampDailyPlan.day_index == day_index)
    plans = (await db.execute(stmt)).scalars().all()

    # Today's upsolve queue: open mistakes updated in last 48h
    upsolve_rows = (
        await db.execute(
            select(MistakeBook)
            .options(joinedload(MistakeBook.problem))
            .where(
                MistakeBook.user_id == target_uid,
                MistakeBook.status != "resolved",
            )
            .order_by(MistakeBook.updated_at.desc())
            .limit(8)
        )
    ).scalars().all()

    await db.commit()
    cur_day = 1
    if camp.start_date:
        cur_day = max(1, min(camp.days, (date.today() - camp.start_date).days + 1))

    return {
        "bootcamp": _serialize_camp(camp),
        "member": {
            "user_id": member.user_id,
            "tier": member.tier,
            "feasibility": member.feasibility,
            "sub_goal": member.sub_goal,
            "placement_completed": member.placement_completed,
            "placement_score": member.placement_score,
            "gap_hours": gap_hours,
            "award_readiness": readiness,
            "readiness_breakdown": breakdown,
            "promotion_suggestion": member.promotion_suggestion,
        },
        "current_day": cur_day,
        "days": [
            {
                "day_index": pl.day_index,
                "day_type": pl.day_type,
                "theme": pl.theme,
                "blocks": pl.blocks,
            }
            for pl in plans
        ],
        "upsolve_queue": [
            {
                "id": m.problem_id,
                "mistake_id": m.id,
                "problem_id": m.problem_id,
                "pid": m.problem.pid if m.problem else "",
                "title": m.problem.title if m.problem else "",
                "error_tag": m.error_tag,
                "last_score": m.last_score,
            }
            for m in upsolve_rows
        ],
    }


@router.patch("/{bootcamp_id}/members/{student_id}/tier")
async def override_member_tier(
    bootcamp_id: str,
    student_id: str,
    payload: BootcampTierOverrideRequest,
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    camp = (
        await db.execute(
            select(Bootcamp).where(Bootcamp.id == bootcamp_id, Bootcamp.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if camp is None:
        raise AppError(404, "未找到该集训营", "NOT_FOUND")
    if user.role == "coach" and camp.coach_id != user.id:
        raise AppError(403, "无权管理其他教练的集训营", "FORBIDDEN")

    member = (
        await db.execute(
            select(BootcampMember).where(
                BootcampMember.bootcamp_id == camp.id, BootcampMember.user_id == student_id
            )
        )
    ).scalar_one_or_none()
    if member is None:
        raise AppError(404, "未找到该集训学员", "NOT_FOUND")

    member.tier = payload.tier
    member.promotion_suggestion = None
    member.updated_at = datetime.now(timezone.utc)

    target_nodes = await get_target_nodes_for_bootcamp(db, user.tenant_id, camp)
    mastery_rows = (
        await db.execute(
            select(UserMastery.node_id, UserMastery.mastery_score).where(
                UserMastery.user_id == student_id,
                UserMastery.node_id.in_([n.id for n in target_nodes]),
            )
        )
    ).all() if target_nodes else []
    mastery_map = {nid: float(sc) for nid, sc in mastery_rows}
    await generate_member_schedule(
        db, bootcamp=camp, member=member, target_nodes=target_nodes, mastery_map=mastery_map
    )
    await db.commit()
    return {"ok": True, "student_id": student_id, "tier": member.tier}


@router.get("/{bootcamp_id}/nightly-report")
async def get_bootcamp_nightly_report(
    bootcamp_id: str,
    day_index: int | None = Query(default=None, ge=1, le=60),
    user: User = Depends(require_coach),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    camp = (
        await db.execute(
            select(Bootcamp).where(Bootcamp.id == bootcamp_id, Bootcamp.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if camp is None:
        raise AppError(404, "未找到该集训营", "NOT_FOUND")
    if user.role == "coach" and camp.coach_id != user.id:
        raise AppError(403, "无权访问其他教练的集训营", "FORBIDDEN")

    members = (
        await db.execute(
            select(BootcampMember)
            .options(joinedload(BootcampMember.user))
            .where(BootcampMember.bootcamp_id == camp.id)
            .order_by(BootcampMember.award_readiness.desc())
        )
    ).scalars().all()
    uids = [m.user_id for m in members]
    since_24h = datetime.now(timezone.utc) - timedelta(hours=24)

    solved_today_map: dict[str, int] = defaultdict(int)
    upsolve_map: dict[str, int] = defaultdict(int)
    if uids:
        s_rows = (
            await db.execute(
                select(Submission.user_id, func.count(func.distinct(Submission.problem_id)))
                .where(
                    Submission.user_id.in_(uids),
                    Submission.verdict.in_(["AC", "PASS"]),
                    Submission.created_at >= since_24h,
                )
                .group_by(Submission.user_id)
            )
        ).all()
        solved_today_map = {uid: int(cnt) for uid, cnt in s_rows}

        u_rows = (
            await db.execute(
                select(MistakeBook.user_id, func.count(MistakeBook.id))
                .where(MistakeBook.user_id.in_(uids), MistakeBook.status != "resolved")
                .group_by(MistakeBook.user_id)
            )
        ).all()
        upsolve_map = {uid: int(cnt) for uid, cnt in u_rows}

    eff_day = day_index or (
        max(1, min(camp.days, (date.today() - camp.start_date).days + 1)) if camp.start_date else 1
    )
    tier_dist = {"A": 0, "B": 0, "C": 0, "unplaced": 0}
    promotions = []
    summaries = []
    readiness_vals = []
    bench = get_benchmark(camp.target_award, camp.province_tier)

    for m in members:
        t = m.tier if m.tier in ("A", "B", "C") else "unplaced"
        tier_dist[t] += 1
        r_val = round(float(m.award_readiness or 0.0), 1)
        readiness_vals.append(r_val)
        dname = m.user.display_name if m.user else m.user_id
        if m.promotion_suggestion:
            promotions.append(
                {
                    "student_id": m.user_id,
                    "display_name": dname,
                    "current_tier": m.tier,
                    "suggested_tier": "A" if m.tier == "B" else "B",
                    "reason": m.promotion_suggestion,
                }
            )
        summaries.append(
            {
                "student_id": m.user_id,
                "display_name": dname,
                "tier": m.tier,
                "feasibility": m.feasibility,
                "award_readiness": r_val,
                "solved_today": solved_today_map.get(m.user_id, 0),
                "upsolve_pending": upsolve_map.get(m.user_id, 0),
            }
        )

    avg_readiness = round(sum(readiness_vals) / len(readiness_vals), 1) if readiness_vals else 0.0
    lines = [
        f"【智竞学堂集训战报｜{camp.name} · Day {eff_day}/{camp.days}】",
        f"目标：{bench['name']}（{camp.province_tier}档） | 在营学员：{len(members)} 人 | 平均拿奖达成度：{avg_readiness}%",
        f"分层分布：A班 {tier_dist['A']} 人 · B班 {tier_dist['B']} 人 · C班 {tier_dist['C']} 人",
        "",
        "今日学员完成概览：",
    ]
    for st in summaries[:15]:
        lines.append(
            f"- {st['display_name']}（{st['tier'] or '待定级'}班）：拿奖达成度 {st['award_readiness']}% · 今日过题 {st['solved_today']} 道 · 待补题 {st['upsolve_pending']} 道"
        )
    if promotions:
        lines.append("")
        lines.append("升班建议：")
        for pr in promotions:
            lines.append(f"- {pr['display_name']}：{pr['current_tier']} → {pr['suggested_tier']}（{pr['reason']}）")

    return {
        "bootcamp_id": camp.id,
        "bootcamp_name": camp.name,
        "day_index": eff_day,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "active_students": len(members),
        "avg_readiness": avg_readiness,
        "tier_distribution": tier_dist,
        "promotion_suggestions": promotions,
        "student_summaries": summaries,
        "share_text_md": "\n".join(lines),
    }
