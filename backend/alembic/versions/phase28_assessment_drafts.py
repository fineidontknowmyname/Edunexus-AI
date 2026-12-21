"""Store recoverable answer drafts for timed assessments."""

import sqlalchemy as sa
from alembic import op

revision = "phase28_assessment_drafts"
down_revision = "phase27_ingestion_backoff"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("quiz_attempts", sa.Column("draft_answers", sa.JSON(), nullable=True))
    op.add_column("quiz_attempts", sa.Column("draft_revision", sa.Integer(), server_default="0", nullable=False))
    op.add_column("quiz_attempts", sa.Column("draft_saved_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("quiz_attempts", "draft_saved_at")
    op.drop_column("quiz_attempts", "draft_revision")
    op.drop_column("quiz_attempts", "draft_answers")
