"""Account-scoped store visibility overrides."""
from alembic import op
import sqlalchemy as sa
revision = "0021_store_visibility"
down_revision = "0020_marketplace_pull"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("store_visibility",
        sa.Column("account_id", sa.String(36), sa.ForeignKey("easyboss_accounts.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("platform", sa.String(20), primary_key=True),
        sa.Column("store_id", sa.String(100), primary_key=True),
        sa.Column("hidden", sa.Boolean(), nullable=False))


def downgrade():
    op.drop_table("store_visibility")
