"""Empty marketplace is proven by a complete store directory, not by errors."""
from datetime import timedelta
from urllib.parse import parse_qs
import httpx
import pytest
from sqlalchemy.orm import Session as DB
from seller import sync_engine as eng
from seller.easyboss import BrokerError, Denied
from seller.mcp_catalog import CATALOG
from seller.models import SyncDataset, now
from seller.sales_report import COUNT_FIELDS, AMOUNT_FIELDS
from test_dashboard import dashboard, get
from test_mcp import mcp_env
from test_foundation import db


def test_report_empty_marketplaces(dashboard,monkeypatch):
    env,session=dashboard
    admin=session("admin")
    dates={"date_from":"2026-12-20","date_to":"2026-12-26"}
    original=env.broker._transport
    mode={"empty":{"lazada"},"partial":False,"broken":False}
    report_calls=[]
    def handler(req):
        form=parse_qs(req.content.decode())
        p=form.get("platform",[""])[0]
        if req.url.path==CATALOG["stores"].path:
            if mode["partial"]:
                return httpx.Response(200,json={"result":True,"shopList":[],"total":1})
            if p in mode["empty"]:
                return httpx.Response(200,json={"result":True,"shopList":[],"total":0})
        if req.url.path==CATALOG["reports"].path:
            report_calls.append(p)
            if p in mode["empty"] or mode["broken"]:
                return httpx.Response(200,json={"result":False})
            return httpx.Response(200,json={"result":True,"orderCount":1,
                **{k:100 for k in AMOUNT_FIELDS}})
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    with DB(env.db) as d:
        for p in eng.PLATFORMS:
            r={"platform":p,"shopId":"A","opOrderPackageId":p,"platformOrderSn":p,
               "order_status":"completed","orderAmount":"200","currency":"IDR",
               "gmtOrderStart":"2026-12-23 12:00:00","gmtSettlement":"2026-12-24 12:00:00"}
            d.add(SyncDataset(account_id="A",dataset="orders:"+p,status="success",snapshot=[r],
                              row_count=1,synced_at=now(),interval_minutes=30))
        d.commit()
    for empty in eng.PLATFORMS:
        mode["empty"]={empty}
        for basis in ("start","settlement"):
            report_calls.clear()
            r=get(admin,"reports",platform=empty,basis=basis,**dates)
            assert r.status_code==200
            z=r.json()
            assert z["empty_marketplaces"]==[empty] and z["missing_platforms"]==[]
            assert not z["stale"] and not z["refresh_pending"]
            assert all(z[k]==0 for k in COUNT_FIELDS)
            assert all(z[k]=="0" for k in AMOUNT_FIELDS)
            assert report_calls==[]
            r=get(admin,"reports",platform="",basis=basis,**dates)
            assert r.status_code==200
            z=r.json()
            assert z["orderCount"]==2 and z["exchangedOrderAmount"]=="400"
            assert z["exchangedEscrowAmount"]=="200"
            assert z["empty_marketplaces"]==[empty] and z["missing_platforms"]==[]
            assert set(report_calls)==set(eng.PLATFORMS)-{empty}
    mode["empty"]=set(eng.PLATFORMS)
    report_calls.clear()
    z=get(admin,"reports",platform="",**dates).json()
    assert z["orderCount"]==0 and z["exchangedCostAmount"]=="0"
    assert z["empty_marketplaces"]==list(eng.PLATFORMS) and report_calls==[]
    assert get(session("other"),"reports",platform="",**dates).status_code==403
    assert get(session("staff"),"reports",platform="",**dates).status_code==403
    mode["partial"]=True
    assert get(admin,"reports",platform="lazada",**dates).status_code==503
    mode.update(partial=False,empty=set(),broken=True)
    assert get(admin,"reports",platform="lazada",**dates).status_code==503


