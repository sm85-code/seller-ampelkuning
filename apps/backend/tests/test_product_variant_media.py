from copy import deepcopy
import pytest
import httpx
import json
from urllib.parse import parse_qs
from seller import product_actions as p
from seller.easyboss import BrokerError
from seller.store_operations import INACTIVE
from test_product_actions import product_mock,TARGET,post
from test_dashboard import dashboard
from test_mcp import mcp_env
from test_foundation import db
from test_product_attributes import fake_item

IMG=["https://example.invalid/a.jpg","https://example.invalid/b.jpg","https://example.invalid/c.jpg"]
SOURCE={"source":"shopee","sourceNameFw":"shopee","sourceAddress":None,"sourceAddressFw":None,"oriItemNum":"","price":50000,"sourceItemId":"P","sourceSite":"id"}
def sample(platform,kind):
    if kind=="gallery":
        return {"imgUrls":IMG},{"imageUrls" if platform=="shopee" else "imgUrls":IMG,"itemName" if platform=="shopee" else "productName":"Product"},{"image_order":[2,1,3]}
    if kind=="brand":
        return {"brandId":"1","brandName":"Original"},{"brandId":"1","brandName":"Original"},{"brand_id":"0"}
    if platform=="shopee":
        return {"skus":[{"skuId":"SKU","name":"One","skuNameList":["One"],"skuItemNum":"OLD"},
                        {"skuId":"SKU2","name":"Two","skuNameList":["Two"],"skuItemNum":"SECOND"}],"sourceItemInfo":SOURCE}, {"modelList":[{"modelId":"SKU","modelSku":"OLD"},{"modelId":"SKU2","modelSku":"SECOND"}],"salePropType":"multiple"}, {"platform_sku_id":"SKU","text":"NEW"}
    return {"skuList":[{"skuId":"SKU","skuName":"One","skuNameList":["One"],"sellerSku":"OLD"},
                      {"skuId":"SKU2","skuName":"Two","skuNameList":["Two"],"sellerSku":"SECOND"}],"sourceItemInfo":[]},{"skus":[{"id":"SKU","sellerSku":"OLD"},{"id":"SKU2","sellerSku":"SECOND"}],"salePropType":"multiple"},{"platform_sku_id":"SKU","text":"NEW"}

def plan(monkeypatch,platform,kind,old,detail,args,**kw):
    monkeypatch.setattr(p,"product_xhr",lambda *a,**k:{"result":"success","itemList":[fake_item(old,title="Product",salePropType="multiple",**kw)]})
    monkeypatch.setattr(p,"require_tiktok_active",lambda *a:[{"brandId":"0","brandName":"No Brand"}])
    t=p.AttributeChange(**TARGET,platform=platform,attribute=kind,**args)
    return p.attribute_plan(None,[],t,"PLATFORM",detail)

@pytest.mark.parametrize("platform,kind",[("shopee","variant_sku"),("tiktok","variant_sku"),("shopee","gallery"),("tiktok","gallery"),("tiktok","brand")])
def test_verified_plan(monkeypatch,platform,kind):
    old,detail,args=sample(platform,kind)
    original=deepcopy(old)
    v=plan(monkeypatch,platform,kind,old,detail,args)
    assert v["before"]!=v["after"] and old==original
    assert set(v["metadata"])==set(p.ATTRIBUTE_METADATA[(platform,kind)])
    if kind=="variant_sku":
        key="skus" if platform=="shopee" else "skuList"
        assert old[key][1]==v["new"][key][1] and old["sourceItemInfo"]==v["new"]["sourceItemInfo"]
        assert v["after"]["attribute"]=={"SKU":"NEW","SKU2":"SECOND"}
    if kind=="gallery":
        assert v["metadata"]["imgUrls"]==IMG and v["new"]["imgUrls"]==[IMG[1],IMG[0],IMG[2]]
    if kind=="brand":assert v["new"]=={"brandId":"0","brandName":"No Brand"}
    for bad in ({},):
        with pytest.raises(p.ProductDenied):plan(monkeypatch,platform,kind,old,bad,args)
    with pytest.raises(p.ProductDenied):plan(monkeypatch,platform,kind,old,detail,args,shopId="B")

