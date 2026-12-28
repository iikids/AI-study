"""V5.2 Learn Module Upgrade: Rich Slides JSON, Vibe Script/Audio, Exam Value Meta & Drill Tiers.

Revision ID: 0005_v5_learn_upgrade
Revises: 0004_v4_smart_exams_examples
Create Date: 2026-12-28 15:10:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0005_v5_learn_upgrade"
down_revision = "0004_v4_smart_exams_examples"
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

    # 1. Additive V5.2 columns on lessons (100% PG16-safe plain literals / nullable JSONB)
    if "lessons" in tables:
        _add_column_if_missing(insp, "lessons", sa.Column("slides_json", json_t, nullable=True))
        _add_column_if_missing(insp, "lessons", sa.Column("vibe_script_json", json_t, nullable=True))
        _add_column_if_missing(insp, "lessons", sa.Column("vibe_audio_url", sa.String(500), nullable=True))
        _add_column_if_missing(
            insp,
            "lessons",
            sa.Column("vibe_duration_ms", sa.Integer(), nullable=False, server_default="0"),
        )
        _add_column_if_missing(insp, "lessons", sa.Column("exam_value_meta", json_t, nullable=True))

    # 2. Additive V5.2 drill_tier + sort_order on problem_knowledge_nodes
    if "problem_knowledge_nodes" in tables:
        _add_column_if_missing(
            insp,
            "problem_knowledge_nodes",
            sa.Column("drill_tier", sa.String(32), nullable=True),
        )
        _add_column_if_missing(
            insp,
            "problem_knowledge_nodes",
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        )
        _create_index_if_missing(
            insp,
            "ix_pkn_tenant_node_role_sort",
            "problem_knowledge_nodes",
            ["tenant_id", "node_id", "role", "sort_order"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    tables = set(insp.get_table_names())

    if "problem_knowledge_nodes" in tables:
        existing_idx = {idx["name"] for idx in insp.get_indexes("problem_knowledge_nodes")}
        if "ix_pkn_tenant_node_role_sort" in existing_idx:
            op.drop_index("ix_pkn_tenant_node_role_sort", table_name="problem_knowledge_nodes")
        existing_cols = {c["name"] for c in insp.get_columns("problem_knowledge_nodes")}
        for col_name in ("sort_order", "drill_tier"):
            if col_name in existing_cols:
                op.drop_column("problem_knowledge_nodes", col_name)

    if "lessons" in tables:
        existing_cols = {c["name"] for c in insp.get_columns("lessons")}
        for col_name in (
            "exam_value_meta",
            "vibe_duration_ms",
            "vibe_audio_url",
            "vibe_script_json",
            "slides_json",
        ):
            if col_name in existing_cols:
                op.drop_column("lessons", col_name)
