"""Stage 1D dashboard contract and isolation with real read executor, mocked EasyBoss."""
from datetime import timedelta
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session as DB
from seller.auth import COOKIE, token_digest, configure
from seller.models import User, DashboardSession, StaffScope, EasyBossAccount, AccountRequest, now
from seller.main import app
from test_mcp import mcp_env
from test_foundation import db
from test_auth import env, client, admin, sign, approved

@pytest.fixture
def dashboard(mcp_env):
    configure(app,mcp_env.db,mcp_env.box,mcp_env.broker)
    with DB(mcp_env.db) as d:
        d.add(User(id="other",email="other@example.invalid",role="account_admin",active=True))
        d.flush()
        d.get(EasyBossAccount,"B").owner_id="other"
        d.add(StaffScope(user_id="staff",account_id="A",store_ids=["A"],
                         menus={m:["read"] for m in ("home","stores","orders","products","reports","collect_box")}))
        for uid in ("admin","other","staff","super"):
            d.add(DashboardSession(token_hash=token_digest("test-only-"+uid),user_id=uid,expires_at=now()+timedelta(hours=1)))
        d.commit()
    def session(uid):
        c=TestClient(app,base_url="https://seller.ampelkuning.com")
        c.cookies.set(COOKIE,"test-only-"+uid)
        return c
    yield mcp_env, session
    for attr in ("engine","box","broker"):
        delattr(app.state,attr)

def get(c,path,aid="A",**kw):
    return c.get("/api/dashboard/"+path,params={"account_id":aid,**kw})

def test_dashboard_reads(dashboard):
    env, session=dashboard
    a,b,s=session("admin"),session("other"),session("super")
    assert client().get("/api/accounts").status_code==401
    assert client().get("/api/dashboard/orders?account_id=A").status_code==401
    assert [x["id"] for x in a.get("/api/accounts").json()]==["A"]
    assert [x["id"] for x in b.get("/api/accounts").json()]==["B"]
    assert {x["id"] for x in s.get("/api/accounts").json()}=={"A","B"}
    assert a.get("/api/accounts").json()[0]["session_status"]=="available"
    assert get(a,"summary").json()["recent_orders"][0]["platformOrderSn"]=="ORDER-A"
    assert get(a,"stores").json()["stores"][0]["shopId"]=="A"
    assert get(a,"orders").json()["orders"][0]["platformOrderSn"]=="ORDER-A"
    assert get(a,"orders/ORDER-A").json()["order"]["shopId"]=="A"
    assert get(a,"orders/DOES-NOT-EXIST").status_code==404
    assert get(a,"products").json()["products"][0]["itemId"]=="A"
    assert get(a,"products/A").json()["product"]["itemId"]=="A"
    assert get(a,"products/B").status_code==404
    assert get(a,"collect-box").json()["quota"]["maxLimit"]==10
    report=get(a,"reports",date_from="2026-12-01",date_to="2026-12-12").json()
    assert report["orderCount"] is None and report["refresh_pending"]
    assert get(b,"orders","B").json()["orders"][0]["shopId"]=="B"
    assert get(s,"orders","B").json()["orders"][0]["shopId"]=="B"
    before=len(env.seen)
    assert get(a,"orders","B").status_code==403
    assert get(a,"orders","missing").status_code==403
    assert len(env.seen)==before
    assert get(a,"orders",page=0).status_code==403
    assert get(a,"reports",date_from="2026-12-12",date_to="2026-12-01").status_code==403
    assert get(a,"stores").headers["cache-control"]=="no-store"
    assert a.post("/api/dashboard/orders?account_id=A").status_code==405
    env.mode["error"]="redirect"
    assert get(a,"orders").status_code==503
    env.mode["error"]="identity"
    assert get(a,"orders").status_code==403
    with DB(env.db) as d:
        assert d.get(EasyBossAccount,"A").state=="quarantined"

@pytest.mark.parametrize("mode", ["expiry-identity", "expiry-business"])
def test_overview_recovers_expired_session(dashboard, mode):
    env, session=dashboard
    env.mode["error"]=mode
    response=get(session("admin"),"overview")
    assert response.status_code==200
    assert response.json()["account"]["connection_label"]=="Terhubung"
    assert env.relogins==["a@example.invalid"]
    env.mode["error"] = "redirect"
    partial = get(session("admin"), "overview").json()
    assert all(p["error"] for p in partial["platforms"])
    assert all(v is None for v in partial["totals"].values())

