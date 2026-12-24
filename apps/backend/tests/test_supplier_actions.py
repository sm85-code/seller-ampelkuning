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

def test_supplier_minimal_create_rename(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    row={"goodsSupplierId":"SUP","shopName":"Old","source":"other","settlementMethod":"payBeforeDelivery","goodsNum":0,"purchaseNum":0}
    state={"exists":0,"check_result":"success","list_result":"success","rows":[row]}
    writes=[]
    def handler(req):
        if req.url.path.endswith("/checkSupplierShopNameExists"):
            return httpx.Response(200,json={"result":state["check_result"],"isExists":state["exists"]})
        if req.url.path.endswith("/getSupplierList"):
            return httpx.Response(200,json={"result":state["list_result"],"list":state["rows"],"total":len(state["rows"])})
        if req.url.path.endswith(("/addSupplier","/saveSupplier")):
            writes.append(parse_qs(req.content.decode(),keep_blank_values=True))
            return httpx.Response(200,json={"result":"success"})
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    def run(name,params):return call(env.client,access,"easyboss_native_"+name,{"account_id":"A",**params})
    create={"name":"New"}
    rename={**create,"record_id":"SUP"}
    for v in (1,None):
        state["exists"]=v
        assert run("create_supplier",create)["isError"]
    state["exists"]=0
    state["check_result"]="fail";assert run("create_supplier",create)["isError"];state["check_result"]="success"
    state["list_result"]="fail";assert run("rename_supplier",rename)["isError"];state["list_result"]="success"
    assert run("rename_supplier",{**rename,"record_id":"missing"})["isError"]
    for key,value in (("bankName","filled"),("extra",1),("goodsNum",1),("source","1688"),("settlementMethod","unknown"),("shopName",None)):
        old=row.get(key);had=key in row;row[key]=value
        assert run("rename_supplier",rename)["isError"]
        if had:row[key]=old
        else:del row[key]
    assert not writes
    for name,args in (("create_supplier",create),("rename_supplier",rename)):
        preview=run(name,args)["structuredContent"]
        assert preview["scope"]=="single_supplier" and not preview["upstream_dispatched"]
        confirmed={**args,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]}
        assert run(name,confirmed)["structuredContent"]["dispatch_status"]=="accepted"
        assert run(name,confirmed)["isError"]
    assert writes[0]["bankCardNumber"]==[""] and writes[0]["source"]==["other"]
    assert writes[1]["goodsSupplierId"]==["SUP"] and writes[1]["shopName"]==["New"]
