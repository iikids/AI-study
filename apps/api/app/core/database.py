from __future__ import annotations

from collections.abc import AsyncIterator
from sqlalchemy import inspect, text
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
            # Most installations already have these columns. Avoid an exclusive table
            # lock on every worker restart, and never shorten a site's wider fields.
            def columns(sync):
                schema = inspect(sync)
                tables = set(schema.get_table_names())
                audit = {c["name"] for c in schema.get_columns("problems")}
                lengths = {c["name"]: getattr(c["type"], "length", None)
                           for c in schema.get_columns("problem_solutions")}
                indexes = {i["name"] for i in schema.get_indexes("problems")}
                plan_cols = {c["name"] for c in schema.get_columns("student_plans")} if "student_plans" in tables else set()
                cq_cols = {c["name"] for c in schema.get_columns("class_questions")} if "class_questions" in tables else set()
                return tables, audit, lengths, indexes, plan_cols, cq_cols

            tables, present, lengths, indexes, plan_cols, cq_cols = await conn.run_sync(columns)
            await conn.execute(text("SET LOCAL lock_timeout = '5s'"))
            for name, spec in (
                ("audit_status", "VARCHAR(24) NOT NULL DEFAULT 'unreviewed'"),
                ("audit_notes", "TEXT"), ("audited_at", "TIMESTAMPTZ"), ("audited_by", "VARCHAR(100)"),
            ):
                if name not in present:
                    await conn.execute(text(f"ALTER TABLE problems ADD COLUMN IF NOT EXISTS {name} {spec}"))
            if "ix_problems_audit_status" not in indexes:
                await conn.execute(text(
                    "CREATE INDEX IF NOT EXISTS ix_problems_audit_status ON problems (audit_status)"
                ))
            for name in ("approach_name", "time_complexity", "space_complexity"):
                if name not in lengths:
                    raise RuntimeError(f"Missing problem_solutions.{name}")
                if lengths[name] is not None and lengths[name] < 256:
                    await conn.execute(text(
                        f"ALTER TABLE problem_solutions ALTER COLUMN {name} TYPE VARCHAR(256)"
                    ))
            if "student_plans" in tables and "profile_meta" not in plan_cols:
                await conn.execute(text(
                    "ALTER TABLE student_plans ADD COLUMN IF NOT EXISTS profile_meta JSONB NOT NULL DEFAULT '{}'::jsonb"
                ))
            if "class_questions" in tables and "diagnostic_context" not in cq_cols:
                await conn.execute(text(
                    "ALTER TABLE class_questions ADD COLUMN IF NOT EXISTS diagnostic_context JSONB"
                ))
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
            plan_cols = {
                row[1]
                for row in (await conn.execute(text("PRAGMA table_info(student_plans)"))).fetchall()
            }
            if plan_cols and "profile_meta" not in plan_cols:
                await conn.execute(
                    text("ALTER TABLE student_plans ADD COLUMN profile_meta JSON NOT NULL DEFAULT '{}'")
                )
            cq_cols = {
                row[1]
                for row in (await conn.execute(text("PRAGMA table_info(class_questions)"))).fetchall()
            }
            if cq_cols and "diagnostic_context" not in cq_cols:
                await conn.execute(
                    text("ALTER TABLE class_questions ADD COLUMN diagnostic_context JSON")
                )


async def get_db() -> AsyncIterator[AsyncSession]:
    factory = get_session_factory()
    async with factory() as session:
        yield session
