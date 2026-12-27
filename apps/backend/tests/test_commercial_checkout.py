"""Commercial defaults, customer transfer lifecycle and plan boundaries using isolated fixtures."""
from datetime import date,timedelta,timezone
from sqlalchemy.orm import Session as DB
from seller import billing
from seller.models import User,ServicePlan,BillingRate,BillingInvoice,StaffScope,now
from test_foundation import db
from test_mcp import mcp_env
from test_dashboard import dashboard
from test_auth import env,client,admin,approved,PW

def test_checkout(dashboard,monkeypatch):
    e,session=dashboard
    sa,owner,other,staff=map(session,("super","admin","other","staff"))
    from seller.service import staff_limit_for
    with DB(e.db) as d:
        assert staff_limit_for(d,d.get(User,"admin")) is None
    root="/api/admin/billing"
    catalog=owner.get("/api/billing/catalog").json()
    assert catalog["trial_days"]==7 and catalog["annual_free_months"]==2 and catalog["bank_name"]=="BCA"
    plans={p["id"]:p for p in catalog["plans"]}
    assert plans["starter"]["totals"]=={"1":99000,"3":267300,"6":504900,"12":990000}
    assert plans["bisnis"]["staff_limit"]==0 and plans["pro"]["staff_limit"] is None
    assert "reports" not in plans["starter"]["modules"] and "automation" in plans["bisnis"]["modules"]
    assert all("collect_box" not in p["modules"] for p in plans.values())
    assert all(not ({"reports","staff"} & set(plans[k]["modules"])) for k in ("starter","bisnis"))
    assert {"reports","staff"} <= set(plans["pro"]["modules"])
    assert [p["trial_eligible"] for p in catalog["plans"]]==[True,True,False]
    assert "bank_account" not in catalog
    settings=sa.get(root+"/config").json()["commercial_settings"]
    assert settings["bank_account"]=="7895444375"
    update={**settings,"discount_3":20,"discount_6":25,"annual_free_months":1}
    assert owner.put(root+"/config",json={"payment_instructions":"","commercial_settings":update}).status_code==403
    assert sa.put(root+"/config",json={"payment_instructions":"Transfer","commercial_settings":update}).status_code==200
    assert owner.get("/api/billing/catalog").json()["plans"][0]["totals"]["3"]==237600
    assert sa.put(root+"/config",json={"payment_instructions":"","commercial_settings":settings}).status_code==200
    assert sa.put(root+"/config",json={"payment_instructions":"","commercial_settings":{**settings,"discount_3":100}}).status_code==422
    url="/api/billing/invoices"
    args={"plan_id":"starter","duration_months":3}
    assert staff.post(url,json=args).status_code==403
    assert sa.post(url,json=args).status_code==403
    assert owner.post(url,json={**args,"duration_months":2}).status_code==422
    with DB(e.db) as d:
        d.get(User,"admin").service_status="pending";d.commit()
    assert owner.post(url,json=args).status_code==409
    with DB(e.db) as d:
        u=d.get(User,"admin");u.service_status="active";u.service_ends_at=now()+timedelta(days=10)
        prior=u.service_ends_at
        d.get(ServicePlan,"starter").active=False;d.commit()
    assert owner.post(url,json=args).status_code==422
    assert not any(p["id"]=="starter" for p in owner.get("/api/billing/catalog").json()["plans"])
    with DB(e.db) as d:
        d.get(ServicePlan,"starter").active=True;d.commit()
    invoice=owner.post(url,json=args).json()
    assert invoice["payment_status"]=="unpaid" and invoice["base_amount_idr"]==267300 and invoice["amount_idr"]==267300+invoice["unique_code"]
    assert owner.post(url,json=args).json()["id"]==invoice["id"]
    assert owner.get("/api/billing/me").json()["commercial_settings"]==settings
    with monkeypatch.context() as m:
        m.setattr(billing,"CODE_RANGE",range(invoice["unique_code"],invoice["unique_code"]+1))
        assert other.post(url,json=args).status_code==409
    second=other.post(url,json=args).json()
    assert second["amount_idr"]!=invoice["amount_idr"] and second["unique_code"]!=invoice["unique_code"]
    transfer=url+"/"+invoice["id"]+"/transfer"
    assert other.post(transfer,json={"revision":1}).status_code==404
    assert staff.post(transfer,json={"revision":1}).status_code==403
    assert owner.post(transfer,json={"revision":2}).status_code==409
    verified=owner.post(transfer,json={"revision":1}).json()
    assert verified["payment_status"]=="verifying" and verified["revision"]==2
    assert owner.post(transfer,json={"revision":1}).json()["revision"]==2
    assert sa.get(root+"/invoices",params={"status":"verifying"}).json()["total"]==1
    payment=root+"/invoices/"+invoice["id"]+"/payment"
    assert owner.patch(payment,json={"revision":2,"status":"paid"}).status_code==403
    returned=sa.patch(payment,json={"revision":2,"status":"unpaid"}).json()
    assert returned["payment_status"]=="unpaid" and returned["revision"]==3
    with DB(e.db) as d:
        d.get(ServicePlan,"starter").active=False;d.commit()
    assert sa.patch(payment,json={"revision":3,"status":"paid"}).status_code==409
    with DB(e.db) as d:
        d.get(ServicePlan,"starter").active=True;d.commit()
    paid=sa.patch(payment,json={"revision":3,"status":"paid"}).json()
    assert paid["status"]=="paid" and paid["service_applied_at"]
    service=owner.get("/api/service/me").json()
    assert service["plan_id"]=="starter" and "reports" not in service["modules"] and "automation" not in service["modules"]
    with DB(e.db) as d:
        expected=billing.calendar_add(prior.astimezone(billing.WIB),3).astimezone(timezone.utc)
        assert d.get(User,"admin").service_ends_at.replace(tzinfo=timezone.utc)==expected
    assert owner.post(transfer,json={"revision":4}).status_code==409
    assert sa.patch(payment,json={"revision":4,"status":"unpaid"}).json()["status"]=="unpaid"
    assert sa.patch(payment,json={"revision":5,"status":"paid"}).json()["status"]=="paid"
    assert owner.get("/api/service/me").json()==service
    assert owner.get("/api/dashboard/order-automation",params={"account_id":"A"}).status_code==403
    with DB(e.db) as d:
        d.get(BillingRate,"pro").amount_idr=10**12;d.commit()
    assert other.post(url,json={"plan_id":"pro","duration_months":1}).status_code==422
    assert billing.calendar_add(date(2028,1,31),1)==date(2028,2,29)

