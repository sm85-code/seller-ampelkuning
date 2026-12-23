import httpx
from urllib.parse import parse_qs
from sqlalchemy import select
from sqlalchemy.orm import Session as DB
from seller import collect_box_actions as collect
from seller.models import NativeDispatch,User
from seller.mcp_main import invoke,directory
from seller.mcp_oauth import SCOPE,LEGACY_SCOPE
from seller.native_actions import NativeCollectTarget
from seller.easyboss import BrokerError
from test_mcp import mcp_env,login,call
from test_foundation import db

def test_collect_item_editor_claim_and_delete(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    mode={"status":"success","missing":False,"detail":"ok","title":"Audit item","claim":"ok","store":"normal"}
    writes=[]
    def handler(req):
        path=req.url.path
        if path=="/api/move/common_collect_box/searchDetailList":
            assert req.method=="POST"
            form=parse_qs(req.content.decode(),keep_blank_values=True)
            assert form["pageNo"]==["1"] and form["filter[tabPaneName]"]==["all"]
            items=[] if mode["missing"] else [{"commonCollectBoxDetailId":"D","title":mode["title"],"status":mode["status"],"currency":"IDR"}]
            return httpx.Response(200,json={"result":"success","detailList":items,"total":len(items)})
        if path=="/api/auth/shop/getShopList":
            assert req.method=="POST"
            return httpx.Response(200,json={"result":"success","shopList":[{"shopId":"S","status":mode["store"]}],"total":1})
        if path==collect.DETAIL:
            assert req.method=="GET" and dict(req.url.params)=={"detailId":"D"}
            data={"commonCollectBoxDetailId":"D","title":"Synthetic editor","currency":"IDR","price":100,"skuMap":{";red;;":{"price":100,"stock":2,"private":"hidden"}},"colorMap":{"red":{"name":"Red"}},"sizeMap":{},"private":"hidden"}
            if mode["detail"]=="fail":return httpx.Response(200,json={"result":"fail"})
            if mode["detail"]=="shape":del data["skuMap"]
            if mode["detail"]=="wrong":data["commonCollectBoxDetailId"]="X"
            if mode["detail"]=="mapping":data["skuMap"]=[]
            if mode["detail"]=="key":data["skuMap"]={"password=secret":{"stock":1}}
            return httpx.Response(200,json={"result":"success","editCommonBoxDetail":data})
        if path in (collect.DELETE,collect.CLAIM):
            assert req.method=="POST"
            form=parse_qs(req.content.decode(),keep_blank_values=True)
            if path==collect.DELETE:assert form=={"detailIds[0]":["D"]}
            else:assert form=={"detailSerialNumberShopIdList[0][detailId]":["D"],"detailSerialNumberShopIdList[0][serialNumber]":["1"],"detailSerialNumberShopIdList[0][shopId]":["S"]}
            writes.append(path)
            result={"result":"success","successCnt":1,"failCnt":0}
            if mode["claim"]=="fail":result["failCnt"]=1
            if mode["claim"]=="missing":del result["successCnt"]
            return httpx.Response(200,json=result)
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    d="easyboss_native_collect_item_detail";c="easyboss_native_claim_collect_item";x="easyboss_native_delete_collect_item"
    args={"account_id":"A","detail_id":"D"};claim={**args,"platform":"shopee","store_id":"S"}
    data=call(env.client,access,d,args)["structuredContent"]
    assert data["item"]["skuMap"]==[{"key":";red;;","price":100,"stock":2}] and "hidden" not in str(data)
    assert data["evidence"]=="official_ui_schema_no_populated_live_response"
    for v in ("fail","shape","wrong","mapping","key"):
        mode["detail"]=v
        assert call(env.client,access,d,args)["isError"]
    mode["detail"]="ok"
    mode["missing"]=True
    for tool,params in ((d,args),(c,claim),(x,args)):assert call(env.client,access,tool,params)["isError"]
    mode["missing"]=False;mode["status"]="processing"
    for tool,params in ((d,args),(c,claim),(x,args)):assert call(env.client,access,tool,params)["isError"]
    mode["status"]="fail"
    assert call(env.client,access,c,claim)["isError"]
    assert call(env.client,access,x,args)["structuredContent"]["target"]["status"]=="fail"
    mode["status"]="success";mode["store"]="disabled"
    assert call(env.client,access,c,claim)["isError"]
    mode["store"]="normal"
    assert c not in {t["name"] for t in directory(LEGACY_SCOPE)} and x not in {t["name"] for t in directory(LEGACY_SCOPE)}
    with DB(env.db) as session:
        assert invoke(session,env.broker,session.get(User,"staff"),d,args,SCOPE)["isError"]
    def preview(tool,params):
        result=call(env.client,access,tool,params)["structuredContent"]
        assert not result["upstream_dispatched"]
        return result["intent_token"]
    def confirm(tool,params,intent):
        return call(env.client,access,tool,{**params,"dry_run":False,"confirm":True,"intent_token":intent})
    intent=preview(c,claim)
    assert writes==[]
    mode["title"]="Changed"
    assert confirm(c,claim,intent)["isError"] and writes==[]
    mode["title"]="Audit item"
    assert confirm(c,{**claim,"store_id":"OTHER"},intent)["isError"] and writes==[]
    result=confirm(c,claim,intent)["structuredContent"]
    assert result["dispatch_status"]=="accepted" and not result["completion_verified"]
    assert confirm(c,claim,intent)["isError"] and writes==[collect.CLAIM]
    intent=preview(x,args)
    assert confirm(x,args,intent)["structuredContent"]["dispatch_status"]=="accepted"
    assert confirm(x,args,intent)["isError"] and writes==[collect.CLAIM,collect.DELETE]
    for v in ("fail","missing"):
        mode["claim"]=v
        intent=preview(c,claim)
        assert confirm(c,claim,intent)["isError"]
        assert confirm(c,claim,intent)["isError"]
    with DB(env.db) as session:
        assert [r.status for r in session.scalars(select(NativeDispatch))].count("accepted")==2
        assert [r.status for r in session.scalars(select(NativeDispatch))].count("unknown")==2
