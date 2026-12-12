"""Committed reservation table for non-idempotent order writes (additive).

Separate from 0004 because 0004 was already applied on the live seller-db.
"""
from alembic import op
import sqlalchemy as sa

revision = "0005_order_write_intents"
down_revision = "0004_order_audit"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("order_write_intents",
        sa.Column("account_id", sa.String(36), sa.ForeignKey("easyboss_accounts.id"), primary_key=True),
        sa.Column("store_id", sa.String(100), primary_key=True),
        sa.Column("order_id", sa.String(100), primary_key=True),
        sa.Column("package_id", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))

def downgrade():
    op.drop_table("order_write_intents")
