"""Student questions, classroom replies and independent follow-up."""

from alembic import op

from app.models.entities import ClassQuestion

revision = "0006_class_questions"
down_revision = "0005_v5_learn_upgrade"
branch_labels = None
depends_on = None


def upgrade() -> None:
    ClassQuestion.__table__.create(op.get_bind(), checkfirst=True)


def downgrade() -> None:
    ClassQuestion.__table__.drop(op.get_bind(), checkfirst=True)
