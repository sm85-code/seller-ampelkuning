"""One-time confirmations for verified native EasyBoss dispatches."""
from alembic import op
import sqlalchemy as sa

revision = "0012_native_dispatches"
down_revision = "0011_manual_billing"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("native_dispatches",
        sa.Column("token_hash",sa.String(64),primary_key=True),
        sa.Column("account_id",sa.String(36),sa.ForeignKey("easyboss_accounts.id"),nullable=False),
        sa.Column("actor_id",sa.String(36),sa.ForeignKey("users.id"),nullable=False),
        sa.Column("action",sa.String(32),nullable=False),
        sa.Column("status",sa.String(16),nullable=False),
        sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),
        sa.CheckConstraint("status IN ('reserved','accepted','unknown','not_sent')",name="native_dispatch_state"))
    op.create_index("ix_native_dispatches_account_id","native_dispatches",["account_id"])


def downgrade():
    op.drop_index("ix_native_dispatches_account_id",table_name="native_dispatches")
    op.drop_table("native_dispatches")
