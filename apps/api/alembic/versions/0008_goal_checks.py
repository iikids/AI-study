"""First responses for lesson goals."""

from alembic import op

from app.models.entities import GoalCheck

revision = "0008_goal_checks"
down_revision = "0007_study_plan"
branch_labels = None
depends_on = None


def upgrade() -> None:
    GoalCheck.__table__.create(op.get_bind(), checkfirst=True)


def downgrade() -> None:
    GoalCheck.__table__.drop(op.get_bind(), checkfirst=True)
