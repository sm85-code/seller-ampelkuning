from datetime import timedelta
from sqlalchemy.orm import Session as DB
from seller.models import SyncDataset, User, now
from seller.tracking_monitor import KEYS
from test_foundation import db
from test_mcp import mcp_env
from test_dashboard import dashboard


def row(i,store,platform,status,courier="JNE",source="normal"):
    return {"opOrderPackageLogisticsTraceId":str(i),"opOrderPackageId":"P"+str(i),"shopId":store,
            "shopName":"Toko "+store,"platform":platform,"platformOrderSn":"ORDER-"+str(i),
            "logisticsNo":"RESI-"+str(i),"logisticsCompany":courier,"status":source,
            "logisticsStatus":status,"gmtLastTrace":"2026-12-22 18:00:00"}


def test_monitor_scope_filters_refresh_and_freshness(dashboard):
    env,session=dashboard
    a,b,st,sa=map(session,("admin","other","staff","super"))
    url="/api/dashboard/tracking-monitor"
    def get(c,**params):
        return c.get(url,params={"account_id":"A",**params})
    def refresh(c):
        return c.post(url+"/refresh",json={"account_id":"A"})
    before=len(env.seen)
    v=get(a).json()
    assert v["partial"] and v["stale"] and v["items"]==[] and v["can_refresh"]
    assert get(b).status_code==403 and get(st,store_id="B").status_code==403
    assert refresh(b).status_code==403 and refresh(st).status_code==403
    assert refresh(a).status_code==202
    assert refresh(a).status_code==202  # durable slot deduplication
    normal=[row(1,"A","shopee","inTransit"),row(2,"A","tiktok","delivered","SPX"),
            row(3,"B","lazada","undelivered"),row(4,"B","shopee","alert"),
            row(5,"A","lazada","wait"),row(6,"A","shopee","new_code"),
            row(7,"A","tiktok","pickUp"),row(8,"A","shopee","notFound")]
    paused=[row(1,"A","shopee","returned",source="pause"),row(9,"B","tiktok","transitTooLong",source="pause")]
    with DB(env.db) as d:
        for key,items,minutes in zip(KEYS,[normal,paused],[30,180]):
            slot=d.get(SyncDataset,("A",key))
            slot.snapshot=items;slot.row_count=len(items);slot.status="success";slot.interval_minutes=minutes
            slot.synced_at=now()-timedelta(minutes=1 if key.endswith("normal") else 0)
        d.commit()
    v=get(a).json()
    assert not v["partial"] and not v["stale"] and v["total"]==9
    assert v["sync"]["synced"] and "datasets" not in v
    assert len(get(sa).json()["datasets"])==2
    assert v["counts"]=={"shipping":1,"delivered":1,"failed":1,"returned":1,"exception":3,"waiting":1,"unknown":1}
    assert v["late_sla_available"] is False
    assert {r["shopId"] for r in v["items"]}=={"A","B"}
    assert get(a,keyword="resi-1").json()["items"][0]["logisticsStatus"]=="returned"
    assert get(a,platform="tiktok",courier="SPX").json()["total"]==1
    assert get(a,store_id="B",status="failed").json()["items"][0]["tracking_status_label"]=="Pengiriman gagal"
    assert len(get(a,page=2,page_size=5).json()["items"])==4
    assert get(a,page_size=51).status_code==422
    restricted=get(st).json()
    assert restricted["total"]==6 and not restricted["can_refresh"]
    assert [(s["id"],s["name"]) for s in restricted["stores"]]==[("A","Toko A")]
    assert restricted["counts"]["failed"]==0
    assert all(x["shopId"]=="A" for x in restricted["items"])
    assert get(st,keyword="RESI-3").json()["total"]==0
    assert get(sa).json()["total"]==9
    assert len(env.seen)==before  # local reads and queue, no upstream call
    with DB(env.db) as d:
        slot=d.get(SyncDataset,("A",KEYS[0]));slot.synced_at=now()-timedelta(hours=1);d.commit()
    assert get(a).json()["stale"]
    with DB(env.db) as d:
        slot=d.get(SyncDataset,("A",KEYS[0]));slot.synced_at=now();slot.error_code="upstream_unavailable";d.commit()
    assert get(a).json()["stale"] and get(a).json()["total"]==9
    with DB(env.db) as d:
        d.get(User,"admin").module_overrides={"sync":False};d.commit()
    assert not get(a).json()["can_refresh"] and refresh(a).status_code==403
    with DB(env.db) as d:
        owner=d.get(User,"admin");owner.service_status="active";owner.service_ends_at=now()-timedelta(seconds=1);d.commit()
    assert get(a).status_code==403 and get(st).status_code==403
    assert a.get("/api/dashboard/tracking/ORDER-A",params={"account_id":"A","store_id":"A"}).status_code==403
