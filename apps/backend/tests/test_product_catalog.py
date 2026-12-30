from datetime import timedelta
from sqlalchemy.orm import Session as DB
from seller.models import SyncDataset,User,now
from test_foundation import db
from test_mcp import mcp_env
from test_dashboard import dashboard


def catalog_fixture(monkeypatch):
    from seller import product_catalog as cat
    original=cat.xhr
    def read(b,c,key,args,ids=()):
        data=original(b,c,key,args,ids)
        if key.startswith("products_"):
            return {**data,"products":[{**r,"shopId":r["itemId"],
                "skus":[{"outerSkuId":"SKU-"+r["itemId"],"skuSubName":"White"}]}
                for r in data["products"]]}
        return data
    monkeypatch.setattr(cat,"xhr",read)


def test_scoped_product_catalog(dashboard,monkeypatch):
    catalog_fixture(monkeypatch)
    env,session=dashboard
    a,b,staff=map(session,("admin","other","staff"))
    url="/api/dashboard/product-catalog"
    def get(c,**args):return c.get(url,params={"account_id":"A",**args})
    assert get(a).status_code==404
    assert get(b,fallback_live=True).status_code==403
    fallback=get(a,fallback_live=True).json()
    assert fallback["source"]=="live" and fallback["total"]==1 and fallback["can_refresh"]
    assert fallback["products"][0]["shopId"]=="A" and fallback["synced_at"]
    assert fallback["sync_status"]=="not_synced"
    scoped=get(staff,fallback_live=True,keyword="SKU-A",search_by="sku").json()
    assert scoped["source"]=="live" and scoped["total"]==1 and scoped["scoped_total"] and not scoped["can_refresh"]
    assert get(a,fallback_live=True,keyword="White",search_by="sku").json()["total"]==1
    assert get(a,fallback_live=True,keyword="A",search_by="id").json()["total"]==1
    assert get(a,fallback_live=True,keyword="SKU-A",search_by="title").json()["total"]==0
    assert get(a,fallback_live=True,status="offline").json()["products"][0]["status"]=="forsale"
    assert get(a,fallback_live=True,store_id="B").json()["total"]==0
    assert get(a,fallback_live=True,native_status="forsale").json()["total"]==0
    assert get(b).status_code==403
    assert get(staff,store_id="B").status_code==403
    products=[
        {"itemId":"001","platformItemId":"PL-1","shopId":"A","itemTitle":"Partisi putih","status":"onsale","itemSku":"MAIN-A",
         "skus":[{"itemSkuId":"S-1","platformSkuId":"PS-1","outerSkuId":"SKU-ALPHA","skuSubName":"Merah"}]},
        {"itemId":"002","shopId":"B","itemTitle":"Partisi hitam","status":"forsale","skus":[{"outerSkuId":"SKU-SECRET"}]},
        {"itemId":"003","shopId":"A","title":"Kandang","status":"onsale","outerSkuId":"MAIN-C","skus":None},
    ]
    with DB(env.db) as d:
        d.add(SyncDataset(account_id="A",dataset="products:shopee:onsale",status="success",
                          snapshot=[products[0],products[2]],row_count=2,synced_at=now(),interval_minutes=60))
        d.add(SyncDataset(account_id="A",dataset="products:shopee:offline",status="success",
                          snapshot=[products[1]],row_count=1,synced_at=now(),interval_minutes=60))
        d.commit()
    before=len(env.seen)
    v=get(a,keyword="partisi").json()
    assert v["total"]==1 and not v["stale"] and not v["scoped_total"] and v["can_refresh"]
    assert v["native_statuses"]==["onsale"]
    assert get(a,native_status="forsale").json()["total"]==0
    assert get(a,status="offline").json()["native_statuses"]==["forsale"]
    assert get(a,status="offline",keyword="partisi").json()["total"]==1
    assert get(staff,native_status="forsale").json()["total"]==0
    assert get(staff).json()["native_statuses"]==["onsale"] and not get(staff).json()["can_refresh"]
    assert get(a,keyword="001",search_by="id").json()["products"][0]["itemId"]=="001"
    assert get(a,keyword="PL-1",search_by="id").json()["total"]==1
    for q in ("MAIN-A","SKU-ALPHA","S-1","PS-1","Merah","MAIN-C"):
        assert get(a,keyword=q,search_by="sku").json()["total"]==1
    assert get(a,keyword="SKU-ALPHA",search_by="title").json()["total"]==0
    assert get(a,store_id="B").json()["total"]==0
    page=get(staff,page=1,page_size=1).json()
    assert page["total"]==2 and page["scoped_total"] and page["next_page"]==2
    assert get(staff,page=2,page_size=1).json()["products"][0]["itemId"]=="003"
    assert get(staff,keyword="SECRET").json()["total"]==0
    with DB(env.db) as d:
        slot=d.get(SyncDataset,("A","products:shopee:offline"));slot.snapshot=products;slot.row_count=3;d.commit()
    assert get(a,status="offline").status_code==404
    assert get(a,page_size=51).status_code==422
    assert len(env.seen)==before
    with DB(env.db) as d:
        slot=d.get(SyncDataset,("A","products:shopee:onsale"));slot.synced_at=now()-timedelta(hours=2);d.commit()
    assert get(a).json()["stale"]
    with DB(env.db) as d:
        slot=d.get(SyncDataset,("A","products:shopee:onsale"));slot.error_code="upstream_unavailable";slot.synced_at=now();d.commit()
    assert get(a).json()["stale"]
    with DB(env.db) as d:
        d.get(User,"admin").module_overrides={"products":False};d.commit()
    assert get(a).status_code==403 and get(staff).status_code==403


