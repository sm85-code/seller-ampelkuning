"""Manual billing, independent from existing entitlement and EasyBoss data."""
from alembic import op
import sqlalchemy as sa

revision = "0011_manual_billing"
down_revision = "0010_sync_datasets"
branch_labels = None
depends_on = None


def upgrade():
    config = op.create_table("billing_config",
        sa.Column("id",sa.Integer(),primary_key=True),
        sa.Column("payment_instructions",sa.Text(),nullable=False),
        sa.CheckConstraint("id = 1",name="billing_config_singleton"))
    op.bulk_insert(config,[{"id":1,"payment_instructions":""}])
    op.create_table("billing_rates",
        sa.Column("plan_id",sa.String(40),sa.ForeignKey("service_plans.id"),primary_key=True),
        sa.Column("amount_idr",sa.BigInteger(),nullable=False),
        sa.Column("period_days",sa.Integer(),nullable=False),
        sa.CheckConstraint("amount_idr BETWEEN 0 AND 1000000000000 AND period_days BETWEEN 1 AND 3660",name="billing_rate_bounds"))
    op.create_table("billing_invoices",
        sa.Column("id",sa.String(36),primary_key=True),
        sa.Column("customer_id",sa.String(36),sa.ForeignKey("users.id"),nullable=False),
        sa.Column("plan_id",sa.String(40),sa.ForeignKey("service_plans.id"),nullable=False),
        sa.Column("plan_name",sa.String(100),nullable=False),
        sa.Column("amount_idr",sa.BigInteger(),nullable=False),
        sa.Column("period_start",sa.Date(),nullable=False),
        sa.Column("period_end",sa.Date(),nullable=False),
        sa.Column("due_date",sa.Date(),nullable=False),
        sa.Column("status",sa.String(16),nullable=False),
        sa.Column("revision",sa.Integer(),nullable=False),
        sa.Column("created_by",sa.String(36),sa.ForeignKey("users.id"),nullable=False),
        sa.Column("created_at",sa.DateTime(timezone=True),nullable=False),
        sa.Column("paid_at",sa.DateTime(timezone=True)),
        sa.Column("verified_by",sa.String(36),sa.ForeignKey("users.id")),
        sa.Column("payment_note",sa.Text(),nullable=False),
        sa.Column("service_applied_at",sa.DateTime(timezone=True)),
        sa.CheckConstraint("status IN ('paid','unpaid') AND revision >= 1",name="billing_invoice_state"),
        sa.CheckConstraint("amount_idr BETWEEN 0 AND 1000000000000 AND period_end >= period_start",name="billing_invoice_bounds"),
        sa.CheckConstraint("(status = 'paid' AND paid_at IS NOT NULL AND verified_by IS NOT NULL) OR (status = 'unpaid' AND paid_at IS NULL AND verified_by IS NULL)",name="billing_invoice_verification"))
    op.create_index("ix_billing_invoices_customer_id","billing_invoices",["customer_id"])


def downgrade():
    op.drop_index("ix_billing_invoices_customer_id",table_name="billing_invoices")
    op.drop_table("billing_invoices")
    op.drop_table("billing_rates")
    op.drop_table("billing_config")
