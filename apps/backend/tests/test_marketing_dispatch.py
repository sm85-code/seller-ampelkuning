import httpx
import pytest
from types import SimpleNamespace
from seller.easyboss import Denied,BrokerError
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
    from seller import marketing_operations as m
    monkeypatch.setattr(m,"listing",lambda *a:{"total":1})
    monkeypatch.setattr(m,"plan",lambda *a:("/api/mock/confirmed",{"id":"R"},{"id":"R"}))
    args={"kind":"shopee_discount","store_id":"S"}
    assert run("marketing_campaigns",args)["total"]==1
    assert execute("change_marketing_campaign",{**args,"record_id":"R","operation":"stop","acknowledge_promotion":True})["dispatch_status"]=="accepted"

    from seller import top_picks_actions as top
    products=[{"platformItemId":str(i),"eligible":True,"isCnsc":False} for i in range(1,5)]
    state={"rows":[],"ids":["1","2","3","4"],"complete":True,"raw_override":None}
    monkeypatch.setattr(m,"listing",lambda *a:{"complete":state["complete"],"rows":state["rows"]})
    monkeypatch.setattr(top.product_lifecycle,"listing",lambda *a:{"products":products})
    def native(b,c,method,path,fields):
        if "checkShopTopPicksMaxCntLimit" in path:
            return {"result":"success"}
        if "getTopPicksInfo" in path:
            row=state["rows"][0]
            raw={**row,"itemList":[{"platformItemId":i} for i in state["ids"]],"platformItemIds":state["ids"]}
            return {"result":"success","topPicksInfo":state["raw_override"] if state["raw_override"] is not None else raw}
        raise AssertionError(path)
    monkeypatch.setattr(top,"request_json",native)
    def handler_top(req):
        if req.url.path.endswith(("/addTopPicks","/updateTopPicks")):
            from urllib.parse import parse_qs
            data=parse_qs(req.content.decode())
            assert data["isActivated"]==["0"]
            name=data["topPicksName"][0]
            state["rows"]=[{"shopId":"S","topPicksId":"R","topPicksName":name,"isActivated":"0","isAutoTopPicks":"0"}]
            return httpx.Response(200,json={"result":"success"})
        return handler(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler_top))
    base={"store_id":"S","name":"Manual","product_ids":["1","2","3","4"],"acknowledge_promotion":True}
    assert execute("create_shopee_top_picks",base)["completion_verified"]
    d=run("shopee_top_picks_detail",{"store_id":"S","record_id":"R"})
    assert d["product_ids"]==base["product_ids"]
    edit={**base,"name":"Manual baru","record_id":"R","expected_snapshot_sha256":d["snapshot_sha256"]}
    assert execute("edit_shopee_top_picks",edit)["completion_verified"]
    def obj(**changes):return SimpleNamespace(**{**base,"product_page":1,"keyword":"",**changes})
    with pytest.raises(Denied):top.plan(None,[],top.CREATE,obj(acknowledge_promotion=False))
    with pytest.raises(Denied):top.plan(None,[],top.CREATE,obj(name="Manual baru"))
    with pytest.raises(Denied):top.plan(None,[],top.EDIT,obj(record_id="R",expected_snapshot_sha256="bad"))
    state["rows"][0]["isActivated"]="1"
    with pytest.raises(Denied):top.plan(None,[],top.EDIT,obj(record_id="R"))
    with pytest.raises(BrokerError):top.verify(None,[],top.EDIT,obj(record_id="R",name="Manual baru"))
    state["rows"][0]["isActivated"]="0"
    d=top.detail(None,[],obj(record_id="R"))
    with pytest.raises(Denied):top.plan(None,[],top.EDIT,obj(record_id="R",name="Manual baru",expected_snapshot_sha256=d["snapshot_sha256"]))
    products[0]["eligible"]=False
    with pytest.raises(Denied):top.plan(None,[],top.CREATE,obj(name="Other"))
    products[0]["eligible"]=True
    state["complete"]=False
    with pytest.raises(Denied):top.campaigns(None,[],"S")
    state["complete"]=True
    state["raw_override"]={}
    with pytest.raises(BrokerError):top.detail(None,[],obj(record_id="R"))
    state["raw_override"]={**state["rows"][0],"itemList":[],"platformItemIds":[]}
    with pytest.raises(BrokerError):top.detail(None,[],obj(record_id="R"))
    state["raw_override"]=None
    with pytest.raises(BrokerError):top.verify(None,[],top.EDIT,obj(record_id="R",name="Manual baru",product_ids=["4","3","2","1"]))

    from seller import shopee_campaign_detail as cd
    from datetime import datetime,timedelta
    from zoneinfo import ZoneInfo
    day=datetime.now(ZoneInfo("Asia/Jakarta")).date().isoformat()
    record={"shopId":"S","promotionId":"R","site":"ID","name":"Discount"}
    item={"platformItemId":"P","skus":[{"platformSkuId":"SKU"}]}
    promo={"result":"success","promotion":record}
    flash={"result":"success","flashSale":{"shopId":"S","flashSaleId":"R"},"items":[item]}
    ad={"result":"success","productCampaign":{"shopId":"S","platformCampaignId":"R","currency":"IDR"},"dailyPerformanceStatInfo":{"currency":"IDR"},"dailyPerformanceList":[{"date":day,"currency":"IDR","clicks":10}]}
    state={"site":"ID","rows":[{"shopId":"S","flashSaleId":"R","platformCampaignId":"R"}]}
    monkeypatch.setattr(m,"listing",lambda *a:{"rows":[record]})
    monkeypatch.setattr(cd.product_lifecycle,"shop",lambda *a:{"site":state["site"]})
    monkeypatch.setattr(cd,"xhr",lambda *a:{"rows":state["rows"]})
    def request(b,c,method,path,fields):
        if "getPromotionInfo?" in path:return promo
        if "getAllPromotionItems?" in path:return {"result":"success","promotionItems":[item]}
        if "get_flash_sale?" in path:return flash
        assert path.endswith("getProductCampaignDailyPerformanceStatDetail") and method=="POST"
        return ad
    monkeypatch.setattr(cd,"request_json",request)
    params={"store_id":"S","record_id":"R"}
    assert run("shopee_discount_detail",params)["items"][0]["skus"][0]["platformSkuId"]=="SKU"
    assert run("shopee_flash_sale_detail",params)["flash_sale"]["flashSaleId"]=="R"
    assert run("shopee_ad_campaign_detail",{**params,"date_from":day,"date_to":day})["daily"][0]["clicks"]==10
    a=SimpleNamespace(**params,page=1,date_from=day,date_to=day)
    record["site"]="SG"
    with pytest.raises(BrokerError):cd.detail(None,[],cd.DISCOUNT,a)
    record["site"]="ID"
    state["site"]="SG"
    with pytest.raises(Denied):cd.detail(None,[],cd.FLASH,a)
    state["site"]="ID"
    state["rows"][0]["shopId"]="X"
    with pytest.raises(Denied):cd.detail(None,[],cd.FLASH,a)
    state["rows"][0]["shopId"]="S"
    flash["flashSale"]["shopId"]="X"
    with pytest.raises(BrokerError):cd.detail(None,[],cd.FLASH,a)
    flash["flashSale"]["shopId"]="S"
    for invalid in ([{}],[{"platformItemId":"P","skus":[{}]}],[item,item]):
        with pytest.raises(BrokerError):cd.items({"items":invalid},"items",[])
    with pytest.raises(Denied):cd.detail(None,[],cd.ADS,SimpleNamespace(**{**vars(a),"date_from":"2026-99-99"}))
    with pytest.raises(Denied):cd.detail(None,[],cd.ADS,SimpleNamespace(**{**vars(a),"date_from":"2020-01-01"}))
    ad["productCampaign"]["currency"]="CNY"
    with pytest.raises(BrokerError):cd.detail(None,[],cd.ADS,a)
    ad["productCampaign"]["currency"]="IDR"
    ad["dailyPerformanceList"][0]["date"]="2020-01-01"
    with pytest.raises(BrokerError):cd.detail(None,[],cd.ADS,a)
