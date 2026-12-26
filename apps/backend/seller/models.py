"""Local metadata schema. No plaintext secrets or raw upstream responses."""
from datetime import date, datetime, timezone
from uuid import uuid4
from sqlalchemy import String, Text, Date, DateTime, Integer, BigInteger, ForeignKey, UniqueConstraint, CheckConstraint, Boolean, ForeignKeyConstraint, JSON, Index, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

def now():
    return datetime.now(timezone.utc)

def uid():
    return str(uuid4())

class Base(DeclarativeBase):
    pass

class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    full_name: Mapped[str] = mapped_column(String(160), default="")
    whatsapp: Mapped[str | None] = mapped_column(String(40))
    password_hash: Mapped[str | None] = mapped_column(Text, deferred=True)
    staff_owner_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    role: Mapped[str] = mapped_column(String(20))
    active: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    service_status: Mapped[str] = mapped_column(String(24), default="legacy", server_default="legacy")
    service_plan_id: Mapped[str | None] = mapped_column(ForeignKey("service_plans.id"))
    service_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    service_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    trial_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    trial_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    module_overrides: Mapped[dict | None] = mapped_column(JSON)
    __table_args__ = (CheckConstraint("role IN ('super_admin','account_admin','staff')", name="user_role"),)

class EasyBossAccount(Base):
    __tablename__ = "easyboss_accounts"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    alias: Mapped[str] = mapped_column(String(100))
    upstream_id: Mapped[str | None] = mapped_column(String(128), unique=True)
    login_email: Mapped[str] = mapped_column(String(320), unique=True)
    credential_ciphertext: Mapped[str] = mapped_column(Text, deferred=True)
    cookie_ciphertext: Mapped[str | None] = mapped_column(Text, deferred=True)
    read_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    write_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    state: Mapped[str] = mapped_column(String(24), default="pending")
    __table_args__ = (
        UniqueConstraint("owner_id", "alias"),
        CheckConstraint("state IN ('pending','active','expired','quarantined','revoked')", name="account_state"),
        CheckConstraint("state != 'active' OR upstream_id IS NOT NULL", name="active_identity"),
    )

class AccountRequest(Base):
    __tablename__ = "account_requests"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    requester_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    account_label: Mapped[str] = mapped_column(String(100), default="")
    note: Mapped[str | None] = mapped_column(Text)
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(16))
    login_email: Mapped[str] = mapped_column(String(320))
    credential_ciphertext: Mapped[str | None] = mapped_column(Text, deferred=True)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    reviewer_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    account_id: Mapped[str | None] = mapped_column(ForeignKey("easyboss_accounts.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        Index("uq_pending_email", "login_email", unique=True,
              sqlite_where=text("status = 'pending'"), postgresql_where=text("status = 'pending'")),
        CheckConstraint("kind IN ('signup','add_account')", name="request_kind"),
        CheckConstraint("status IN ('pending','approved','rejected')", name="request_status"),
        CheckConstraint("(status = 'pending' AND reviewer_id IS NULL AND reviewed_at IS NULL AND account_id IS NULL) OR (status = 'approved' AND reviewer_id IS NOT NULL AND reviewed_at IS NOT NULL AND account_id IS NOT NULL) OR (status = 'rejected' AND reviewer_id IS NOT NULL AND reviewed_at IS NOT NULL AND account_id IS NULL)", name="request_review"),
    )

class StaffPermission(Base):
    __tablename__ = "staff_permissions"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("easyboss_accounts.id"), primary_key=True)
    permission: Mapped[str] = mapped_column(String(80), primary_key=True)

class StaffScope(Base):
    __tablename__ = "staff_scopes"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("easyboss_accounts.id"), primary_key=True)
    store_ids: Mapped[list | None] = mapped_column(JSON, nullable=True)
    menus: Mapped[dict] = mapped_column(JSON)

class DashboardSession(Base):
    __tablename__ = "dashboard_sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

