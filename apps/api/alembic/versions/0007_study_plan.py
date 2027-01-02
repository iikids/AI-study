"""Personal study preferences and scheduled lesson practice."""

from alembic import op

from app.models.entities import LessonPractice, StudentPlan

revision = "0007_study_plan"
down_revision = "0006_class_questions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for model in (LessonPractice, StudentPlan):
        model.__table__.create(op.get_bind(), checkfirst=True)


def downgrade() -> None:
    for model in (StudentPlan, LessonPractice):
        model.__table__.drop(op.get_bind(), checkfirst=True)
