"""Persist successful store directory evidence independently of transient failures."""
from alembic import op
import sqlalchemy as sa
revision = "0022_verified_store_directories"
down_revision = "0021_store_visibility"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("verified_store_directories",
        sa.Column("account_id", sa.String(36), sa.ForeignKey("easyboss_accounts.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("platform", sa.String(20), primary_key=True),
        sa.Column("store_ids", sa.JSON(), nullable=False),
        sa.Column("removed_ids", sa.JSON(), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=False))


def downgrade():
    op.drop_table("verified_store_directories")