class Session(Base):
    __tablename__ = "sessions"
    account_id: Mapped[str] = mapped_column(ForeignKey("easyboss_accounts.id"), primary_key=True)
    cookie_ciphertext: Mapped[str] = mapped_column(Text, deferred=True)
    verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    actor_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    account_id: Mapped[str | None] = mapped_column(ForeignKey("easyboss_accounts.id"))
    request_id: Mapped[str | None] = mapped_column(ForeignKey("account_requests.id"))
    order_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    channel: Mapped[str | None] = mapped_column(String(16))
    store_id: Mapped[str | None] = mapped_column(String(100))
    target_id: Mapped[str | None] = mapped_column(String(100))
    detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    __table_args__ = tuple(Index("ix_audit_logs_" + name, name) for name in ("created_at", "actor_id", "account_id"))
    operation: Mapped[str] = mapped_column(String(80))
    outcome: Mapped[str] = mapped_column(String(24))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class OrderWriteIntent(Base):
    """Committed reservation; no DB lock held while non-idempotent upstream request is sent."""
    __tablename__ = "order_write_intents"
    account_id: Mapped[str] = mapped_column(ForeignKey("easyboss_accounts.id"), primary_key=True)
    store_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    order_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    package_id: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)

class OrderLabelPrint(Base):
    """Successful Seller PDF retrieval; no label bytes or recipient data stored."""
    __tablename__ = "order_label_prints"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    account_id: Mapped[str] = mapped_column(ForeignKey("easyboss_accounts.id"), nullable=False)
    store_id: Mapped[str] = mapped_column(String(100), nullable=False)
    order_id: Mapped[str] = mapped_column(String(100), nullable=False)
    package_id: Mapped[str] = mapped_column(String(100), nullable=False)
    printed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, nullable=False)
    __table_args__ = (Index("ix_order_label_prints_package","account_id","store_id","order_id","package_id","printed_at"),)


class MCPOAuthClient(Base):
    __tablename__ = "mcp_oauth_clients"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    owner_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    redirect_uri: Mapped[str] = mapped_column(String(2048))
    active: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (UniqueConstraint("id", "owner_id"),)

class MCPOAuthToken(Base):
    __tablename__ = "mcp_oauth_tokens"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    client_id: Mapped[str] = mapped_column(String(36))
    owner_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, deferred=True)
    audience: Mapped[str] = mapped_column(String(255))
    scope: Mapped[str] = mapped_column(String(255))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    kind: Mapped[str] = mapped_column(String(16), default="access")
    family: Mapped[str | None] = mapped_column(String(36), index=True)
    challenge: Mapped[str | None] = mapped_column(String(43))
    __table_args__ = (ForeignKeyConstraint(["client_id","owner_id"], ["mcp_oauth_clients.id","mcp_oauth_clients.owner_id"]),)

class MCPOAuthFlow(Base):
    __tablename__ = "mcp_oauth_flows"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    client_id: Mapped[str] = mapped_column(ForeignKey("mcp_oauth_clients.id"))
    csrf_hash: Mapped[str] = mapped_column(String(64))
    scope: Mapped[str] = mapped_column(String(64), default="easyboss:read")
    challenge: Mapped[str] = mapped_column(String(43))
    state: Mapped[str] = mapped_column(String(1024))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ProductWriteIntent(Base):
    """Durable reservation, never stores credentials or raw upstream responses."""
    __tablename__ = "product_write_intents"
    account_id: Mapped[str] = mapped_column(ForeignKey("easyboss_accounts.id"), primary_key=True)
    store_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    product_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    kind: Mapped[str] = mapped_column(String(10), primary_key=True)
    value_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    status: Mapped[str] = mapped_column(String(16))
    before_value: Mapped[dict] = mapped_column(JSON)
    after_value: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (
        CheckConstraint("status IN ('pending','applied','not_applied','unknown')", name="product_intent_status"),
        Index("uq_product_pending_write", "account_id", "store_id", "product_id", unique=True,
              sqlite_where=text("status IN ('pending','unknown')"),
              postgresql_where=text("status IN ('pending','unknown')")),
    )


