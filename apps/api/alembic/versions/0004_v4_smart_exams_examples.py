"""V4 Smart Exams, Learn-by-Doing Example Attempts & Keyboard Dojo schema upgrade.

Revision ID: 0004_v4_smart_exams_examples
Revises: 0003_v3_three_portals
Create Date: 2026-12-26 15:20:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from app.core.database import Base
import app.models  # noqa: F401

revision = "0004_v4_smart_exams_examples"
down_revision = "0003_v3_three_portals"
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

    # 1. Create any newly introduced V4 tables cleanly (example_attempts, keyboard_progress)
    Base.metadata.create_all(bind=bind, checkfirst=True)
    insp = sa.inspect(bind)

    # 2. Additive columns on existing exams table (100% PG16-safe plain string defaults!)
    if "exams" in tables:
        _add_column_if_missing(
            insp,
            "exams",
            sa.Column("source_type", sa.String(24), nullable=False, server_default="template"),
        )
        _add_column_if_missing(
            insp,
            "exams",
            sa.Column("exam_level", sa.String(32), nullable=True),
        )
        _add_column_if_missing(
            insp,
            "exams",
            sa.Column("status", sa.String(24), nullable=False, server_default="published"),
        )
        _add_column_if_missing(
            insp,
            "exams",
            sa.Column("owner_student_id", sa.String(36), nullable=True),
        )
        _add_column_if_missing(
            insp,
            "exams",
            sa.Column("target_class_id", sa.String(36), nullable=True),
        )
        _add_column_if_missing(
            insp,
            "exams",
            sa.Column("target_bootcamp_id", sa.String(36), nullable=True),
        )
        _add_column_if_missing(
            insp,
            "exams",
            sa.Column("target_student_ids", json_t, nullable=False, server_default="[]"),
        )
        _add_column_if_missing(
            insp,
            "exams",
            sa.Column("paper_blueprint", json_t, nullable=False, server_default="[]"),
        )
        _create_index_if_missing(
            insp,
            "ix_exams_tenant_source_status",
            "exams",
            ["tenant_id", "source_type", "status"],
        )
        _create_index_if_missing(
            insp,
            "ix_exams_tenant_owner",
            "exams",
            ["tenant_id", "owner_student_id"],
        )
        _create_index_if_missing(
            insp,
            "ix_exams_tenant_level",
            "exams",
            ["tenant_id", "exam_level"],
        )


def downgrade() -> None:
    for tbl in ("keyboard_progress", "example_attempts"):
        op.drop_table(tbl)
