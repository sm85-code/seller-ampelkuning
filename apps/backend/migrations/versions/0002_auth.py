"""Dashboard auth, approval, per-account staff grants."""
from alembic import op
import sqlalchemy as sa

revision = "0002_auth"
down_revision = "0001_foundation"
branch_labels = None
depends_on = None

def review(status):
    return ("(status = 'pending' AND reviewer_id IS NULL AND reviewed_at IS NULL AND account_id IS NULL) OR "
            f"(status = '{status}' AND reviewer_id IS NOT NULL AND reviewed_at IS NOT NULL AND account_id IS NOT NULL) OR "
            "(status = 'rejected' AND reviewer_id IS NOT NULL AND reviewed_at IS NOT NULL AND account_id IS NULL)")

def change_status(old, new):
    # SQLite rebuild has no inbound FKs at this point; PostgreSQL uses ALTER.
    with op.batch_alter_table("account_requests") as b:
        b.drop_constraint("request_status", type_="check")
        b.drop_constraint("request_review", type_="check")
    op.execute(sa.text(f"UPDATE account_requests SET status='{new}' WHERE status='{old}'"))
    with op.batch_alter_table("account_requests") as b:
        b.create_check_constraint("request_status", f"status IN ('pending','{new}','rejected')")
        b.create_check_constraint("request_review", review(new))

def upgrade():
    with op.batch_alter_table("users") as b:
        b.add_column(sa.Column("full_name", sa.String(160), nullable=False, server_default=""))
        b.add_column(sa.Column("whatsapp", sa.String(40)))
        b.add_column(sa.Column("password_hash", sa.Text))
        b.add_column(sa.Column("staff_owner_id", sa.String(36)))
        b.create_foreign_key("fk_staff_owner", "users", ["staff_owner_id"], ["id"])
    op.add_column("easyboss_accounts", sa.Column("cookie_ciphertext", sa.Text))
    op.add_column("easyboss_accounts", sa.Column("read_enabled", sa.Boolean, nullable=False, server_default=sa.true()))
    op.add_column("easyboss_accounts", sa.Column("write_enabled", sa.Boolean, nullable=False, server_default=sa.false()))
    op.create_index("uq_easyboss_login_email", "easyboss_accounts", ["login_email"], unique=True)
    change_status("accepted", "approved")
    op.create_index("uq_pending_email", "account_requests", ["login_email"], unique=True,
                    sqlite_where=sa.text("status = 'pending'"), postgresql_where=sa.text("status = 'pending'"))
    op.add_column("account_requests", sa.Column("account_label", sa.String(100), nullable=False, server_default=""))
    op.add_column("account_requests", sa.Column("note", sa.Text))
    op.add_column("account_requests", sa.Column("rejection_reason", sa.Text))
    with op.batch_alter_table("audit_logs") as b:
        b.add_column(sa.Column("request_id", sa.String(36)))
        b.create_foreign_key("fk_audit_request", "account_requests", ["request_id"], ["id"])
    op.create_table("staff_scopes", sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), primary_key=True),
                    sa.Column("account_id", sa.String(36), sa.ForeignKey("easyboss_accounts.id"), primary_key=True),
                    sa.Column("store_ids", sa.JSON), sa.Column("menus", sa.JSON, nullable=False))
    op.create_table("dashboard_sessions", sa.Column("token_hash", sa.String(64), primary_key=True),
                    sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
                    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_dashboard_sessions_user_id", "dashboard_sessions", ["user_id"])

def downgrade():
    op.drop_table("dashboard_sessions")
    op.drop_table("staff_scopes")
    with op.batch_alter_table("audit_logs") as b:
        b.drop_constraint("fk_audit_request", type_="foreignkey")
        b.drop_column("request_id")
    op.drop_index("uq_pending_email", table_name="account_requests")
    op.drop_index("uq_easyboss_login_email", table_name="easyboss_accounts")
    change_status("approved", "accepted")
    with op.batch_alter_table("account_requests") as b:
        for col in ("rejection_reason", "note", "account_label"):
            b.drop_column(col)
    with op.batch_alter_table("easyboss_accounts") as b:
        for col in ("write_enabled", "read_enabled", "cookie_ciphertext"):
            b.drop_column(col)
    with op.batch_alter_table("users") as b:
        b.drop_constraint("fk_staff_owner", type_="foreignkey")
        for col in ("staff_owner_id", "password_hash", "whatsapp", "full_name"):
            b.drop_column(col)
