from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Iterable

import bcrypt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import AppError
from app.models.entities import User

bearer_scheme = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    raw = password.encode("utf-8")
    return bcrypt.hashpw(raw, bcrypt.gensalt(rounds=10)).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except Exception:
        return False


async def hash_password_async(password: str) -> str:
    return await asyncio.to_thread(hash_password, password)


async def verify_password_async(password: str, password_hash: str) -> bool:
    return await asyncio.to_thread(verify_password, password, password_hash)


def create_access_token(user: User) -> tuple[str, int]:
    settings = get_settings()
    expires_in = settings.effective_jwt_expire_seconds
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user.id,
        "tid": user.tenant_id,
        "role": user.role,
        "usr": user.username,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=expires_in)).timestamp()),
    }
    token = jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)
    return token, expires_in


def decode_access_token(token: str) -> dict:
    settings = get_settings()
    try:
        return jwt.decode(token, settings.JWT_SECRET, algorithms=[settings.JWT_ALGORITHM])
    except JWTError as exc:
        raise AppError(401, "登录凭证无效或已过期", "UNAUTHORIZED") from exc


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    if credentials is None or not credentials.credentials:
        raise AppError(401, "请先登录", "UNAUTHORIZED")
    payload = decode_access_token(credentials.credentials)
    user_id = payload.get("sub")
    if not user_id:
        raise AppError(401, "无效的登录凭证", "UNAUTHORIZED")

    result = await db.execute(select(User).where(User.id == user_id, User.is_active.is_(True)))
    user = result.scalar_one_or_none()
    if user is None:
        raise AppError(401, "用户不存在或已禁用", "UNAUTHORIZED")

    from app.services.v3_helpers import format_expiry_shanghai, is_student_expired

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
    return user


def require_roles(allowed_roles: Iterable[str]):
    allowed = set(allowed_roles)

    async def _guard(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise AppError(403, "无权限访问该功能", "FORBIDDEN")
        return user

    return _guard


require_coach = require_roles({"coach", "content_author", "super_admin"})
require_author = require_roles({"content_author", "super_admin"})
require_super_admin = require_roles({"super_admin"})