def test_staff_limits_and_trial(env):
    sa,owner=admin(),client()
    aid=approved(owner,sa)
    uid=owner.get("/api/auth/me").json()["id"]
    assert owner.get("/api/service/me").json()["plan_id"]=="bisnis"
    path="/api/admin/customers/"+uid
    args={"account_id":aid}
    for plan in ("starter","bisnis"):
        assert sa.patch(path,json={"plan_id":plan,"overrides":{"reports":True,"staff":True,"collect_box":True}}).status_code==200
        me=owner.get("/api/auth/me").json()
        assert not ({"reports","collect_box"} & set(me["accounts"][0]["permissions"]))
        assert not me["can_manage_staff"]
        assert owner.get("/api/staff").status_code==403
        assert owner.get("/api/dashboard/collect-box",params=args).status_code==403
        assert owner.get("/api/dashboard/reports",params={**args,"date_from":"2026-12-01","date_to":"2026-12-02"}).status_code==403
    assert sa.patch(path,json={"plan_id":"pro"}).status_code==422
    assert sa.patch(path,json={"plan_id":"pro","status":"active","ends_at":(now()+timedelta(days=30)).isoformat()}).status_code==200
    assert owner.get("/api/staff").status_code==200
    assert owner.get("/api/dashboard/collect-box",params=args).status_code==403
    # Pro may still be configured with a finite staff limit by Super Admin.
    with DB(env.db) as d:
        d.get(ServicePlan,"pro").staff_limit=3
        d.commit()
    ids=[]
    for i in range(4):
        p={"full_name":"Staff Uji","email":f"staff-commercial-{i}@example.invalid","password":PW,
           "easyboss_account_ids":[aid],"permissions":{"home":["read"]}}
        r=owner.post("/api/staff",json=p)
        assert r.status_code==(201 if i<3 else 409),r.text
        if i<3: ids.append(r.json()["id"])
    assert owner.patch("/api/staff/"+ids[0],json={"active":False}).status_code==200
    fourth=owner.post("/api/staff",json=p)
    assert fourth.status_code==201
    ids.append(fourth.json()["id"])
    assert owner.patch("/api/staff/"+ids[0],json={"active":True}).status_code==409
    with DB(env.db) as d:
        from seller.service import allowed
        assert sum(allowed(d,d.get(User,x),uid,"home") for x in ids)==3
        d.get(ServicePlan,"pro").staff_limit=None
        d.commit()
    assert owner.patch("/api/staff/"+ids[0],json={"active":True}).status_code==200
    assert sa.patch(path,json={"plan_id":"bisnis"}).status_code==200
    assert owner.get("/api/staff").status_code==403
    with DB(env.db) as d:
        from seller.service import allowed
        assert not any(allowed(d,d.get(User,x),uid,"home") for x in ids)
    assert sa.patch(path,json={"plan_id":"pro"}).status_code==200
    with DB(env.db) as d:
        from seller.service import allowed
        assert all(allowed(d,d.get(User,x),uid,"home") for x in ids)


