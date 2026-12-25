"""Official online status/delete form, exercised only with a mock upstream."""
from urllib.parse import parse_qs
import httpx
from seller import product_lifecycle as contract
from seller.store_operations import BRAND_PATH
from test_mcp import mcp_env,login,call
from test_foundation import db

def test_native_product_lifecycle(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    store={"shopId":"S","platform":"shopee","status":"normal","authStatus":"valid","platformStatus":"normal","isCb":"0","isCnsc":"0","isSip":"0"}
    item={"itemId":"I","platformItemId":"12345678901234567890","shopId":"S","title":"Synthetic","status":"forsale","isCnsc":False,"platformPromotionId":"","promotionItemId":""}
    state={"result":"success","shops":[store],"shop_total":1,"items":[item],"total":1,"success":["12345678901234567890"],"failed":[]}
    writes=[]
    def handler(req):
        path=req.url.path
        if path=="/api/auth/shop/getShopList":
            return httpx.Response(200,json={"result":state["result"],"shopList":state["shops"],"total":state["shop_total"]})
        if path==BRAND_PATH:
            return httpx.Response(200,json={"result":"success","brandList":[]})
        if path.endswith("/searchItemList"):
            return httpx.Response(200,json={"result":state["result"],"itemList":state["items"],"total":state["total"]})
        if path.rsplit("/",1)[-1] in contract.PATHS.values():
            writes.append((path,parse_qs(req.content.decode(),keep_blank_values=True)))
            return httpx.Response(200,json={"result":"success","successPlatformItemIds":state["success"],"failedPlatformItemIds":state["failed"],"errorMap":{}})
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    def run(name,args):return call(env.client,access,"easyboss_native_"+name,{"account_id":"A","store_id":"S","platform":"shopee",**args})
    read="lifecycle_products";write="change_product_lifecycle"
    args={"current_status":"forsale","product_id":"I","operation":"list"}
    assert run(read,{"current_status":"forsale"})["structuredContent"]["products"][0]["eligible"]
    state["result"]="fail";assert run(read,{"current_status":"forsale"})["isError"];state["result"]="success"
    state["shop_total"]=2;assert run(write,args)["isError"];state["shop_total"]=1
    store["isCb"]="1";assert run(write,args)["isError"];store["isCb"]="0"
    state["total"]=2;assert run(write,args)["isError"];state["total"]=1
    for k,v in (("shopId","OTHER"),("itemId",""),("status","onsale"),("isCnsc",True),("promotionItemId","ACTIVE"),("platformPromotionId",{"bad":1})):
        old=item[k];item[k]=v;assert run(write,args)["isError"];item[k]=old
    assert run(write,{**args,"operation":"delist"})["isError"]
    assert run(write,{**args,"operation":"delete"})["isError"]
    assert run(write,{**args,"product_id":"missing"})["isError"]
    assert not writes
    for platform in ("shopee","tiktok","lazada"):
        store["platform"]=platform
        for action,status in (("list","forsale"),("delist","onsale"),("delete","forsale")):
            item["status"]=status
            params={**args,"platform":platform,"current_status":status,"operation":action,"acknowledge_delete":action=="delete"}
            preview=run(write,params)["structuredContent"]
            assert preview["dry_run"] and not preview["upstream_dispatched"]
            confirmed={**params,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]}
            assert run(write,confirmed)["structuredContent"]["dispatch_status"]=="accepted"
            assert run(write,confirmed)["isError"]
    assert writes[0][1]["status"]==["onsale"] and writes[0][1]["items[0][isCnsc]"]==["false"]
    assert writes[2][1]["skipPromotionItem"]==["true"]
    assert "status" not in writes[3][1] and "items[0][isCnsc]" not in writes[3][1]
    store["platform"]="shopee";item["status"]="forsale"
    state["success"]=["other"]
    preview=run(write,args)["structuredContent"]
    assert run(write,{**args,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]})["isError"]

    # Exercise the same native batch endpoints without dispatching to a real store.
    batch_write="change_products_lifecycle_batch"
    other={**item,"itemId":"J","platformItemId":"98765432109876543210"}
    state.update(items=[item,other],total=2,success=[item["platformItemId"],other["platformItemId"]])
    batch={"current_status":"forsale","product_ids":["I","J"],"operation":"list","acknowledge_batch":True}
    for bad in ({"acknowledge_batch":False},{"product_ids":["I","I"]},{"product_ids":["I","MISSING"]},{"operation":"delete"}):
        assert run(batch_write,{**batch,**bad})["isError"]
    other["platformPromotionId"]="ACTIVE"
    assert run(batch_write,batch)["isError"]
    other["platformPromotionId"]=""
    for platform in ("shopee","tiktok","lazada"):
        store["platform"]=platform
        for action,status in (("list","forsale"),("delist","onsale")):
            item["status"]=other["status"]=status
            params={**batch,"platform":platform,"operation":action,"current_status":status}
            preview=run(batch_write,params)["structuredContent"]
            assert preview["scope"]=="multiple_marketplace_products" and preview["target"]["count"]==2
            confirmed={**params,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]}
            assert run(batch_write,confirmed)["structuredContent"]["dispatch_status"]=="accepted"
            assert writes[-1][1]["items[1][platformItemId]"]==[other["platformItemId"]]
            assert run(batch_write,confirmed)["isError"]
    store["platform"]="shopee";item["status"]=other["status"]="forsale"
    state["success"]=[item["platformItemId"]]
    preview=run(batch_write,batch)["structuredContent"]
    assert run(batch_write,{**batch,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]})["isError"]