def test_overview_uses_single_identity_and_preserves_scope(dashboard):
    from seller.easyboss import IDENTITY
    env, session = dashboard
    a = session("admin")
    assert a.get("/api/auth/me").json()["accounts"] == a.get("/api/accounts").json()
    before = len(env.seen)
    result = get(a,"overview").json()
    assert result["account"]["connection"] == "terhubung"
    assert sum(x[2] == IDENTITY for x in env.seen[before:]) == 1
    assert [p["platform"] for p in result["platforms"]] == ["shopee","tiktok","lazada"]
    restricted = get(session("staff"),"overview").json()
    assert restricted["scope_filtered"]
    assert all(v is None for v in restricted["totals"].values())
    assert get(session("other"),"overview").status_code == 403
    env.mode["error"] = "identity"
    assert get(a,"overview").status_code == 403

def test_staff_scope(dashboard):
    env, session=dashboard
    c=session("staff")
    assert [x["id"] for x in c.get("/api/accounts").json()]==["A"]
    assert get(c,"orders","B").status_code==403
    assert get(c,"orders",store_id="B").status_code==403
    assert get(c,"stores").json()["stores"][0]["shopId"]=="A"
    res=get(c,"orders",store_id="A").json()
    assert res["total"] is None and res["scope_filtered"] and "next_page" not in res
    assert get(c,"summary").json()["store_count"] is None
    assert get(c,"products").json()["products"]==[] # no proven shopId in upstream product fixture
    assert get(c,"orders/ORDER-A").status_code==200
    assert get(c,"collect-box").status_code==403
    assert get(c,"reports",date_from="2026-12-01",date_to="2026-12-12").status_code==403
    with DB(env.db) as d:
        grant=d.get(StaffScope,("staff","A"))
        grant.store_ids=["OTHER"]
        d.commit()
    assert get(c,"orders").json()["orders"]==[]
    assert get(c,"orders/ORDER-A").status_code==404
    assert get(c,"orders/DOES-NOT-EXIST").status_code==404
    with DB(env.db) as d:
        grant=d.get(StaffScope,("staff","A"))
        grant.store_ids=[]
        d.commit()
    assert get(c,"orders").status_code==403
    with DB(env.db) as d:
        grant=d.get(StaffScope,("staff","A"))
        grant.store_ids=None
        grant.menus={"stores":["read"]}
        d.commit()
    assert get(c,"stores").status_code==200
    assert get(c,"orders").status_code==403
    assert c.get("/api/admin/mcp-status").status_code==403
    assert c.patch("/api/admin/users/admin",json={"active":False}).status_code==403

def test_admin_controls(env):
    s=admin(); c=client()
    aid=approved(c,s)
    from test_auth import paid_pro
    paid_pro(c,s)
    uid=c.get("/api/auth/me").json()["id"]
    assert c.get("/api/admin/mcp-status").status_code==403
    assert s.get("/api/admin/mcp-status").json()["active_clients"]==0
    assert s.get("/api/admin/mcp-status").json()["live_verified"] is False
    assert s.patch("/api/admin/users/missing",json={"active":False}).status_code==404
    assert s.patch("/api/admin/users/"+s.get("/api/auth/me").json()["id"],json={"active":False}).status_code==403
    assert s.patch("/api/admin/users/"+uid,json={"active":False}).json()["active"] is False
    assert c.get("/api/auth/me").status_code==401
    assert s.patch("/api/admin/users/"+uid,json={"active":True}).json()["active"] is True
    pending=sign(client(),"pending@example.invalid").json()["requester_id"]
    assert s.patch("/api/admin/users/"+pending,json={"active":True}).status_code==409
    staff=s.post("/api/staff",json={"full_name":"Staff","email":"staff@example.invalid","password":"synthetic-only-123","easyboss_account_ids":[aid],"permissions":{"home":["read"]}}).json()["id"]
    assert s.delete("/api/staff/"+staff).status_code==200
    assert s.patch("/api/admin/users/"+staff,json={"active":True}).status_code==409

def test_order_counts_scope(dashboard):
    _,session=dashboard
    assert get(session("admin"),"order-counts",tab="waitProcess").json()=={"count":1,"tab":"waitProcess","status_counts":{"to_process":1,"to_ship":0}}
    assert get(session("staff"),"order-counts",tab="waitShip").json()=={"count":0,"tab":"waitShip","status_counts":{"to_process":1,"to_ship":0}}
    assert get(session("staff"),"order-counts",store_id="OTHER").status_code==403
    assert get(session("admin"),"order-counts",tab="waitReceiverConfirm").json()=={"count":103,"tab":"waitReceiverConfirm"}
    assert get(session("staff"),"order-counts",tab="waitReceiverConfirm").json()=={"count":4,"tab":"waitReceiverConfirm"}
    assert get(session("admin"),"order-counts",tab="invalid").status_code==403
    assert get(session("admin"),"order-counts",platform="tiktok").status_code==503


