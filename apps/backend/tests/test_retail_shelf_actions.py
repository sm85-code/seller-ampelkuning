"""Focused regression for the newly captured retail/shelf wire contracts."""
import httpx
from copy import deepcopy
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
    shelf={"warehouseId":"W","warehouseShelfId":"S","shelfName":"Old","shelfPrefix":"OLD","shelfRows":1,"shelfColumns":1,"shelfConnector":"-","cellType":"1","cells":[{"warehouseShelfCellId":"C","warehouseShelfCellCode":"OLD01-01","stockNum":0,"useStatus":"normal","stuffCount":0}]}
    goods={"goodsSkuId":"G","goodsSkuOuterId":"SKU","goodsName":"Synthetic","quantitySectionPriceList":[{"min":1,"max":"","price":100}]}
    state={"shelves":[shelf],"goods":[goods],"total":1,"result":"success"}
    writes=[]
    original_shelf=deepcopy(shelf)
    original_goods=deepcopy(goods)
    def handler(req):
        path=req.url.path
        if path==contract.SHELF_ROOT+"getWarehouseList":
            return httpx.Response(200,json={"result":"success","warehouseList":[{"warehouseId":"W","warehouseName":"Synthetic"}]})
        if path==contract.SHELF_ROOT+"getWarehouseShelf":
            assert req.method=="GET" and req.url.params["needCell"]=="true"
            return httpx.Response(200,json={"result":state["result"],"warehouseShelfList":state["shelves"]})
        if path==contract.RETAIL_LIST:
            assert req.method=="POST"
            query=parse_qs(req.content.decode())
            filtered=state["goods"]
            total=state["total"]
            if query.get("goodsSkuOuterIdsRp")==["eq"] and query.get("goodsSkuOuterIds"):
                filtered=[g for g in filtered if g["goodsSkuOuterId"]==query["goodsSkuOuterIds"][0]]
                total=len(filtered)
            return httpx.Response(200,json={"result":state["result"],"goodsSkuList":filtered,"total":total})
        if path in [contract.SHELF_ROOT+x for x in ("saveWarehouseShelf","updateWarehouseShelfName","deleteWarehouseShelf")] or path==contract.RETAIL_SAVE:
            q=parse_qs(req.content.decode(),keep_blank_values=True)
            writes.append((path,q))
            if path==contract.RETAIL_SAVE:
                for i in range(10):
                    prefix=f"goodsSkuQuantitySectionPriceList[{i}]"
                    if prefix+"[goodsSkuId]" not in q:break
                    g=next(g for g in state["goods"] if g["goodsSkuId"]==q[prefix+"[goodsSkuId]"][0])
                    tiers=[]
                    for j in range(20):
                        base=prefix+f"[quantitySectionPriceList][{j}]"
                        if base+"[min]" not in q:break
                        tiers.append({k:q[base+f"[{k}]"][0] for k in ("min","max","price")})
                    g["quantitySectionPriceList"]=tiers
            elif path.endswith("deleteWarehouseShelf"):
                state["shelves"]=[x for x in state["shelves"] if x["warehouseShelfId"]!=q["warehouseShelfId"][0]]
            elif path.endswith("updateWarehouseShelfName"):
                shelf["shelfName"]=q["shelfName"][0]
            else:
                saved={k:q[k][0] for k in ("warehouseId","warehouseShelfId","shelfName","shelfPrefix","shelfRows","shelfColumns","shelfConnector","cellType")}
                saved["cells"]=[{"warehouseShelfCellId":f"{r}-{c}","warehouseShelfCellCode":f"{saved['shelfPrefix']}{r:02d}{saved['shelfConnector']}{c:02d}","stockNum":0,"stuffCount":0,"useStatus":"normal"} for r in range(1,int(saved["shelfRows"])+1) for c in range(1,int(saved["shelfColumns"])+1)]
                if not saved["warehouseShelfId"]:
                    saved["warehouseShelfId"]="NEW"
                    state["shelves"].append(saved)
                else:
                    shelf.clear();shelf.update(saved)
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
        assert run(name,confirmed)["structuredContent"]["completion_verified"] is True
        assert run(name,confirmed)["isError"]
    assert len(writes)==5
    shelf.clear();shelf.update(deepcopy(original_shelf));state["shelves"]=[shelf]
    goods.clear();goods.update(deepcopy(original_goods))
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
    monkeypatch.setattr("seller.warehouse_followup.no_active_stocktake",lambda *a: {})
    reconfigure={**target,"name":"Reconfigured","prefix":"R","connector":"-","rows":1,"columns":1,"acknowledge_reconfigure":True}
    assert run("reconfigure_empty_shelf",{**reconfigure,"acknowledge_reconfigure":False})["isError"]
    state["shelves"].append({**shelf,"warehouseShelfId":"S2","shelfName":"Reconfigured"})
    assert run("reconfigure_empty_shelf",reconfigure)["isError"]
    state["shelves"].pop()
    preview=run("reconfigure_empty_shelf",reconfigure)["structuredContent"]
    assert preview["target"]["removed_codes"]==2
    result=run("reconfigure_empty_shelf",{**reconfigure,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]})["structuredContent"]
    assert result["completion_verified"] and result["cell_count"]==1
    state["goods"].append({**deepcopy(goods),"goodsSkuId":"G2","goodsSkuOuterId":"SKU2"})
    state["total"]=2
    items=[{"sku":"SKU","record_id":"G","registered":True,"tiers":[{"price":"120"}]},{"sku":"SKU2","record_id":"G2","registered":True,"tiers":[{"price":"130"}]}]
    assert run("set_retail_prices_batch",{"items":[items[0],items[0]]})["isError"]
    preview=run("set_retail_prices_batch",{"items":items})["structuredContent"]
    result=run("set_retail_prices_batch",{"items":items,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]})["structuredContent"]
    assert result["completion_verified"] and result["verified_sku_ids"]==["G","G2"]
    assert run("retail_goods",{"sku":"SKU","exact":True})["structuredContent"]["total"]==1
    assert run("retail_goods",{"name_query":"wrong","exact":True})["isError"]
    with pytest.raises(BrokerError):contract.canonical_tiers([{}])
    # Accepted native response without actual state change must not be called complete.
    with monkeypatch.context() as m:
        m.setattr(contract,"exact_retail",lambda *a:{"rows":[goods]})
        with pytest.raises(BrokerError):contract.verify(None,None,"retail_prices",None,{"goodsSkuQuantitySectionPriceList":[{"goodsSkuId":"G","goodsSkuOuterId":"SKU","quantitySectionPriceList":[{"min":1,"max":"","price":"999"}]}]},None,{})
        m.setattr(contract,"shelf_list",lambda *a:[shelf])
        from types import SimpleNamespace
        a=SimpleNamespace(warehouse_id="W",record_id="S",name="wrong")
        with pytest.raises(BrokerError):contract.verify(None,None,"shelf_delete",a,{},None,{})
        with pytest.raises(BrokerError):contract.verify(None,None,"shelf_rename",a,{},{"cells_digest":""},{})
        with pytest.raises(BrokerError):contract.verify(None,None,"shelf_expand",a,{**shelf,"shelfRows":10},None,{})
        saved=shelf["cells"];shelf["cells"]=[]
        with pytest.raises(BrokerError):contract.verify(None,None,"shelf_expand",a,{**shelf,"shelfRows":1,"shelfColumns":1},None,{})
        shelf["cells"]=saved