def test_variant_media_guards(monkeypatch):
    old,detail,args=sample("shopee","variant_sku")
    for bad in ({**old,"sourceItemInfo":{"unexpected":"x"}},{**old,"skus":[]},{**old,"skus":[old["skus"][0],old["skus"][0]]},
                {**old,"skus":[{**old["skus"][0],"skuItemNum":None},old["skus"][1]]},
                {**old,"skus":[{**old["skus"][0],"skuNameList":[None]},old["skus"][1]]}):
        with pytest.raises(p.ProductDenied):plan(monkeypatch,"shopee","variant_sku",bad,detail,args)
    for bad in ({**detail,"modelList":detail["modelList"][:1]},{**detail,"salePropType":"singleItem"}):
        with pytest.raises(p.ProductDenied):plan(monkeypatch,"shopee","variant_sku",old,bad,args)
    for bad in ({**args,"platform_sku_id":"NOPE"},{**args,"text":"SECOND"},{**args,"text":" invalid"}):
        with pytest.raises(p.ProductDenied):plan(monkeypatch,"shopee","variant_sku",old,detail,bad)
    old,detail,args=sample("shopee","gallery")
    for images in ([],[IMG[0],IMG[0]],["http://example.invalid/a"]):
        with pytest.raises(p.ProductDenied):plan(monkeypatch,"shopee","gallery",{"imgUrls":images},detail,args)
    with pytest.raises(p.ProductDenied):plan(monkeypatch,"shopee","gallery",old,detail,{"image_order":[1,1,3]})
    old,detail,args=sample("tiktok","brand")
    with pytest.raises(p.ProductDenied):plan(monkeypatch,"tiktok","brand",old,detail,{"brand_id":"999"})

@pytest.mark.parametrize("platform,kind",[("shopee","variant_sku"),("shopee","gallery"),("tiktok","brand")])
def test_attribute_roundtrip_and_restore(product_mock,monkeypatch,platform,kind):
    e,session,state=product_mock
    c=session("admin")
    old,detail,args=sample(platform,kind)
    old=deepcopy(old);detail=deepcopy(detail)
    initial=deepcopy(old)
    original=e.broker._transport
    writes=[]
    batch=p.ATTRIBUTE_BATCH[kind]
    def handler(req):
        nonlocal old,detail
        path=req.url.path
        q=parse_qs(req.content.decode(),keep_blank_values=True)
        if path.endswith("getItemDetail"):
            return httpx.Response(200,json={"result":"success","itemDetail":{("productId" if platform=="tiktok" else "platformItemId"):"PLATFORM",**detail}})
        if q.get("batchType")==[batch]:
            if path.endswith("buildBatchItemList"):
                return httpx.Response(200,json={"result":"success","itemList":[fake_item(old,title="Product",salePropType="multiple")]})
            assert path.endswith("saveBatchItemListNewValue")
            new=json.loads(q["itemList[0][newValue]"][0])
            assert json.loads(q["itemList[0][oldValue]"][0])==old
            if kind=="gallery":
                assert [q[f"itemList[0][imgUrls][{i}]"][0] for i in range(len(IMG))]==old["imgUrls"]
                detail["imageUrls"]=new["imgUrls"]
            elif kind=="variant_sku":
                detail["modelList"][0]["modelSku"]=new["skus"][0]["skuItemNum"]
            else:detail.update(new)
            old=new;writes.append(new)
            return httpx.Response(200,json={"result":"success","successNum":1,"failNum":0,"errReasonMap":[]})
        if path.endswith("searchBrandList"):
            return httpx.Response(200,json={"result":"success","brandList":[{"brandId":"0","brandName":"No Brand","authorizedStatus":"AUTHORIZED","brandStatus":"AVAILABLE"},{"brandId":"1","brandName":"Original","authorizedStatus":"AUTHORIZED","brandStatus":"AVAILABLE"}]})
        return original.handle_request(req)
    monkeypatch.setattr(e.broker,"_transport",httpx.MockTransport(handler))
    def run(values,**extra):return post(c,"attribute",platform=platform,attribute=kind,**values,**extra)
    first=run(args).json()
    assert first["dry_run"] and not writes
    assert run(args,dry_run=False,confirm=True,intent_token=first["intent_token"]).json()["applied"]
    restore={"platform_sku_id":"SKU","text":"OLD"} if kind=="variant_sku" else {"image_order":[2,1,3]} if kind=="gallery" else {"brand_id":"1"}
    second=run(restore).json()
    assert run(restore,dry_run=False,confirm=True,intent_token=second["intent_token"]).json()["applied"]
    assert old==initial and len(writes)==2
