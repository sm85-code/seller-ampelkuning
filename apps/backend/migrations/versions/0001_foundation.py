"""Initial immutable foundation schema."""
from alembic import op
import sqlalchemy as sa

revision = "0001_foundation"
down_revision = None
branch_labels = None
depends_on = None

def S(n): return sa.String(n)
def C(name, typ, *args, **kwargs): return sa.Column(name, typ, *args, **kwargs)
def ID(): return C("id", S(36), primary_key=True)
def FK(name, target, **kwargs): return C(name, S(36), sa.ForeignKey(target), **kwargs)
def DT(name, nullable=False): return C(name, sa.DateTime(timezone=True), nullable=nullable)

def upgrade():
    op.create_table("users", ID(), C("email", S(320), nullable=False, unique=True), C("role", S(20), nullable=False), C("active", sa.Boolean, nullable=False), DT("created_at"), sa.CheckConstraint("role IN ('super_admin','account_admin','staff')", name="user_role"))
    op.create_table("easyboss_accounts", ID(), FK("owner_id","users.id",nullable=False), C("alias", S(100), nullable=False), C("upstream_id", S(128), unique=True), C("login_email", S(320), nullable=False), C("credential_ciphertext", sa.Text, nullable=False), C("state", S(24), nullable=False), sa.UniqueConstraint("owner_id","alias"), sa.CheckConstraint("state IN ('pending','active','expired','quarantined','revoked')",name="account_state"), sa.CheckConstraint("state != 'active' OR upstream_id IS NOT NULL",name="active_identity"))
    op.create_index("ix_easyboss_accounts_owner_id","easyboss_accounts",["owner_id"])
    op.create_table("account_requests", ID(), FK("requester_id","users.id",nullable=False), C("kind",S(16),nullable=False), C("login_email",S(320),nullable=False), C("credential_ciphertext",sa.Text), C("status",S(16),nullable=False), FK("reviewer_id","users.id"), FK("account_id","easyboss_accounts.id"), DT("created_at"), DT("reviewed_at",True), sa.CheckConstraint("kind IN ('signup','add_account')",name="request_kind"), sa.CheckConstraint("status IN ('pending','accepted','rejected')",name="request_status"), sa.CheckConstraint("(status = 'pending' AND reviewer_id IS NULL AND reviewed_at IS NULL AND account_id IS NULL) OR (status = 'accepted' AND reviewer_id IS NOT NULL AND reviewed_at IS NOT NULL AND account_id IS NOT NULL) OR (status = 'rejected' AND reviewer_id IS NOT NULL AND reviewed_at IS NOT NULL AND account_id IS NULL)",name="request_review"))
    op.create_index("ix_account_requests_requester_id","account_requests",["requester_id"])
    op.create_table("staff_permissions", FK("user_id","users.id",primary_key=True), FK("account_id","easyboss_accounts.id",primary_key=True), C("permission",S(80),primary_key=True))
    op.create_table("sessions", FK("account_id","easyboss_accounts.id",primary_key=True), C("cookie_ciphertext",sa.Text,nullable=False), DT("verified_at"), DT("expires_at",True))
    op.create_table("audit_logs", ID(), FK("actor_id","users.id"), FK("account_id","easyboss_accounts.id"), C("operation",S(80),nullable=False), C("outcome",S(24),nullable=False), DT("created_at"))
    op.create_table("mcp_oauth_clients", ID(), FK("owner_id","users.id",nullable=False), C("redirect_uri",S(2048),nullable=False), C("active",sa.Boolean,nullable=False), sa.UniqueConstraint("id","owner_id"))
    op.create_table("mcp_oauth_tokens", ID(), C("client_id",S(36),nullable=False), FK("owner_id","users.id",nullable=False), C("token_hash",S(64),nullable=False,unique=True), C("audience",S(255),nullable=False), C("scope",S(255),nullable=False), DT("expires_at"), C("revoked",sa.Boolean,nullable=False), sa.ForeignKeyConstraint(["client_id","owner_id"],["mcp_oauth_clients.id","mcp_oauth_clients.owner_id"]))

def downgrade():
    for table in ("mcp_oauth_tokens","mcp_oauth_clients","audit_logs","sessions","staff_permissions","account_requests","easyboss_accounts","users"):
        op.drop_table(table)
