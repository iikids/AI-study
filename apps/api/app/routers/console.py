from __future__ import annotations

import csv
import io
import secrets
import shutil
import string
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import String, cast, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.core.cache import cache
from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import hash_password_async, require_super_admin
from app.models.entities import (
    AIUsageLog,
    AuditLog,
    Bootcamp,
    Campus,
    ClassMember,
    ClassRoom,
    Problem,
    Submission,
    User,
)
from app.schemas.api import (
    CampusCreateRequest,
    CampusUpdateRequest,
    ConsoleBatchImportUsersRequest,
    ConsoleCreateUserRequest,
    ConsoleRenewUserRequest,
    ConsoleResetPasswordRequest,
    ConsoleUpdateUserRequest,
    CopyrightResolveRequest,
)
from app.services.adaptive_engine import invalidate_track_cache, stage_label_for_rating
from app.services.judge_client import judge_client
from app.services.v3_helpers import (
    as_utc,
    compute_days_until_expiry,
    compute_season_expiry,
    ensure_default_campus,
    format_expiry_shanghai,
    invalidate_v3_curriculum_cache,
    is_student_expired,
    normalize_enabled_competitions,
    write_audit_log,
)

router = APIRouter(prefix="/console", tags=["console"])


def _generate_temp_password() -> str:
    alphabet = string.ascii_letters + string.digits
    tail = "".join(secrets.choice(alphabet) for _ in range(6))
    return f"Oi{datetime.now().year}{tail}"