def test_home_snapshot_summary(dashboard,monkeypatch):
    from seller.models import SyncDataset, Session
    from seller.order_period import period_range, native_bounds
    from seller import dashboard as dash
    env,session=dashboard
    c=session("admin")
    def no_live(*args,**kw):
        pytest.fail("Home snapshot must not contact EasyBoss")
    monkeypatch.setattr(dash,"run_account",no_live)
    flags={"snapshot_only":True}
    cold=get(c,"overview",**flags).json()
    assert cold["refresh_pending"] and cold["totals"]["orders_today"] is None
    assert cold["account"]["connection_source"]=="stored_session"
    lower,_=native_bounds(*period_range("today",None,None))
    stamp=lower.isoformat(" ",timespec="seconds")
    with DB(env.db) as d:
        for platform in ("shopee","tiktok","lazada"):
            stores=d.get(SyncDataset,("A","stores:"+platform))
            stores.snapshot=[{"platform":platform,"shopId":"A","status":"normal","operational_status":"active"},
                             {"platform":platform,"shopId":"OTHER","status":"disabled","operational_status":"inactive"}]
            stores.row_count=2;stores.status="success";stores.synced_at=now();stores.requested_at=now()-timedelta(minutes=1)
            orders=d.get(SyncDataset,("A","orders:"+platform))
            orders.snapshot=[{"platform":platform,"shopId":shop,"opOrderPackageId":str(i),"platformOrderSn":str(i),"gmtOrderStart":stamp,
                              "currency":"IDR","orderAmount":str(1000*i),"order_status":status,"appPackageOperateStatus":workflow}
                             for i,shop,status,workflow in ((1,"A","to_process","wait_audit"),(2,"A","to_ship","wait_ship"),(3,"A","shipping","ship_success"),(4,"OTHER","cancelled","ship_fail"),(5,"OTHER","return","ship_success"),(6,"OTHER","unpaid","wait_audit"))]
            orders.row_count=6;orders.status="success";orders.synced_at=now()-timedelta(minutes=20);orders.requested_at=orders.synced_at
        d.get(EasyBossAccount,"A").write_enabled=True
        d.commit()
    r=get(c,"overview",**flags).json()
    assert r["source"]=="snapshot" and r["stale"] and r["refresh_pending"]
    assert r["totals"]=={"store_count":3,"active_store_count":3,"orders_to_process":3,"orders_to_ship":3,"orders_shipping":3,"orders_today":9,"turnover_today":"18000"}
    assert all(p["orders_today"]==3 and p["turnover_today"]=="6000" for p in r["platforms"])
    assert r["write_mode"]["user_can_write_orders"] and r["account"]["connection"]=="terhubung"
    scoped=get(session("staff"),"overview",**flags).json()
    assert scoped["scope_filtered"] and scoped["totals"]["orders_today"]==9 and scoped["totals"]["turnover_today"]=="18000"
    assert scoped["totals"]["store_count"]==3 and not scoped["write_mode"]["user_can_write_orders"]
    assert get(session("other"),"overview",**flags).status_code==403
    with DB(env.db) as d:
        d.get(StaffScope,("staff","A")).menus={"home":["read"]}
        d.delete(d.get(Session,"A"))
        stores=d.get(SyncDataset,("A","stores:tiktok"))
        stores.snapshot=[{"platform":"tiktok","shopId":"A","status":"normal","operational_status":"unknown"}];stores.row_count=1
        d.commit()
    restricted=get(session("staff"),"overview",**flags).json()
    assert all(v is None for v in restricted["totals"].values())
    assert restricted["account"]["connection"]=="bermasalah"
    assert get(c,"overview",**flags).json()["totals"]["active_store_count"] is None
    original=dash.scope_for
    calls=[]
    def changed(*args,**kw):
        result=original(*args,**kw)
        calls.append(result)
        return result if len(calls)==1 else ["A"]
    with monkeypatch.context() as m:
        m.setattr(dash,"scope_for",changed)
        assert get(c,"overview",**flags).status_code==403


