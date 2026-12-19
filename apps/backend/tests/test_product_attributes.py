"""Verified batch shapes captured from EasyBoss with all writes blocked."""
from copy import deepcopy
import json
import httpx
import pytest
from urllib.parse import parse_qs
from seller import product_actions as p
from test_product_actions import product_mock, TARGET, post, login, call
from test_dashboard import dashboard
from test_mcp import mcp_env
from test_foundation import db
from seller.mcp_main import PRODUCT_ATTRIBUTE

DIMS={"packageLength":5,"packageWidth":6,"packageHeight":7}
IMAGE="https://example.invalid/photo.jpg"
def case(platform,kind):
    if kind=="notes":
        old={"notes":"Original text" if platform=="shopee" else "<p>Original text</p>","imgUrls":[IMAGE]}
        if platform=="shopee":old.update(descriptionType="normal",isSupportRichTextDesc=False)
        if platform=="lazada":old.update(platformSkuId="SKU",skuItemNum="CODE")
        detail={"notes" if platform=="lazada" else "description":old["notes"]}
        return old,detail,{"text":"Extra <text>","description_mode":"append"}
    if kind=="parent_sku":
        return {"itemNum":"OLD"},{"itemSku":"OLD"},{"text":"NEW"}
    if kind=="cod":
        return {"isCodOpen":0},{"isCodOpen":"0"},{"enabled":True}
    if kind=="preorder":
        if platform=="shopee":return {"preOrderType":"spu","isPreSale":False,"daysToShip":1},{"preOrder":{"isPreOrder":False,"daysToShip":1}},{"enabled":True,"days":5}
        return {"platformSkuId":"SKU","skuItemNum":"CODE","preorderEnable":"Yes","preorderDays":"7"},{"preorderEnable":"Yes","preorderDays":"7"},{"enabled":False}
    args={"weight_kg":"2.25"} if kind=="weight" else {"dimensions_cm":["9","8.5","7"]}
    if platform=="lazada":
        models={";One;":{"platformSkuId":"SKU","itemNum":"CODE","weight":"1",**DIMS},
                ";Two;":{"platformSkuId":"SKU2","itemNum":"CODE2","weight":"1.5",**DIMS}}
        sku=[{"skuId":v["platformSkuId"],"name":k,"itemNum":v["itemNum"],**({"weight":v["weight"]} if kind=="weight" else {"length":"5","width":"6","height":"7"})} for k,v in models.items()]
        return {"skus":sku},{"skuMap":models},{**args,"all_variants":True}
    if platform=="shopee":
        return ({"weight":1},{"weight":1},args) if kind=="weight" else ({"dimension":DIMS},{"dimension":DIMS},args)
    old={**DIMS,"packageDimensionUnit":"metric"}
    if kind=="weight":old["weight"]="1"
    return old,{**DIMS,"packageDimensionUnit":"metric","packageWeightUnit":"KILOGRAM","packageWeight":"1"},args

CASES=[pair for pair in p.ATTRIBUTE_METADATA if pair[1] not in ("sku_code","gallery","brand","logistics","sku_image","category")]

def fake_item(old,**kw):
    return {"shopId":"A","platformItemId":"PLATFORM","shopName":"Toko","site":"ID","picUrl":IMAGE,"oldValue":old,**kw}

def plan(monkeypatch,platform,kind,old,detail,args,**kw):
    monkeypatch.setattr(p,"product_xhr",lambda *a,**x:{"result":"success","itemList":[fake_item(old,**kw)]})
    target=p.AttributeChange(**TARGET,platform=platform,attribute=kind,**args)
    return p.attribute_plan(None,[],target,"PLATFORM",detail)

