import pytest
from types import SimpleNamespace
from sqlalchemy.orm import Session as DB
from seller import tracking
from seller.easyboss import BrokerError,Denied
from seller.mcp_catalog import Tracking,TrackingDetail,payload
from seller.mcp_main import invoke,directory
from seller.mcp_oauth import SCOPE,LEGACY_SCOPE
from seller.models import User
from test_foundation import db
from test_mcp import mcp_env,login,call
from test_dashboard import dashboard


def test_tracking_and_mcp(dashboard):
    env, session=dashboard
    a,b,st=session("admin"),session("other"),session("staff")
    path="/api/dashboard/tracking/ORDER-A"
    args={"account_id":"A","store_id":"A"}
    result=a.get(path,params=args).json()["tracking"]
    assert len(result)==1 and len(result[0]["events"])==2 and result[0]["timeline_available"] is True
    assert result[0]["events"][0]["updateTime"]==1798020000
    assert "hidden" not in str(result)
    assert b.get(path,params=args).status_code==403
    assert st.get(path,params={**args,"store_id":"B"}).status_code==403
    assert st.get(path,params=args).status_code==200
    assert a.get("/api/dashboard/tracking/INVALID!",params=args).status_code==422
    assert a.get("/api/dashboard/tracking/MISSING",params=args).json()=={"tracking":[]}
    _,auth=login(env.client)
    access=auth["access_token"]
    listing=call(env.client,access,"easyboss_list_tracking",{"account_id":"A"})["structuredContent"]
    assert listing["total"]==1 and listing["tracking"][0]["shopId"]=="A"
    exported=call(env.client,access,"easyboss_list_tracking",{"account_id":"A","format":"csv"})["structuredContent"]
    assert exported["row_count"]==1 and exported["complete"] and exported["recipient_and_trace_text_omitted"]
    assert "ORDER-A" in exported["csv"] and "RESI-A" in exported["csv"]
    assert "lastTraceMessage" not in exported["columns"] and "hidden" not in exported["csv"]
    t=call(env.client,access,"easyboss_get_tracking",{"account_id":"A","order_number":"ORDER-A","store_id":"A"})
    assert t["structuredContent"]["tracking"][0]["events"]==result[0]["events"]
    assert call(env.client,access,"easyboss_get_tracking",{"account_id":"B","order_number":"ORDER-A","store_id":"A"})["structuredContent"]=={"tracking":[]}
    env.mode["tracking_wait"]=True
    waiting=a.get(path,params=args)
    assert waiting.status_code==200
    assert waiting.json()["tracking"][0]["events"]==[]
    assert waiting.json()["tracking"][0]["timeline_available"] is False
    via_mcp=call(env.client,access,"easyboss_get_tracking",{"account_id":"A","order_number":"ORDER-A","store_id":"A"})["structuredContent"]
    assert via_mcp["tracking"][0]["timeline_available"] is False
    env.mode["tracking_wait"]=False
    env.mode["error"]="redirect"
    assert a.get(path,params=args).status_code==503
    env.mode["error"]="identity"
    assert a.get(path,params=args).status_code==403
    env.mode["error"]=None
    assert a.get(path,params=args).status_code==403


