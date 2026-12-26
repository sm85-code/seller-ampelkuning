from datetime import timedelta
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session as DB
from seller import sync_engine as eng
from seller.store_directory import policy, reconcile, filter_response, store_ids
from seller.models import (AutoOrderRule, StoreVisibility, VerifiedStoreDirectory, SyncDataset,
                           AuditLog, OrderWriteIntent, StaffScope, PushDevice, PushDelivery, now)
from seller.easyboss import BrokerError, RateLimited
from seller.auth import audit
from test_dashboard import dashboard, get
from test_foundation import db
from test_mcp import mcp_env


def slot(d, aid, name, rows):
    d.add(SyncDataset(account_id=aid,dataset=name,status="success",synced_at=now(),snapshot=rows,row_count=len(rows)))


def test_deleted_store_full_sync(dashboard, monkeypatch):
    env,session=dashboard
    keep={"shopId":"A","platform":"shopee","status":"normal"}
    gone={"shopId":"gone","platform":"shopee","status":"normal"}
    with DB(env.db) as d:
        slot(d,"A","stores:shopee",[keep,gone])
        slot(d,"A","orders:shopee",[keep,gone])
        slot(d,"A","products:shopee:onsale",[keep,gone])
        slot(d,"A","tracking:normal",[gone,keep,{"shopId":"gone","platform":"tiktok"}])
        slot(d,"B","orders:shopee",[gone])
        for aid,actor,sid in (("A","admin","gone"),("A","admin","A"),("B","other","gone")):
            d.add(AutoOrderRule(account_id=aid,store_id=sid,platform="shopee",actor_id=actor,enabled=False))
            d.add(StoreVisibility(account_id=aid,store_id=sid,platform="shopee",hidden=False))
        d.flush()
        d.get(SyncDataset,("A","products:shopee:onsale")).marketplace_failed_stores=["gone","A"]
        d.get(StaffScope,("staff","A")).store_ids=["gone","A"]
        d.add(PushDevice(id="device",user_id="admin",endpoint_hash="a"*64,subscription_ciphertext="synthetic"))
        d.flush()
        d.add(PushDelivery(device_id="device",account_id="A",store_id="gone",payload={}))
        audit(d,"admin","order_arrange","started",account="A",store_id="gone",target_id="GONE",order_id="GONE")
        audit(d,"admin","order_arrange","started",account="A",store_id="A",target_id="KEEP")
        audit(d,"other","order_arrange","started",account="B",store_id="gone",target_id="OTHER")
        d.add(OrderWriteIntent(account_id="A",store_id="gone",order_id="GONE",package_id="P"))
        d.commit()
        eng.enqueue(d,"A","stores:shopee")
    monkeypatch.setattr(eng,"run_account",lambda *a:{"stores":[keep],"total":1,"complete":True})
    with DB(env.db) as d:
        assert eng.refresh_one(d,env.broker)
        assert d.get(AutoOrderRule,("A","gone")) is None
        assert d.get(StoreVisibility,("A","shopee","gone")) is None
        assert d.get(AutoOrderRule,("A","A")) and d.get(AutoOrderRule,("B","gone"))
        assert d.get(StoreVisibility,("B","shopee","gone"))
        assert d.get(StaffScope,("staff","A")).store_ids==["A"]
        assert not list(d.scalars(select(PushDelivery)))
        assert d.get(OrderWriteIntent,("A","gone","GONE"))
        assert d.scalar(select(AuditLog).where(AuditLog.target_id=="GONE"))
        assert d.get(SyncDataset,("A","orders:shopee")).snapshot==[keep]
        assert d.get(SyncDataset,("A","products:shopee:onsale")).row_count==1
        assert d.get(SyncDataset,("A","products:shopee:onsale")).marketplace_failed_stores==["A"]
        assert d.get(SyncDataset,("B","orders:shopee")).snapshot==[gone]
        # Another marketplace has not yet been verified; do not delete its data.
        assert d.get(VerifiedStoreDirectory,("A","shopee")).removed_ids==["gone"]
        assert d.get(SyncDataset,("A","tracking:normal")).snapshot==[keep,{"shopId":"gone","platform":"tiktok"}]
        assert policy(d,"A").missing("gone","shopee")
        assert not policy(d,"B").missing("gone","shopee")
        assert not policy(d,"A").missing(None)
    a=session("admin"); superuser=session("super")
    assert [r["store_id"] for r in a.get("/api/dashboard/order-automation",params={"account_id":"A"}).json()["rules"]]==["A"]
    assert "GONE" not in [r["target_id"] for r in a.get("/api/activity").json()["items"]]
    assert "OTHER" in [r["target_id"] for r in superuser.get("/api/activity").json()["items"]]
    assert superuser.get("/api/activity/changes").json()["total"]==0
    assert not any(r.get("order_id")=="GONE" for r in superuser.get("/api/admin/audit-logs").json())


@pytest.mark.parametrize("failure",["partial","rate","duplicate","wrong_platform","invalid_id"])
def test_failed_directory_never_removes(dashboard,monkeypatch,failure):
    env,_=dashboard
    with DB(env.db) as d:
        d.add(AutoOrderRule(account_id="A",store_id="old",platform="shopee",actor_id="admin"))
        d.add(StoreVisibility(account_id="A",store_id="old",platform="shopee",hidden=True))
        d.commit()
        eng.enqueue(d,"A","stores:shopee")
    def read(*args):
        if failure=="rate":
            raise RateLimited(60)
        rows={"partial":[],"duplicate":[{"shopId":"A"},{"shopId":"A"}],
              "wrong_platform":[{"shopId":"A","platform":"tiktok"}],
              "invalid_id":[{"shopId":True}]}[failure]
        return {"stores":rows,"total":len(rows)+(failure=="partial"),"complete":failure!="partial"}
    monkeypatch.setattr(eng,"run_account",read)
    with DB(env.db) as d:
        assert eng.refresh_one(d,env.broker)
        assert d.get(AutoOrderRule,("A","old")) and d.get(StoreVisibility,("A","shopee","old"))
        assert d.get(VerifiedStoreDirectory,("A","shopee")) is None