class ServicePlan(Base):
    __tablename__ = "service_plans"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    modules: Mapped[list] = mapped_column(JSON)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    staff_limit: Mapped[int | None] = mapped_column(Integer)


class ServiceConfig(Base):
    __tablename__ = "service_config"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trial_days: Mapped[int] = mapped_column(Integer, default=14)
    __table_args__ = (CheckConstraint("id = 1 AND trial_days BETWEEN 1 AND 365", name="valid_service_config"),)


class SyncDataset(Base):
    """One durable sync slot per account and verified upstream dataset."""
    __tablename__ = "sync_datasets"
    account_id: Mapped[str] = mapped_column(ForeignKey("easyboss_accounts.id", ondelete="CASCADE"), primary_key=True)
    dataset: Mapped[str] = mapped_column(String(40), primary_key=True)
    status: Mapped[str] = mapped_column(String(16), default="queued")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    priority: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_token: Mapped[str | None] = mapped_column(String(36))
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    marketplace_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    marketplace_error: Mapped[str | None] = mapped_column(String(40))
    marketplace_failed_stores: Mapped[list | None] = mapped_column(JSON)
    error_code: Mapped[str | None] = mapped_column(String(40))
    interval_minutes: Mapped[int | None] = mapped_column(Integer)
    snapshot: Mapped[list | None] = mapped_column(JSON, deferred=True)
    row_count: Mapped[int | None] = mapped_column(Integer)
    __table_args__ = (
        CheckConstraint("status IN ('queued','running','success','failed')", name="sync_dataset_status"),
        Index("ix_sync_dataset_due", "status", "due_at"),
        Index("ix_sync_dataset_priority_due", "priority", "due_at"),
    )


class StoreVisibility(Base):
    __tablename__ = "store_visibility"
    account_id: Mapped[str] = mapped_column(ForeignKey("easyboss_accounts.id", ondelete="CASCADE"), primary_key=True)
    platform: Mapped[str] = mapped_column(String(20), primary_key=True)
    store_id: Mapped[str] = mapped_column(String(100), primary_key=True)
    hidden: Mapped[bool] = mapped_column(Boolean)


class VerifiedStoreDirectory(Base):
    """Last complete successful directory; removed identities are not permissions."""
    __tablename__ = "verified_store_directories"
    account_id: Mapped[str] = mapped_column(ForeignKey("easyboss_accounts.id", ondelete="CASCADE"), primary_key=True)
    platform: Mapped[str] = mapped_column(String(20), primary_key=True)
    store_ids: Mapped[list] = mapped_column(JSON)
    removed_ids: Mapped[list] = mapped_column(JSON)
    verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MarketplacePull(Base):
    """Shared native pull state per account and marketplace (orders account-wide)."""
    __tablename__ = "marketplace_pulls"
    account_id: Mapped[str] = mapped_column(ForeignKey("easyboss_accounts.id", ondelete="CASCADE"), primary_key=True)
    scope: Mapped[str] = mapped_column(String(40), primary_key=True)
    status: Mapped[str] = mapped_column(String(16))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    state: Mapped[dict] = mapped_column(JSON)


class AutoOrderRule(Base):
    """Opt-in Seller automation; one rule per account and marketplace store."""
    __tablename__ = "auto_order_rules"
    account_id: Mapped[str] = mapped_column(ForeignKey("easyboss_accounts.id",ondelete="CASCADE"),primary_key=True)
    store_id: Mapped[str] = mapped_column(String(100),primary_key=True)
    platform: Mapped[str] = mapped_column(String(20))
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    enabled: Mapped[bool] = mapped_column(Boolean,default=False)
    generation: Mapped[str] = mapped_column(String(36),default=uid)
    start_hour: Mapped[int] = mapped_column(Integer,default=0)
    end_hour: Mapped[int] = mapped_column(Integer,default=24)
    courier: Mapped[str] = mapped_column(String(100),default="")
    next_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),default=now)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_result: Mapped[dict | None] = mapped_column(JSON)
    __table_args__ = (
        CheckConstraint("platform IN ('shopee','tiktok','lazada')",name="auto_order_platform"),
        CheckConstraint("start_hour BETWEEN 0 AND 23 AND end_hour BETWEEN 1 AND 24 AND start_hour < end_hour",name="auto_order_hours"),
        Index("ix_auto_order_due","enabled","next_due_at"),
    )


