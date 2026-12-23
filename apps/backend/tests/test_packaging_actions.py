"""Exact native packaging contracts; no live mutations."""
import httpx
from urllib.parse import parse_qs
from seller.packaging_actions import PATHS
from seller.models import NativeDispatch
from sqlalchemy.orm import Session as DB
from sqlalchemy import select
from test_mcp import mcp_env,login,call
from test_foundation import db

def test_packaging_actions(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    state={"name":"Existing","stock":2,"missing":False,"duplicate":False,"bad_search":False,"fail":False,"partial":False}
    writes=[]
    row={"packagingId":"P","name":"Existing","price":100,"length":10,"width":10,"height":10,"weight":10,"availableStockNum":2,"remark":"before"}
    fields={"name":"New","price":123,"length_cm":11,"width_cm":12,"height_cm":13,"weight_g":14,"remark":"synthetic"}
    expected={"name":["New"],"price":["123"],"length":["11"],"width":["12"],"height":["13"],"weight":["14"],"remark":["synthetic"]}
    def handler(req):
        if req.url.path=="/api/warehouse/packaging/searchPackagingList":
            assert req.method=="GET"
            params=dict(req.url.params)
            if "name" in params:
                assert params=={"page":"1","pageSize":"20","packagingCodesRp":"ss","name":"New"}
                data=[{**row,"name":"New"}] if state["duplicate"] else []
                if state["bad_search"]:return httpx.Response(200,json={"result":"fail"})
                total=21 if state["partial"] else len(data)
            else:
                assert params=={"page":"1","pageSize":"20","packagingCodesRp":"ss"}
                data=[] if state["missing"] else [{**row,"name":state["name"],"availableStockNum":state["stock"]}]
                total=len(data)
            return httpx.Response(200,json={"result":"success","packagingList":data,"total":total})
        if req.url.path in PATHS.values():
            assert req.method=="POST"
            key=next(k for k,v in PATHS.items() if v==req.url.path)
            form=parse_qs(req.content.decode(),keep_blank_values=True)
            if key=="packaging_add":assert form=={**expected,"packagingId":[""]}
            elif key=="packaging_edit":assert form=={**expected,"packagingId":["P"]}
            elif key=="packaging_stock":assert form=={"mode":["fixed"],"stockNum":["5"],"addStockNum":["0"],"subStockNum":["0"],"remark":["synthetic"],"packagingId":["P"]}
            else:assert form=={"packagingIds[0]":["P"]}
            writes.append(key)
            return httpx.Response(200,json={"result":"fail" if state["fail"] else "success"})
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    add="easyboss_native_add_packaging";edit="easyboss_native_edit_packaging"
    stock="easyboss_native_set_packaging_stock";delete="easyboss_native_delete_packaging"
    args={"account_id":"A"};target={**args,"packaging_id":"P"}
    create={**args,**fields};change={**target,**fields};adjust={**target,"stock":5,"remark":"synthetic"}
    remove={**target,"acknowledge_product_reference_removal":True}
    def preview(tool,params):
        data=call(env.client,access,tool,params)["structuredContent"]
        assert data["scope"]=="single_packaging_material" and not data["upstream_dispatched"]
        return data["intent_token"]
    def confirm(tool,params,intent):
        return call(env.client,access,tool,{**params,"dry_run":False,"confirm":True,"intent_token":intent})
    for flag in ("duplicate","bad_search","partial"):
        state[flag]=True
        assert call(env.client,access,add,create)["isError"]
        state[flag]=False
    assert call(env.client,access,delete,target)["isError"]
    state["missing"]=True
    for tool,params in ((edit,change),(stock,adjust),(delete,remove)):
        assert call(env.client,access,tool,params)["isError"]
    state["missing"]=False;state["stock"]=-1
    assert call(env.client,access,stock,adjust)["isError"]
    state["stock"]=2
    intent=preview(stock,adjust);state["stock"]=3
    assert confirm(stock,adjust,intent)["isError"] and not writes
    state["stock"]=2
    for tool,params in ((add,create),(edit,change),(stock,adjust),(delete,remove)):
        intent=preview(tool,params)
        result=confirm(tool,params,intent)["structuredContent"]
        assert result["dispatch_status"]=="accepted" and not result["completion_verified"]
        assert confirm(tool,params,intent)["isError"]
    assert writes==["packaging_add","packaging_edit","packaging_stock","packaging_delete"]
    state["fail"]=True
    intent=preview(stock,adjust);assert confirm(stock,adjust,intent)["isError"]
    with DB(env.db) as session:
        assert [x.status for x in session.scalars(select(NativeDispatch))].count("accepted")==4
        assert [x.status for x in session.scalars(select(NativeDispatch))].count("unknown")==1
