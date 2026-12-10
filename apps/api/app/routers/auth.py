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
from app.models.entities import Tenant, User
from app.schemas.api import (
    AuthResponse,
    LoginRequest,
    RegisterRequest,
    UserProfile,
    UserUpdateRequest,
)
from app.services.ai_gateway import is_user_exam_locked

router = APIRouter(prefix="/auth", tags=["auth"])


async def _serialize_user(db: AsyncSession, user: User) -> UserProfile:
    locked, lock_info = await is_user_exam_locked(db, user)
    return UserProfile(
        id=user.id,
        tenant_id=user.tenant_id,
        username=user.username,
        display_name=user.display_name,
        role=user.role,
        email=user.email,
        target_track_code=user.target_track_code,
        exam_target_date=user.exam_target_date,
        active_exam_attempt_id=lock_info["attempt_id"] if locked and lock_info else None,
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

    existing = (
        await db.execute(
            select(User).where(User.tenant_id == tenant.id, User.username == payload.username.strip())
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise AppError(409, "该用户名已被注册", "CONFLICT")

    user = User(
        tenant_id=tenant.id,
        username=payload.username.strip(),
        email=payload.email,
        password_hash=await hash_password_async(payload.password),
        display_name=payload.display_name.strip(),
        role="student",
        target_track_code="oi_csp_j",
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
    await db.commit()
    await db.refresh(user)
    return await _serialize_user(db, user)
