from datetime import timedelta
from uuid import uuid4
from sqlalchemy.orm import Session as DB
from sqlalchemy import select
from seller.models import BillingInvoice,User,AuditLog,now
from seller.billing import WIB
from test_foundation import db
from test_mcp import mcp_env
from test_dashboard import dashboard


def payload(customer="admin",**changes):
    today=now().astimezone(WIB).date()
    return {"id":str(uuid4()),"customer_id":customer,"plan_id":"starter","amount_idr":125000,
            "period_start":today.isoformat(),"period_end":(today+timedelta(days=30)).isoformat(),
            "due_date":(today-timedelta(days=1)).isoformat(),**changes}


def test_manual_billing_lifecycle(dashboard):
    env,session=dashboard
    sa,owner,other,staff=map(session,("super","admin","other","staff"))
    base="/api/admin/billing"
    assert owner.get(base+"/config").status_code==403
    assert staff.get("/api/billing/me").status_code==403
    assert sa.get("/api/billing/me").status_code==403
    initial=sa.get(base+"/config").json()
    assert initial["payment_instructions"]=="" and set(initial["rates"])=={"starter","bisnis","pro"}
    assert sa.put(base+"/config",json={"payment_instructions":"Transfer manual; konfirmasi ke pengurus."}).status_code==200
    assert sa.put(base+"/rates/missing",json={"amount_idr":10,"period_days":30}).status_code==404
    assert sa.put("/api/admin/service-plans/custom",json={"name":"Custom","modules":["home","orders"]}).status_code==200
    assert sa.put(base+"/rates/custom",json={"amount_idr":125000,"period_days":30}).status_code==200
    assert sa.put(base+"/rates/custom",json={"amount_idr":140000,"period_days":31}).status_code==200
    assert sa.put(base+"/rates/starter",json={"amount_idr":-1,"period_days":30}).status_code==422
    assert owner.get("/api/billing/me").json()["payment_instructions"].startswith("Transfer manual")
    assert owner.get("/api/billing/me").json()["items"]==[]
    args=payload()
    path=base+"/invoices"
    assert owner.post(path,json=args).status_code==403
    assert sa.post(path,json=payload("missing")).status_code==409
    assert sa.post(path,json=payload("staff")).status_code==409
    assert sa.post(path,json=payload(plan_id="missing")).status_code==422
    assert sa.post(path,json=payload(period_end="2000-01-01")).status_code==422
    with DB(env.db) as d:
        d.get(User,"other").service_status="pending";d.commit()
    assert sa.post(path,json=payload("other")).status_code==409
    with DB(env.db) as d:
        d.get(User,"other").service_status="legacy";d.commit()
    response=sa.post(path,json=args);assert response.status_code==201,response.text
    inv=response.json();assert inv["status"]=="unpaid" and inv["overdue"] and inv["amount_idr"]==125000
    assert sa.post(path,json=args).json()["id"]==inv["id"]
    assert sa.post(path,json={**args,"amount_idr":1}).status_code==409
    assert sa.post(path,json=payload("other")).status_code==201
    assert sa.get(path).json()["total"]==2
    assert sa.get(path,params={"customer_id":"admin","status":"unpaid"}).json()["total"]==1
    assert len(sa.get(path,params={"page":2,"page_size":1}).json()["items"])==1
    mine=owner.get("/api/billing/me").json()["items"]
    assert len(mine)==1 and mine[0]["id"]==inv["id"] and "verified_by" not in mine[0]
    assert other.get("/api/billing/me").json()["items"][0]["id"]!=inv["id"]
    invoice=path+"/"+inv["id"]
    payment=invoice+"/payment"
    activate=invoice+"/activate"
    assert owner.patch(payment,json={"revision":1,"status":"paid"}).status_code==403
    assert sa.patch(path+"/missing/payment",json={"revision":1,"status":"paid"}).status_code==404
    assert sa.post(activate,json={"revision":1}).status_code==409
    before=owner.get("/api/service/me").json()
    assert sa.patch(payment,json={"revision":1,"status":"unpaid"}).json()["revision"]==1
    paid=sa.patch(payment,json={"revision":1,"status":"paid","payment_note":"Verifikasi manual"}).json()
    assert paid["status"]=="paid" and paid["paid_at"] and paid["verified_by"]=="super" and not paid["overdue"]
    assert owner.get("/api/service/me").json()==before
    assert sa.patch(payment,json={"revision":1,"status":"unpaid"}).status_code==409
    corrected=sa.patch(payment,json={"revision":2,"status":"paid","payment_note":"Catatan diperbarui"}).json()
    assert corrected["revision"]==3 and corrected["paid_at"]==paid["paid_at"]
    applied=sa.post(activate,json={"revision":3});assert applied.status_code==200,applied.text
    assert applied.json()["service"]["status"]=="active" and applied.json()["invoice"]["service_applied_at"]
    assert sa.post(activate,json={"revision":4}).status_code==409
    reversed=sa.patch(payment,json={"revision":4,"status":"unpaid","payment_note":"Koreksi verifikasi"}).json()
    assert reversed["status"]=="unpaid" and reversed["paid_at"] is None and reversed["verified_by"] is None
    assert owner.get("/api/service/me").json()["status"]=="active"  # deliberate separation
    assert sa.patch(payment,json={"revision":5,"status":"paid"}).json()["status"]=="paid"
    with DB(env.db) as d:
        logs=list(d.scalars(select(AuditLog).where(AuditLog.target_id==inv["id"])))
        assert {"billing_invoice_create","billing_payment_update","billing_service_apply"}<={x.operation for x in logs}
        assert len([x for x in logs if x.operation=="billing_payment_update"])==4


def test_invoice_activation_guards(dashboard):
    env,session=dashboard
    sa=session("super")
    today=now().astimezone(WIB).date()
    base="/api/admin/billing/invoices"
    def make(**changes):
        r=sa.post(base,json=payload(**changes));assert r.status_code==201,r.text
        path=base+"/"+r.json()["id"]
        assert sa.patch(path+"/payment",json={"revision":1,"status":"paid"}).status_code==200
        return path+"/activate"
    expired=make(period_start=(today-timedelta(days=30)).isoformat(),period_end=(today-timedelta(days=1)).isoformat())
    assert sa.post(expired,json={"revision":2}).status_code==409
    future=make(period_start=(today+timedelta(days=50)).isoformat(),period_end=(today+timedelta(days=80)).isoformat())
    assert sa.post(future,json={"revision":2}).status_code==409
    short=make(period_end=(today+timedelta(days=2)).isoformat())
    with DB(env.db) as d:
        u=d.get(User,"admin");u.service_status="active";u.service_ends_at=now()+timedelta(days=20);d.commit()
    assert sa.post(short,json={"revision":2}).status_code==409
    long=make(period_end=(today+timedelta(days=40)).isoformat())
    with DB(env.db) as d:
        d.get(User,"admin").active=False;d.commit()
    assert sa.post(long,json={"revision":2}).status_code==409
    with DB(env.db) as d:
        d.get(User,"admin").active=True;d.commit()
    assert sa.post(long,json={"revision":2}).status_code==200
