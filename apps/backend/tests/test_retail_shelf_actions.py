"""Focused regression for the newly captured retail/shelf wire contracts."""
import httpx
import pytest
from urllib.parse import parse_qs
from seller import retail_shelf_actions as contract
from seller.easyboss import BrokerError, Denied
from seller.native_actions import NativeRetailList, NativeRetailPrices, NativeShelfCreate, NativeShelfRename, NativeShelfDelete
from test_mcp import mcp_env,login,call
from test_foundation import db

def test_retail_shelf_contracts(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    shelf={"warehouseId":"W","warehouseShelfId":"S","shelfName":"Old","shelfPrefix":"OLD","shelfRows":1,"shelfColumns":1,"shelfConnector":"-","cellType":"1","cells":[{"warehouseShelfCellId":"C","warehouseShelfCellCode":"OLD01-01","stockNum":0,"useStatus":"normal"}]}
    goods={"goodsSkuId":"G","goodsSkuOuterId":"SKU","goodsName":"Synthetic","quantitySectionPriceList":[{"min":1,"max":"","price":100}]}
    state={"shelves":[shelf],"goods":[goods],"total":1,"result":"success"}
    writes=[]
    def handler(req):
        path=req.url.path
        if path==contract.SHELF_ROOT+"getWarehouseList":
            return httpx.Response(200,json={"result":"success","warehouseList":[{"warehouseId":"W","warehouseName":"Synthetic"}]})
        if path==contract.SHELF_ROOT+"getWarehouseShelf":
            assert req.method=="GET" and req.url.params["needCell"]=="true"
            return httpx.Response(200,json={"result":state["result"],"warehouseShelfList":state["shelves"]})
        if path==contract.RETAIL_LIST:
            assert req.method=="POST"
            return httpx.Response(200,json={"result":state["result"],"goodsSkuList":state["goods"],"total":state["total"]})
        if path in [contract.SHELF_ROOT+x for x in ("saveWarehouseShelf","updateWarehouseShelfName","deleteWarehouseShelf")] or path==contract.RETAIL_SAVE:
            writes.append((path,parse_qs(req.content.decode(),keep_blank_values=True)))
            return httpx.Response(200,json={"result":"success"})
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    def run(name,params):return call(env.client,access,"easyboss_native_"+name,{"account_id":"A",**params})
    w={"warehouse_id":"W"};target={**w,"record_id":"S"}
    add={**w,"name":"New","prefix":"NEW","rows":2,"columns":3}
    sku={"record_id":"G","tiers":[{"max_quantity":4,"price":"100"},{"price":"90.50"}]}
    assert run("shelf_list",w)["structuredContent"]["total"]==1
    assert run("retail_goods",{})["structuredContent"]["rows"][0]["goodsSkuOuterId"]=="SKU"
    assert run("retail_goods",{"registered":False})["structuredContent"]["registered"] is False
    for invalid in ({**w,"warehouse_id":"OTHER"},):
        assert run("shelf_list",invalid)["isError"]
    for field,bad in (("warehouseId","OTHER"),("warehouseShelfId",""),("cells",None)):
        old=shelf[field];shelf[field]=bad
        assert run("shelf_list",w)["isError"]
        shelf[field]=old
    for field,bad in (("goodsSkuId",""),("goodsSkuOuterId",""),("quantitySectionPriceList",None),("quantitySectionPriceList",[])):
        old=goods[field];goods[field]=bad
        assert run("retail_goods",{})["isError"]
        goods[field]=old
    state["result"]="fail"
    assert run("retail_goods",{})["isError"]
    state["result"]="success";state["total"]=2
    assert run("retail_goods",{})["isError"]
    state["total"]=1
    for params in ({**sku,"record_id":"other"},{**sku,"tiers":[]},{**sku,"registered":False,"tiers":[],"acknowledge_clear":True},{**sku,"tiers":[{"price":"1"},{"price":"2"}]},{**sku,"tiers":[{"max_quantity":3,"price":"1"},{"max_quantity":2,"price":"2"}]}):
        assert run("set_retail_prices",params)["isError"]
    assert run("add_shelf",{**add,"name":"Old"})["isError"]
    assert run("add_shelf",{**add,"prefix":"OLD"})["isError"]
    shelf["cells"][0]["warehouseShelfCellCode"]="NEW01-01"
    assert run("add_shelf",add)["isError"]
    shelf["cells"][0]["warehouseShelfCellCode"]="OLD01-01"
    state["shelves"].append({**shelf,"warehouseShelfId":"S2","shelfName":"Occupied"})
    assert run("rename_shelf",{**target,"name":"Occupied"})["isError"]
    state["shelves"].pop()
    assert run("delete_shelf",target)["isError"]
    for key,bad in (("stockNum",None),("stockNum",1),("useStatus","used")):
        cell=shelf["cells"][0];old=cell[key];cell[key]=bad
        assert run("delete_shelf",{**target,"acknowledge_delete":True})["isError"]
        cell[key]=old
    assert not writes
    for name,params in (("add_shelf",add),("rename_shelf",{**target,"name":"Renamed"}),("delete_shelf",{**target,"acknowledge_delete":True}),("set_retail_prices",sku),("set_retail_prices",{**sku,"tiers":[],"acknowledge_clear":True})):
        preview=run(name,params)["structuredContent"]
        assert preview["dry_run"] and not preview["upstream_dispatched"]
        confirmed={**params,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]}
        assert run(name,confirmed)["structuredContent"]["dispatch_status"]=="accepted"
        assert run(name,confirmed)["isError"]
    assert len(writes)==5
    expand={**target,"rows":2,"columns":1}
    assert run("expand_shelf",{**expand,"rows":1})["isError"]
    for key,bad in (("shelfRows",None),("shelfPrefix",""),("shelfConnector","?"),("cellType","other")):
        old=shelf[key];shelf[key]=bad
        assert run("expand_shelf",expand)["isError"]
        shelf[key]=old
    cell=shelf["cells"][0];cell["stockNum"]=1
    assert run("expand_shelf",expand)["isError"]
    cell["stockNum"]=0
    state["shelves"].append({**shelf,"warehouseShelfId":"S2","cells":[{**cell,"warehouseShelfCellCode":"OLD02-01"}]})
    assert run("expand_shelf",expand)["isError"]
    state["shelves"].pop()
    preview=run("expand_shelf",expand)["structuredContent"]
    assert preview["target"]["additional_cells"]==1 and not preview["upstream_dispatched"]
    assert run("expand_shelf",{**expand,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]})["structuredContent"]["dispatch_status"]=="accepted"
    assert writes[-1][1]["warehouseShelfId"]==["S"] and writes[-1][1]["shelfRows"]==["2"]
    assert writes[0][1]["cellType"]==["1"] and writes[0][1]["warehouseShelfId"]==[""]
    assert writes[3][1]["goodsSkuQuantitySectionPriceList[0][quantitySectionPriceList][1][min]"]==["5"]
