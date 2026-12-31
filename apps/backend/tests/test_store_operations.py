import httpx
import pytest
from seller import store_operations as s
from seller.easyboss import BrokerError, Denied, SessionExpired
from test_dashboard import dashboard,get
from test_product_actions import product_mock,TARGET,post
from test_mcp import mcp_env
from test_foundation import db

def test_catalog_and_operational_evidence(monkeypatch):
    def response(result):
        monkeypatch.setattr(s,"request_json",lambda *a:result)
    response({"result":"success","brandList":[
        {"brandId":"0","brandName":"No Brand","authorizedStatus":"AUTHORIZED","brandStatus":"AVAILABLE"},
        {"brandId":"1","brandName":"Unlicensed","authorizedStatus":"UNAUTHORIEZD","brandStatus":"AVAILABLE"}]})
    assert s.require_tiktok_active(None,[],"shopee","A")==[]
    assert s.require_tiktok_active(None,[],"tiktok","A")==[{"brandId":"0","brandName":"No Brand"}]
    assert s.enrich_tiktok_stores(None,[],{"stores":[{"shopId":"A"}]})["stores"][0]["operational_status"]=="active"
    response({"result":"fail","reason":s.INACTIVE})
    assert s.tiktok_brand_catalog(None,[],"A")==("inactive",[])
    with pytest.raises(s.StoreInactive):s.require_tiktok_active(None,[],"tiktok","A")
    assert s.enrich_tiktok_stores(None,[],{"stores":[{"shopId":"A"}]})["stores"][0]["operational_status"]=="inactive"
    for result in ({"result":"fail","reason":"temporary"},{"result":"success","brandList":{}},{"result":"success","brandList":[None]},
                   {"result":"success","brandList":[{"brandId":None,"brandName":"bad","authorizedStatus":"AUTHORIZED","brandStatus":"AVAILABLE"}]},
                   {"result":"success","brandList":[{"brandId":"0","brandName":"No Brand","authorizedStatus":"AUTHORIZED","brandStatus":"AVAILABLE"}]*2}):
        response(result)
        with pytest.raises(BrokerError):s.tiktok_brand_catalog(None,[],"A")
    assert s.enrich_tiktok_stores(None,[],{"stores":[{"shopId":"A"}]})["stores"][0]["operational_status"]=="unknown"
    with pytest.raises(Denied):s.tiktok_brand_catalog(None,[],"bad/")
    def expired(*a):raise SessionExpired("expired")
    monkeypatch.setattr(s,"request_json",expired)
    with pytest.raises(SessionExpired):s.enrich_tiktok_stores(None,[],{"stores":[{"shopId":"A"}]})

def test_inactive_store_blocks_detail_preview_and_preserves_history(product_mock):
    env,session,state=product_mock
    c=session("admin")
    env.mode["inactive_store"]=True
    assert get(c,"stores",platform="tiktok").json()["stores"]==[]
    assert get(c,"stores",platform="tiktok",include_hidden=True).json()["stores"][0]["operational_status"]=="inactive"
    assert next(x for x in get(c,"overview").json()["platforms"] if x["platform"]=="tiktok")["active_store_count"]==0
    for action,params in (("detail",{}),("price-stock",{"price":110}),("attribute",{"attribute":"brand","brand_id":"0"})):
        r=post(c,action,platform="tiktok",**params)
        assert r.status_code==403 and "nonaktif" in r.json()["detail"]
    assert not state["saves"]
    # The previous read-only historical list is preserved, no data deletion.
    assert get(c,"products",platform="tiktok").status_code==200
    env.mode["inactive_store"]=False
    assert get(c,"stores",platform="tiktok").json()["stores"][0]["operational_status"]=="active"
    assert next(x for x in get(c,"overview").json()["platforms"] if x["platform"]=="tiktok")["active_store_count"]==1
    assert post(c,"detail",platform="tiktok").json()["detail"]["brandOptions"]==[{"brandId":"0","brandName":"No Brand"}]

def test_inactive_store_blocks_order_actions(dashboard,monkeypatch):
    from seller import order_actions as o
    e,session=dashboard
    e.mode["inactive_store"]=True
    def exact(*a,**kw):return {},{"platform":"tiktok"},"PACKAGE"
    monkeypatch.setattr(o,"exact_order",exact)
    for action in ("options","label","arrange"):
        response=session("admin").post("/api/dashboard/order-actions/"+action,json={"account_id":"A","store_id":"A","order_id":"ORDER-A"})
        assert response.status_code==403
    assert not any(x[2] in (o.ARRANGE,o.LABEL) for x in e.seen)


def test_worker_store_probes_stay_on_main_thread(monkeypatch):
    from types import SimpleNamespace
    import threading
    from seller import store_operations
    thread=threading.current_thread()
    def probe(*args):
        assert threading.current_thread() is thread
        return "active",[]
    monkeypatch.setattr(store_operations,"tiktok_brand_catalog",probe)
    result=store_operations.enrich_tiktok_stores(SimpleNamespace(sync_worker=True),[],{"stores":[{"shopId":"A"},{"shopId":"B"}]})
    assert [r["operational_status"] for r in result["stores"]]==["active","active"]