def test_tracking_invalid_source(monkeypatch):
    good={"opOrderPackageLogisticsTraceId":"T","opOrderPackageId":"P","shopId":"S","logisticsNo":"R","status":"normal",
          "opOrder":{"shopId":"S","platform":"shopee","platformOrderSn":"O"},
          "package":{"shopId":"S","opOrderPackageId":"P"},"shop":{"shopId":"S"}}
    args=Tracking()
    for row in (1,{**good,"shop":None},{**good,"shopId":"B"},{**good,"status":"pause"},{**good,"opOrder":{"shopId":"S"}}):
        with pytest.raises(BrokerError):
            tracking.tracking_rows({"list":[row],"total":1},args,[])
    with pytest.raises(BrokerError):
        tracking.tracking_rows({"list":[good],"total":None},args,[])
    with pytest.raises(BrokerError):
        tracking.tracking_rows({"list":[good],"total":1},Tracking(order_number="X"),[])
    export_args=Tracking(format="csv")
    with pytest.raises(BrokerError):
        tracking.tracking_rows({"list":[good],"total":2},export_args,[])
    with pytest.raises(BrokerError):
        tracking.tracking_rows({"list":[good,good],"total":2},export_args,[])
    exported=tracking.tracking_rows({"list":[{**good,"lastTraceMessage":"private","logisticsNo":"=TEST"}],"total":1},export_args,[])
    assert "'=TEST" in exported["csv"] and "private" not in exported["csv"]
    assert tracking.tracking_rows({"list":[],"total":0},export_args,[])["row_count"]==0
    assert payload("tracking",Tracking(order_number="O"))["platformOrderSns"]=="O"
    item=tracking.tracking_rows({"list":[good],"total":1},args,[])["tracking"][0]
    from seller import mcp_read
    def mock_list(b,c,key,a):
        return {"tracking":[item] if a["status"]=="normal" else [],"complete":True}
    monkeypatch.setattr(mcp_read,"xhr",mock_list)
    a=TrackingDetail(order_number="O",store_id="S")
    base={"result":"success","errors":[],"traceInfoMap":{"T":{**good,"traceInfo":{"appTrackList":[{"description":"OK","updateTime":1}]}}}}
    for v in ({"result":"fail"}, {**base,"traceInfoMap":{"T":{**good,"shopId":"B"}}},
              {**base,"traceInfoMap":{"T":good}},
              {**base,"traceInfoMap":{"T":{**good,"traceInfo":{"appTrackList":[{"description":"OK","updateTime":"bad"}]}}}}):
        monkeypatch.setattr(tracking,"request_json",lambda *args:v)
        with pytest.raises(BrokerError):
            tracking.trace_details(None,[],a)
    monkeypatch.setattr(mcp_read,"xhr",lambda *args:{"tracking":[item],"complete":True})
    with pytest.raises(BrokerError,match="ambigu"):
        tracking.trace_details(None,[],a)
    monkeypatch.setattr(mcp_read,"xhr",lambda *args:{"tracking":[],"complete":False})
    with pytest.raises(BrokerError,match="ambigu"):
        tracking.trace_details(None,[],a)


def test_mcp_sync_tools(mcp_env):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    for name,args,count in (("easyboss_sync_orders",{"account_id":"A","platform":"shopee"},2),
                            ("easyboss_sync_products",{"account_id":"A","platform":"tiktok"},2),
                            ("easyboss_sync_products",{"account_id":"A","platform":"lazada","status":"onsale"},1),
                            ("easyboss_sync_stores",{"account_id":"A","platform":"shopee"},1),
                            ("easyboss_sync_tracking",{"account_id":"A"},2),
                            ("easyboss_sync_tracking",{"account_id":"A","status":"pause"},1)):
        result=call(env.client,access,name,args)["structuredContent"]
        assert len(result["datasets"])==count and not result["marketplace_modified"]
    status=call(env.client,access,"easyboss_sync_status",{"account_id":"A"})["structuredContent"]
    assert len(status["datasets"])==8
    assert call(env.client,access,"easyboss_sync_orders",{"account_id":"missing"})["isError"]
    assert not any(x["name"]=="easyboss_sync_orders" for x in directory(LEGACY_SCOPE))
    with DB(env.db) as d:
        assert invoke(d,env.broker,d.get(User,"super"),"easyboss_sync_orders",{"account_id":"A"},LEGACY_SCOPE)["isError"]
        assert invoke(d,env.broker,d.get(User,"staff"),"easyboss_sync_orders",{"account_id":"A"},SCOPE)["isError"]
        d.get(User,"admin").module_overrides={"sync":False};d.commit()
    assert call(env.client,access,"easyboss_sync_orders",{"account_id":"A"})["isError"]


