from types import SimpleNamespace
import httpx
import pytest
from seller import promotion_details as p
from seller.easyboss import BrokerError, Denied
from test_mcp import mcp_env, login, call
from test_foundation import db

def test_promotion_contract(monkeypatch):
    a=SimpleNamespace(store_id="S",promotion_id="P",page=1,acknowledge_end_promotion=True,acknowledge_boost_change=True,enabled=True)
    promotion={"shopId":"S","platformPromotionId":"P","status":"2","title":"Promo"}
    item={"shopId":"S","platformPromotionId":"P","platformItemId":"I","skuList":[{"platformSkuId":"K","promotionPrice":20}]}
    state={"complete":True,"store":"S","result":"success","total":1,"toggle":"0","row":{"shopId":"S","parseStatus":"normal","toggle":0,"boostItemNum":1},"promotion":promotion,"items":[item]}
    def xhr(b,c,key,args):
        if key=="stores":return {"complete":state["complete"],"stores":[{"shopId":state["store"]}]}
        if key=="boost_config_shopee":return {"values":{"toggle":state["toggle"]}}
        return {"rows":[state["row"]]}
    def request(b,c,m,path,fields):
        if path.endswith("getPromotionInfo"):return {"result":state["result"],"promotion":state["promotion"]}
        return {"result":"success","total":state["total"],"promotionItemList":state["items"]}
    monkeypatch.setattr(p,"xhr",xhr)
    monkeypatch.setattr(p,"request_json",request)
    monkeypatch.setattr(p.product_lifecycle,"shop",lambda *args:None)
    assert p.status(None,[],p.DETAIL,a)["promotion"]["title"]=="Promo"
    assert p.status(None,[],p.ITEMS,a)["items"][0]["skuList"][0]["platformSkuId"]=="K"
    state["complete"]=False
    with pytest.raises(Denied):p.promotion(None,[],a)
    state["complete"]=True
    state["store"]="X"
    with pytest.raises(Denied):p.promotion(None,[],a)
    state["store"]="S"
    state["result"]="failure"
    with pytest.raises(BrokerError):p.promotion(None,[],a)
    state["result"]="success"
    for bad in (None,{**promotion,"shopId":"X"},{**promotion,"platformPromotionId":"X"},{**promotion,"status":"0"}):
        state["promotion"]=bad
        with pytest.raises(Denied):p.promotion(None,[],a)
    state["promotion"]=promotion
    state["items"]=[{**item,"shopId":"X"}]
    with pytest.raises(BrokerError):p.status(None,[],p.ITEMS,a)
    state["items"]=[item]
    state["total"]=2
    with pytest.raises(BrokerError):p.status(None,[],p.ITEMS,a)
    state["total"]=1
    assert p.plan(None,[],"tiktok_promotion_stop",a)[0].endswith("deactivatePromotion")
    a.acknowledge_end_promotion=False
    with pytest.raises(Denied):p.plan(None,[],"tiktok_promotion_stop",a)
    a.acknowledge_end_promotion=True
    with pytest.raises(BrokerError):p.verify(None,[],"tiktok_promotion_stop",a)
    promotion["status"]="4"
    assert p.verify(None,[],"tiktok_promotion_stop",a)
    with pytest.raises(Denied):p.plan(None,[],"tiktok_promotion_stop",a)
    assert p.plan(None,[],"shopee_shop_boost_toggle",a)[1]=={"shopId":"S","toggle":1}
    for key,value in (("toggle","1"),):
        state[key]=value
        with pytest.raises(Denied):p.boost_row(None,[],a)
        state[key]="0"
    for bad in ({"parseStatus":"busy"},{"toggle":2}):
        row=state["row"];state["row"]={**row,**bad}
        with pytest.raises(Denied):p.boost_row(None,[],a)
        state["row"]=row
    a.acknowledge_boost_change=False
    with pytest.raises(Denied):p.plan(None,[],"shopee_shop_boost_toggle",a)
    a.acknowledge_boost_change=True
    state["row"]["boostItemNum"]=0
    with pytest.raises(Denied):p.plan(None,[],"shopee_shop_boost_toggle",a)
    state["row"]["boostItemNum"]=1
    with pytest.raises(BrokerError):p.verify(None,[],"shopee_shop_boost_toggle",a)
    state["row"]["toggle"]=1
    assert p.verify(None,[],"shopee_shop_boost_toggle",a)
    with pytest.raises(Denied):p.plan(None,[],"shopee_shop_boost_toggle",a)
    a.enabled=False
    assert p.plan(None,[],"shopee_shop_boost_toggle",a)[1]["toggle"]==0

def test_promotion_dispatch(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    writes=[]
    def handler(req):
        if req.url.path in (p.ROOT+"deactivatePromotion",p.BOOST+"saveBoostShopToggle"):
            writes.append(req.url.path)
            return httpx.Response(200,json={"result":"success"})
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    monkeypatch.setattr(p,"status",lambda b,c,n,a:{"name":n})
    monkeypatch.setattr(p,"plan",lambda b,c,action,a:((p.ROOT+"deactivatePromotion") if action=="tiktok_promotion_stop" else (p.BOOST+"saveBoostShopToggle"),{"id":"S"},{"id":"S"}))
    monkeypatch.setattr(p,"verify",lambda *args:True)
    for tool in (p.DETAIL,p.ITEMS):
        assert call(env.client,access,tool,{"account_id":"A","store_id":"S","promotion_id":"P"})["structuredContent"]["name"]==tool
    for tool,args in (("easyboss_native_stop_tiktok_promotion",{"promotion_id":"P","acknowledge_end_promotion":True}),("easyboss_native_set_shopee_shop_boost",{"enabled":True,"acknowledge_boost_change":True})):
        args={"account_id":"A","store_id":"S",**args}
        preview=call(env.client,access,tool,args)["structuredContent"]
        assert preview["dry_run"] and not preview["upstream_dispatched"]
        result=call(env.client,access,tool,{**args,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]})["structuredContent"]
        assert result["completion_verified"] and result["upstream_dispatched"]
    assert len(writes)==2
