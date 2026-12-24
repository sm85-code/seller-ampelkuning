import httpx
from seller import scan_returns as s
from test_mcp import mcp_env,login,call
from test_foundation import db
import pytest
from seller.easyboss import Denied

def test_scan_and_return(mcp_env,monkeypatch):
    env=mcp_env;_,auth=login(env.client);original=env.broker._transport
    p={"appPackageNo":"P","opOrderPackageId":"K","platform":"shopee","items":[{"platformOuterSkuId":"A","quantity":2},{"quantity":1}],"giftItems":None}
    r={"warehouseReturnOrderId":"R","returnSn":"RET","status":"waitIn","goodsList":[{"warehouseReturnOrderGoodsId":"L","warehouseType":"self","warehouseId":"W","returnableQuantity":2}]}
    slot={"warehouseShelfCellId":"SL","cellType":"1"}
    monkeypatch.setattr(s,"warehouse",lambda *a:{"warehouseId":"W"})
    monkeypatch.setattr(s,"no_active_stocktake",lambda *a:{"taking":0})
    monkeypatch.setattr(s,"all_slots",lambda *a:[slot])
    def handler(req):
        if req.url.path.endswith("scan_shipment/searchOrderPackageList"):return httpx.Response(200,json={"result":"success","orderPackageList":[p]})
        if req.url.path.endswith("searchWarehouseReturnOrderList"):return httpx.Response(200,json={"result":"success","list":[r]})
        if req.url.path.endswith("batchInStorageWarehouseReturnOrder"):return httpx.Response(200,json={"result":"success","successCount":1})
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    def run(n,a):return call(env.client,auth["access_token"],"easyboss_native_"+n,{"account_id":"A",**a})
    assert run("scan_package",{"keyword":"P"})["structuredContent"]["unidentified_quantity"]==1
    p["items"][1]["goodsSkuOuterId"]="B"
    assert run("scan_package",{"keyword":"P","scanned":[{"sku":"A","quantity":2},{"sku":"B","quantity":1}]})["structuredContent"]["inspection_complete"]
    assert run("scan_package",{"keyword":"OTHER"})["isError"]
    assert len(run("return_detail",{"record_id":"R"})["structuredContent"]["goods"])==1
    a={"record_id":"R","line_id":"L","warehouse_id":"W","slot_id":"SL","quantity":1,"acknowledge_return":True}
    assert run("receive_return",{**a,"acknowledge_return":False})["isError"]
    r["status"]="finished";assert run("receive_return",a)["isError"];r["status"]="waitIn"
    assert run("receive_return",{**a,"quantity":3})["isError"]
    slot["cellType"]="2";assert run("receive_return",a)["isError"];slot["cellType"]="1"
    t=run("receive_return",a)["structuredContent"]
    assert not t["upstream_dispatched"]
    assert run("receive_return",{**a,"dry_run":False,"confirm":True,"intent_token":t["intent_token"]})["structuredContent"]["dispatch_status"]=="accepted"
    with pytest.raises(Denied):s.check_response({"successCount":0})
