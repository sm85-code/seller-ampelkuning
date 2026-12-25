"""Persist successfully generated Seller shipping label PDFs."""
from alembic import op
import sqlalchemy as sa

revision = "0016_order_label_prints"
down_revision = "0015_product_offline_snapshot"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("order_label_prints",
        sa.Column("id",sa.String(36),primary_key=True),
        sa.Column("account_id",sa.String(36),sa.ForeignKey("easyboss_accounts.id"),nullable=False),
        sa.Column("store_id",sa.String(100),nullable=False),
        sa.Column("order_id",sa.String(100),nullable=False),
        sa.Column("package_id",sa.String(100),nullable=False),
        sa.Column("printed_at",sa.DateTime(timezone=True),nullable=False))
    op.create_index("ix_order_label_prints_package","order_label_prints",
                    ["account_id","store_id","order_id","package_id","printed_at"])


def downgrade():
    op.drop_table("order_label_prints")
