"""VIP entitlement, retire legacy package and retain cancelled invoices."""
from alembic import op
import sqlalchemy as sa

revision = "0018_vip_cancel_invoice"
down_revision = "0017_commercial_billing"
branch_labels = None
depends_on = None

MODULES = ["home","stores","orders","products","reports","collect_box","staff","activity","sync",
           "warehouse","inventory","purchases","finance","erp","automation"]

def upgrade():
    db=op.get_bind()
    db.execute(sa.text("INSERT INTO service_plans (id,name,modules,active,staff_limit) "
                       "VALUES ('vip','VIP',:modules,true,NULL) ON CONFLICT (id) DO NOTHING")
               .bindparams(sa.bindparam("modules",type_=sa.JSON())),{"modules":MODULES})
    db.execute(sa.text("UPDATE service_plans SET active=false WHERE id='standard'"))
    db.execute(sa.text("UPDATE users SET service_plan_id='vip', service_status='vip', "
                       "service_ends_at=NULL, module_overrides=:overrides "
                       "WHERE lower(email)='azfa9store@gmail.com' AND role='account_admin' AND active=true")
               .bindparams(sa.bindparam("overrides",type_=sa.JSON())),{"overrides":{}})
    with op.batch_alter_table("billing_invoices") as batch:
        batch.drop_constraint("billing_invoice_state",type_="check")
        batch.drop_constraint("billing_invoice_verification",type_="check")
        batch.create_check_constraint("billing_invoice_state",
                                      "status IN ('paid','unpaid','cancelled') AND revision >= 1")
        batch.create_check_constraint("billing_invoice_verification",
                                      "(status = 'paid' AND paid_at IS NOT NULL AND verified_by IS NOT NULL) OR "
                                      "(status IN ('unpaid','cancelled') AND paid_at IS NULL AND verified_by IS NULL)")

def downgrade():
    # Downgrade is for disposable databases; production rollback restores a verified backup.
    db=op.get_bind()
    db.execute(sa.text("UPDATE billing_invoices SET status='unpaid', payment_note='Dibatalkan sebelum downgrade' WHERE status='cancelled'"))
    with op.batch_alter_table("billing_invoices") as batch:
        batch.drop_constraint("billing_invoice_state",type_="check")
        batch.drop_constraint("billing_invoice_verification",type_="check")
        batch.create_check_constraint("billing_invoice_state","status IN ('paid','unpaid') AND revision >= 1")
        batch.create_check_constraint("billing_invoice_verification",
                                      "(status = 'paid' AND paid_at IS NOT NULL AND verified_by IS NOT NULL) OR "
                                      "(status = 'unpaid' AND paid_at IS NULL AND verified_by IS NULL)")
    db.execute(sa.text("UPDATE users SET service_status='legacy',service_plan_id=NULL WHERE service_plan_id='vip'"))
    db.execute(sa.text("DELETE FROM service_plans WHERE id='vip'"))
    db.execute(sa.text("UPDATE service_plans SET active=true WHERE id='standard'"))