def _serialize_console_user(
    u: User,
    *,
    campus_name: str = "",
    class_names: list[str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    days_left = compute_days_until_expiry(u.expires_at, now=now)
    expired = is_student_expired(u, now=now)
    expiring_soon = bool(
        u.role == "student" and not expired and days_left is not None and 0 <= days_left <= 30
    )
    return {
        "id": u.id,
        "username": u.username,
        "display_name": u.display_name,
        "email": u.email,
        "role": u.role,
        "campus_id": u.campus_id,
        "campus_name": campus_name,
        "enabled_competitions": normalize_enabled_competitions(u.enabled_competitions),
        "assigned_track_code": u.assigned_track_code or u.target_track_code or "oi_csp_j",
        "oi_rating": int(u.oi_rating or 800),
        "stage_label": stage_label_for_rating(int(u.oi_rating or 800)),
        "learning_pace": u.learning_pace or "junior",
        "expires_at": format_expiry_shanghai(u.expires_at),
        "days_until_expiry": days_left,
        "is_expired": expired,
        "is_expiring_soon": expiring_soon,
        "is_active": u.is_active,
        "class_names": class_names or [],
        "created_at": u.created_at.isoformat(),
    }


@router.get("/overview")
async def get_console_overview(
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    since_24h = now - timedelta(hours=24)
    since_7d = now - timedelta(days=7)
    in_30d = now + timedelta(days=30)

    tid = user.tenant_id

    campuses_cnt = int((await db.execute(select(func.count(Campus.id)).where(Campus.tenant_id == tid))).scalar() or 0)
    teachers_cnt = int(
        (await db.execute(select(func.count(User.id)).where(User.tenant_id == tid, User.role.in_(["coach", "content_author"])))).scalar()
        or 0
    )
    students_cnt = int(
        (await db.execute(select(func.count(User.id)).where(User.tenant_id == tid, User.role == "student"))).scalar() or 0
    )
    active_students_cnt = int(
        (
            await db.execute(
                select(func.count(User.id)).where(
                    User.tenant_id == tid,
                    User.role == "student",
                    User.is_active.is_(True),
                    or_(User.expires_at.is_(None), User.expires_at >= now),
                )
            )
        ).scalar()
        or 0
    )
    expiring_30d_cnt = int(
        (
            await db.execute(
                select(func.count(User.id)).where(
                    User.tenant_id == tid,
                    User.role == "student",
                    User.is_active.is_(True),
                    User.expires_at.isnot(None),
                    User.expires_at >= now,
                    User.expires_at <= in_30d,
                )
            )
        ).scalar()
        or 0
    )
    expired_cnt = int(
        (
            await db.execute(
                select(func.count(User.id)).where(
                    User.tenant_id == tid,
                    User.role == "student",
                    User.expires_at.isnot(None),
                    User.expires_at < now,
                )
            )
        ).scalar()
        or 0
    )
    classes_cnt = int((await db.execute(select(func.count(ClassRoom.id)).where(ClassRoom.tenant_id == tid))).scalar() or 0)
    camps_cnt = int(
        (await db.execute(select(func.count(Bootcamp.id)).where(Bootcamp.tenant_id == tid, Bootcamp.status == "active"))).scalar()
        or 0
    )

    total_probs = int((await db.execute(select(func.count(Problem.id)).where(Problem.tenant_id == tid))).scalar() or 0)
    active_clean_probs = int(
        (
            await db.execute(
                select(func.count(Problem.id)).where(
                    Problem.tenant_id == tid,
                    Problem.is_archived.is_(False),
                    Problem.copyright_status == "clean",
                )
            )
        ).scalar()
        or 0
    )
    quarantined_probs = int(
        (
            await db.execute(
                select(func.count(Problem.id)).where(
                    Problem.tenant_id == tid,
                    Problem.is_archived.is_(False),
                    Problem.copyright_status == "review_required",
                )
            )
        ).scalar()
        or 0
    )
    archived_probs = int(
        (await db.execute(select(func.count(Problem.id)).where(Problem.tenant_id == tid, Problem.is_archived.is_(True)))).scalar()
        or 0
    )
    exam_reserved_probs = int(
        (
            await db.execute(
                select(func.count(Problem.id)).where(
                    Problem.tenant_id == tid,
                    Problem.is_archived.is_(False),
                    cast(Problem.usage_pools, String).ilike('%"exam_reserved"%'),
                )
            )
        ).scalar()
        or 0
    )

    total_subs = int((await db.execute(select(func.count(Submission.id)).where(Submission.tenant_id == tid))).scalar() or 0)
    subs_24h = int(
        (
            await db.execute(
                select(func.count(Submission.id)).where(Submission.tenant_id == tid, Submission.created_at >= since_24h)
            )
        ).scalar()
        or 0
    )

    # Expiring within 30d or already expired students (top 15)
    exp_rows = (
        await db.execute(
            select(User)
            .where(
                User.tenant_id == tid,
                User.role == "student",
                User.expires_at.isnot(None),
                User.expires_at <= in_30d,
            )
            .order_by(User.expires_at.asc())
            .limit(15)
        )
    ).scalars().all()
    cids = list({u.campus_id for u in exp_rows if u.campus_id})
    campus_map: dict[str, str] = {}
    if cids:
        campus_map = {
            cid: cname
            for cid, cname in (await db.execute(select(Campus.id, Campus.name).where(Campus.id.in_(cids)))).all()
        }

    # AI usage stats
    tok_7d = int(
        (
            await db.execute(
                select(func.coalesce(func.sum(AIUsageLog.total_tokens), 0)).where(
                    AIUsageLog.tenant_id == tid, AIUsageLog.created_at >= since_7d
                )
            )
        ).scalar()
        or 0
    )
    tok_24h = int(
        (
            await db.execute(
                select(func.coalesce(func.sum(AIUsageLog.total_tokens), 0)).where(
                    AIUsageLog.tenant_id == tid, AIUsageLog.created_at >= since_24h
                )
            )
        ).scalar()
        or 0
    )
    calls_24h = int(
        (
            await db.execute(
                select(func.count(AIUsageLog.id)).where(
                    AIUsageLog.tenant_id == tid, AIUsageLog.created_at >= since_24h
                )
            )
        ).scalar()
        or 0
    )
    by_purpose_rows = (
        await db.execute(
            select(
                AIUsageLog.purpose,
                func.coalesce(func.sum(AIUsageLog.total_tokens), 0),
                func.count(AIUsageLog.id),
            )
            .where(AIUsageLog.tenant_id == tid, AIUsageLog.created_at >= since_7d)
            .group_by(AIUsageLog.purpose)
        )
    ).all()

    # Live system health + disk usage
    db_status = "ok"
    try:
        await db.execute(text("SELECT 1"))
    except Exception:
        db_status = "error"
    redis_status = await cache.health()
    judge_status = await judge_client.health()

    disk_free_gb = 0.0
    disk_total_gb = 0.0
    disk_used_pct = 0.0
    try:
        du = shutil.disk_usage("/")
        disk_total_gb = round(du.total / (1024**3), 1)
        disk_free_gb = round(du.free / (1024**3), 1)
        disk_used_pct = round((du.used / du.total) * 100.0, 1) if du.total else 0.0
    except Exception:
        pass

    recent_logs = (
        await db.execute(
            select(AuditLog)
            .where(AuditLog.tenant_id == tid)
            .order_by(AuditLog.created_at.desc())
            .limit(20)
        )
    ).scalars().all()

    return {
        "counts": {
            "campuses": campuses_cnt,
            "teachers": teachers_cnt,
            "students": students_cnt,
            "active_students": active_students_cnt,
            "expiring_30d": expiring_30d_cnt,
            "expired_students": expired_cnt,
            "classes": classes_cnt,
            "active_bootcamps": camps_cnt,
            "total_problems": total_probs,
            "active_clean_problems": active_clean_probs,
            "quarantined_problems": quarantined_probs,
            "archived_problems": archived_probs,
            "exam_reserved_problems": exam_reserved_probs,
            "total_submissions": total_subs,
            "submissions_24h": subs_24h,
        },
        "expiring_students": [
            _serialize_console_user(u, campus_name=campus_map.get(u.campus_id or "", ""), now=now)
            for u in exp_rows
        ],
        "ai_usage": {
            "total_tokens_7d": tok_7d,
            "total_tokens_24h": tok_24h,
            "calls_24h": calls_24h,
            "by_purpose": [
                {"purpose": p, "tokens": int(t), "calls": int(c)} for p, t, c in by_purpose_rows
            ],
        },
        "system_health": {
            "db": db_status,
            "redis": redis_status,
            "judge": judge_status,
            "disk_free_gb": disk_free_gb,
            "disk_total_gb": disk_total_gb,
            "disk_used_pct": disk_used_pct,
        },
        "recent_audit_logs": [
            {
                "id": lg.id,
                "actor_id": lg.actor_id,
                "actor_username": lg.actor_username,
                "action": lg.action,
                "target_type": lg.target_type,
                "target_id": lg.target_id,
                "detail": lg.detail or {},
                "created_at": lg.created_at.isoformat(),
            }
            for lg in recent_logs
        ],
    }


@router.get("/audit-logs")
async def list_audit_logs(
    action: str | None = Query(default=None),
    actor_username: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=30, ge=1, le=100),
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    filters = [AuditLog.tenant_id == user.tenant_id]
    if action and action.strip():
        filters.append(AuditLog.action.ilike(f"%{action.strip()}%"))
    if actor_username and actor_username.strip():
        filters.append(AuditLog.actor_username.ilike(f"%{actor_username.strip()}%"))

    total = int((await db.execute(select(func.count(AuditLog.id)).where(*filters))).scalar() or 0)
    rows = (
        await db.execute(
            select(AuditLog)
            .where(*filters)
            .order_by(AuditLog.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()
    return {
        "items": [
            {
                "id": lg.id,
                "actor_id": lg.actor_id,
                "actor_username": lg.actor_username,
                "action": lg.action,
                "target_type": lg.target_type,
                "target_id": lg.target_id,
                "detail": lg.detail or {},
                "created_at": lg.created_at.isoformat(),
            }
            for lg in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


# --- Account Center ---
@router.get("/users")
async def list_console_users(
    role: str | None = Query(default=None),
    campus_id: str | None = Query(default=None),
    q: str | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    expiring_within_days: int | None = Query(default=None, ge=1, le=365),
    expired: bool | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    filters = [User.tenant_id == user.tenant_id]
    if role:
        filters.append(User.role == role)
    if campus_id:
        filters.append(User.campus_id == campus_id)
    if is_active is not None:
        filters.append(User.is_active.is_(is_active))
    if q and q.strip():
        like = f"%{q.strip()}%"
        filters.append(or_(User.username.ilike(like), User.display_name.ilike(like), User.email.ilike(like)))
    if expiring_within_days is not None:
        cutoff = now + timedelta(days=expiring_within_days)
        filters.append(User.role == "student")
        filters.append(User.expires_at.isnot(None))
        filters.append(User.expires_at >= now)
        filters.append(User.expires_at <= cutoff)
    if expired is True:
        filters.append(User.role == "student")
        filters.append(User.expires_at.isnot(None))
        filters.append(User.expires_at < now)
    elif expired is False:
        filters.append(or_(User.expires_at.is_(None), User.expires_at >= now))

    total = int((await db.execute(select(func.count(User.id)).where(*filters))).scalar() or 0)
    rows = (
        await db.execute(
            select(User)
            .where(*filters)
            .order_by(User.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()

    uids = [u.id for u in rows]
    cids = list({u.campus_id for u in rows if u.campus_id})
    campus_map: dict[str, str] = {}
    if cids:
        campus_map = {
            cid: cname
            for cid, cname in (await db.execute(select(Campus.id, Campus.name).where(Campus.id.in_(cids)))).all()
        }

    cls_names_map: dict[str, list[str]] = defaultdict(list)
    if uids:
        cm_rows = (
            await db.execute(
                select(ClassMember.user_id, ClassRoom.name)
                .join(ClassRoom, ClassRoom.id == ClassMember.class_id)
                .where(ClassMember.user_id.in_(uids))
            )
        ).all()
        for uid, clname in cm_rows:
            cls_names_map[uid].append(clname)

    # Summary stats
    in_30d = now + timedelta(days=30)
    tid = user.tenant_id
    total_all = int((await db.execute(select(func.count(User.id)).where(User.tenant_id == tid))).scalar() or 0)
    teachers_cnt = int(
        (await db.execute(select(func.count(User.id)).where(User.tenant_id == tid, User.role.in_(["coach", "content_author"])))).scalar()
        or 0
    )
    active_stu_cnt = int(
        (
            await db.execute(
                select(func.count(User.id)).where(
                    User.tenant_id == tid,
                    User.role == "student",
                    User.is_active.is_(True),
                    or_(User.expires_at.is_(None), User.expires_at >= now),
                )
            )
        ).scalar()
        or 0
    )
    expiring_30d_cnt = int(
        (
            await db.execute(
                select(func.count(User.id)).where(
                    User.tenant_id == tid,
                    User.role == "student",
                    User.expires_at.isnot(None),
                    User.expires_at >= now,
                    User.expires_at <= in_30d,
                )
            )
        ).scalar()
        or 0
    )
    expired_cnt = int(
        (
            await db.execute(
                select(func.count(User.id)).where(
                    User.tenant_id == tid,
                    User.role == "student",
                    User.expires_at.isnot(None),
                    User.expires_at < now,
                )
            )
        ).scalar()
        or 0
    )

    return {
        "items": [
            _serialize_console_user(
                u,
                campus_name=campus_map.get(u.campus_id or "", ""),
                class_names=cls_names_map.get(u.id, []),
                now=now,
            )
            for u in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
        "summary": {
            "total_users": total_all,
            "active_students": active_stu_cnt,
            "teachers": teachers_cnt,
            "expiring_30d": expiring_30d_cnt,
            "expired_count": expired_cnt,
        },
    }


@router.post("/users", status_code=201)
async def create_console_user(
    payload: ConsoleCreateUserRequest,
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    uname = payload.username.strip()
    dup = (
        await db.execute(
            select(User).where(User.tenant_id == user.tenant_id, User.username == uname)
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise AppError(409, f"用户名 {uname} 已存在", "CONFLICT")

    campus_id = payload.campus_id
    campus_name = ""
    if campus_id:
        camp = (
            await db.execute(
                select(Campus).where(Campus.id == campus_id, Campus.tenant_id == user.tenant_id)
            )
        ).scalar_one_or_none()
        if camp is None:
            raise AppError(404, "指定的校区不存在", "NOT_FOUND")
        campus_name = camp.name
    else:
        default_camp = await ensure_default_campus(db, user.tenant_id)
        campus_id = default_camp.id
        campus_name = default_camp.name

    expires_at: datetime | None = None
    if payload.expires_at is not None:
        expires_at = as_utc(payload.expires_at)
    elif payload.custom_end_year is not None:
        expires_at = compute_season_expiry(custom_end_year=payload.custom_end_year)
    elif payload.role == "student":
        expires_at = compute_season_expiry(years=payload.season_years or 1)

    assigned_track = (payload.assigned_track_code or "oi_csp_j").strip()
    start_rating = 700 if assigned_track == "oi_cpp_0" else (750 if payload.learning_pace == "primary" else (850 if payload.learning_pace == "junior" else 1100))

    new_u = User(
        tenant_id=user.tenant_id,
        campus_id=campus_id,
        username=uname,
        email=payload.email,
        password_hash=await hash_password_async(payload.password),
        display_name=payload.display_name.strip(),
        role=payload.role,
        target_track_code=assigned_track,
        assigned_track_code=assigned_track,
        enabled_competitions=normalize_enabled_competitions(payload.enabled_competitions),
        expires_at=expires_at,
        learning_pace=payload.learning_pace,
        oi_rating=start_rating,
        impl_rating=start_rating,
        model_rating=start_rating,
        thinking_rating=start_rating,
        opt_rating=start_rating,
        theory_rating=start_rating,
    )
    db.add(new_u)
    await db.flush()

    if payload.class_id:
        cls = (
            await db.execute(
                select(ClassRoom).where(ClassRoom.id == payload.class_id, ClassRoom.tenant_id == user.tenant_id)
            )
        ).scalar_one_or_none()
        if cls is not None:
            db.add(ClassMember(tenant_id=user.tenant_id, class_id=cls.id, user_id=new_u.id))

    await write_audit_log(
        db,
        actor=user,
        action="user.create",
        target_type="user",
        target_id=new_u.id,
        detail={
            "username": new_u.username,
            "role": new_u.role,
            "campus_id": campus_id,
            "enabled_competitions": new_u.enabled_competitions,
            "expires_at": format_expiry_shanghai(new_u.expires_at),
        },
    )
    await db.commit()
    await db.refresh(new_u)
    return _serialize_console_user(new_u, campus_name=campus_name)


@router.patch("/users/{user_id}")
async def update_console_user(
    user_id: str,
    payload: ConsoleUpdateUserRequest,
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    target = (
        await db.execute(
            select(User).where(User.id == user_id, User.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if target is None:
        raise AppError(404, "未找到该账号", "NOT_FOUND")

    if target.id == user.id:
        if payload.is_active is False:
            raise AppError(422, "不能禁用当前登录的总控管理员账号", "VALIDATION_ERROR")
        if payload.role is not None and payload.role != "super_admin":
            raise AppError(422, "不能降级当前登录的总控管理员权限", "VALIDATION_ERROR")

    changes: dict[str, Any] = {}
    if payload.display_name is not None:
        target.display_name = payload.display_name.strip()
        changes["display_name"] = target.display_name
    if "email" in payload.model_fields_set:
        target.email = payload.email
    if payload.role is not None:
        target.role = payload.role
        changes["role"] = target.role
    if payload.campus_id is not None:
        camp = (
            await db.execute(
                select(Campus).where(Campus.id == payload.campus_id, Campus.tenant_id == user.tenant_id)
            )
        ).scalar_one_or_none()
        if camp is None:
            raise AppError(404, "指定校区不存在", "NOT_FOUND")
        target.campus_id = camp.id
        changes["campus_id"] = camp.id
    if payload.enabled_competitions is not None:
        target.enabled_competitions = normalize_enabled_competitions(payload.enabled_competitions)
        changes["enabled_competitions"] = target.enabled_competitions
    if payload.assigned_track_code is not None:
        tc = payload.assigned_track_code.strip()
        target.assigned_track_code = tc
        target.target_track_code = tc
        changes["assigned_track_code"] = tc
    if payload.learning_pace is not None:
        target.learning_pace = payload.learning_pace
    if payload.oi_rating is not None:
        target.oi_rating = payload.oi_rating
    if payload.is_active is not None:
        target.is_active = payload.is_active
        changes["is_active"] = target.is_active
    if "expires_at" in payload.model_fields_set:
        target.expires_at = as_utc(payload.expires_at)
        changes["expires_at"] = format_expiry_shanghai(target.expires_at)
    elif payload.custom_end_year is not None:
        target.expires_at = compute_season_expiry(custom_end_year=payload.custom_end_year)
        changes["expires_at"] = format_expiry_shanghai(target.expires_at)
    elif payload.season_years is not None:
        target.expires_at = compute_season_expiry(years=payload.season_years)
        changes["expires_at"] = format_expiry_shanghai(target.expires_at)
    if payload.new_password:
        target.password_hash = await hash_password_async(payload.new_password)
        changes["password_reset"] = True

    await write_audit_log(
        db,
        actor=user,
        action="user.update",
        target_type="user",
        target_id=target.id,
        detail={"username": target.username, "changes": changes},
    )
    await db.commit()
    await db.refresh(target)
    campus_name = ""
    if target.campus_id:
        campus_name = (
            await db.execute(select(Campus.name).where(Campus.id == target.campus_id))
        ).scalar_one_or_none() or ""
    return _serialize_console_user(target, campus_name=campus_name)


@router.post("/users/{user_id}/renew")
async def renew_console_user(
    user_id: str,
    payload: ConsoleRenewUserRequest,
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    target = (
        await db.execute(
            select(User).where(User.id == user_id, User.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if target is None:
        raise AppError(404, "未找到该账号", "NOT_FOUND")

    old_exp = format_expiry_shanghai(target.expires_at)
    target.expires_at = compute_season_expiry(
        years=payload.season_years,
        base_expires_at=target.expires_at,
        custom_end_year=payload.custom_end_year,
    )
    new_exp = format_expiry_shanghai(target.expires_at)
    await write_audit_log(
        db,
        actor=user,
        action="user.renew",
        target_type="user",
        target_id=target.id,
        detail={
            "username": target.username,
            "season_years": payload.season_years,
            "old_expires_at": old_exp,
            "new_expires_at": new_exp,
        },
    )
    await db.commit()
    await db.refresh(target)
    campus_name = ""
    if target.campus_id:
        campus_name = (
            await db.execute(select(Campus.name).where(Campus.id == target.campus_id))
        ).scalar_one_or_none() or ""
    return _serialize_console_user(target, campus_name=campus_name)


@router.post("/users/{user_id}/reset-password")
async def reset_console_user_password(
    user_id: str,
    payload: ConsoleResetPasswordRequest,
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    target = (
        await db.execute(
            select(User).where(User.id == user_id, User.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if target is None:
        raise AppError(404, "未找到该账号", "NOT_FOUND")

    temp_pwd = (payload.new_password or "").strip() or _generate_temp_password()
    target.password_hash = await hash_password_async(temp_pwd)
    await write_audit_log(
        db,
        actor=user,
        action="user.reset_password",
        target_type="user",
        target_id=target.id,
        detail={"username": target.username},
    )
    await db.commit()
    return {
        "ok": True,
        "user_id": target.id,
        "username": target.username,
        "temporary_password": temp_pwd,
    }


@router.post("/users/batch-import", status_code=201)
async def batch_import_console_users(
    payload: ConsoleBatchImportUsersRequest,
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    parsed_rows: list[tuple[int, dict[str, str]]] = []

    if payload.rows:
        for idx, r in enumerate(payload.rows, start=1):
            parsed_rows.append(
                (
                    idx,
                    {
                        "username": str(r.get("username") or "").strip(),
                        "display_name": str(r.get("display_name") or r.get("name") or "").strip(),
                        "password": str(r.get("password") or "").strip(),
                        "assigned_track_code": str(r.get("assigned_track_code") or "").strip(),
                    },
                )
            )
    elif payload.csv_text:
        reader = csv.reader(io.StringIO(payload.csv_text.strip()))
        for idx, cols in enumerate(reader, start=1):
            clean_cols = [c.strip() for c in cols]
            if not any(clean_cols):
                continue
            # Skip header line if present
            if idx == 1 and clean_cols[0].lower() in ("username", "账号", "用户名"):
                continue
            if len(clean_cols) == 1:
                # Single column: treat as display_name, auto-generate username
                dname = clean_cols[0]
                uname = f"stu_{secrets.token_hex(3)}"
                parsed_rows.append((idx, {"username": uname, "display_name": dname, "password": "", "assigned_track_code": ""}))
            else:
                parsed_rows.append(
                    (
                        idx,
                        {
                            "username": clean_cols[0],
                            "display_name": clean_cols[1] if len(clean_cols) > 1 and clean_cols[1] else clean_cols[0],
                            "password": clean_cols[2] if len(clean_cols) > 2 else "",
                            "assigned_track_code": clean_cols[3] if len(clean_cols) > 3 else "",
                        },
                    )
                )

    if not parsed_rows:
        raise AppError(422, "请提供至少一条学生导入数据", "VALIDATION_ERROR")

    campus_id = payload.campus_id
    if campus_id:
        camp = (
            await db.execute(
                select(Campus).where(Campus.id == campus_id, Campus.tenant_id == user.tenant_id)
            )
        ).scalar_one_or_none()
        if camp is None:
            raise AppError(404, "指定校区不存在", "NOT_FOUND")
    else:
        campus_id = (await ensure_default_campus(db, user.tenant_id)).id

    target_class: ClassRoom | None = None
    if payload.class_id:
        target_class = (
            await db.execute(
                select(ClassRoom).where(ClassRoom.id == payload.class_id, ClassRoom.tenant_id == user.tenant_id)
            )
        ).scalar_one_or_none()

    incoming_unames = [r["username"] for _, r in parsed_rows if r["username"]]
    existing_unames = set(
        (
            await db.execute(
                select(User.username).where(
                    User.tenant_id == user.tenant_id,
                    User.username.in_(incoming_unames),
                )
            )
        ).scalars().all()
    ) if incoming_unames else set()

    exp_dt = compute_season_expiry(
        years=payload.season_years,
        custom_end_year=payload.custom_end_year,
    )
    comps = normalize_enabled_competitions(payload.enabled_competitions)

    created: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    seen_batch: set[str] = set()

    for line_no, item in parsed_rows:
        uname = item["username"]
        dname = item["display_name"] or uname
        if len(uname) < 2:
            skipped.append({"line": line_no, "username": uname, "reason": "用户名长度不足 2 位"})
            continue
        if uname in existing_unames or uname in seen_batch:
            skipped.append({"line": line_no, "username": uname, "reason": "用户名已存在"})
            continue
        seen_batch.add(uname)

        raw_pwd = item["password"] if len(item["password"]) >= 6 else _generate_temp_password()
        tc = item["assigned_track_code"] or payload.assigned_track_code or "oi_csp_j"
        start_r = 700 if tc == "oi_cpp_0" else 850

        new_u = User(
            tenant_id=user.tenant_id,
            campus_id=campus_id,
            username=uname,
            password_hash=await hash_password_async(raw_pwd),
            display_name=dname,
            role="student",
            target_track_code=tc,
            assigned_track_code=tc,
            enabled_competitions=comps,
            expires_at=exp_dt,
            learning_pace=payload.learning_pace,
            oi_rating=start_r,
            impl_rating=start_r,
            model_rating=start_r,
            thinking_rating=start_r,
            opt_rating=start_r,
            theory_rating=start_r,
        )
        db.add(new_u)
        await db.flush()
        if target_class is not None:
            db.add(ClassMember(tenant_id=user.tenant_id, class_id=target_class.id, user_id=new_u.id))

        created.append(
            {
                "id": new_u.id,
                "username": uname,
                "display_name": dname,
                "initial_password": raw_pwd,
                "expires_at": format_expiry_shanghai(exp_dt),
                "assigned_track_code": tc,
            }
        )

    await write_audit_log(
        db,
        actor=user,
        action="user.batch_import",
        target_type="user",
        detail={
            "created_count": len(created),
            "skipped_count": len(skipped),
            "campus_id": campus_id,
            "class_id": payload.class_id,
            "expires_at": format_expiry_shanghai(exp_dt),
        },
    )
    await db.commit()
    return {
        "created_count": len(created),
        "skipped_count": len(skipped),
        "created": created,
        "skipped": skipped,
    }


# --- Campuses CRUD ---
@router.get("/campuses")
async def list_campuses(
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    tid = user.tenant_id
    await ensure_default_campus(db, tid)
    await db.commit()

    campuses = (
        await db.execute(
            select(Campus).where(Campus.tenant_id == tid).order_by(Campus.created_at.asc())
        )
    ).scalars().all()
    cids = [c.id for c in campuses]

    teacher_counts: dict[str, int] = defaultdict(int)
    student_counts: dict[str, int] = defaultdict(int)
    class_counts: dict[str, int] = defaultdict(int)

    if cids:
        u_rows = (
            await db.execute(
                select(User.campus_id, User.role, func.count(User.id))
                .where(User.tenant_id == tid, User.campus_id.in_(cids))
                .group_by(User.campus_id, User.role)
            )
        ).all()
        for cid, role, cnt in u_rows:
            if cid is None:
                continue
            if role == "student":
                student_counts[cid] += int(cnt)
            elif role in ("coach", "content_author"):
                teacher_counts[cid] += int(cnt)

        cl_rows = (
            await db.execute(
                select(ClassRoom.campus_id, func.count(ClassRoom.id))
                .where(ClassRoom.tenant_id == tid, ClassRoom.campus_id.in_(cids))
                .group_by(ClassRoom.campus_id)
            )
        ).all()
        for cid, cnt in cl_rows:
            if cid is not None:
                class_counts[cid] = int(cnt)

    return [
        {
            "id": c.id,
            "name": c.name,
            "code": c.code,
            "address": c.address,
            "is_active": c.is_active,
            "teacher_count": teacher_counts.get(c.id, 0),
            "student_count": student_counts.get(c.id, 0),
            "class_count": class_counts.get(c.id, 0),
            "created_at": c.created_at.isoformat(),
        }
        for c in campuses
    ]


@router.post("/campuses", status_code=201)
async def create_campus(
    payload: CampusCreateRequest,
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    code = payload.code.strip().lower()
    dup = (
        await db.execute(
            select(Campus).where(Campus.tenant_id == user.tenant_id, Campus.code == code)
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise AppError(409, f"校区代码 {code} 已存在", "CONFLICT")

    campus = Campus(
        tenant_id=user.tenant_id,
        name=payload.name.strip(),
        code=code,
        address=payload.address.strip(),
        is_active=payload.is_active,
    )
    db.add(campus)
    await db.flush()
    await write_audit_log(
        db,
        actor=user,
        action="campus.create",
        target_type="campus",
        target_id=campus.id,
        detail={"name": campus.name, "code": campus.code},
    )
    await db.commit()
    await db.refresh(campus)
    return {
        "id": campus.id,
        "name": campus.name,
        "code": campus.code,
        "address": campus.address,
        "is_active": campus.is_active,
        "teacher_count": 0,
        "student_count": 0,
        "class_count": 0,
        "created_at": campus.created_at.isoformat(),
    }


@router.patch("/campuses/{campus_id}")
async def update_campus(
    campus_id: str,
    payload: CampusUpdateRequest,
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    campus = (
        await db.execute(
            select(Campus).where(Campus.id == campus_id, Campus.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if campus is None:
        raise AppError(404, "未找到该校区", "NOT_FOUND")

    data = payload.model_dump(exclude_none=True)
    for k, v in data.items():
        setattr(campus, k, v.strip() if isinstance(v, str) else v)

    await write_audit_log(
        db,
        actor=user,
        action="campus.update",
        target_type="campus",
        target_id=campus.id,
        detail={"changes": data},
    )
    await db.commit()
    await db.refresh(campus)
    return {
        "id": campus.id,
        "name": campus.name,
        "code": campus.code,
        "address": campus.address,
        "is_active": campus.is_active,
        "created_at": campus.created_at.isoformat(),
    }


# --- Copyright Review Queue (232 AcWing Quarantined Items) ---
@router.get("/copyright-queue")
async def get_copyright_queue(
    status: str = Query(default="review_required", pattern="^(review_required|archived|all)$"),
    q: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    tid = user.tenant_id
    filters = [Problem.tenant_id == tid]
    if status == "review_required":
        filters.append(Problem.copyright_status == "review_required")
        filters.append(Problem.is_archived.is_(False))
    elif status == "archived":
        filters.append(Problem.is_archived.is_(True))
    else:
        filters.append(or_(Problem.copyright_status == "review_required", Problem.is_archived.is_(True)))

    if q and q.strip():
        like = f"%{q.strip()}%"
        filters.append(or_(Problem.title.ilike(like), Problem.pid.ilike(like), Problem.slug.ilike(like)))

    total = int((await db.execute(select(func.count(Problem.id)).where(*filters))).scalar() or 0)
    rows = (
        await db.execute(
            select(Problem)
            .options(joinedload(Problem.node))
            .where(*filters)
            .order_by(Problem.updated_at.desc(), Problem.pid.asc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()

    rr_cnt = int(
        (
            await db.execute(
                select(func.count(Problem.id)).where(
                    Problem.tenant_id == tid,
                    Problem.copyright_status == "review_required",
                    Problem.is_archived.is_(False),
                )
            )
        ).scalar()
        or 0
    )
    arch_cnt = int(
        (
            await db.execute(
                select(func.count(Problem.id)).where(Problem.tenant_id == tid, Problem.is_archived.is_(True))
            )
        ).scalar()
        or 0
    )
    ex_res_cnt = int(
        (
            await db.execute(
                select(func.count(Problem.id)).where(
                    Problem.tenant_id == tid,
                    Problem.is_archived.is_(False),
                    cast(Problem.usage_pools, String).ilike('%"exam_reserved"%'),
                )
            )
        ).scalar()
        or 0
    )
    clean_cnt = int(
        (
            await db.execute(
                select(func.count(Problem.id)).where(
                    Problem.tenant_id == tid,
                    Problem.is_archived.is_(False),
                    Problem.copyright_status == "clean",
                )
            )
        ).scalar()
        or 0
    )

    return {
        "items": [
            {
                "id": p.id,
                "pid": p.pid,
                "slug": p.slug,
                "title": p.title,
                "source_series": p.source_series,
                "quality_tier": p.quality_tier,
                "difficulty_rating": int(p.difficulty_rating or 1000),
                "copyright_status": p.copyright_status,
                "is_archived": bool(p.is_archived),
                "node_id": p.node_id,
                "node_title": p.node.title if p.node else "",
                "tags": p.tags or [],
            }
            for p in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
        "summary": {
            "review_required_count": rr_cnt,
            "archived_count": arch_cnt,
            "exam_reserved_count": ex_res_cnt,
            "clean_active_count": clean_cnt,
        },
    }


@router.post("/copyright-queue/{problem_id}/resolve")
async def resolve_copyright_item(
    problem_id: str,
    payload: CopyrightResolveRequest,
    user: User = Depends(require_super_admin),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    prob = (
        await db.execute(
            select(Problem).where(Problem.id == problem_id, Problem.tenant_id == user.tenant_id)
        )
    ).scalar_one_or_none()
    if prob is None:
        raise AppError(404, "未找到该题目", "NOT_FOUND")

    if payload.action == "archive":
        prob.is_archived = True
        prob.copyright_status = "review_required"
    elif payload.action == "approve_clean":
        prob.copyright_status = "clean"
        prob.is_archived = False
    elif payload.action == "keep_quarantined":
        prob.copyright_status = "review_required"
        prob.is_archived = False

    await write_audit_log(
        db,
        actor=user,
        action="copyright.resolve",
        target_type="problem",
        target_id=prob.id,
        detail={
            "slug": prob.slug,
            "title": prob.title,
            "resolution": payload.action,
            "note": payload.note,
        },
    )
    await db.commit()
    await cache.delete(f"problem_meta:{user.tenant_id}:{prob.id}")
    await invalidate_track_cache(user.tenant_id)
    await invalidate_v3_curriculum_cache(user.tenant_id)
    return {
        "ok": True,
        "problem_id": prob.id,
        "copyright_status": prob.copyright_status,
        "is_archived": prob.is_archived,
    }
