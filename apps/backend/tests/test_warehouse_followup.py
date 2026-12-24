"""Focused exact-wire regression; all mutation responses synthetic."""
import httpx
from urllib.parse import parse_qs
from seller.warehouse_followup import ROOT,TAKE
from test_mcp import mcp_env,login,call
from test_foundation import db

def test_slot_and_stocktake_followup(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    slot={"warehouseShelfCellId":"C","warehouseShelfId":"S","warehouseId":"W","warehouseShelfCellCode":"CODE","cellType":"1","stockNum":0,"stuffCount":0,"useStatus":"stock_empty"}
    shelf={"warehouseShelfId":"S","warehouseId":"W","shelfName":"Shelf","cells":[slot]}
    counts={"wait":0,"taking":0,"wait_confirm":0,"complete":0,"cancel":0}
    task={"warehouseTakeStockTaskId":"T","status":"taking","takeStatInfo":{"hasTakeCount":1,"waitTakeCount":0}}
    state={"slots":[slot],"total":1,"counts":counts,"inventory":1,"task":task,"response":{"result":"success","successCount":1,"failCount":0,"skipCount":0}}
    writes=[]
    def handler(req):
        path=req.url.path
        if path==ROOT+"getWarehouseList":
            return httpx.Response(200,json={"result":"success","warehouseList":[{"warehouseId":"W","warehouseName":"Synthetic"}]})
        if path==ROOT+"getWarehouseShelf":
            return httpx.Response(200,json={"result":"success","warehouseShelfList":[shelf]})
        if path==ROOT+"searchWarehouseShelfCellList":
            return httpx.Response(200,json={"result":"success","warehouseShelfCellList":state["slots"],"total":state["total"]})
        if path==TAKE+"getTaskStatusCountMap":
            return httpx.Response(200,json={"result":"success","statusAndCountMap":state["counts"]})
        if path=="/api/warehouse/goods/searchGoodsSkuWarehouseList":
            return httpx.Response(200,json={"result":"success","total":state["inventory"]})
        if path==TAKE+"getTaskDetail":
            return httpx.Response(200,json={"result":"success","taskDetail":state["task"]})
        if path in (ROOT+"saveWarehouseShelfCell",ROOT+"deleteWarehouseShelfCells",ROOT+"recycleStockEmptyWarehouseShelfCell",TAKE+"createTask",TAKE+"submitTask",TAKE+"completeTask"):
            writes.append((path,parse_qs(req.content.decode(),keep_blank_values=True)))
            return httpx.Response(200,json=state["response"])
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    def run(name,args):
        return call(env.client,access,"easyboss_native_"+name,{"account_id":"A",**args})
    w={"warehouse_id":"W"}
    create={**w,"shelf_id":"S","code":"NEW"}
    rename={**w,"record_id":"C","code":"NEW"}
    remove={**w,"record_id":"C","acknowledge_removal":True}
    take={**w,"name":"Count","acknowledge_full_warehouse":True}
    finish={"record_id":"T","acknowledge_stock_adjustment":True}
    counts["taking"]=1;assert run("create_shelf_slot",create)["isError"];counts["taking"]=0
    state["slots"]=[{**slot,"warehouseShelfCellId":str(i)} for i in range(20)];state["total"]=1001
    assert run("create_shelf_slot",create)["isError"]
    state["slots"]=[slot];state["total"]=1
    state["slots"]=[slot,slot];state["total"]=2
    assert run("create_shelf_slot",create)["isError"]
    state["slots"]=[slot];state["total"]=1
    assert run("create_shelf_slot",{**create,"code":"code"})["isError"]
    assert run("create_shelf_slot",{**create,"shelf_id":"missing"})["isError"]
    assert run("rename_shelf_slot",{**rename,"record_id":"missing"})["isError"]
    slot["warehouseShelfId"]="0";assert run("delete_shelf_slot",remove)["isError"];slot["warehouseShelfId"]="S"
    for k,v in (("stockNum",1),("stuffCount",1),("useStatus","stock_used")):
        old=slot[k];slot[k]=v;assert run("delete_shelf_slot",remove)["isError"];slot[k]=old
    slot["cellType"]="other";assert run("rename_shelf_slot",rename)["isError"];slot["cellType"]="1"
    slot2={**slot,"warehouseShelfCellId":"C2","warehouseShelfCellCode":"NEW"}
    state["slots"]=[slot,slot2];state["total"]=2
    assert run("rename_shelf_slot",rename)["isError"]
    state["slots"]=[slot];state["total"]=1
    assert run("delete_shelf_slot",{**remove,"acknowledge_removal":False})["isError"]
    slot["useStatus"]="normal";assert run("recycle_shelf_slot",remove)["isError"];slot["useStatus"]="stock_empty"
    assert run("create_stocktake",{**take,"warehouse_id":"missing"})["isError"]
    counts["wait"]=1;assert run("create_stocktake",take)["isError"];counts["wait"]=0
    state["inventory"]=0;assert run("create_stocktake",take)["isError"];state["inventory"]=1
    assert run("create_stocktake",{**take,"acknowledge_full_warehouse":False})["isError"]
    assert run("submit_stocktake",{**finish,"record_id":"missing"})["isError"]
    task["takeStatInfo"]["waitTakeCount"]=1;assert run("submit_stocktake",finish)["isError"];task["takeStatInfo"]["waitTakeCount"]=0
    assert run("submit_stocktake",{**finish,"acknowledge_stock_adjustment":False})["isError"]
    assert not writes
    for name,args in (("create_shelf_slot",create),("rename_shelf_slot",rename),("delete_shelf_slot",remove),("recycle_shelf_slot",remove),("create_stocktake",take),("submit_stocktake",finish),("complete_stocktake",finish)):
        if name=="complete_stocktake":task["status"]="wait_confirm"
        preview=run(name,args)["structuredContent"]
        assert preview["dry_run"] and not preview["upstream_dispatched"]
        confirmed={**args,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]}
        assert run(name,confirmed)["structuredContent"]["dispatch_status"]=="accepted"
        assert run(name,confirmed)["isError"]
    assert writes[0][1]["warehouseShelfCellCode"]==["NEW"]
    assert writes[2][1]["warehouseShelfCellIds[0]"]==["C"]
    assert writes[4][1]["type"]==["all"]
    state["response"]={"result":"success","successCount":0}
    preview=run("delete_shelf_slot",remove)["structuredContent"]
    assert run("delete_shelf_slot",{**remove,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]})["isError"]
    state["response"]={"result":"success","takeNumLessLockNumSkuList":[{}]}
    preview=run("complete_stocktake",finish)["structuredContent"]
    assert run("complete_stocktake",{**finish,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]})["isError"]

