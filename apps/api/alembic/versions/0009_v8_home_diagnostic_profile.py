"""Add profile_meta to student_plans and diagnostic_context to class_questions."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0009_v8_home_diagnostic_profile"
down_revision = "0008_goal_checks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    schema = inspect(bind)
    tables = set(schema.get_table_names())
    if "student_plans" in tables:
        cols = {c["name"] for c in schema.get_columns("student_plans")}
        if "profile_meta" not in cols:
            op.add_column(
                "student_plans",
                sa.Column("profile_meta", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
            )
    if "class_questions" in tables:
        cols = {c["name"] for c in schema.get_columns("class_questions")}
        if "diagnostic_context" not in cols:
            op.add_column(
                "class_questions",
                sa.Column("diagnostic_context", sa.JSON(), nullable=True),
            )


def downgrade() -> None:
    bind = op.get_bind()
    schema = inspect(bind)
    tables = set(schema.get_table_names())
    if "class_questions" in tables:
        cols = {c["name"] for c in schema.get_columns("class_questions")}
        if "diagnostic_context" in cols:
            op.drop_column("class_questions", "diagnostic_context")
    if "student_plans" in tables:
        cols = {c["name"] for c in schema.get_columns("student_plans")}
        if "profile_meta" in cols:
            op.drop_column("student_plans", "profile_meta")
