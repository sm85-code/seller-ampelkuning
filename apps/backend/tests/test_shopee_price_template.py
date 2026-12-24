from types import SimpleNamespace
import pytest
from seller import shopee_price_template as template
from seller.easyboss import BrokerError,Denied
from seller.native_actions import NativeShopeeTemplateUpdate
from test_mcp import mcp_env,login,call
from test_foundation import db
from urllib.parse import parse_qs
import httpx

PARAMS={"account_id":"A","settings":{"name":"Synthetic","platform_charge_percent":10,"payment_charge_percent":1,"activity_charge_percent":0,"withdraw_charge_percent":0,"wastage_charge_percent":0,"other_charge_amount":0,"shipping_cost":0,"fixed_profit_amount":20000,"discount_percent":0},"cost":100000,"weight_kg":1,"length_cm":10,"width_cm":10,"height_cm":10,"acknowledge_template":True,"record_id":"T"}

def test_template_contract(monkeypatch):
    args=NativeShopeeTemplateUpdate.model_validate(PARAMS)
    account={"result":"success","extConfig":{"currency":"IDR"}}
    shops={"result":"success","total":1,"shopList":[{"platform":"shopee","site":"ID","currency":"IDR","status":"normal","authStatus":"valid","platformStatus":"normal","isCb":"0","isCnsc":"0"}]}
    result={"result":"success","siteCurrency":"IDR","price":134859,"promotionPrice":134859,"profit":20000}
    old={**template.fields(args.settings),"priceTemplateId":"T"}
    def req(b,c,m,p,d):
        if p.endswith("getAccountInfo"):return account
        if p.endswith("getShopList"):return shops
        if p.endswith("getPriceTemplate"):return {"result":"success","priceTemplateInfo":old}
        assert p==template.ROOT+"calculatePrice" and d["currency"]=="IDR"
        return result
    monkeypatch.setattr(template,"request_json",req)
    monkeypatch.setattr(template,"xhr",lambda *a:{"rows":[{"priceTemplateId":"T"}]})
    assert template.calculate(None,[],args)["calculation"]["profit"]==20000
    del shops["shopList"][0]["currency"]
    assert template.calculate(None,[],args)["calculation"]["profit"]==20000
    shops["shopList"][0]["currency"]="USD"
    with pytest.raises(Denied):template.calculate(None,[],args)
    del shops["shopList"][0]["currency"]
    shops["shopList"][0]["isSip"]="1"
    with pytest.raises(Denied):template.calculate(None,[],args)
    del shops["shopList"][0]["isSip"]
    assert template.plan(None,[],"price_template_create",args)[1]["priceTemplateId"]==""
    assert template.plan(None,[],"price_template_update",args)[1]["priceTemplateId"]=="T"
    assert template.fields(args.settings.model_copy(update={"shipping_cost":10000}))["logisticsComputeType"]=="fixed"
    with pytest.raises(Denied):template.fields(args.settings.model_copy(update={"platform_charge_percent":99}))
    with pytest.raises(Denied):template.plan(None,[],"price_template_create",args.model_copy(update={"acknowledge_template":False}))
    account["extConfig"]["currency"]="USD"
    with pytest.raises(Denied):template.calculate(None,[],args)
    account["extConfig"]["currency"]="IDR";shops["total"]=2
    with pytest.raises(Denied):template.calculate(None,[],args)
    shops["total"]=1;result["result"]="fail"
    with pytest.raises(BrokerError):template.calculate(None,[],args)
    result["result"]="success";result["price"]="invalid"
    with pytest.raises(BrokerError):template.calculate(None,[],args)
    result["price"]=134859;old["currency"]="USD"
    with pytest.raises(Denied):template.plan(None,[],"price_template_update",args)
    old["currency"]="IDR";old["profitType"]="costPriceProfit"
    with pytest.raises(Denied):template.plan(None,[],"price_template_update",args)


def test_template_mcp_routes(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport;writes=[]
    def handler(req):
        if req.url.path in (template.ROOT+"addPriceTemplate",template.ROOT+"updatePriceTemplate"):
            writes.append(parse_qs(req.content.decode(),keep_blank_values=True))
            return httpx.Response(200,json={"result":"success"})
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    monkeypatch.setattr(template,"calculate",lambda *a:{"calculation":{"price":1},"marketplace_modified":False})
    monkeypatch.setattr(template,"plan",lambda b,c,action,a:(template.ROOT+("addPriceTemplate" if action=="price_template_create" else "updatePriceTemplate"),{"priceTemplateId":"" if action=="price_template_create" else a.record_id},{"template_only":True}))
    base={k:v for k,v in PARAMS.items() if k not in ("record_id","acknowledge_template")}
    assert call(env.client,access,template.READ,base)["structuredContent"]["calculation"]["price"]==1
    for tool,params in (("create_shopee_price_template",{**base,"acknowledge_template":True}), ("update_shopee_price_template",PARAMS)):
        name="easyboss_native_"+tool
        preview=call(env.client,access,name,params)["structuredContent"]
        assert preview["dry_run"] and not preview["upstream_dispatched"]
        confirmed={**params,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]}
        assert call(env.client,access,name,confirmed)["structuredContent"]["dispatch_status"]=="accepted"
        assert call(env.client,access,name,confirmed)["isError"]
    assert writes==[{"priceTemplateId":[""]},{"priceTemplateId":["T"]}]
