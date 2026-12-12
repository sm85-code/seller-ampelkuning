"""OAuth registration, one-time consent and hashed token lifecycle."""
from alembic import op
import sqlalchemy as sa
revision = "0003_mcp"
down_revision = "0002_auth"
branch_labels = None
depends_on = None

def upgrade():
    with op.batch_alter_table("mcp_oauth_clients") as b:
        b.alter_column("owner_id", existing_type=sa.String(36), nullable=True)
    op.add_column("mcp_oauth_tokens", sa.Column("kind", sa.String(16), nullable=False, server_default="access"))
    op.add_column("mcp_oauth_tokens", sa.Column("family", sa.String(36)))
    op.add_column("mcp_oauth_tokens", sa.Column("challenge", sa.String(43)))
    op.create_index("ix_mcp_oauth_tokens_family", "mcp_oauth_tokens", ["family"])
    op.create_table("mcp_oauth_flows",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("client_id", sa.String(36), sa.ForeignKey("mcp_oauth_clients.id"), nullable=False),
        sa.Column("csrf_hash", sa.String(64), nullable=False),
        sa.Column("challenge", sa.String(43), nullable=False),
        sa.Column("state", sa.String(1024), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempted_at", sa.DateTime(timezone=True)))

def downgrade():
    op.drop_table("mcp_oauth_flows")
    op.execute("DELETE FROM mcp_oauth_tokens WHERE family IS NOT NULL")
    op.execute("DELETE FROM mcp_oauth_clients WHERE owner_id IS NULL")
    op.drop_index("ix_mcp_oauth_tokens_family", table_name="mcp_oauth_tokens")
    with op.batch_alter_table("mcp_oauth_tokens") as b:
        for name in ("challenge", "family", "kind"):
            b.drop_column(name)
    with op.batch_alter_table("mcp_oauth_clients") as b:
        b.alter_column("owner_id", existing_type=sa.String(36), nullable=False)
