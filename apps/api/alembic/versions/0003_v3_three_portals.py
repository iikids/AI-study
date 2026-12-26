"""V3 Three-Portal Architecture, Campuses, Season Expiry, Mixed Diagnostic & Audit Logs.

Revision ID: 0003_v3_three_portals
Revises: 0002_v2_closed_loop
Create Date: 2026-12-26 14:15:00
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from app.core.database import Base
import app.models  # noqa: F401

revision = "0003_v3_three_portals"
down_revision = "0002_v2_closed_loop"
branch_labels = None
depends_on = None


def _json_type(dialect_name: str):
    return postgresql.JSONB() if dialect_name == "postgresql" else sa.JSON()


def _add_column_if_missing(insp, table: str, col: sa.Column) -> None:
    existing = {c["name"] for c in insp.get_columns(table)}
    if col.name not in existing:
        op.add_column(table, col)


def _create_index_if_missing(insp, index_name: str, table: str, columns: list[str]) -> None:
    existing = {idx["name"] for idx in insp.get_indexes(table)}
    if index_name not in existing:
        op.create_index(index_name, table, columns)


def upgrade() -> None:
    bind = op.get_bind()
    dialect = bind.dialect.name
    json_t = _json_type(dialect)
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    # 1. Create any newly introduced V3 tables cleanly (idempotent)
    Base.metadata.create_all(bind=bind, checkfirst=True)

    # Refresh inspector after create_all
    insp = sa.inspect(bind)

    # 2. Additive columns on existing V2 tables (100% safe for live 5,814-problem PG16 DB)
    if "users" in tables:
        _add_column_if_missing(insp, "users", sa.Column("campus_id", sa.String(36), nullable=True))
        _add_column_if_missing(
            insp,
            "users",
            sa.Column("enabled_competitions", json_t, nullable=False, server_default='["oi"]'),
        )
        _add_column_if_missing(insp, "users", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))
        _add_column_if_missing(
            insp,
            "users",
            sa.Column("assigned_track_code", sa.String(64), nullable=False, server_default="oi_csp_j"),
        )
        _create_index_if_missing(insp, "ix_users_tenant_campus", "users", ["tenant_id", "campus_id"])
        _create_index_if_missing(insp, "ix_users_tenant_expires", "users", ["tenant_id", "role", "expires_at"])

        # Backfill assigned_track_code from target_track_code when present
        op.execute(
            sa.text(
                """
                UPDATE users
                SET assigned_track_code = target_track_code
                WHERE target_track_code IS NOT NULL AND target_track_code != ''
                """
            )
        )

    if "classes" in tables:
        _add_column_if_missing(insp, "classes", sa.Column("campus_id", sa.String(36), nullable=True))
        _create_index_if_missing(insp, "ix_classes_tenant_campus", "classes", ["tenant_id", "campus_id"])

    if "bootcamps" in tables:
        _add_column_if_missing(insp, "bootcamps", sa.Column("campus_id", sa.String(36), nullable=True))
        _create_index_if_missing(insp, "ix_bootcamps_tenant_campus", "bootcamps", ["tenant_id", "campus_id"])

    if "problems" in tables:
        _add_column_if_missing(
            insp,
            "problems",
            sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        )
        _create_index_if_missing(
            insp,
            "ix_problems_tenant_archived",
            "problems",
            ["tenant_id", "is_archived", "copyright_status"],
        )

    # 3. Ensure every existing tenant has a default campus "总校区" (code="main") and backfill campus_id
    tenant_rows = bind.execute(sa.text("SELECT id FROM tenants")).fetchall()
    now_utc = datetime.now(timezone.utc)
    for (tid,) in tenant_rows:
        existing_campus = bind.execute(
            sa.text("SELECT id FROM campuses WHERE tenant_id = :tid AND code = 'main' LIMIT 1"),
            {"tid": tid},
        ).fetchone()
        if existing_campus is None:
            cid = str(uuid.uuid4())
            bind.execute(
                sa.text(
                    """
                    INSERT INTO campuses (id, tenant_id, name, code, address, is_active, created_at)
                    VALUES (:id, :tid, :name, 'main', '', true, :created_at)
                    """
                ),
                {"id": cid, "tid": tid, "name": "总校区", "created_at": now_utc},
            )
        else:
            cid = existing_campus[0]

        for tbl in ("users", "classes", "bootcamps"):
            bind.execute(
                sa.text(f"UPDATE {tbl} SET campus_id = :cid WHERE tenant_id = :tid AND campus_id IS NULL"),
                {"cid": cid, "tid": tid},
            )


def downgrade() -> None:
    for tbl in (
        "audit_logs",
        "diagnostic_sessions",
        "parent_report_tokens",
        "campuses",
    ):
        op.drop_table(tbl)
