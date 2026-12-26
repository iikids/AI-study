from __future__ import annotations

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError


class AppError(Exception):
    def __init__(
        self,
        status_code: int,
        detail: str,
        code: str = "ERROR",
        extra: dict[str, object] | None = None,
    ):
        self.status_code = status_code
        self.detail = detail
        self.code = code
        self.extra = extra or {}
        super().__init__(detail)


async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    body: dict[str, object] = {"detail": exc.detail, "code": exc.code}
    if exc.extra:
        body.update(exc.extra)
    return JSONResponse(
        status_code=exc.status_code,
        content=body,
    )


async def integrity_error_handler(_: Request, __: IntegrityError) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        content={"detail": "数据已存在或违反唯一性约束", "code": "CONFLICT"},
    )


async def http_exception_handler(_: Request, exc: HTTPException) -> JSONResponse:
    code_map = {
        401: "UNAUTHORIZED",
        403: "FORBIDDEN",
        404: "NOT_FOUND",
        409: "CONFLICT",
        422: "VALIDATION_ERROR",
        429: "QUOTA_EXCEEDED",
        503: "SERVICE_UNAVAILABLE",
    }
    detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
    code = code_map.get(exc.status_code, "HTTP_ERROR")
    if isinstance(exc.detail, dict):
        detail = exc.detail.get("detail", str(exc.detail))
        code = exc.detail.get("code", code)
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": detail, "code": code},
    )
