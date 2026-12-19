"""Link misconception resolution to scored practice evidence."""

import sqlalchemy as sa
from alembic import op

revision = "phase25_practice_evidence"
down_revision = "phase24_evidence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("misconceptions", sa.Column("resolution_quiz_attempt_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_misconceptions_resolution_attempt", "misconceptions", "quiz_attempts",
        ["resolution_quiz_attempt_id"], ["id"], ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint("fk_misconceptions_resolution_attempt", "misconceptions", type_="foreignkey")
    op.drop_column("misconceptions", "resolution_quiz_attempt_id")
