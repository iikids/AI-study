from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import (
    create_access_token,
    get_current_user,
    hash_password_async,
    verify_password_async,
)
from app.models.entities import Bootcamp, BootcampMember, Campus, Tenant, User
from app.schemas.api import (
    AuthResponse,
    LoginRequest,
    RegisterRequest,
    UserProfile,
    UserUpdateRequest,
)
from app.services.adaptive_engine import stage_label_for_rating
from app.services.ai_gateway import is_user_exam_locked
from app.services.v3_helpers import (
    compute_days_until_expiry,
    compute_season_expiry,
    default_portal_for_role,
    ensure_default_campus,
    format_expiry_shanghai,
    is_student_expired,
    normalize_enabled_competitions,
)

router = APIRouter(prefix="/auth", tags=["auth"])


async def _serialize_user(db: AsyncSession, user: User) -> UserProfile:
    locked, lock_info = await is_user_exam_locked(db, user)
    active_camp_id = (
        await db.execute(
            select(Bootcamp.id)
            .join(BootcampMember, BootcampMember.bootcamp_id == Bootcamp.id)
            .where(
                BootcampMember.user_id == user.id,
                Bootcamp.tenant_id == user.tenant_id,
                Bootcamp.status == "active",
            )
            .order_by(Bootcamp.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    campus_name: str | None = None
    if user.campus_id:
        campus_name = (
            await db.execute(select(Campus.name).where(Campus.id == user.campus_id))
        ).scalar_one_or_none()

    assigned_track = user.assigned_track_code or user.target_track_code or "oi_csp_j"
    enabled_comps = normalize_enabled_competitions(user.enabled_competitions)
    return UserProfile(
        id=user.id,
        tenant_id=user.tenant_id,
        username=user.username,
        display_name=user.display_name,
        role=user.role,
        email=user.email,
        target_track_code=user.target_track_code or assigned_track,
        assigned_track_code=assigned_track,
        exam_target_date=user.exam_target_date,
        active_exam_attempt_id=lock_info["attempt_id"] if locked and lock_info else None,
        oi_rating=int(user.oi_rating or 800),
        impl_rating=int(user.impl_rating or 800),
        model_rating=int(user.model_rating or 800),
        thinking_rating=int(user.thinking_rating or 800),
        opt_rating=int(user.opt_rating or 800),
        theory_rating=int(user.theory_rating or 800),
        learning_pace=user.learning_pace or "junior",
        study_mode=user.study_mode or "foundation",
        sprint_target_tier=user.sprint_target_tier or "T1_T2",
        stage_label=stage_label_for_rating(int(user.oi_rating or 800)),
        active_bootcamp_id=active_camp_id,
        campus_id=user.campus_id,
        campus_name=campus_name,
        enabled_competitions=enabled_comps,
        expires_at=format_expiry_shanghai(user.expires_at),
        days_until_expiry=compute_days_until_expiry(user.expires_at),
        default_portal=default_portal_for_role(user.role),
    )


@router.post("/login", response_model=AuthResponse)
async def login(payload: LoginRequest, db: AsyncSession = Depends(get_db)) -> AuthResponse:
    user = (
        await db.execute(
            select(User).where(User.username == payload.username.strip(), User.is_active.is_(True))
        )
    ).scalar_one_or_none()
    if user is None or not await verify_password_async(payload.password, user.password_hash):
        raise AppError(401, "用户名或密码错误", "UNAUTHORIZED")

    if is_student_expired(user):
        raise AppError(
            403,
            "ACCOUNT_EXPIRED",
            "ACCOUNT_EXPIRED",
            extra={
                "expires_at": format_expiry_shanghai(user.expires_at),
                "message": "账号赛年有效期已到期，请联系老师续期",
            },
        )

    token, expires_in = create_access_token(user)
    return AuthResponse(
        access_token=token,
        expires_in=expires_in,
        user=await _serialize_user(db, user),
    )


@router.post("/register", response_model=AuthResponse)
async def register(payload: RegisterRequest, db: AsyncSession = Depends(get_db)) -> AuthResponse:
    tenant = (await db.execute(select(Tenant).order_by(Tenant.created_at.asc()).limit(1))).scalar_one_or_none()
    if tenant is None:
        tenant = Tenant(slug="default", name="智竞学堂默认机构")
        db.add(tenant)
        await db.flush()

    campus = await ensure_default_campus(db, tenant.id)

    existing = (
        await db.execute(
            select(User).where(User.tenant_id == tenant.id, User.username == payload.username.strip())
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise AppError(409, "该用户名已被注册", "CONFLICT")

    start_rating = 700 if payload.learning_pace == "primary" else (850 if payload.learning_pace == "junior" else 1050)
    user = User(
        tenant_id=tenant.id,
        campus_id=campus.id,
        username=payload.username.strip(),
        email=payload.email,
        password_hash=await hash_password_async(payload.password),
        display_name=payload.display_name.strip(),
        role="student",
        target_track_code="oi_csp_j",
        assigned_track_code="oi_csp_j",
        enabled_competitions=["oi"],
        expires_at=compute_season_expiry(1),
        learning_pace=payload.learning_pace,
        oi_rating=start_rating,
        impl_rating=start_rating,
        model_rating=start_rating,
        thinking_rating=start_rating,
        opt_rating=start_rating,
        theory_rating=start_rating,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    token, expires_in = create_access_token(user)
    return AuthResponse(
        access_token=token,
        expires_in=expires_in,
        user=await _serialize_user(db, user),
    )


@router.get("/me", response_model=UserProfile)
async def get_me(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserProfile:
    return await _serialize_user(db, user)


@router.patch("/me", response_model=UserProfile)
async def update_me(
    payload: UserUpdateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> UserProfile:
    if payload.display_name is not None:
        user.display_name = payload.display_name.strip()
    if payload.target_track_code is not None:
        user.target_track_code = payload.target_track_code.strip()
    if "exam_target_date" in payload.model_fields_set:
        user.exam_target_date = payload.exam_target_date
    if payload.learning_pace is not None:
        user.learning_pace = payload.learning_pace
    if payload.study_mode is not None:
        user.study_mode = payload.study_mode
    if payload.sprint_target_tier is not None:
        user.sprint_target_tier = payload.sprint_target_tier
    await db.commit()
    await db.refresh(user)
    return await _serialize_user(db, user)