def test_cancel_and_vip(dashboard):
    e,session=dashboard
    sa,owner,other,staff=map(session,("super","admin","other","staff"))
    from seller.service import ACTIVE_MODULES
    assert [p["id"] for p in sa.get("/api/admin/service-plans").json()]==["starter","bisnis","pro","vip"]
    assert [p["id"] for p in owner.get("/api/billing/catalog").json()["plans"]]==["starter","bisnis","pro"]
    assert sa.put("/api/admin/service-plans/vip",json={"name":"VIP","modules":["home"]}).status_code==409
    path="/api/admin/customers/admin"
    assert sa.patch(path,json={"plan_id":"vip","status":"vip","overrides":{"orders":False}}).status_code==200
    s=owner.get("/api/service/me").json()
    assert s["status"]=="vip" and s["plan_id"]=="vip" and s["ends_at"] is None and set(s["modules"])==set(ACTIVE_MODULES)
    assert sa.patch(path,json={"status":"active","ends_at":(now()+timedelta(days=30)).isoformat()}).status_code==422
    assert sa.patch(path,json={"plan_id":"starter"}).status_code==422
    assert sa.patch(path,json={"status":"suspended"}).status_code==200
    assert owner.get("/api/service/me").json()["modules"]==[]
    assert sa.patch(path,json={"plan_id":"vip"}).status_code==200
    url="/api/billing/invoices"
    args={"plan_id":"starter","duration_months":1}
    assert owner.post(url,json={**args,"plan_id":"vip"}).status_code==422
    first=owner.post(url,json=args).json()
    cancel=url+"/"+first["id"]+"/cancel"
    assert staff.post(cancel,json={"revision":1}).status_code==403
    assert other.post(cancel,json={"revision":1}).status_code==404
    assert owner.post(cancel,json={"revision":2}).status_code==409
    assert owner.post(cancel,json={"revision":1}).json()["payment_status"]=="cancelled"
    empty=owner.get('/api/billing/me',params={'page':2,'page_size':1}).json()
    assert empty['items']==[] and empty['total']==0 and empty['page']==1
    assert owner.get("/api/service/me").json()["status"]=="vip"
    assert owner.post(cancel,json={"revision":2}).status_code==409
    assert owner.post(url+"/"+first["id"]+"/transfer",json={"revision":2}).status_code==409
    assert sa.patch("/api/admin/billing/invoices/"+first["id"]+"/payment",json={"revision":2,"status":"paid"}).status_code==409
    assert sa.get("/api/admin/billing/invoices",params={"status":"cancelled"}).json()["total"]==1
    second=owner.post(url,json=args).json()
    assert second["id"]!=first["id"]
    assert owner.post(url+"/"+second["id"]+"/transfer",json={"revision":1}).status_code==200
    assert owner.post(url+"/"+second["id"]+"/cancel",json={"revision":2}).status_code==409
    third=owner.post(url,json={"plan_id":"bisnis","duration_months":1}).json()
    for page,expected in ((1,third["id"]),(2,second["id"]),(3,second["id"])):
        result=owner.get("/api/billing/me",params={"page":page,"page_size":1}).json()
        assert result["total"]==2 and result["page"]==min(page,2)
        assert [r["id"] for r in result["items"]]==[expected]
    admin_result=sa.get("/api/admin/billing/invoices",params={"customer_id":"admin","page_size":10}).json()
    assert admin_result["total"]==3
    assert any(r["id"]==first["id"] and r["status"]=="cancelled" for r in admin_result["items"])
