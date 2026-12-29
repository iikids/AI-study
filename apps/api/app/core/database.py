from __future__ import annotations

from collections.abc import AsyncIterator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings


class Base(DeclarativeBase):
    pass


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def build_engine(database_url: str | None = None) -> AsyncEngine:
    settings = get_settings()
    url = database_url or settings.DATABASE_URL
    if url.startswith("sqlite"):
        kwargs: dict = {"echo": settings.DEBUG, "future": True}
        if ":memory:" in url:
            kwargs["poolclass"] = StaticPool
            kwargs["connect_args"] = {"check_same_thread": False}
        return create_async_engine(url, **kwargs)
    return create_async_engine(
        url,
        echo=settings.DEBUG,
        pool_size=settings.DB_POOL_SIZE,
        max_overflow=settings.DB_MAX_OVERFLOW,
        pool_pre_ping=True,
        pool_recycle=1800,
    )


def get_engine() -> AsyncEngine:
    global _engine
    if _engine is None:
        _engine = build_engine()
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    global _session_factory
    if _session_factory is None:
        _session_factory = async_sessionmaker(
            bind=get_engine(),
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return _session_factory


def reset_engine(database_url: str | None = None) -> AsyncEngine:
    global _engine, _session_factory
    _engine = build_engine(database_url)
    _session_factory = async_sessionmaker(
        bind=_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    return _engine


async def close_engine() -> None:
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None


async def ensure_v7_schema_columns(engine: AsyncEngine | None = None) -> None:
    """Idempotently add V7 audit columns to `problems` on both PostgreSQL and SQLite."""
    eng = engine or get_engine()
    dialect = eng.dialect.name
    async with eng.begin() as conn:
        if dialect == "postgresql":
            await conn.execute(
                text(
                    "ALTER TABLE problems "
                    "ADD COLUMN IF NOT EXISTS audit_status VARCHAR(24) NOT NULL DEFAULT 'unreviewed'"
                )
            )
            await conn.execute(
                text("ALTER TABLE problems ADD COLUMN IF NOT EXISTS audit_notes TEXT")
            )
            await conn.execute(
                text("ALTER TABLE problems ADD COLUMN IF NOT EXISTS audited_at TIMESTAMPTZ")
            )
            await conn.execute(
                text("ALTER TABLE problems ADD COLUMN IF NOT EXISTS audited_by VARCHAR(100)")
            )
            await conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_problems_audit_status ON problems (audit_status)"
                )
            )
            await conn.execute(
                text(
                    "ALTER TABLE problem_solutions "
                    "ALTER COLUMN approach_name TYPE VARCHAR(256), "
                    "ALTER COLUMN time_complexity TYPE VARCHAR(256), "
                    "ALTER COLUMN space_complexity TYPE VARCHAR(256)"
                )
            )
        elif dialect == "sqlite":
            cols = {
                row[1]
                for row in (await conn.execute(text("PRAGMA table_info(problems)"))).fetchall()
            }
            if cols:
                if "audit_status" not in cols:
                    await conn.execute(
                        text(
                            "ALTER TABLE problems ADD COLUMN audit_status VARCHAR(24) NOT NULL DEFAULT 'unreviewed'"
                        )
                    )
                if "audit_notes" not in cols:
                    await conn.execute(text("ALTER TABLE problems ADD COLUMN audit_notes TEXT"))
                if "audited_at" not in cols:
                    await conn.execute(text("ALTER TABLE problems ADD COLUMN audited_at DATETIME"))
                if "audited_by" not in cols:
                    await conn.execute(
                        text("ALTER TABLE problems ADD COLUMN audited_by VARCHAR(100)")
                    )


async def get_db() -> AsyncIterator[AsyncSession]:
    factory = get_session_factory()
    async with factory() as session:
        yield session