def test_stocktake_single_count(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    task={"warehouseTakeStockTaskId":"T","status":"taking"}
    row={"warehouseShelfCellId":"C","warehouseShelfCellCode":"A1","currentStockNum":10,"takeStockNum":None,"appNote":"","goodsSkuInfo":{"goodsSkuId":"I","goodsSkuOuterId":"SKU"}}
    state={"task":task,"rows":[row],"total":1,"read_ok":True,"readback":True}
    writes=[]
    def handler(req):
        path=req.url.path
        if path==TAKE+"getTaskDetail":
            return httpx.Response(200,json={"result":"success","taskDetail":state["task"]})
        if path==TAKE+"searchTaskGoodsSkuList":
            return httpx.Response(200,json={"result":"success" if state["read_ok"] else "failure","list":state["rows"],"total":state["total"]})
        if path==TAKE+"saveTakeTakeStorage":
            fields=parse_qs(req.content.decode(),keep_blank_values=True)
            writes.append(fields)
            if state["readback"]:
                row["takeStockNum"]=int(fields["dataList[0][takeStockNum]"][0])
                row["appNote"]=fields["dataList[0][appNote]"][0]
            return httpx.Response(200,json={"result":"success"})
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    def run(name,args):
        return call(env.client,access,"easyboss_native_"+name,{"account_id":"A",**args})
    read={"record_id":"T"}
    args={**read,"goods_sku_id":"I","slot_id":"C","counted_quantity":7,"note":"Counted","acknowledge_physical_count":True}
    assert run("stocktake_items",read)["structuredContent"]["rows"][0]["goodsSkuInfo"]["goodsSkuId"]=="I"
    assert run("stocktake_items",{"record_id":"X"})["isError"]
    state["read_ok"]=False
    assert run("stocktake_items",read)["isError"]
    state["read_ok"]=True
    state["rows"]=[{**row,"goodsSkuInfo":None}]
    assert run("stocktake_items",read)["isError"]
    state["rows"]=[row]
    state["total"]=2
    assert run("stocktake_items",read)["isError"]
    state["total"]=1
    task["status"]="wait"
    assert run("save_stocktake_count",args)["isError"]
    task["status"]="taking"
    assert run("save_stocktake_count",{**args,"acknowledge_physical_count":False})["isError"]
    assert run("save_stocktake_count",{**args,"slot_id":"X"})["isError"]
    row["currentStockNum"]=None
    assert run("save_stocktake_count",args)["isError"]
    row["currentStockNum"]=10
    preview=run("save_stocktake_count",args)["structuredContent"]
    assert preview["target"]["difference"]==-3 and not preview["upstream_dispatched"] and not writes
    confirmed={**args,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]}
    assert run("save_stocktake_count",confirmed)["structuredContent"]["completion_verified"]
    assert len(writes)==1 and writes[0]["dataList[0][goodsSkuOuterId]"]==["SKU"]
    assert run("save_stocktake_count",confirmed)["isError"]
    state["readback"]=False
    args["counted_quantity"]=4
    preview=run("save_stocktake_count",args)["structuredContent"]
    assert run("save_stocktake_count",{**args,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]})["isError"]
