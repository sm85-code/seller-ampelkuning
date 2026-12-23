"""Durable account-scoped read synchronization slots."""
from alembic import op
import sqlalchemy as sa

revision = "0010_sync_datasets"
down_revision = "0009_saas_foundation"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("sync_datasets",
        sa.Column("account_id", sa.String(36), sa.ForeignKey("easyboss_accounts.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("dataset", sa.String(40), primary_key=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_until", sa.DateTime(timezone=True)),
        sa.Column("lease_token", sa.String(36)),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True)),
        sa.Column("error_code", sa.String(40)),
        sa.Column("interval_minutes", sa.Integer()),
        sa.Column("snapshot", sa.JSON()),
        sa.Column("row_count", sa.Integer()),
        sa.CheckConstraint("status IN ('queued','running','success','failed')", name="sync_dataset_status"))
    op.create_index("ix_sync_dataset_due", "sync_datasets", ["status", "due_at"])


def downgrade():
    op.drop_index("ix_sync_dataset_due", table_name="sync_datasets")
    op.drop_table("sync_datasets")