def test_sales_report_excludes_cancelled_and_keeps_financial_source(dashboard):
    from seller.models import SyncDataset, VerifiedStoreDirectory
    from seller.sales_report import period_rows, sales_values
    from datetime import date
    env,session=dashboard
    c=session("admin")
    dates={"date_from":"2026-12-19","date_to":"2026-12-25"}
    env.mode["report_finance"]={
        "shopee":{"orderCount":4,"exchangedOrderAmount":99999,"exchangedOrderProfit":4000,
                  "exchangedEscrowAmount":6000,"exchangedOrderAlreadySettledAmountTotal":1000,
                  "exchangedOrderUnSettledAmountTotal":5000,"exchangedCostAmount":20,"exchangedRefundAmount":10},
        "tiktok":{"orderCount":1,"exchangedOrderAmount":99999,"exchangedEscrowAmount":500,
                  "exchangedOrderAlreadySettledAmountTotal":0,"exchangedOrderUnSettledAmountTotal":500,
                  "exchangedRefundAmount":0},
        "lazada":{"orderCount":0}}
    with DB(env.db) as d:
        def row(platform,pkg,sn,status,value,start="2026-12-19 01:00:00",settled=None):
            return {"platform":platform,"shopId":"A","opOrderPackageId":pkg,"platformOrderSn":sn,
                    "order_status":status,"currency":"IDR","orderAmount":value,"gmtOrderStart":start,"gmtSettlement":settled}
        for platform,rows in {
            "shopee":[row("shopee","1","ONE","completed","1000",settled="2026-12-25 23:59:59"),
                      row("shopee","2","ONE","completed","1000.00",settled="2026-12-25 23:59:59"),
                      row("shopee","3","TWO","cancelled","9000",settled="2026-12-20 01:00:00"),
                      row("shopee","4","THREE","to_ship","2500"),
                      row("shopee","5","OLD","completed","700",start="2026-12-19 00:59:59",settled="2026-12-19 01:00:00"),
                      row("shopee","6","NEXT","completed","800",start="2026-12-26 01:00:00",settled="2026-12-26 01:00:00")],
            "tiktok":[row("tiktok","1","ONE","shipping","500")],
            "lazada":[]}.items():
            d.add(SyncDataset(account_id="A",dataset="orders:"+platform,status="success",snapshot=rows,
                              row_count=len(rows),synced_at=now(),interval_minutes=30))
        d.add(VerifiedStoreDirectory(account_id="A",platform="shopee",store_ids=["A"],removed_ids=["deleted-shop"],verified_at=now()))
        d.commit()
    r=get(c,"reports",platform="shopee",**dates).json()
    assert r["orderCount"]==2 and r["cancelledCount"]==1 and r["exchangedOrderAmount"]=="3500"
    assert r["exchangedEscrowAmount"]=="6000" and r["exchangedOrderUnSettledAmountTotal"]=="5000"
    assert r["exchangedOrderAlreadySettledAmountTotal"]=="1000" and r["exchangedCostAmount"]=="20" and r["exchangedRefundAmount"]=="10"
    from seller.mcp_catalog import CATALOG
    calls=[fields for aid,method,path,fields in env.seen if path==CATALOG["reports"].path]
    assert calls[-1]["shopIds[0]"]==["A"] and "deleted-shop" not in str(calls[-1])
    assert "exchangedOrderProfit" not in r
    r=get(c,"reports",platform="",**dates).json()
    assert r["orderCount"]==3 and r["cancelledCount"]==1 and r["exchangedOrderAmount"]=="4000"
    assert r["exchangedEscrowAmount"]=="6500" and r["exchangedCostAmount"] is None
    assert r["exchangedOrderAlreadySettledAmountTotal"]=="1000" and r["exchangedOrderUnSettledAmountTotal"]=="5500" and r["exchangedRefundAmount"]=="10"
    r=get(c,"reports",platform="lazada",**dates).json()
    assert r["orderCount"]==0 and all(r[k]=="0" for k in ("exchangedOrderAmount","exchangedEscrowAmount","exchangedOrderAlreadySettledAmountTotal","exchangedOrderUnSettledAmountTotal","exchangedCostAmount","exchangedRefundAmount"))
    r=get(c,"reports",platform="shopee",basis="settlement",**dates).json()
    assert r["orderCount"]==2 and r["cancelledCount"]==1 and r["exchangedOrderAmount"]=="1700"
    assert get(c,"reports",platform="bogus",**dates).status_code==403
    assert get(session("staff"),"reports",platform="",**dates).status_code==403
    assert get(session("other"),"reports",platform="",**dates).status_code==403
    assert sales_values([row("shopee","1","ONE","unknown","1000")])["orderCount"] is None
    assert sales_values([row("shopee","1","ONE","completed","1000"),row("shopee","2","ONE","completed","9000")])["exchangedOrderAmount"] is None
    assert sales_values([row("shopee","1","ONE","completed",None)])["exchangedOrderAmount"] is None
    assert period_rows([row("shopee","1","ONE","completed","1000",settled="bad")],"shopee",(date(2026,12,19),date(2026,12,25)),"settlement") is None
    env.mode["error"]="redirect"
    assert get(c,"reports",platform="",**dates).status_code==503
