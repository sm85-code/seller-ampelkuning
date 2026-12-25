"""Commercial plans and structured transfer configuration; preserve existing services/invoices."""
from alembic import op
import sqlalchemy as sa
import json

revision = "0017_commercial_billing"
down_revision = "0016_order_label_prints"
branch_labels = None
depends_on = None

DEFAULTS={"bank_name":"BCA","bank_account":"7895444375","bank_holder":"SAEPUL MISBAHUDIN",
          "whatsapp":"081313511101","discount_3":10,"discount_6":15,"annual_free_months":2}
STARTER=["home","stores","orders","products","collect_box","activity","sync"]
BUSINESS=STARTER+["reports","staff","automation"]

def upgrade():
    op.add_column("billing_config",sa.Column("commercial_settings",sa.JSON(),nullable=False,
        server_default=sa.text("'"+json.dumps(DEFAULTS)+"'")))
    op.add_column("service_plans",sa.Column("staff_limit",sa.Integer(),nullable=True))
    for name in ("duration_months","unique_code"):
        op.add_column("billing_invoices",sa.Column(name,sa.Integer(),nullable=True))
    op.add_column("billing_invoices",sa.Column("base_amount_idr",sa.BigInteger(),nullable=True))
    op.add_column("billing_invoices",sa.Column("customer_transferred_at",sa.DateTime(timezone=True),nullable=True))
    db=op.get_bind()
    for plan,name,modules,limit,price in (("starter","Starter",STARTER,0,99000),
            ("bisnis","Bisnis",BUSINESS,3,199000),("pro","Pro",BUSINESS,None,349000)):
        db.execute(sa.text("INSERT INTO service_plans (id,name,modules,active,staff_limit) "
            "VALUES (:id,:name,:modules,true,:limit) ON CONFLICT (id) DO NOTHING")
            .bindparams(sa.bindparam("modules",type_=sa.JSON())),dict(id=plan,name=name,modules=modules,limit=limit))
        db.execute(sa.text("INSERT INTO billing_rates (plan_id,amount_idr,period_days) "
            "VALUES (:id,:price,30) ON CONFLICT (plan_id) DO NOTHING"),dict(id=plan,price=price))

def downgrade():
    # Do not remove plan/rate rows potentially referenced by live invoices or users.
    for name in ("customer_transferred_at","base_amount_idr","unique_code","duration_months"):
        op.drop_column("billing_invoices",name)
    op.drop_column("service_plans","staff_limit")
    op.drop_column("billing_config","commercial_settings")
