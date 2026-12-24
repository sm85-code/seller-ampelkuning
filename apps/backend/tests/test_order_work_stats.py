import httpx
import pytest
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from urllib.parse import parse_qs
from seller import order_work_stats as work
from seller.easyboss import BrokerError
from test_mcp import mcp_env,login,call
from test_foundation import db

def test_native_work_outbound(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    state={"mode":"ok"}
    today=datetime.now(ZoneInfo("Asia/Jakarta")).date()
    start=str(today-timedelta(days=7));end=str(today-timedelta(days=1))
    def handler(req):
        path=req.url.path
        mode=state["mode"]
        if path=="/api/warehouse/setting/getWarehouseList":
            data={"warehouseList":[{"warehouseId":"WH"}]}
        elif path=="/api/auth/shop/getAllShop":
            data={"shopList":[{"shopId":"S","site":"ID","platform":"shopee"}]}
        elif path=="/api/auth/shop/getOfflineOrderShopList":
            platform=parse_qs(req.content.decode())["platform"][0]
            data={"shopList":[{"shopId":platform,"platform":platform}]}
        elif path==work.CONFIG:
            assert req.method=="POST"
            data={"shopList":[{"shopId":"S","site":"ID"}],"operatorOptionList":[{"subAppAccountId":8,"fullName":"hidden"}]}
            if mode=="scope":data["shopList"][0]["shopId"]="OTHER"
            if mode=="duplicate":data["operatorOptionList"]*=2
            if mode=="missing":data["operatorOptionList"]=[{}]
            if mode=="empty":data["operatorOptionList"]=[]
        elif path==work.WORK:
            assert req.method=="POST"
            assert parse_qs(req.content.decode())=={"gmtFrom":[start],"gmtTo":[end],"warehouseList[0]":["self_WH"],"subAppAccountIds[0]":["8"],"siteList[0]":["ID"],"siteList[1]":["manual"],"siteList[2]":["retail"],"shopFilterType":["shopId"],"shopIds[0]":["S"],"shopIds[1]":["manual"],"shopIds[2]":["retail"],"pageNo":["1"],"pageSize":["20"]}
            data={"list":[{"dt":end,"subAppAccountId":"8",**{k:"0" for k in work.METRICS}}],"total":1,"sumData":{k:0 for k in work.METRICS}}
            if mode=="row":data["list"][0]["subAppAccountId"]="OTHER"
            if mode=="metric":data["list"][0]["shipCount"]=-1
            if mode=="metric_missing":del data["sumData"]["shipCount"]
            if mode=="page":data["total"]=2
        elif path==work.OUTBOUND:
            assert req.method=="GET" and not req.url.query
            data={"outInBizCodeOptions":[{"value":"a","label":"A","options":[{"value":"private"}]}]}
            if mode=="label":data["outInBizCodeOptions"][0]["label"]=None
        else:return original.handle_request(req)
        return httpx.Response(200,json={"result":"fail" if mode=="fail" else "success",**data})
    from seller.mcp_catalog import CATALOG
    # Use exact verified warehouse path rather than assume its route.
    paths={CATALOG["warehouse_list"].path:"/api/warehouse/setting/getWarehouseList"}
    def routed(req):
        if req.url.path in paths and req.url.path!=paths[req.url.path]:
            req.url=req.url.copy_with(path=paths[req.url.path])
        return handler(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(routed))
    name="easyboss_native_order_work_statistics"
    args={"account_id":"A","warehouse_id":"WH"}
    data=call(env.client,access,name,args)["structuredContent"]
    assert data["total"]==1 and data["summary"]["shipCount"]==0 and "hidden" not in str(data)
    assert call(env.client,access,name,{**args,"warehouse_id":"NO"})["isError"]
    for mode in ("scope","duplicate","missing","empty","row","metric","metric_missing","page"):
        state["mode"]=mode
        assert call(env.client,access,name,args)["isError"],mode
    name="easyboss_native_outbound_business_options";args={"account_id":"A"}
    state["mode"]="ok"
    assert call(env.client,access,name,args)["structuredContent"]["groups"]==[{"value":"a","label":"A","option_count":1}]
    for mode in ("label","fail"):
        state["mode"]=mode
        assert call(env.client,access,name,args)["isError"]

def test_work_incomplete_scope(monkeypatch):
    from types import SimpleNamespace
    from seller.easyboss import BrokerError
    def query(broker,cookies,key,arguments):
        return {"warehouses":[{"warehouseId":"WH"}]} if key=="warehouse_list" else {"complete":False,"rows":[]}
    monkeypatch.setattr(work,"xhr",query)
    with pytest.raises(BrokerError):work.work_query(None,[],SimpleNamespace(warehouse_id="WH"))
