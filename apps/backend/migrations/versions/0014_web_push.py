"""Per-device Web Push subscriptions and account-scoped order outbox."""
from alembic import op
import sqlalchemy as sa

revision = "0014_web_push"
down_revision = "0013_auto_order_rules"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("push_devices",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("endpoint_hash", sa.String(64), unique=True, nullable=False),
        sa.Column("subscription_ciphertext", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_test_at", sa.DateTime(timezone=True)))
    op.create_index("ix_push_devices_user_id", "push_devices", ["user_id"])
    op.create_table("push_seen_orders",
        sa.Column("account_id", sa.String(36), sa.ForeignKey("easyboss_accounts.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("platform", sa.String(20), primary_key=True),
        sa.Column("order_hash", sa.String(64), primary_key=True))
    op.create_table("push_deliveries",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("device_id", sa.String(36), sa.ForeignKey("push_devices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("account_id", sa.String(36), sa.ForeignKey("easyboss_accounts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("store_id", sa.String(100), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_push_deliveries_device_id", "push_deliveries", ["device_id"])
    op.create_index("ix_push_delivery_due", "push_deliveries", ["due_at"])

def downgrade():
    op.drop_table("push_deliveries")
    op.drop_table("push_seen_orders")
    op.drop_table("push_devices")