def test_catalog_fallback_fail_closed(dashboard,monkeypatch):
    catalog_fixture(monkeypatch)
    from seller import product_catalog as cat
    from seller.easyboss import Denied
    from seller.models import StaffScope
    env,session=dashboard
    a,staff=map(session,("admin","staff"))
    url="/api/dashboard/product-catalog"
    def get(c,**args):return c.get(url,params={"account_id":"A","fallback_live":True,**args})
    def bad_read(*args,**kwargs):raise Denied("denied")
    with monkeypatch.context() as m:
        m.setattr(cat,"run_account",bad_read)
        assert get(a).status_code==403
    original=cat.xhr
    for kind in ("incomplete","foreign","pagination"):
        def bad_xhr(b,c,key,args,ids=()):
            data=original(b,c,key,args,ids)
            if key=="stores" and kind=="incomplete":return {**data,"complete":False}
            if key.startswith("products_") and kind=="foreign":return {**data,"products":[{"shopId":"OTHER","itemId":"X","status":"onsale"}]}
            if key.startswith("products_") and kind=="pagination":return {**data,"total":10}
            return data
        with monkeypatch.context() as m:
            m.setattr(cat,"xhr",bad_xhr)
            assert get(a).status_code==503
    def duplicate(b,c,key,args,ids=()):
        data=original(b,c,key,args,ids)
        if key.startswith("products_"):return {**data,"products":data["products"]*2,"total":2}
        return data
    with monkeypatch.context() as m:
        m.setattr(cat,"xhr",duplicate)
        assert get(a,keyword="A").status_code==503
    actual=cat.run_account
    def changed(*args,**kw):
        result=actual(*args,**kw)
        with DB(env.db) as d:
            d.get(StaffScope,("staff","A")).store_ids=["B"];d.commit()
        return result
    with monkeypatch.context() as m:
        m.setattr(cat,"run_account",changed)
        assert get(staff).status_code==403