def test_empty_and_reappearance(dashboard):
    env,_=dashboard
    with DB(env.db) as d:
        d.add(AutoOrderRule(account_id="A",store_id="orphan",platform="shopee",actor_id="admin"))
        d.add(StoreVisibility(account_id="A",store_id="orphan",platform="shopee",hidden=True))
        slot(d,"A","orders:shopee",[{"shopId":"orphan"}])
        d.commit()
        reconcile(d,"A","shopee",[])
        d.commit()
        assert policy(d,"A").missing("orphan")
        assert not policy(d,"A").missing("unverified","tiktok")
        assert d.get(SyncDataset,("A","orders:shopee")).snapshot==[]
        result=filter_response(d,"A","shopee",{"items":[{"shopId":"orphan"},{"title":"unassigned"}],"total":2,"complete":True})
        assert result["items"]==[{"title":"unassigned"}] and result["total"]==1
        assert filter_response(d,"A","shopee",{"items":[{"shopId":"orphan"}],"total":3,"complete":False})["total"] is None
        reconcile(d,"A","tiktok",[{"shopId":"orphan"}])
        assert not policy(d,"A").missing("orphan")
        assert policy(d,"A").missing("orphan","shopee")
        reconcile(d,"A","lazada",[])
        assert policy(d,"A").missing("never-seen")
        from seller.store_directory import visible_history
        audit(d,"admin","order_arrange","started",account="A",store_id="never-seen",target_id="X")
        d.flush()
        assert not list(d.scalars(select(AuditLog).where(AuditLog.target_id=="X",visible_history(d,AuditLog.account_id,AuditLog.store_id))))
        assert filter_response(d,"A","shopee",{"sources":[{"shopId":"orphan"},{"source":"website"}],"source_count":2})["source_count"]==1
        reconcile(d,"A","shopee",[{"shopId":"orphan"}])
        d.commit()
        assert not policy(d,"A").missing("orphan","shopee")
        assert d.get(AutoOrderRule,("A","orphan")) is None
        assert d.get(StoreVisibility,("A","shopee","orphan")) is None
        assert store_ids([{"shopId":1}],"shopee")=={"1"}
        with pytest.raises(BrokerError):
            store_ids([{"shopId":"x"},{"shopId":"x"}],"shopee")


def test_finance_and_deleted_detail_guards(dashboard):
    from datetime import date
    from seller.sales_report import report_summary
    from seller.order_actions import check_access, OrderTarget
    from seller.product_actions import access, ProductTarget, ProductDenied
    from seller.easyboss import Denied
    env,session=dashboard
    with DB(env.db) as d:
        d.add(StoreVisibility(account_id="A",platform="shopee",store_id="gone",hidden=True))
        d.commit()
        reconcile(d,"A","shopee",[{"shopId":"A","platform":"shopee"}])
        d.commit()
        result=report_summary(d,"A",{"shopee":{"orderCount":3,"exchangedEscrowAmount":400}},(date(2026,12,1),date(2026,12,25)),"start")
        assert result["exchangedEscrowAmount"] is None and result["finance_unverified_platforms"]==["shopee"]
        with pytest.raises(Denied):
            check_access(d,"admin",OrderTarget(account_id="A",store_id="gone",order_id="O"),False)
        with pytest.raises(ProductDenied):
            access(d,"admin",ProductTarget(account_id="A",store_id="gone",platform="shopee",product_id="P",status="onsale"),False)
    r=session("admin").get("/api/dashboard/tracking/O",params={"account_id":"A","store_id":"gone","order_number":"O"})
    assert r.status_code==403


def test_worker_handles_rule_deleted_during_scan(dashboard,monkeypatch):
    from seller import auto_orders
    from sqlalchemy.orm.exc import ObjectDeletedError
    from sqlalchemy import inspect
    env,_=dashboard
    with DB(env.db) as d:
        d.add(AutoOrderRule(account_id="A",store_id="gone",platform="shopee",actor_id="admin",enabled=True))
        d.commit()
        def vanished(db, rule):
            raise ObjectDeletedError(inspect(rule))
        monkeypatch.setattr(auto_orders,"managing_actor",vanished)
        assert auto_orders.run_one(d,env.broker)


def test_deleted_store_cannot_be_recreated_from_stale_response(dashboard, monkeypatch):
    from seller import auto_order_api, dashboard as dashboard_module
    env,session=dashboard
    with DB(env.db) as d:
        reconcile(d,"A","shopee",[{"shopId":"A"}])
        d.commit()
    # Simulate a previously loaded valid directory/verification becoming stale
    # before the account lock is obtained.
    monkeypatch.setattr(auto_order_api,"verify_store",lambda *a:{"shopId":"gone"})
    monkeypatch.setattr(dashboard_module,"read",lambda *a,**kw:{"complete":True,"stores":[{"shopId":"gone"}]})
    client=session("admin")
    payload={"account_id":"A","platform":"shopee","store_id":"gone"}
    assert client.post("/api/dashboard/order-automation",json={**payload,"enabled":False}).status_code==409
    assert client.post("/api/dashboard/stores/visibility",json={**payload,"hidden":True}).status_code==404
    with DB(env.db) as d:
        assert d.get(AutoOrderRule,("A","gone")) is None
        assert d.get(StoreVisibility,("A","shopee","gone")) is None
