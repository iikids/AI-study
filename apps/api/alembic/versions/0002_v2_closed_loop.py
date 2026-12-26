"""V2 Closed-Loop OI Curriculum, Multi-Solution, Authoring & Bootcamp schema upgrade.

Revision ID: 0002_v2_closed_loop
Revises: 0001_initial_schema
Create Date: 2026-12-26 12:30:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from app.core.database import Base
import app.models  # noqa: F401

revision = "0002_v2_closed_loop"
down_revision = "0001_initial_schema"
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

    # 1. Create any newly introduced V2 tables cleanly (idempotent)
    Base.metadata.create_all(bind=bind, checkfirst=True)

    # 2. Additive columns on existing V1 tables (safe for live 47.103.86.6 PostgreSQL DB)
    if "users" in tables:
        _add_column_if_missing(insp, "users", sa.Column("oi_rating", sa.Integer(), nullable=False, server_default="800"))
        _add_column_if_missing(insp, "users", sa.Column("impl_rating", sa.Integer(), nullable=False, server_default="800"))
        _add_column_if_missing(insp, "users", sa.Column("model_rating", sa.Integer(), nullable=False, server_default="800"))
        _add_column_if_missing(insp, "users", sa.Column("thinking_rating", sa.Integer(), nullable=False, server_default="800"))
        _add_column_if_missing(insp, "users", sa.Column("opt_rating", sa.Integer(), nullable=False, server_default="800"))
        _add_column_if_missing(insp, "users", sa.Column("theory_rating", sa.Integer(), nullable=False, server_default="800"))
        _add_column_if_missing(insp, "users", sa.Column("learning_pace", sa.String(24), nullable=False, server_default="junior"))
        _add_column_if_missing(insp, "users", sa.Column("study_mode", sa.String(24), nullable=False, server_default="foundation"))
        _add_column_if_missing(insp, "users", sa.Column("sprint_target_tier", sa.String(24), nullable=False, server_default="T1_T2"))
        _create_index_if_missing(insp, "ix_users_tenant_rating", "users", ["tenant_id", "oi_rating"])

    if "knowledge_nodes" in tables:
        _add_column_if_missing(insp, "knowledge_nodes", sa.Column("phase", sa.Integer(), nullable=False, server_default="0"))
        _add_column_if_missing(insp, "knowledge_nodes", sa.Column("gesp_level", sa.Integer(), nullable=True))
        _add_column_if_missing(insp, "knowledge_nodes", sa.Column("estimated_hours", sa.Float(), nullable=False, server_default="2.5"))
        _add_column_if_missing(insp, "knowledge_nodes", sa.Column("is_canonical", sa.Boolean(), nullable=False, server_default=sa.text("true")))
        _create_index_if_missing(insp, "ix_nodes_tenant_phase_gesp", "knowledge_nodes", ["tenant_id", "phase", "gesp_level"])

    if "lessons" in tables:
        _add_column_if_missing(insp, "lessons", sa.Column("story_md", sa.Text(), nullable=False, server_default=""))
        _add_column_if_missing(insp, "lessons", sa.Column("knowledge_md", sa.Text(), nullable=False, server_default=""))
        _add_column_if_missing(insp, "lessons", sa.Column("slides_md", sa.Text(), nullable=False, server_default=""))
        _add_column_if_missing(insp, "lessons", sa.Column("pptx_path", sa.String(500), nullable=True))
        _add_column_if_missing(
            insp,
            "lessons",
            sa.Column("quick_checks", json_t, nullable=False, server_default="[]"),
        )

    if "lesson_completions" in tables:
        _add_column_if_missing(insp, "lesson_completions", sa.Column("quick_check_passed", sa.Boolean(), nullable=False, server_default=sa.text("false")))
        _add_column_if_missing(insp, "lesson_completions", sa.Column("quick_check_score", sa.Integer(), nullable=False, server_default="0"))

    if "problems" in tables:
        _add_column_if_missing(insp, "problems", sa.Column("source_series", sa.String(64), nullable=False, server_default="original"))
        _add_column_if_missing(insp, "problems", sa.Column("quality_tier", sa.String(8), nullable=False, server_default="A"))
        _add_column_if_missing(
            insp,
            "problems",
            sa.Column("usage_pools", json_t, nullable=False, server_default='["practice_pool"]'),
        )
        _add_column_if_missing(insp, "problems", sa.Column("copyright_status", sa.String(24), nullable=False, server_default="clean"))
        _add_column_if_missing(insp, "problems", sa.Column("cognitive_level", sa.String(8), nullable=False, server_default="T2"))
        _add_column_if_missing(insp, "problems", sa.Column("difficulty_rating", sa.Integer(), nullable=False, server_default="1000"))
        _add_column_if_missing(
            insp,
            "problems",
            sa.Column(
                "dimension_weights",
                json_t,
                nullable=False,
                server_default='{"impl":0.25,"model":0.25,"thinking":0.2,"opt":0.15,"theory":0.15}',
            ),
        )
        _create_index_if_missing(
            insp,
            "ix_problems_tenant_rating_tier",
            "problems",
            ["tenant_id", "competition", "copyright_status", "difficulty_rating", "quality_tier"],
        )
        _create_index_if_missing(
            insp,
            "ix_problems_tenant_source_cog",
            "problems",
            ["tenant_id", "source_series", "cognitive_level"],
        )

    # Backfill ProblemKnowledgeNode for any existing problems lacking M2M links
    op.execute(
        sa.text(
            """
            INSERT INTO problem_knowledge_nodes (id, tenant_id, problem_id, node_id, is_primary, role, weight)
            SELECT p.id, p.tenant_id, p.id, p.node_id, true, 'practice', 1.0
            FROM problems p
            WHERE NOT EXISTS (
                SELECT 1 FROM problem_knowledge_nodes pkn
                WHERE pkn.problem_id = p.id AND pkn.node_id = p.node_id
            )
            """
        )
    )


def downgrade() -> None:
    for tbl in (
        "bootcamp_daily_plans",
        "bootcamp_members",
        "bootcamps",
        "user_node_overrides",
        "mistake_reflections",
        "problem_solutions",
        "problem_knowledge_nodes",
        "goal_track_nodes",
    ):
        op.drop_table(tbl)