def test_catalog_mcp(dashboard):
    from seller.mcp_main import invoke
    from seller.mcp_oauth import SCOPE,LEGACY_SCOPE
    env,_=dashboard
    name="easyboss_search_product_catalog"
    args={"account_id":"A","platform":"shopee","search_by":"sku","keyword":"PARENT"}
    with DB(env.db) as d:
        user=d.get(User,"super")
        assert invoke(d,env.broker,user,name,args,SCOPE)["isError"]
        d.add(SyncDataset(account_id="A",dataset="products:shopee:onsale",status="success",
              snapshot=[{"shopId":"A","itemId":"P","status":"onsale","itemNum":"PARENT-01"}],row_count=1,synced_at=now(),interval_minutes=60))
        d.commit()
        assert invoke(d,env.broker,user,name,args,SCOPE)["structuredContent"]["total"]==1
        assert invoke(d,env.broker,user,name,args,LEGACY_SCOPE)["structuredContent"]["total"]==1
        assert invoke(d,env.broker,user,name,{**args,"account_id":"missing"},SCOPE)["isError"]
        assert invoke(d,env.broker,d.get(User,"staff"),name,args,SCOPE)["isError"]
        assert invoke(d,env.broker,d.get(User,"admin"),name,args,SCOPE)["isError"]


def test_product_snapshot_invalidation(dashboard):
    import pytest
    from seller import sync_engine as eng
    env,_=dashboard
    key="products:shopee:onsale"
    with DB(env.db) as d:
        eng.invalidate_product_snapshot(d,"A","shopee")
        eng.enqueue(d,"A",key,schedule=60,change_schedule=True)
        aid,ds,lease=eng.claim(d)
        slot=d.get(SyncDataset,(aid,ds));slot.snapshot=[{"itemId":"P","shopId":"A"}];slot.row_count=1;slot.synced_at=now();d.commit()
        eng.invalidate_product_snapshot(d,aid,"shopee");d.commit()
        slot=d.get(SyncDataset,(aid,ds))
        assert slot.status=="queued" and slot.error_code=="product_changed" and slot.interval_minutes==60
        assert slot.snapshot==[{"itemId":"P","shopId":"A"}]
        assert eng.fresh_slot(d,aid,ds) is None
        with pytest.raises(eng.SyncError,match="lease_lost"):eng.renew(d,aid,ds,lease)
        d.rollback()
        d.get(User,"admin").module_overrides={"sync":False};d.commit()
        eng.invalidate_product_snapshot(d,aid,"shopee");d.commit()
        assert d.get(SyncDataset,(aid,ds)).status=="failed"
        d.get(User,"admin").module_overrides={};d.commit()
        eng.enqueue(d,aid,ds)
        assert d.get(SyncDataset,(aid,ds)).error_code=="product_changed"
        slot=d.get(SyncDataset,(aid,ds));slot.error_code="upstream_unavailable";slot.status="failed";d.commit()
        eng.enqueue(d,aid,ds)
        assert d.get(SyncDataset,(aid,ds)).error_code=="upstream_unavailable"


def test_catalog_failed_stores_respect_visibility(dashboard):
    from seller.models import StoreVisibility
    env,session=dashboard
    with DB(env.db) as d:
        d.add(SyncDataset(account_id="A",dataset="stores:tiktok",status="success",snapshot=[
            {"shopId":"A","status":"normal","operational_status":"active"},
            {"shopId":"B","status":"normal","operational_status":"inactive"},
            {"shopId":"C","status":"normal","operational_status":"active"},
            {"shopId":"D","status":"normal","operational_status":"inactive"},
        ],row_count=4,synced_at=now()))
        d.add(SyncDataset(account_id="A",dataset="products:tiktok:onsale",status="success",
            snapshot=[{"shopId":"A","itemId":"P","status":"onsale"}],row_count=1,synced_at=now(),
            marketplace_failed_stores=["A","B","C","D"]))
        d.add_all([StoreVisibility(account_id="A",platform="tiktok",store_id="C",hidden=True),
                   StoreVisibility(account_id="A",platform="tiktok",store_id="D",hidden=False)])
        d.commit()
    url="/api/dashboard/product-catalog"
    params={"account_id":"A","platform":"tiktok"}
    assert session("super").get(url,params=params).json()["marketplace_failed_stores"]==["A","D"]
    assert "marketplace_failed_stores" not in session("admin").get(url,params=params).json()
    assert "marketplace_failed_stores" not in session("staff").get(url,params=params).json()
    with DB(env.db) as d:
        assert d.get(SyncDataset,("A","products:tiktok:onsale")).marketplace_failed_stores==["A","B","C","D"]
