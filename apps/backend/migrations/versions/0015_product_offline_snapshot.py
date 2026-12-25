"""Invalidate snapshots collected with EasyBoss's invalid offline status."""
from alembic import op
import sqlalchemy as sa

revision = "0015_product_offline_snapshot"
down_revision = "0014_web_push"
branch_labels = None
depends_on = None


def invalidate():
    op.execute(sa.text("""
        UPDATE sync_datasets
        SET snapshot = NULL, row_count = NULL, synced_at = NULL,
            error_code = 'product_status_mismatch', attempts = 0,
            lease_until = NULL, lease_token = NULL,
            status = CASE WHEN interval_minutes IS NULL THEN 'failed' ELSE 'queued' END,
            due_at = CURRENT_TIMESTAMP, requested_at = CURRENT_TIMESTAMP,
            updated_at = CURRENT_TIMESTAMP
        WHERE dataset IN ('products:shopee:offline','products:tiktok:offline','products:lazada:offline')
    """))


def upgrade():
    invalidate()


def downgrade():
    # Cached data is derived; never restore contaminated rows.
    invalidate()
