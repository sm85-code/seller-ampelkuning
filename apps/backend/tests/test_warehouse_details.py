import httpx
from urllib.parse import parse_qs
from seller.warehouse_details import ACTIONS,DETAILS
from seller.warehouse_operations import LISTS
from test_mcp import mcp_env,login,call
from test_foundation import db

def test_warehouse_details_and_actions(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    ids={"warehouse_packaging":"P","warehouse_batches":"B","warehouse_stocktakes":"T"}
    state={"missing":False,"stock":2,"locked":0,"faulty":0,"status":"wait","mode":"ok"}
    writes=[]
    def handler(req):
        path=req.url.path
        for key,identifier in ids.items():
            spec=LISTS[key]
            if path==spec[1]:
                row={spec[-1]:identifier}
                if key=="warehouse_batches":
                    row.update(availableStockNum=state["stock"],lockedStockNum=state["locked"],faultyStockNum=state["faulty"])
                if key=="warehouse_stocktakes":
                    row.update(status=state["status"],name="Synthetic")
                data=[] if state["missing"] else [row]
                return httpx.Response(200,json={"result":"success",spec[2]:data,"total":len(data)})
        if path.endswith("/searchPackagingStockLog"):
            assert req.method=="GET" and dict(req.url.params)=={"pageSize":"20","page":"1","packagingId":"P"}
            data={"packagingList":[{"changeNum":2,"private":"hidden"}],"total":1,"totalWarehouseIn":2,"totalWarehouseOut":0}
        elif path.endswith("/searchGoodsSkuWarehouseBatchLogPage"):
            assert req.method=="POST" and parse_qs(req.content.decode())=={"pageSize":["20"],"page":["1"],"gmtField":["gmtCreate"],"bizNoListRp":["ss"],"goodsSkuWarehouseBatchStorageId":["B"]}
            data={"goodsSkuWarehouseBatchLogList":[{"goodsSkuWarehouseBatchLogId":9007199254740993,"changeStockNum":1,"private":"hidden"}],"total":1}
        elif path.endswith("/getTaskDetail"):
            assert req.method=="POST" and parse_qs(req.content.decode())=={"warehouseTakeStockTaskId":["T"]}
            task={"warehouseTakeStockTaskId":"T","name":"Synthetic","type":"all","warehouseId":"W","searchGoodsCondition":{"isSkipZeroStock":0,"private":"hidden"},"takeStatInfo":{"hasTakeCount":0,"waitTakeCount":1},"private":"hidden"}
            if state["mode"]=="shape":del task["takeStatInfo"]
            if state["mode"]=="wrong":task["warehouseTakeStockTaskId"]="X"
            data={"taskDetail":task}
        elif path in [s[2] for s in ACTIONS.values()]:
            assert req.method=="POST"
            form=parse_qs(req.content.decode(),keep_blank_values=True)
            action=next(k for k,v in ACTIONS.items() if v[2]==path)
            if action=="batch_adjust":assert form=={"goodsSkuWarehouseBatchStorageId":["B"],"newStockNum":["5"],"note":["Synthetic"]}
            elif action=="stocktake_start":assert form=={"warehouseTakeStockTaskId":["T"]}
            else:assert form=={"warehouseTakeStockTaskIds[0]":["T"]}
            writes.append(action)
            return httpx.Response(200,json={"result":"success"})
        else:return original.handle_request(req)
        if state["mode"]=="fail":return httpx.Response(200,json={"result":"fail"})
        if state["mode"]=="page":data["total"]=2
        return httpx.Response(200,json={"result":"success",**data})
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    def args(id):return {"account_id":"A","record_id":id}
    def run(tool,p):return call(env.client,access,tool,p)
    for name,(key,_) in DETAILS.items():
        data=run(name,args(ids[key]))["structuredContent"]
        assert "hidden" not in str(data) and data["record_id"]==ids[key]
        state["mode"]="fail"
        assert run(name,args(ids[key]))["isError"]
        state["mode"]="ok"
    for mode in ("shape","wrong"):
        state["mode"]=mode
        assert run("easyboss_native_stocktake_detail",args("T"))["isError"]
    state["mode"]="page"
    assert run("easyboss_native_batch_log",args("B"))["isError"]
    state["mode"]="ok"
    batch="easyboss_native_adjust_batch_stock";start="easyboss_native_start_stocktake";delete="easyboss_native_delete_stocktake"
    adjustment={**args("B"),"stock":5,"note":"Synthetic"};begin={**args("T"),"acknowledge_stock_lock":True}
    for field,bad,good in (("stock",-1,2),("locked",1,0),("faulty",1,0)):
        state[field]=bad
        assert run(batch,adjustment)["isError"]
        state[field]=good
    state["missing"]=True
    assert run(batch,adjustment)["isError"]
    state["missing"]=False;state["status"]="taking"
    assert run(start,begin)["isError"] and run(delete,args("T"))["isError"]
    state["status"]="wait"
    assert run(start,args("T"))["isError"]
    def preview(tool,p):
        v=run(tool,p)["structuredContent"];assert not v["upstream_dispatched"];return v["intent_token"]
    def confirm(tool,p,intent):return run(tool,{**p,"dry_run":False,"confirm":True,"intent_token":intent})
    intent=preview(batch,adjustment)
    state["stock"]=3
    assert confirm(batch,adjustment,intent)["isError"] and not writes
    state["stock"]=2
    for tool,p in ((batch,adjustment),(start,begin),(delete,args("T"))):
        intent=preview(tool,p)
        assert confirm(tool,p,intent)["structuredContent"]["dispatch_status"]=="accepted"
        assert confirm(tool,p,intent)["isError"]
    assert writes==["batch_adjust","stocktake_start","stocktake_delete"]
