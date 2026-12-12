"""Add audit context and last successful dashboard login."""
from alembic import op
import sqlalchemy as sa

revision = "0007_audit_context"
down_revision = "0006_product_write_intents"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("audit_logs") as batch:
        batch.add_column(sa.Column("channel", sa.String(16), nullable=True))
        batch.add_column(sa.Column("store_id", sa.String(100), nullable=True))
        batch.add_column(sa.Column("target_id", sa.String(100), nullable=True))
        batch.add_column(sa.Column("detail", sa.JSON(), nullable=True))
        for name in ("created_at", "actor_id", "account_id"):
            batch.create_index("ix_audit_logs_" + name, [name])
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    with op.batch_alter_table("users") as batch:
        batch.drop_column("last_login_at")
    with op.batch_alter_table("audit_logs") as batch:
        for name in ("account_id", "actor_id", "created_at"):
            batch.drop_index("ix_audit_logs_" + name)
        for name in ("detail", "target_id", "store_id", "channel"):
            batch.drop_column(name)