def test_empty_directory_cold_order_and_product_slots(dashboard,monkeypatch):
    env,session=dashboard
    admin=session("admin")
    with DB(env.db) as d:
        for p in eng.PLATFORMS:
            d.add(SyncDataset(account_id="A",dataset="stores:"+p,status="success",snapshot=[],
                              row_count=0,synced_at=now(),interval_minutes=30))
        d.commit()
    def no_live(*args,**kwargs):
        pytest.fail("Known empty marketplace must not query live orders/catalog")
    from seller import dashboard as dash, product_catalog as cat
    monkeypatch.setattr(dash,"run_account",no_live)
    monkeypatch.setattr(cat,"run_account",no_live)
    for p in eng.PLATFORMS:
        r=get(admin,"orders",platform=p,include_total_value=True,order_number="MISSING").json()
        assert r["total"]==0 and r["orders"]==[] and r["complete"]
        assert r["missing_platforms"]==[] and not r["refresh_pending"]
        assert all(x==0 for x in r["status_counts"].values())
        r=get(admin,"product-catalog",platform=p,status="offline").json()
        assert r["total"]==0 and r["no_stores"] and r["complete"]
        r=get(admin,"stores",platform=p,prefer_snapshot=True).json()
        assert r["total"]==0 and r["stores"]==[]
    r=get(admin,"orders",platform="",include_total_value=True).json()
    assert r["total"]==0 and r["missing_platforms"]==[]
    r=get(admin,"overview",snapshot_only=True).json()
    assert all(x["error"] is None and x["store_count"]==0 and x["orders_today"]==0 for x in r["platforms"])
    assert r["totals"]["orders_today"]==0 and r["totals"]["turnover_today"]=="0"
    with DB(env.db) as d:
        # Stale, failed or malformed store evidence does not establish absence.
        for p,stamp,count,snapshot,error in (
            ("shopee",now()-timedelta(hours=1),0,[],None),
            ("tiktok",now(),0,[],"upstream_unavailable"),
            ("lazada",now(),0,None,None),
        ):
            slot=d.get(SyncDataset,("A","stores:"+p))
            slot.synced_at=stamp;slot.row_count=count;slot.snapshot=snapshot;slot.error_code=error
        d.commit()
        assert all(eng.empty_store_stamp(d,"A",p) is None for p in eng.PLATFORMS)
    assert get(admin,"product-catalog",platform="lazada").status_code==404
    assert get(admin,"orders",platform="lazada",include_total_value=True).json()["total"] is None
    assert get(session("other"),"orders",platform="lazada",include_total_value=True).status_code==403


def test_worker_empty_marketplace_confirmation(dashboard,monkeypatch):
    env,_=dashboard
    ds="orders:lazada"
    mode={"kind":"empty"}
    def read(d,b,aid,key,args):
        assert aid=="A"
        if key=="stores":
            return {"complete":mode["kind"]!="partial","total":0 if mode["kind"] in ("empty","partial") else 1,
                    "stores":[] if mode["kind"] in ("empty","partial") else [{"shopId":"A"}]}
        if mode["kind"]=="denied":
            raise Denied("not allowed")
        if mode["kind"]=="late" and args["page"]==1:
            return {"orders":[{"opOrderPackageId":"X","shopId":"A"}],"total":2,"complete":False,"next_page":2}
        raise BrokerError("query rejected")
    monkeypatch.setattr(eng,"run_account",read)
    monkeypatch.setattr(eng.time,"sleep",lambda _:None)
    with DB(env.db) as d:
        eng.enqueue(d,"A",ds)
        assert eng.refresh_one(d,env.broker)
        slot=d.get(SyncDataset,("A",ds))
        assert slot.status=="success" and slot.row_count==0 and slot.snapshot==[]
        for kind in ("partial","nonempty","denied","late"):
            mode["kind"]=kind
            eng.enqueue(d,"A",ds)
            assert eng.refresh_one(d,env.broker)
            slot=d.get(SyncDataset,("A",ds))
            assert slot.error_code=="upstream_unavailable" and slot.row_count==0
        mode["kind"]="empty"
        eng.enqueue(d,"A","stores:lazada")
        # A store-query error cannot itself be interpreted as absence.
        monkeypatch.setattr(eng,"run_account",lambda *a:(_ for _ in ()).throw(BrokerError("failed")))
        assert eng.refresh_one(d,env.broker)
        assert d.get(SyncDataset,("A","stores:lazada")).error_code=="upstream_unavailable"
