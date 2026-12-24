import httpx
from seller import offline_orders as o
from test_mcp import mcp_env,login,call
from test_foundation import db

def test_offline_order_contracts(mcp_env,monkeypatch):
    env=mcp_env;_,auth=login(env.client);original=env.broker._transport
    state={"shops":True,"status":"normal","country":True,"stock":5,"duplicate":False,"sku_mode":"single","price":100,"result_error":False}
    def xhr(b,c,key,args):
        if key=="offline_order_shops":return {"complete":state["shops"],"rows":[{"shopId":"S","platform":args["platform"],"status":state["status"],"authStatus":"valid","platformStatus":"normal"}]}
        if key=="warehouse_list":return {"warehouses":[{"warehouseId":"W"}]}
        if key=="manual_order_currencies":return {"values":["IDR"]}
        return {"goods":[{"goodsSkuId":"G","goodsSkuOuterId":"SKU","goodsName":"Item","goodsMode":state["sku_mode"],"goodsStatus":"normal"}]}
    monkeypatch.setattr(o,"xhr",xhr);monkeypatch.setattr(o,"warehouse",lambda *a:{"warehouseId":"W"})
    monkeypatch.setattr(o,"no_active_stocktake",lambda *a:{"taking":0,"wait_confirm":0})
    monkeypatch.setattr(o,"retail_list",lambda *a:{"rows":[{"goodsSkuId":"G","quantitySectionPriceList":[{"min":1,"max":None,"price":state["price"]}]}]})
    sent=[]
    def handler(req):
        name=req.url.path.rsplit("/",1)[-1]
        if name=="getSupportCountryList":return httpx.Response(200,json={"result":"success","areas":[{"areaId":"ID","areaNameEn":"Indonesia"}] if state["country"] else []})
        if name=="searchGoodsSkuWarehouseList":return httpx.Response(200,json={"result":"success","goodsSkuWarehouseList":[{"goodsSkuId":"G","warehouseId":"W","availableStockNum":state["stock"]}]})
        if name=="searchOrderPackageList":return httpx.Response(200,json={"result":"success","packageList":[{}] if state["duplicate"] else [],"total":int(state["duplicate"])})
        if name in ("createManualOrder","createOfflineRetailOrder"):
            sent.append(name)
            return httpx.Response(200,json={"result":"success","errorReason":"failure" if state["result_error"] else ""})
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    def run(n,p):return call(env.client,auth["access_token"],"easyboss_native_"+n,{"account_id":"A",**p})
    assert run("offline_order_options",{"order_type":"manual"})["structuredContent"]["countries"][0]["area_id"]=="ID"
    assert run("offline_order_options",{"order_type":"retail"})["structuredContent"]["countries"]==[]
    base={"warehouse_id":"W","store_id":"S","goods_sku_id":"G","quantity":2,"unit_price":100,"acknowledge_order":True}
    manual={**base,"order_number":"MO-1","order_time":"2026-12-24 08:00:00","payment_method":"COD","recipient_name":"Mock","phone":"81234567890","country_area_id":"ID","zipcode":"12345","address":"Mock Address"}
    retail={**base,"payment_method":"cash","pay_amount":200}
    assert run("create_manual_order",{**manual,"acknowledge_order":False})["isError"]
    for field,bad,good in (("shops",False,True),("status","invalid","normal"),("country",False,True),("sku_mode","bundle","single"),("stock",1,5),("duplicate",True,False)):
        state[field]=bad;assert run("create_manual_order",manual)["isError"];state[field]=good
    assert run("create_manual_order",{**manual,"order_time":"2026-02-31 08:00:00"})["isError"]
    assert run("create_manual_order",{**manual,"country_area_id":"XX"})["isError"]
    assert run("create_manual_order",{**manual,"discount":201})["isError"]
    state["price"]=99;assert run("create_retail_order",retail)["isError"];state["price"]=100
    assert run("create_retail_order",{**retail,"pay_amount":100})["isError"]
    def execute(tool,params):
        result=run(tool,params)["structuredContent"]
        assert not result["upstream_dispatched"]
        assert "recipient_name" not in result["parameters"]
        return run(tool,{**params,"dry_run":False,"confirm":True,"intent_token":result["intent_token"]})
    for tool,params in (("create_manual_order",manual),("create_retail_order",retail)):
        assert execute(tool,params)["structuredContent"]["dispatch_status"]=="accepted"
    state["result_error"]=True
    assert execute("create_retail_order",retail)["isError"]
    assert sent==["createManualOrder","createOfflineRetailOrder","createOfflineRetailOrder"]
    import pytest
    from seller.easyboss import Denied
    with pytest.raises(Denied):o.amount("NaN")
