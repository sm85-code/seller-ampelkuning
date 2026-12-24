from datetime import datetime, timezone
from sqlalchemy.orm import Session as DB
from sqlalchemy import select
from seller.models import AuditLog, OrderWriteIntent, ProductWriteIntent, StaffScope, User
from seller.auth import audit
from seller.activity import utc
from test_foundation import db
from test_mcp import mcp_env
from test_dashboard import dashboard, get
from test_auth import client


def test_history(dashboard):
    env, session = dashboard
    path = "/api/activity"
    with DB(env.db) as d:
        d.get(User,"staff").staff_owner_id="admin"
        audit(d,"admin","product_price","started",account="A",store_id="A",target_id="P",detail={"before":1,"after":2,"token":"bad"})
        audit(d,"staff","order_arrange","started",account="A",store_id="A",target_id="O",channel="mcp")
        audit(d,"super","easyboss_native_delete_supplier",account="A",channel="mcp")
        audit(d,"super","product_price","started",account="A",store_id="A",target_id="SECRET",channel="dashboard")
        audit(d,"staff","order_arrange","started",account="A",store_id="A",target_id="OWN",channel="dashboard")
        d.flush()
        started = d.scalar(select(AuditLog.created_at).where(AuditLog.target_id=="O"))
        own_started = d.scalar(select(AuditLog.created_at).where(AuditLog.target_id=="OWN"))
        secret_started = d.scalar(select(AuditLog.created_at).where(AuditLog.target_id=="SECRET"))
        audit(d,"other","dashboard_orders",account="B")
        audit(d,"super","custom",account="B",channel="system")
        audit(d,"staff","dashboard_other",account="A")
        d.add(AuditLog(id="old",actor_id="admin",account_id="A",operation="easyboss_list_stores",outcome="ok",
                       created_at=datetime(2026,12,11,17,tzinfo=timezone.utc)))
        d.add(AuditLog(id="unknown",operation="legacy",outcome="custom",created_at=datetime(2026,12,11,16,59,tzinfo=timezone.utc)))
        d.add(OrderWriteIntent(account_id="A",store_id="A",order_id="O",package_id="P",created_at=started))
        d.add(OrderWriteIntent(account_id="A",store_id="A",order_id="OWN",package_id="P",created_at=own_started))
        d.add(ProductWriteIntent(account_id="A",store_id="A",product_id="SECRET",kind="price",value_hash="y"*64,status="applied",before_value={},after_value={},created_at=secret_started))
        d.add(ProductWriteIntent(account_id="B",store_id="B",product_id="P",kind="price",value_hash="x"*64,status="applied",before_value={"sku":1},after_value={"sku":2}))
        d.commit()
    s,a,st=session("super"),session("admin"),session("staff")
    assert client().get(path).status_code == 401
    assert s.get(path,params={"page_size":101}).status_code == 422
    assert s.get(path).json()["total"] == 7
    assert a.get(path).json()["total"] == 2
    for c in (a,st):
        visible=c.get(path,params={"include_reads":True}).json()
        assert all(x["actor"]["role"]!="super_admin" and x["channel"]!="mcp" for x in visible["items"])
        assert all(x["id"]!="super" for x in visible["actors"])
        assert c.get(path,params={"channel":"mcp","include_reads":True}).json()["total"]==0
        assert c.get(path,params={"actor_id":"super","include_reads":True}).json()["total"]==0
        assert c.get("/api/admin/audit-logs").status_code==403
    assert st.get(path).json()["total"] == 1
    assert st.get(path,params={"include_reads":True,"category":"baca"}).json()["items"][0]["operation_label"]=="Baca data dashboard"
    assert a.get(path,params={"account_id":"B"}).json()["total"] == 0
    assert st.get(path,params={"actor_id":"admin"}).json()["total"] == 0
    assert s.get(path,params={"page":2,"page_size":1}).json()["total"] == 7
    result=s.get(path,params={"include_reads":True,"channel":"mcp","category":"baca","operation":"easyboss_list_stores",
                              "outcome":"ok","date_from":"2026-12-12","date_to":"2026-12-12"}).json()
    assert result["total"] == 1 and result["items"][0]["channel_label"] == "ChatGPT"
    assert result["items"][0]["created_at"] == "2026-12-11T17:00:00Z"
    assert utc(datetime(2026,12,12)) == "2026-12-12T00:00:00Z"
    assert s.get(path,params={"channel":"system"}).json()["total"] == 1
    assert next(x for x in s.get(path,params={"operation":"product_price"}).json()["items"] if x["target_id"]=="P")["detail"] == {"before":1,"after":2}
    assert s.get(path+"/changes").json()["total"] == 4
    assert a.get(path+"/changes").json()["total"] == 1
    assert a.get(path+"/changes").json()["items"][0]["target"] == "OWN"
    assert st.get(path+"/changes").json()["total"] == 1
    assert st.get(path+"/changes").json()["items"][0]["target"] == "OWN"
    with DB(env.db) as d:
        d.get(StaffScope,("staff","A")).store_ids=None
        d.commit()
    assert st.get(path+"/changes").json()["total"] == 1
    # A super-admin cross-account staff grant cannot expose disabled customer history.
    with DB(env.db) as d:
        d.add(StaffScope(user_id="staff",account_id="B",store_ids=None,menus={"orders":["read"]}))
        d.get(User,"admin").module_overrides={"activity":False}
        d.commit()
    assert st.get(path+"/changes").json()["total"] == 0
    assert a.get(path+"/changes").status_code == 403
    assert st.get(path).json()["total"] == 0


