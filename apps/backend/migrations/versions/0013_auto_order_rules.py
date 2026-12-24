"""Explicit opt-in local order automation rules."""
from alembic import op
import sqlalchemy as sa

revision="0013_auto_order_rules"
down_revision="0012_native_dispatches"
branch_labels=None
depends_on=None

def upgrade():
    op.create_table("auto_order_rules",
        sa.Column("account_id",sa.String(36),sa.ForeignKey("easyboss_accounts.id",ondelete="CASCADE"),primary_key=True),
        sa.Column("store_id",sa.String(100),primary_key=True),
        sa.Column("platform",sa.String(20),nullable=False),
        sa.Column("actor_id",sa.String(36),sa.ForeignKey("users.id"),nullable=False),
        sa.Column("enabled",sa.Boolean(),nullable=False),
        sa.Column("generation",sa.String(36),nullable=False),
        sa.Column("start_hour",sa.Integer(),nullable=False),
        sa.Column("end_hour",sa.Integer(),nullable=False),
        sa.Column("courier",sa.String(100),nullable=False),
        sa.Column("next_due_at",sa.DateTime(timezone=True),nullable=False),
        sa.Column("last_run_at",sa.DateTime(timezone=True)),
        sa.Column("last_result",sa.JSON()),
        sa.CheckConstraint("platform IN ('shopee','tiktok','lazada')",name="auto_order_platform"),
        sa.CheckConstraint("start_hour BETWEEN 0 AND 23 AND end_hour BETWEEN 1 AND 24 AND start_hour < end_hour",name="auto_order_hours"))
    op.create_index("ix_auto_order_due","auto_order_rules",["enabled","next_due_at"])

def downgrade():
    op.drop_index("ix_auto_order_due",table_name="auto_order_rules")
    op.drop_table("auto_order_rules")