def test_cross_platform_draft_copy(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    store={"status":"normal","authStatus":"valid","platformStatus":"normal","isCb":"0","isCnsc":"0","isSip":"0","site":"ID"}
    item={"itemId":"I","platformItemId":"123","shopId":"S","title":"Product","status":"onsale","isCnsc":False}
    state={"site":"ID","tasks":[],"items":[item]}
    writes=[]
    def handler(req):
        path=req.url.path
        if path=="/api/auth/shop/getShopList":
            platform=parse_qs(req.content.decode())["platform"][0]
            return httpx.Response(200,json={"result":"success","total":1,"shopList":[{**store,"platform":platform,"shopId":"S" if platform=="shopee" else "T","site":state["site"]}]})
        if path==BRAND_PATH:return httpx.Response(200,json={"result":"success","brandList":[]})
        if path.endswith("/searchItemList"):return httpx.Response(200,json={"result":"success","total":len(state["items"]),"itemList":state["items"]})
        if path.endswith("/getItemMoveTaskProgressInfo"):return httpx.Response(200,json={"result":"success","itemMoveTaskProgressInfoList":state["tasks"]})
        if path.endswith("/claimedToShop"):
            writes.append(parse_qs(req.content.decode()))
            return httpx.Response(200,json={"result":"success"})
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    def run(name,args):return call(env.client,access,"easyboss_native_"+name,{"account_id":"A",**args})
    a={"platform":"shopee","store_id":"S","target_platform":"lazada","target_store_id":"T","current_status":"onsale","product_id":"I","acknowledge_draft_copy":True}
    read={"platform":"shopee"}
    assert run("product_copy_tasks",read)["structuredContent"]["total"]==0
    state["tasks"]=[{"itemMoveTaskId":"J","originPlatform":"shopee","status":"processing"}]
    assert run("product_copy_tasks",read)["structuredContent"]["tasks"][0]["itemMoveTaskId"]=="J"
    state["tasks"]=[{"originPlatform":"other"}]
    assert run("product_copy_tasks",read)["isError"]
    for bad in ({"target_platform":"shopee"},{"target_store_id":"S"},{"acknowledge_draft_copy":False}):
        assert run("copy_product_cross_platform",{**a,**bad})["isError"]
    state["site"]="MY";assert run("copy_product_cross_platform",a)["isError"];state["site"]="ID"
    item["promotionItemId"]="P";assert run("copy_product_cross_platform",a)["isError"];item.pop("promotionItemId")
    preview=run("copy_product_cross_platform",a)["structuredContent"]
    assert preview["target"]["draft_only"] and not writes
    confirmed={**a,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]}
    result=run("copy_product_cross_platform",confirmed)["structuredContent"]
    assert result["upstream_dispatched"] and not result["completion_verified"]
    assert writes[0]["targetShopIds[0]"]==["T"] and writes[0]["shopIdAndPlatformItemIdsMap[S][0]"]==["123"]
    assert writes[0]["platformAndRuleMap[lazada][isUseClaimSetting]"]==["0"]
    assert run("copy_product_cross_platform",confirmed)["isError"]
    second={**item,"itemId":"I2","platformItemId":"456"}
    state["items"]=[item,second]
    batch={k:v for k,v in a.items() if k!="product_id"}
    batch.update(product_ids=["I","I2"],acknowledge_batch=True)
    name="copy_products_cross_platform_batch"
    for bad in ({"acknowledge_batch":False},{"product_ids":["I","I"]},{"product_ids":["I","MISSING"]}):
        assert run(name,{**batch,**bad})["isError"]
    second["platformItemId"]="123";assert run(name,batch)["isError"];second["platformItemId"]="456"
    second["promotionItemId"]="ACTIVE";assert run(name,batch)["isError"];second.pop("promotionItemId")
    preview=run(name,batch)["structuredContent"]
    assert preview["scope"]=="multiple_cross_platform_drafts" and preview["target"]["count"]==2
    assert preview["target"]["draft_only"] and len(writes)==1
    confirmed={**batch,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]}
    second["title"]="Changed"
    assert run(name,confirmed)["isError"] and len(writes)==1
    second["title"]=item["title"]
    result=run(name,confirmed)["structuredContent"]
    assert result["upstream_dispatched"] and not result["completion_verified"]
    assert writes[-1]["shopIdAndPlatformItemIdsMap[S][0]"]==["123"]
    assert writes[-1]["shopIdAndPlatformItemIdsMap[S][1]"]==["456"]
    assert writes[-1]["platformAndRuleMap[lazada][skipClaimed]"]==["1"]
    assert run(name,confirmed)["isError"]