def test_overview(dashboard,monkeypatch):
    env, session = dashboard
    from seller import dashboard as module
    from seller.easyboss import BrokerError
    def fake(d,broker,aid,key,args):
        assert key == "_dashboard_overview"
        if env.mode.get("error")=="redirect":
            raise BrokerError("synthetic")
        return {(platform,kind): (None if platform=="lazada" and kind=="stores" else
                {"stores":[{"shopId":"A","status":"normal","operational_status":"active"}],"total":1,"complete":True}
                if kind=="stores" else {"orders":[{"shopId":"A"}],"total":2})
                for platform in ("shopee","tiktok","lazada") for kind in ("stores","orders")}
    monkeypatch.setattr(module,"run_account",fake)
    a,st=session("admin"),session("staff")
    result=get(a,"overview").json()
    assert result["account"]["connection"]=="terhubung"
    assert result["platforms"][0]["active_store_count"]==1
    assert result["platforms"][2]["error"]
    assert result["totals"]["orders_to_process"]==6
    assert get(st,"overview").json()["scope_filtered"]
    with DB(env.db) as d:
        assert [x.operation for x in d.scalars(select(AuditLog))]==["dashboard_overview","dashboard_overview"]
        d.get(StaffScope,("staff","A")).menus={"orders":["read"]}
        d.commit()
    assert get(st,"overview").status_code==403
    env.mode["error"]="redirect"
    result=get(a,"overview").json()
    assert result["account"]["connection"]=="bermasalah"
    assert result["totals"]["orders_to_process"] is None


def test_history_does_not_leak_cross_account_or_revoked_store(dashboard):
    from seller.models import User
    env,session=dashboard
    with DB(env.db) as d:
        d.get(User,"staff").staff_owner_id="admin"
        d.add(StaffScope(user_id="staff",account_id="B",store_ids=["B"],menus={"orders":["read"]}))
        audit(d,"staff","order_arrange","started",account="A",store_id="A",target_id="OWN")
        audit(d,"staff","order_arrange","started",account="A",store_id="X",target_id="REVOKED")
        audit(d,"staff","order_arrange","started",account="B",store_id="B",target_id="FOREIGN")
        audit(d,"staff","staff_change_password")
        d.commit()
    a,b,st,sa=map(session,("admin","other","staff","super"))
    path="/api/activity"
    def targets(c):return {x["target_id"] for x in c.get(path).json()["items"]}
    assert targets(a)=={"OWN","REVOKED",None}
    assert targets(b)==set()
    assert targets(st)=={"OWN","FOREIGN",None}
    assert targets(sa)=={"OWN","REVOKED","FOREIGN",None}
    assert all(x["id"]!="B" for x in a.get(path).json()["accounts"])
    with DB(env.db) as d:
        d.delete(d.get(StaffScope,("staff","B")));d.commit()
    assert targets(st)=={"OWN",None}
    with DB(env.db) as d:
        d.get(User,"admin").module_overrides={"activity":False};d.commit()
    assert st.get(path).status_code==403
