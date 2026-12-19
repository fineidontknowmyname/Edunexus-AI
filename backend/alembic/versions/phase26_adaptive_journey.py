"""Track explicit practice starts, dismissals and educator decisions."""

import sqlalchemy as sa
from alembic import op

revision = "phase26_adaptive_journey"
down_revision = "phase25_practice_evidence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("quiz_attempts", sa.Column("submission_key", sa.Uuid()))
    op.create_unique_constraint(
        "uq_quiz_attempt_submission_key", "quiz_attempts", ["student_id", "quiz_id", "submission_key"],
    )
    op.add_column("recommendation_logs", sa.Column("started_at", sa.DateTime()))
    op.add_column("recommendation_logs", sa.Column("dismissed_at", sa.DateTime()))
    op.add_column("recommendation_logs", sa.Column("started_quiz_id", sa.Uuid(), sa.ForeignKey("quizzes.id", ondelete="SET NULL")))
    op.add_column("misconceptions", sa.Column("reviewed_by_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL")))
    op.add_column("misconceptions", sa.Column("reviewed_at", sa.DateTime()))
    op.add_column("misconceptions", sa.Column("review_note", sa.Text()))


def downgrade() -> None:
    op.drop_constraint("uq_quiz_attempt_submission_key", "quiz_attempts", type_="unique")
    op.drop_column("quiz_attempts", "submission_key")
    for table, columns in (
        ("misconceptions", ("review_note", "reviewed_at", "reviewed_by_id")),
        ("recommendation_logs", ("started_quiz_id", "dismissed_at", "started_at")),
    ):
        for column in columns:
            op.drop_column(table, column)
