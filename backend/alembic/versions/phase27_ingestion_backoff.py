"""Allow transient ingestion failures to retry after a delay."""

import sqlalchemy as sa
from alembic import op

revision = "phase27_ingestion_backoff"
down_revision = "phase26_adaptive_journey"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ingestion_jobs", sa.Column("available_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("ingestion_jobs", "available_at")
