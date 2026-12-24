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
