import httpx
from test_mcp import mcp_env,login,call
from test_foundation import db

def test_mcp_dispatch(mcp_env,monkeypatch):
    env=mcp_env;_,auth=login(env.client);original=env.broker._transport
    def handler(req):
        if req.url.path=="/api/mock/confirmed":
            return httpx.Response(200,json={"result":"success","successCount":1,"taskId":"TASK"})
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    def run(n,a):return call(env.client,auth["access_token"],"easyboss_native_"+n,{"account_id":"A",**a})["structuredContent"]
    def execute(n,a):
        p=run(n,a);assert not p["upstream_dispatched"]
        return run(n,{**a,"dry_run":False,"confirm":True,"intent_token":p["intent_token"]})
    from seller import shelf_retail_followup as m
    monkeypatch.setattr(m,"inventory",lambda *a:{"total":1})
    monkeypatch.setattr(m,"task",lambda *a:{"status":"success"})
    monkeypatch.setattr(m,"plan",lambda *a:("/api/mock/confirmed",{"id":"R"},{"id":"R"}))
    a={"warehouse_id":"W","slot_id":"S"}
    assert run("shelf_inventory",a)["total"]==1
    assert run("shelf_move_task",{"task_id":"TASK"})["status"]=="success"
    assert execute("move_shelf_stock",{**a,"target_slot_id":"T","goods_warehouse_ids":["G"],"acknowledge_stock_move":True})["task_id"]=="TASK"
