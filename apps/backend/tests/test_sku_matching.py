import httpx
from seller import sku_matching as s
from test_mcp import mcp_env,login,call
from test_foundation import db

def test_sku_matching(mcp_env,monkeypatch):
    env=mcp_env;_,auth=login(env.client);original=env.broker._transport
    r={"itemSkuId":"A","shopId":"S","platform":"shopee","platformItemId":"P","platformSkuId":"V","platformOuterSkuId":"SKU","matchStatus":"no_match"}
    g={"goodsSkuId":"G","goodsMode":"single","goodsStatus":"normal","goodsSkuOuterId":"GS"}
    total=[1]
    monkeypatch.setattr(s,"shop",lambda *a:None)
    monkeypatch.setattr(s,"no_active_stocktake",lambda *a:{"taking":0})
    monkeypatch.setattr(s,"xhr",lambda *a:{"goods":[g]})
    def handler(req):
        if req.url.path.endswith("searchItemSkuList"):return httpx.Response(200,json={"result":"success","itemSkuList":[r],"total":total[0]})
        if req.url.path.endswith(("manualMatchShopItemToGoodsSku","unMatchGoodsSkuMatchShopItem")):return httpx.Response(200,json={"result":"success"})
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    def run(n,a):return call(env.client,auth["access_token"],"easyboss_native_"+n,{"account_id":"A","platform":"shopee","store_id":"S",**a})
    assert run("sku_match_list",{})["structuredContent"]["total"]==1
    assert run("sku_match_list",{"match_status":"has_match"})["isError"]
    r["shopId"]="X";assert run("sku_match_list",{})["isError"];r["shopId"]="S"
    total[0]=2;assert run("sku_match_list",{})["isError"];total[0]=1
    a={"record_id":"A","goods_sku_id":"G","acknowledge_matching":True}
    assert run("match_sku",{**a,"acknowledge_matching":False})["isError"]
    r["platformOuterSkuId"]="";assert run("match_sku",a)["isError"];r["platformOuterSkuId"]="SKU"
    g["goodsMode"]="bundle";assert run("match_sku",a)["isError"];g["goodsMode"]="single"
    def execute(n,p):
        d=run(n,p)["structuredContent"]
        assert not d["upstream_dispatched"]
        assert run(n,{**p,"dry_run":False,"confirm":True,"intent_token":d["intent_token"]})["structuredContent"]["dispatch_status"]=="accepted"
    execute("match_sku",a)
    a.pop("goods_sku_id")
    assert run("unmatch_sku",a)["isError"]
    r["matchStatus"]="has_match";r["goodsSkuMatchShopItemId"]="M"
    execute("unmatch_sku",a)