@pytest.mark.parametrize("platform,kind",CASES)
def test_attribute_plans(monkeypatch,platform,kind):
    old,detail,args=case(platform,kind)
    original=deepcopy(old)
    v=plan(monkeypatch,platform,kind,old,detail,args)
    assert v["before"]!=v["after"]
    assert old==original and set(v["old"])==set(v["new"])
    assert set(v["metadata"])==set(p.ATTRIBUTE_METADATA[(platform,kind)])
    if kind=="notes":
        assert v["new"]["imgUrls"]==[IMAGE] and v["new"]["notes"].startswith(old["notes"])
        if platform!="shopee":assert "&lt;text&gt;" in v["new"]["notes"]
    if kind=="weight" and platform=="tiktok":
        assert v["new"]["packageLength"]==old["packageLength"]
    if platform=="lazada" and kind in ("weight","dims"):
        assert set(v["after"]["attribute"])=={"SKU","SKU2"}
        for a,b in zip(old["skus"],v["new"]["skus"]):
            assert {k:a[k] for k in ("skuId","itemNum","name")}=={k:b[k] for k in ("skuId","itemNum","name")}
    # Assert exact flattened endpoint contract, no extra writable fields.
    sent={}
    monkeypatch.setattr(p,"request_json",lambda broker,cookies,method,path,data:sent.update(path=path,method=method,data=data))
    t=p.AttributeChange(**TARGET,platform=platform,attribute=kind,**args)
    # Undo monkeypatch only on product_xhr for transport contract.
    monkeypatch.undo()
    monkeypatch.setattr(p,"request_json",lambda broker,cookies,method,path,data:sent.update(path=path,method=method,data=data))
    monkeypatch.setattr(p,"pause",lambda *_:None)
    p.product_xhr(None,[],t,"save","PLATFORM",kind,v["old"],v["new"],metadata=v["metadata"])
    assert sent["data"]["batchType"]==p.ATTRIBUTE_BATCH[kind] and sent["data"]["_notDialog"] is True
    assert set(sent["data"]["itemList"][0])=={"shopId","platformItemId","oldValue","newValue",*v["metadata"]}

@pytest.mark.parametrize("platform,kind",CASES)
def test_attribute_rejects_drift(monkeypatch,platform,kind):
    old,detail,args=case(platform,kind)
    with pytest.raises(p.ProductDenied):plan(monkeypatch,platform,kind,old,detail,args,shopId="B")
    with pytest.raises(p.ProductDenied):plan(monkeypatch,platform,kind,{},detail,args)
    with pytest.raises(p.ProductDenied):plan(monkeypatch,platform,kind,old,{},args)

def test_attribute_validation(monkeypatch):
    for v in (None,True,"NaN","-1","10001","1.0001","0"):
        with pytest.raises(p.ProductDenied):p.numeric_attribute(v,positive=True)
    old,detail,args=case("shopee","weight")
    with pytest.raises(p.ProductDenied):plan(monkeypatch,"shopee","weight",old,detail,{**args,"text":"other"})
    with pytest.raises(p.ProductDenied):plan(monkeypatch,"shopee","weight",old,detail,args,site=None)
    with pytest.raises(p.ProductDenied):plan(monkeypatch,"shopee","cod",old,detail,{"enabled":True})
    with pytest.raises(p.ProductDenied):plan(monkeypatch,"shopee","weight",None,detail,args)
    monkeypatch.setattr(p,"product_xhr",lambda *a,**x:{"result":"fail"})
    with pytest.raises(p.ProductDenied):p.attribute_plan(None,[],p.AttributeChange(**TARGET,attribute="weight",**args),"PLATFORM",detail)
    old,detail,args=case("shopee","notes")
    for bad in ({"descriptionType":"extended"},{"isSupportRichTextDesc":True},{"notes":None},{"imgUrls":["http://bad"]}):
        with pytest.raises(p.ProductDenied):plan(monkeypatch,"shopee","notes",{**old,**bad},detail,args)
    for text in (" ","password"+": forbidden","bad\x00"):
        with pytest.raises(p.ProductDenied):plan(monkeypatch,"shopee","notes",old,detail,{**args,"text":text})
    v=plan(monkeypatch,"shopee","notes",old,detail,{"text":"Replacement"})
    assert v["new"]["notes"]=="Replacement"
    old["notes"]="a"*65536;detail["description"]=old["notes"]
    with pytest.raises(p.ProductDenied):plan(monkeypatch,"shopee","notes",old,detail,args)
    old,detail,args=case("shopee","parent_sku")
    with pytest.raises(p.ProductDenied):plan(monkeypatch,"shopee","parent_sku",old,detail,{"text":" BAD "})
    old,detail,args=case("tiktok","cod")
    with pytest.raises(p.ProductDenied):plan(monkeypatch,"tiktok","cod",{"isCodOpen":2},detail,args)
    old,detail,args=case("shopee","preorder")
    with pytest.raises(p.ProductDenied):plan(monkeypatch,"shopee","preorder",{**old,"preOrderType":"sku"},detail,args)
    v=plan(monkeypatch,"shopee","preorder",old,detail,{"enabled":False})
    assert v["after"]["attribute"]=={"enabled":False,"days":1}
    old,detail,args=case("lazada","preorder")
    with pytest.raises(p.ProductDenied):plan(monkeypatch,"lazada","preorder",{**old,"preorderEnable":"Other"},detail,args)
    assert plan(monkeypatch,"lazada","preorder",old,detail,{"enabled":True,"days":3})["new"]["preorderDays"]=="3"
    v=plan(monkeypatch,"lazada","preorder",{**old,"preorderEnable":"No","preorderDays":""},{"preorderEnable":"No","preorderDays":""},args)
    assert v["before"]==v["after"]
    old,detail,args=case("lazada","weight")
    with pytest.raises(p.ProductDenied):plan(monkeypatch,"lazada","weight",old,detail,{**args,"all_variants":False})
    with pytest.raises(p.ProductDenied):plan(monkeypatch,"lazada","weight",old,{"skuMap":{k:{"platformSkuId":"SKU"} for k in ("1","2")}},args)
    bad=deepcopy(old);bad["skus"][1]["skuId"]="SKU"
    with pytest.raises(p.ProductDenied):plan(monkeypatch,"lazada","weight",bad,detail,args)
    old,detail,args=case("tiktok","dims")
    with pytest.raises(p.ProductDenied):plan(monkeypatch,"tiktok","dims",old,{**detail,"packageWeightUnit":"GRAM"},args)

