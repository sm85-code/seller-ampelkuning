"""Prioritize explicit refreshes and initial account snapshots."""
from alembic import op
import sqlalchemy as sa

revision = "0019_sync_priority"
down_revision = "0018_vip_cancel_invoice"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("sync_datasets", sa.Column("priority", sa.Integer(), nullable=False, server_default="0"))
    op.execute("UPDATE sync_datasets SET priority=1 WHERE synced_at IS NULL AND status IN ('queued','running')")
    op.create_index("ix_sync_dataset_priority_due", "sync_datasets", ["priority", "due_at"])


def downgrade():
    op.drop_index("ix_sync_dataset_priority_due", table_name="sync_datasets")
    op.drop_column("sync_datasets", "priority")