def test_tracking_multiple_verified_packages(monkeypatch):
    from seller import mcp_read
    first={"opOrderPackageLogisticsTraceId":"T1","opOrderPackageId":"P1","shopId":"S","logisticsNo":"R1"}
    second={"opOrderPackageLogisticsTraceId":"T2","opOrderPackageId":"P2","shopId":"S","logisticsNo":"R2"}
    foreign={"opOrderPackageLogisticsTraceId":"FOREIGN","opOrderPackageId":"P3","shopId":"OTHER","logisticsNo":"R3"}
    def list_read(b,c,key,args):
        return {"tracking":[first,foreign] if args["status"]=="normal" else [second],"complete":True}
    monkeypatch.setattr(mcp_read,"xhr",list_read)
    def detail_read(b,c,method,path,args):
        assert args=={"opOrderPackageLogisticsTraceIds":["T1","T2"]}
        return {"result":"success","errors":[],"traceInfoMap":{
            "T1":{**first,"traceInfo":{"appTrackList":[{"description":"A","updateTime":1},{"description":"B","updateTime":2}]}},
            "T2":{**second,"traceInfo":None}}}
    monkeypatch.setattr(tracking,"request_json",detail_read)
    v=tracking.trace_details(None,[],TrackingDetail(order_number="O",store_id="S"))["tracking"]
    assert len(v)==2 and v[0]["events"][0]["description"]=="B" and not v[1]["timeline_available"]


def test_capability_inventory_is_super_admin_only(mcp_env):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    result=call(env.client,access,"easyboss_capability_inventory",{})["structuredContent"]
    assert sum(x["pages"] for x in result["domains"])==result["page_dispositions"]==133
    assert result["observed_xhr"]==351 and not result["erp_integration"] and not result["auto_cancel"]
    assert result["runtime_read_bindings"]==148
    assert (result["held_pages"],result["partial_pages"],result["information_pages"],result["account_unavailable_pages"],result["package_unavailable_pages"])==(0,121,6,3,3)
    assert sum(result[k] for k in ("held_pages","partial_pages","information_pages","account_unavailable_pages","package_unavailable_pages"))==133
    info=call(env.client,access,"easyboss_ui_information",{})["structuredContent"]
    assert {x["page"] for x in info["information_only"]}=={84,116,119,120,122,123}
    assert {x["page"] for x in info["partial_information"]}=={117,121}
    assert {x["page"] for x in info["account_unavailable"]}=={75,89,90}
    assert not info["external_navigation"] and all(x["reason"] for x in result["account_unavailable"])
    from seller.mcp_catalog import metadata,CATALOG
    from seller.warehouse_operations import LISTS
    from seller.warehouse_catalog_extra import LISTS as EXTRA_LISTS
    from seller.order_system_reads import EMPTY_LIVE as CONFIG_EMPTY_LIVE
    from seller.product_marketing_reads import EMPTY_LIVE as PRODUCT_EMPTY_LIVE
    from seller.remaining_reads import EMPTY_LIVE as REMAINING_EMPTY_LIVE
    empty_live=set(REMAINING_EMPTY_LIVE)|set(PRODUCT_EMPTY_LIVE)|set(CONFIG_EMPTY_LIVE)|set(LISTS)|set(EXTRA_LISTS)|{"warehouse_authorized_providers"}|{"collect_box_items","warehouse_goods_single","warehouse_shelf_lookup","drafts_tiktok","drafts_lazada"}
    assert all(metadata(k)["evidence"].startswith("live_verified_") for k in CATALOG if k not in empty_live)
    assert all(metadata(k)["evidence"]=="ui_schema_empty_live_verified_2026_12_24" for k in empty_live)
    assert all(x["held"] for x in result["domains"])
    with DB(env.db) as d:
        assert invoke(d,env.broker,d.get(User,"staff"),"easyboss_capability_inventory",{},SCOPE)["isError"]
        assert invoke(d,env.broker,d.get(User,"staff"),"easyboss_ui_information",{},SCOPE)["isError"]
