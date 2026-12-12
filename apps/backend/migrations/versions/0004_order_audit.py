"""Record the target order in local audit logs."""
from alembic import op
import sqlalchemy as sa

revision = "0004_order_audit"
down_revision = "0003_mcp"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("audit_logs", sa.Column("order_id", sa.String(100), nullable=True))
    op.add_column("mcp_oauth_flows", sa.Column("scope", sa.String(64), nullable=False, server_default="easyboss:read"))

def downgrade():
    op.drop_column("mcp_oauth_flows", "scope")
    op.drop_column("audit_logs", "order_id")