def test_attribute_roundtrip(product_mock,monkeypatch):
    e,session,state=product_mock
    c=session("admin")
    original=e.broker._transport
    weight="1"
    writes=[]
    def handler(req):
        nonlocal weight
        path=req.url.path
        args=parse_qs(req.content.decode(),keep_blank_values=True)
        if path.endswith("getItemDetail"):
            return httpx.Response(200,json={"result":"success","itemDetail":{"platformItemId":"PLATFORM","weight":weight}})
        if args.get("batchType")==["weight"]:
            if path.endswith("buildBatchItemList"):
                return httpx.Response(200,json={"result":"success","itemList":[fake_item({"weight":weight})]})
            assert path.endswith("saveBatchItemListNewValue")
            assert args["itemList[0][site]"]==["ID"] and args["_notDialog"]==["true"]
            new=json.loads(args["itemList[0][newValue]"][0])
            writes.append(new)
            weight=new["weight"]
            return httpx.Response(200,json={"result":"success","successNum":1,"failNum":0,"errReasonMap":[]})
        return original.handle_request(req)
    monkeypatch.setattr(e.broker,"_transport",httpx.MockTransport(handler))
    def dry(value):return post(c,"attribute",attribute="weight",weight_kg=value).json()
    def real(value,preview):return post(c,"attribute",attribute="weight",weight_kg=value,dry_run=False,confirm=True,intent_token=preview["intent_token"])
    x=dry("2.25")
    assert x["dry_run"] and not writes
    assert real("3",x).status_code==403 and not writes
    assert real("2.25",x).json()["applied"] and weight=="2.250"
    assert real("1",dry("1")).json()["applied"] and weight=="1.000"
    assert len(writes)==2
    assert post(session("staff"),"attribute",attribute="weight",weight_kg="2").status_code==403
    _,tokens=login(e.client)
    result=call(e.client,tokens["access_token"],PRODUCT_ATTRIBUTE,{**TARGET,"attribute":"weight","weight_kg":"3"})
    assert result["structuredContent"]["dry_run"] and len(writes)==2

def test_lazada_representative_id_guard(monkeypatch):
    old,detail,args=case("lazada","notes")
    with pytest.raises(p.ProductDenied):
        plan(monkeypatch,"lazada","notes",{**old,"platformSkuId":None},detail,args)

def test_lazada_description_cdn_webp_normalization(monkeypatch):
    old,detail,args=case("lazada","notes")
    url="https://id-live-01.slatic.net/p/0123abcd.jpg"
    old["notes"]='<p><img src="'+url+'"></p>'
    detail["notes"]=old["notes"].replace(".jpg",".jpg_webp")
    v=plan(monkeypatch,"lazada","notes",old,detail,args)
    assert v["before"]["attribute"]==old["notes"]
    assert v["new"]["notes"].startswith(old["notes"])
    for bad in (detail["notes"].replace("slatic.net","example.invalid"),detail["notes"]+" changed","<p>different</p>"):
        with pytest.raises(p.ProductDenied):
            plan(monkeypatch,"lazada","notes",old,{"notes":bad},args)
