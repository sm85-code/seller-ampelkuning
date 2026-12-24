import httpx
from urllib.parse import parse_qs
from seller.warehouse_operations import LISTS
from seller.warehouse_transaction_actions import ACTIONS
from test_mcp import mcp_env,login,call
from test_foundation import db

def test_transfer_and_manual_stock_actions(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    state={"status":"ok","empty":False,"quantity":2,"cells":True,"sku":"SKU","missing":False}
    writes=[]
    keys={"warehouse_transfers":"T","warehouse_stock_in":"I","warehouse_stock_out":"O"}
    def handler(req):
        path=req.url.path
        for key,identifier in keys.items():
            spec=LISTS[key]
            if path!=spec[1]:continue
            if key=="warehouse_transfers":
                cell={"allocateQuantity":state["quantity"],"storageInfo":{"warehouseShelfCellId":"C","warehouseShelfCellCode":"S","stockNum":3,"private":"hidden"}}
                line={"goodsSkuOuterId":state["sku"],"goodsSkuId":"G","totalAllocateStorageQuantity":state["quantity"],"allocateStorageOrderSkuCellList":[cell] if state["cells"] else []}
                row={"allocateOrderSn":"SN","allocateStorageOrderId":identifier,"originStatus":"wait_out_storage" if state["status"]=="ok" else "completed","outStorageWarehouse":{"warehouseId":"W1"},"inStorageWarehouse":{"warehouseId":"W2"},"allocateStorageOrderSkuList":[line] if not state["empty"] else []}
                if state["status"]=="no_lines":del row["allocateStorageOrderSkuList"]
            else:
                line={"goodsSkuOuterId":state["sku"],"outInApplyOrderPurchasePrice":100,"outInWarehouseStorageList":[{"quantity":state["quantity"],"warehouseShelfCellCode":"S","availableStockNum":3,"private":"hidden"}] if state["cells"] else []}
                row={"goodsSkuWarehouseOutInApplyOrderId":identifier,"applyOrderStatus":"pending_processing" if state["status"]=="ok" else "completed","warehouseId":"W","goodsSkuList":[line] if not state["empty"] else []}
                if state["status"]=="no_lines":del row["goodsSkuList"]
            data=[] if state["missing"] else [row]
            return httpx.Response(200,json={"result":"success",spec[2]:data,"total":len(data)})
        if path in [v[2] for v in ACTIONS.values()]:
            assert req.method=="POST"
            action=next(k for k,v in ACTIONS.items() if v[2]==path)
            key,identity,_=ACTIONS[action]
            form={identity:[keys[key]]}
            if action.endswith("_execute"):form["note"]=["Synthetic"]
            assert parse_qs(req.content.decode(),keep_blank_values=True)==form
            writes.append(action)
            return httpx.Response(200,json={"result":"success"})
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    def run(tool,p):return call(env.client,access,tool,p)
    def args(id):return {"account_id":"A","record_id":id}
    detail="easyboss_native_warehouse_transaction_detail"
    for kind,id in (("transfer","T"),("stock_in","I"),("stock_out","O")):
        result=run(detail,{**args(id),"kind":kind})["structuredContent"]
        assert result["record"]["lines"][0]["goodsSkuOuterId"]=="SKU" and "hidden" not in str(result)
    state["status"]="no_lines"
    assert run(detail,{**args("T"),"kind":"transfer"})["isError"]
    state["status"]="ok"
    tool_params=[
        ("easyboss_native_delete_transfer",args("T")),
        ("easyboss_native_transfer_stock_out",args("T")),
        ("easyboss_native_delete_stock_in",args("I")),
        ("easyboss_native_execute_stock_in",{**args("I"),"note":"Synthetic"}),
        ("easyboss_native_delete_stock_out",args("O")),
        ("easyboss_native_execute_stock_out",{**args("O"),"note":"Synthetic"}),
    ]
    for field,bad,good in (("status","completed","ok"),("empty",True,False),("sku","", "SKU"),("cells",False,True),("quantity",0,2),("missing",True,False)):
        state[field]=bad
        assert run(tool_params[0][0],tool_params[0][1])["isError"]
        assert run(tool_params[2][0],tool_params[2][1])["isError"]
        state[field]=good
    def preview(tool,p):
        v=run(tool,p)["structuredContent"];assert not v["upstream_dispatched"];return v["intent_token"]
    def confirm(tool,p,intent):
        return run(tool,{**p,"dry_run":False,"confirm":True,"intent_token":intent})
    tool,p=tool_params[1];intent=preview(tool,p);state["quantity"]=3
    assert confirm(tool,p,intent)["isError"] and not writes
    state["quantity"]=2
    for tool,p in tool_params:
        intent=preview(tool,p)
        assert confirm(tool,p,intent)["structuredContent"]["dispatch_status"]=="accepted"
        assert confirm(tool,p,intent)["isError"]
    assert writes==list(ACTIONS)

def test_movement_drafts(mcp_env,monkeypatch):
    from seller import warehouse_transaction_actions as w
    from seller import mcp_read,operational_followup,warehouse_followup
    from seller.easyboss import Denied
    import pytest
    env=mcp_env;_,auth=login(env.client)
    original=env.broker._transport
    monkeypatch.setattr(operational_followup,"warehouse",lambda b,c,wid:{"warehouseId":wid})
    monkeypatch.setattr(warehouse_followup,"all_slots",lambda *a:[{"warehouseShelfCellId":"C","cellType":"1"}])
    monkeypatch.setattr(warehouse_followup,"no_active_stocktake",lambda *a:{"taking":0,"wait_confirm":0})
    monkeypatch.setattr(mcp_read,"xhr",lambda *a,**k:{"goods":[{"goodsSkuId":"G","goodsSkuOuterId":"SKU","goodsMode":"single","goodsStatus":"normal"}]})
    monkeypatch.setattr(w,"target",lambda *a:{"originStatus":"in_transit","inStorageWarehouse":{"warehouseId":"W"},"lines":[{"goodsSkuId":"G","totalAllocateStorageQuantity":5,"totalInStorageQuantity":1}]})
    sent=[]
    state={"options":True,"sku_mode":"single","slot_type":"1","transfer_status":"in_transit","stock":5,"storage_id":"ST","inventory":True}
    monkeypatch.setattr(warehouse_followup,"all_slots",lambda *a:[{"warehouseShelfCellId":"C","cellType":state["slot_type"]}])
    monkeypatch.setattr(mcp_read,"xhr",lambda *a,**k:{"goods":[{"goodsSkuId":"G","goodsSkuOuterId":"SKU","goodsMode":state["sku_mode"],"goodsStatus":"normal"}]})
    monkeypatch.setattr(w,"target",lambda *a:{"originStatus":state["transfer_status"],"inStorageWarehouse":{"warehouseId":"W"},"lines":[{"goodsSkuId":"G","totalAllocateStorageQuantity":5,"totalInStorageQuantity":1}]})
    def handler(req):
        name=req.url.path.rsplit("/",1)[-1]
        if name=="getManualOutInTypeAndBizCodeOptionsMap":
            return httpx.Response(200,json={"result":"success","manualOutInTypeAndBizCodeOptionsMap":{"in":[{"value":"other_in_storage","label":"In"}],"out":[{"value":"other_out_storage","label":"Out"}]} if state["options"] else {}})
        if name=="searchGoodsSkuWarehouseList":
            return httpx.Response(200,json={"result":"success","goodsSkuWarehouseList":[{"goodsSkuId":"G","warehouseId":"W","storageList":[{"warehouseShelfCellId":"C","goodsSkuWarehouseStorageId":state["storage_id"],"availableStockNum":state["stock"]}]}] if state["inventory"] else []})
        if name in ("addInApplyOrder","addOutApplyOrder","addAllocateStorageOrder","allocateInStorage"):
            sent.append(name)
            return httpx.Response(200,json={"result":"success","goodsSkuWarehouseOutInApplyOrderId":"NEW"})
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    def run(name,p):return call(env.client,auth["access_token"],"easyboss_native_"+name,{"account_id":"A",**p})
    assert run("stock_movement_types",{})["structuredContent"]["in"][0]["value"]=="other_in_storage"
    base={"warehouse_id":"W","goods_sku_id":"G","slot_id":"C","quantity":2,"acknowledge_movement":True}
    draft={**base,"note":"Mock","unit_cost":100}
    for field,value,restore,tool,extra in (
        ("options",False,True,"create_stock_in_draft",{"biz_code":"other_in_storage"}),
        ("slot_type","2","1","create_stock_in_draft",{"biz_code":"other_in_storage"}),
        ("sku_mode","bundle","single","create_stock_in_draft",{"biz_code":"other_in_storage"}),
        ("inventory",False,True,"create_stock_out_draft",{"biz_code":"other_out_storage"}),
        ("stock",1,5,"create_stock_out_draft",{"biz_code":"other_out_storage"}),
        ("storage_id","","ST","create_stock_out_draft",{"biz_code":"other_out_storage"}),
    ):
        state[field]=value
        assert run(tool,{**draft,**extra})["isError"]
        state[field]=restore
    assert run("create_stock_in_draft",{**draft,"biz_code":"unknown"})["isError"]
    assert run("create_transfer_draft",{**draft,"target_warehouse_id":"W"})["isError"]
    state["transfer_status"]="completed"
    assert run("receive_transfer",{**base,"record_id":"T"})["isError"]
    state["transfer_status"]="in_transit"
    assert run("receive_transfer",{**base,"record_id":"T","quantity":5})["isError"]
    for tool,p in (("create_stock_in_draft",{**draft,"biz_code":"other_in_storage"}),("create_stock_out_draft",{**draft,"biz_code":"other_out_storage"}),("create_transfer_draft",{**draft,"target_warehouse_id":"W2"}),("receive_transfer",{**base,"record_id":"T"})):
        assert run(tool,{**p,"acknowledge_movement":False})["isError"]
        r=run(tool,p)["structuredContent"];assert not r["upstream_dispatched"]
        assert run(tool,{**p,"dry_run":False,"confirm":True,"intent_token":r["intent_token"]})["structuredContent"]["dispatch_status"]=="accepted"
    assert sent==["addInApplyOrder","addOutApplyOrder","addAllocateStorageOrder","allocateInStorage"]
    with pytest.raises(Denied):w.check_draft_response("stock_in_draft",{})
