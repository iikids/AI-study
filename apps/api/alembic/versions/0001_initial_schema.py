"""Initial multi-tenant OI + LLM learning system schema with pgvector support.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-10 10:20:00
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

from app.core.database import Base
import app.models  # noqa: F401

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(bind=bind, checkfirst=True)
    if bind.dialect.name == "postgresql":
        # Reserve pgvector embedding columns for semantic RAG & problem similarity search
        op.execute(
            sa.text(
                "ALTER TABLE knowledge_nodes ADD COLUMN IF NOT EXISTS embedding vector(1536)"
            )
        )
        op.execute(
            sa.text(
                "ALTER TABLE problems ADD COLUMN IF NOT EXISTS embedding vector(1536)"
            )
        )


def downgrade() -> None:
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind, checkfirst=True)
