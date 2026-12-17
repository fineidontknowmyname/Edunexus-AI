"""Store assessment snapshots, source-aware cache keys and verification outcomes."""

from alembic import op
import sqlalchemy as sa

revision = "phase24_evidence"
down_revision = "phase23_topic_unique"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("quiz_attempts", sa.Column("deadline_at", sa.DateTime(), nullable=True))
    op.add_column("quiz_attempts", sa.Column("assessment_snapshot", sa.JSON(), nullable=True))
    op.add_column("response_cache", sa.Column("evidence_key", sa.String(64), nullable=True))
    op.add_column("chat_messages", sa.Column("verification_status", sa.String(16), nullable=True))


def downgrade() -> None:
    op.drop_column("chat_messages", "verification_status")
    op.drop_column("response_cache", "evidence_key")
    op.drop_column("quiz_attempts", "assessment_snapshot")
    op.drop_column("quiz_attempts", "deadline_at")
