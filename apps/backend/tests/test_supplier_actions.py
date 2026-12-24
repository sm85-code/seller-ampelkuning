"""Synthetic supplier mutation regression; never transmit to EasyBoss."""
from urllib.parse import parse_qs
import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session as DB
from seller.models import NativeDispatch
from seller.supplier_actions import DELETE
from test_mcp import mcp_env,login,call
from test_foundation import db

def test_unused_supplier_delete(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    state={"goodsNum":0,"purchaseNum":"0","name":"Synthetic supplier","missing":False,"duplicate":False,"fail":False}
    writes=[]
    def handler(req):
        account=req.headers["cookie"][-1]
        if req.url.path=="/api/warehouse/goods_supplier/getSupplierList":
            assert req.method=="GET"
            assert dict(req.url.params)=={"page":"1","pageSize":"20","source":"","sortField":"gmtCreate","sortType":"descending"}
            row={"goodsSupplierId":"SUP-"+account,"shopName":state["name"],"goodsNum":state["goodsNum"],"purchaseNum":state["purchaseNum"]}
            rows=[] if state["missing"] else [row,row] if state["duplicate"] else [row]
            return httpx.Response(200,json={"result":"success","list":rows,"total":len(rows)})
        if req.url.path==DELETE:
            assert req.method=="POST"
            assert parse_qs(req.content.decode())=={"goodsSupplierIds[0]":["SUP-"+account]}
            writes.append(account)
            return httpx.Response(200,json={"result":"fail" if state["fail"] else "success"})
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    name="easyboss_native_delete_supplier"
    args={"account_id":"A","record_id":"SUP-A"}
    for key,value in (("goodsNum",1),("goodsNum",None),("goodsNum",False),("purchaseNum","1"),("purchaseNum",None)):
        old=state[key];state[key]=value
        assert call(env.client,access,name,args)["isError"]
        state[key]=old
    for flag in ("missing","duplicate"):
        state[flag]=True
        assert call(env.client,access,name,args)["isError"]
        state[flag]=False
    assert call(env.client,access,name,{**args,"record_id":"SUP-B"})["isError"]
    assert call(env.client,access,name,{**args,"dry_run":False})["isError"]
    preview=call(env.client,access,name,args)["structuredContent"]
    assert preview["dry_run"] and not preview["upstream_dispatched"] and preview["scope"]=="single_supplier"
    assert not writes
    confirmed={**args,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]}
    assert call(env.client,access,name,{**confirmed,"account_id":"B","record_id":"SUP-B"})["isError"]
    state["name"]="Changed supplier"
    assert call(env.client,access,name,confirmed)["isError"] and not writes
    state["name"]="Synthetic supplier"
    result=call(env.client,access,name,confirmed)["structuredContent"]
    assert result["dispatch_status"]=="accepted" and result["upstream_dispatched"] and not result["completion_verified"]
    assert call(env.client,access,name,confirmed)["isError"]
    assert writes==["A"]
    state["fail"]=True
    preview=call(env.client,access,name,args)["structuredContent"]
    assert call(env.client,access,name,{**args,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]})["isError"]
    assert writes==["A","A"]
    with DB(env.db) as session:
        assert sorted(x.status for x in session.scalars(select(NativeDispatch)))==["accepted","unknown"]
