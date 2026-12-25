"""Exercise only mock upstream, never a business transaction."""
import json
from urllib.parse import parse_qs
import httpx
from seller import draft_editor as d
from test_mcp import mcp_env,login,call
from test_foundation import db

def test_shopee_draft_editor(mcp_env,monkeypatch):
    e=mcp_env
    _,auth=login(e.client)
    original=e.broker._transport
    writes=[]
    attr={"attributeId":1,"displayAttributeName":"Material","isMandatory":True,"inputType":"DROP_DOWN","attributeValueList":[{"valueId":2,"displayValueName":"Wood","originalValueName":"Wood"}]}
    state={"cert":[],"draft_id":"D","quota":10}
    monkeypatch.setattr(d.product_lifecycle,"shop",lambda *a:{"site":"ID"})
    monkeypatch.setattr(d.product_categories,"categories",lambda *a:{"101":"Furniture"})
    monkeypatch.setattr(d.product_logistics,"options",lambda *a:[{"id":"5","name":"Delivery"}])
    monkeypatch.setattr(d,"xhr",lambda *a:{"drafts":[{"collectBoxDetailId":"D","shopId":"S","title":"Example furniture"}]})
    def handler(req):
        n=req.url.path.rsplit("/",1)[-1]
        out={"getAuthSiteAttributes":{"attributes":[attr]},"getBrandList":{"brandList":[{"brandId":0,"brandName":"No Brand"}]},"getSiteSizeChartLimit":{"sizeChartLimit":{"sizeChartMandatory":"0"}},"getVariationTree":{"standardiseVariationList":[{"variationName":"Color","variationGroupList":[]}]},"getProductCertificationRuleList":{"certificationRuleList":state["cert"]},"getCollectItemInfo":{"collectItemInfo":{"collectBoxDetailId":"D","shopId":"S","title":"Example furniture","site":"ID"}},"getMoveCollectSetting":{"moveCollectSetting":{"isTiming":"0","intervalMinute":"0","itemStatus":"NORMAL","mainImageIsShopNameWatermark":"0","siteAndSettingMap":[]}},"getCurrMonthPublishInfo":{"totalNum":state["quota"],"usedNum":0}}
        if n in out:return httpx.Response(200,json={"result":"success",**out[n]})
        if n in ("createCollectBoxItem","saveMoveCollectTask"):
            writes.append((n,parse_qs(req.content.decode())))
            return httpx.Response(200,json={"result":"success","collectBoxDetailId":state["draft_id"]})
        return original.handle_request(req)
    monkeypatch.setattr(e.broker,"_transport",httpx.MockTransport(handler))
    def run(name,args):return call(e.client,auth["access_token"],"easyboss_native_"+name,{"account_id":"A","store_id":"S",**args})
    base={"category_id":"101"}
    initial=run("shopee_draft_editor_options",base)["structuredContent"]
    assert initial["category"]=="Furniture" and initial["certification_rules"] is None
    selected={**base,"attribute_values":{"1":["2"]}}
    assert run("shopee_draft_editor_options",selected)["structuredContent"]["certification_rules"]==[]
    state["cert"]=[{"permitId":"7","certificationType":"document","name":"Required example","isMandatory":True,"private":"not exposed"}]
    rules=run("shopee_draft_editor_options",selected)["structuredContent"]["certification_rules"]
    assert rules==[{"permitId":"7","certificationType":"document","name":"Required example","isMandatory":True}] and not writes
    state["cert"]=[]
    a={**base,"title":"Example furniture","description":"A sample description for mock test only","sku":"M","brand_id":"0","attribute_values":{"1":["2"]},"price":10000,"stock":4,"weight_kg":1,"length_cm":10,"width_cm":10,"height_cm":10,"service_ids":["5"],"image_urls":["https://cf.shopee.co.id/file/sample"],"acknowledge_draft":True}
    name="create_shopee_product_draft"
    assert run(name,{**a,"acknowledge_draft":False})["isError"]
    assert run(name,{**a,"attribute_values":{}})["isError"]
    state["cert"]=[{}];assert run(name,a)["isError"];state["cert"]=[]
    def execute(name,a):
        p=run(name,a)["structuredContent"]
        assert not p["upstream_dispatched"]
        return run(name,{**a,"dry_run":False,"confirm":True,"intent_token":p["intent_token"]})
    assert execute(name,a)["structuredContent"]["draft_id"]=="D"
    axes=[{"name":"Color","options":["Red","Blue"]}]
    lines=[{"options":[x],"sku":x,"price":10000,"stock":1} for x in ["Red","Blue"]]
    b={**a,"variant_axes":axes,"variants":lines}
    assert run(name,{**b,"variants":lines[:1]})["isError"]
    assert execute(name,b)["structuredContent"]["draft_id"]=="D"
    item=json.loads(writes[-1][1]["collectItemInfo"][0])
    assert set(item["skuMap"])=={";Red;;",";Blue;;"}
    p={"record_id":"D","expected_title":"Example furniture","acknowledge_publish":True}
    state["quota"]=0;assert run("publish_shopee_product_draft",p)["isError"];state["quota"]=10
    assert execute("publish_shopee_product_draft",p)["structuredContent"]["dispatch_status"]=="accepted"
    assert writes[-1][0]=="saveMoveCollectTask"