class BillingConfig(Base):
    __tablename__ = "billing_config"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    payment_instructions: Mapped[str] = mapped_column(Text, default="")
    commercial_settings: Mapped[dict] = mapped_column(JSON)
    __table_args__ = (CheckConstraint("id = 1", name="billing_config_singleton"),)


class BillingRate(Base):
    __tablename__ = "billing_rates"
    plan_id: Mapped[str] = mapped_column(ForeignKey("service_plans.id"), primary_key=True)
    amount_idr: Mapped[int] = mapped_column(BigInteger)
    period_days: Mapped[int] = mapped_column(Integer)
    __table_args__ = (CheckConstraint("amount_idr BETWEEN 0 AND 1000000000000 AND period_days BETWEEN 1 AND 3660", name="billing_rate_bounds"),)


class BillingInvoice(Base):
    __tablename__ = "billing_invoices"
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    plan_id: Mapped[str] = mapped_column(ForeignKey("service_plans.id"))
    plan_name: Mapped[str] = mapped_column(String(100))
    amount_idr: Mapped[int] = mapped_column(BigInteger)
    period_start: Mapped[date] = mapped_column(Date)
    period_end: Mapped[date] = mapped_column(Date)
    due_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), default="unpaid")
    revision: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"))
    payment_note: Mapped[str] = mapped_column(Text, default="")
    service_applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_months: Mapped[int | None] = mapped_column(Integer)
    unique_code: Mapped[int | None] = mapped_column(Integer)
    base_amount_idr: Mapped[int | None] = mapped_column(BigInteger)
    customer_transferred_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (
        CheckConstraint("status IN ('paid','unpaid','cancelled') AND revision >= 1", name="billing_invoice_state"),
        CheckConstraint("amount_idr BETWEEN 0 AND 1000000000000 AND period_end >= period_start", name="billing_invoice_bounds"),
        CheckConstraint("(status = 'paid' AND paid_at IS NOT NULL AND verified_by IS NOT NULL) OR (status IN ('unpaid','cancelled') AND paid_at IS NULL AND verified_by IS NULL)", name="billing_invoice_verification"),
    )


class NativeDispatch(Base):
    """A consumed confirmation; never stores credentials or raw provider responses."""
    __tablename__ = "native_dispatches"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("easyboss_accounts.id"), index=True)
    actor_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (CheckConstraint("status IN ('reserved','accepted','unknown','not_sent')",name="native_dispatch_state"),)


class PushDevice(Base):
    __tablename__ = "push_devices"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    endpoint_hash: Mapped[str] = mapped_column(String(64), unique=True)
    subscription_ciphertext: Mapped[str] = mapped_column(Text, deferred=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    last_test_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class PushSeenOrder(Base):
    __tablename__ = "push_seen_orders"
    account_id: Mapped[str] = mapped_column(ForeignKey("easyboss_accounts.id", ondelete="CASCADE"), primary_key=True)
    platform: Mapped[str] = mapped_column(String(20), primary_key=True)
    order_hash: Mapped[str] = mapped_column(String(64), primary_key=True)


class PushDelivery(Base):
    __tablename__ = "push_deliveries"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uid)
    device_id: Mapped[str] = mapped_column(ForeignKey("push_devices.id", ondelete="CASCADE"), index=True)
    account_id: Mapped[str] = mapped_column(ForeignKey("easyboss_accounts.id", ondelete="CASCADE"))
    store_id: Mapped[str] = mapped_column(String(100))
    payload: Mapped[dict] = mapped_column(JSON)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    __table_args__ = (Index("ix_push_delivery_due", "due_at"),)
