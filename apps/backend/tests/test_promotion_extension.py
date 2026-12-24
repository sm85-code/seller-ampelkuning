"""Focused regression for the captured shop-level promotion extension form."""
from urllib.parse import parse_qs
import httpx
from seller import promotion_extension as contract
from test_mcp import mcp_env,login,call
from test_foundation import db

def test_promotion_extension_contract(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    base={"marketingAutoExtensionSettingId":"C","appAccountId":"up-A","subAppAccountId":"U","platform":"shopee","bizType":"voucher",
        "toggle":"0","range":"shop","editLogId":None,"gmtCreate":"2026-12-24","gmtModified":"2026-12-24","shopList":[],"bizList":[]}
    shop={"shopId":"S","shopNick":"Synthetic","platformShopId":"P","isCnsc":"0","platform":"shopee","status":"normal"}
    selected={"shopId":"S","shopName":"Synthetic","platformShopId":"P","isCnsc":"0"}
    state={"config":base,"result":"success","shops":[shop],"total":1}
    writes=[]
    def handler(req):
        if req.url.path.endswith("/getAutoExtensionSetting"):
            return httpx.Response(200,json={"result":state["result"],"autoExtensionSetting":state["config"]})
        if req.url.path=="/api/auth/shop/getShopList":
            return httpx.Response(200,json={"result":state["result"],"shopList":state["shops"],"total":state["total"]})
        if req.url.path.endswith("/saveAutoExtensionSetting"):
            writes.append(parse_qs(req.content.decode(),keep_blank_values=True))
            return httpx.Response(200,json={"result":"success"})
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    def run(name,params):
        return call(env.client,access,"easyboss_native_"+name,{"account_id":"A","platform":"shopee","biz_type":"voucher",**params})
    read="promotion_extension_settings";update="update_promotion_extension"
    status=run(read,{})["structuredContent"]
    assert status["editable"] and not status["enabled"]
    assert run(read,{"biz_type":"flashSale"})["isError"]
    state["result"]="fail";assert run(read,{})["isError"];state["result"]="success"
    for bad in ([],{}, {**base,"appAccountId":"different"}, {**base,"toggle":"2"},{**base,"shopList":[{}]},{**base,"shopList":[selected,selected]}):
        state["config"]=bad
        assert run(read,{})["isError"]
    state["config"]=base
    args={"expected_config_sha256":status["config_sha256"],"enabled":True,"shop_ids":["S"]}
    for bad in ({**args,"expected_config_sha256":"0"*64},{**args,"shop_ids":[]},{**args,"shop_ids":["S","S"]},{**args,"shop_ids":["X"]},{**args,"enabled":False}):
        assert run(update,bad)["isError"]
    for bad in ({**base,"range":"all"},{**base,"bizList":[{}]},{**base,"unexpected":1}):
        state["config"]=bad
        assert not run(read,{})["structuredContent"]["editable"]
        assert run(update,{**args,"expected_config_sha256":contract.digest(bad)})["isError"]
    state["config"]=base
    state["total"]=2;assert run(update,args)["isError"];state["total"]=1
    state["shops"]=[{**shop,"shopNick":None}]
    assert run(update,args)["isError"]
    state["shops"]=[shop]
    assert not writes
    preview=run(update,args)["structuredContent"]
    assert preview["scope"]=="promotion_extension_setting" and preview["target"]["shop_ids"]==["S"] and not preview["upstream_dispatched"]
    confirmed={**args,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]}
    assert run(update,confirmed)["structuredContent"]["dispatch_status"]=="accepted"
    assert run(update,confirmed)["isError"]
    active={**base,"toggle":"1","shopList":[selected]}
    state["config"]=active
    disable={"expected_config_sha256":contract.digest(active),"enabled":False}
    preview=run(update,disable)["structuredContent"]
    assert preview["target"]["previous_enabled"] and preview["target"]["shop_ids"]==["S"]
    assert run(update,{**disable,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]})["structuredContent"]["dispatch_status"]=="accepted"
    assert len(writes)==2
    assert writes[0]["toggle"]==["1"] and writes[0]["shopList[0][shopName]"]==["Synthetic"]
    assert writes[1]["toggle"]==["0"] and writes[1]["shopList[0][shopId]"]==["S"]
