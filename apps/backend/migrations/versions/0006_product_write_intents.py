"""Additive durable product write reservations; preserve all deployed revisions."""
from alembic import op
import sqlalchemy as sa

revision = "0006_product_write_intents"
down_revision = "0005_order_write_intents"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("product_write_intents",
        sa.Column("account_id", sa.String(36), sa.ForeignKey("easyboss_accounts.id"), primary_key=True),
        sa.Column("store_id", sa.String(100), primary_key=True),
        sa.Column("product_id", sa.String(100), primary_key=True),
        sa.Column("kind", sa.String(10), primary_key=True),
        sa.Column("value_hash", sa.String(64), primary_key=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("before_value", sa.JSON(), nullable=False),
        sa.Column("after_value", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('pending','applied','not_applied','unknown')", name="product_intent_status"))
    condition = sa.text("status IN ('pending','unknown')")
    op.create_index("uq_product_pending_write", "product_write_intents",
        ["account_id","store_id","product_id","kind"], unique=True,
        sqlite_where=condition, postgresql_where=condition)

def downgrade():
    op.drop_table("product_write_intents")
