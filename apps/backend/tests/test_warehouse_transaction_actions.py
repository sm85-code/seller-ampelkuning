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
