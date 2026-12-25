"""Integrated editor contract checks; no live product writes."""
from copy import deepcopy
from types import SimpleNamespace
import base64
import httpx
import pytest
from seller import product_actions as p, product_logistics as l, product_media as m
from seller.easyboss import Denied
from test_product_actions import product_mock, TARGET, post
from test_dashboard import dashboard
from test_mcp import mcp_env
from test_foundation import db

A="https://cf.shopee.co.id/file/sg-abc"
B="https://cf.shopee.co.id/file/sg-def"
T="https://p16-oec-sg.ibyteimg.com/tos-example/image.jpeg"
IMG=b"\x89PNG\r\n\x1a\n"+b"synthetic"

def shopee():
    old={"logistics":{"8003":{"logisticId":8003,"logisticName":"Reguler","enabled":True,"isFree":False,"sizeId":0},
                      "8005":{"logisticId":8005,"logisticName":"Kargo","enabled":False,"isFree":False,"sizeId":0}}}
    detail={"itemName":"Product","weight":1,"categoryId":"101175","logisticList":[{**v,"logisticId":str(v["logisticId"]),"sizeId":str(v["sizeId"])} for v in old["logistics"].values()]}
    item={"shopId":"A","platformItemId":"PLATFORM","title":"Product","site":"ID","weight":"1.000","cid":"101175","shopName":"Toko","isCb":"0","salePropType":"multiple","picUrl":A}
    choices={"result":"success","shopLogisticOptionsList":[{"shopId":"A","logisticOptions":[{"value":k,"label":v["logisticName"],"feeType":"SIZE_INPUT","isEnableEditShippingFee":False} for k,v in old["logistics"].items()]}]}
    return old,detail,item,choices

def tiktok():
    old={"deliveryServices":[],"warehouseId":"123","packageWeight":"1","packageLength":"5","packageWidth":"6","packageHeight":"7","warehouseName":"Gudang"}
    detail={**old,"packageWeightUnit":"KILOGRAM","packageDimensionUnit":"metric"}
    item={"shopId":"A","platformItemId":"PLATFORM","shopName":"Toko","site":"ID"}
    opt={"shopId":"A","warehouseId":"123","deliveryOptionId":"456","name":"Standard","weightLimit":{"unit":"GRAM","minWeight":0,"maxWeight":49000},"dimensionLimit":{"unit":"CM","maxLength":200,"maxWidth":200,"maxHeight":200}}
    choices={"result":"success","shopIdToWarehouseIdAndWarehouseDeliveryOptionsMap":{"A":{"123":[opt]}}}
    return old,detail,item,choices

@pytest.mark.parametrize("platform,fixture,selected",[("shopee",shopee,["8005"]),("tiktok",tiktok,["456"])])
def test_logistics_contract(monkeypatch,platform,fixture,selected):
    old,detail,item,choices=fixture()
    monkeypatch.setattr(l,"request_json",lambda *a,**kw:choices)
    target=p.AttributeChange(**TARGET,platform=platform,attribute="logistics",service_ids=selected)
    monkeypatch.setattr(p,"product_xhr",lambda *a,**kw:{"result":"success","itemList":[{**item,"oldValue":old}]})
    result=p.attribute_plan(None,[],target,"PLATFORM",detail)
    assert result["before"]!=result["after"]
    assert set(result["metadata"])==set(p.ATTRIBUTE_METADATA[(platform,"logistics")])
    if platform=="shopee":
        assert result["new"]["logistics"]["8005"]["enabled"]
        assert result["new"]["logistics"]["8003"]["enabled"] is False
    else:
        assert result["new"]["deliveryOptionIds"]==selected
        assert result["old"]["deliveryOptionIds"]==[]
        assert l.plan(None,[],target.model_copy(update={"service_ids":[]}),detail,item,old)[1]==[]
    with pytest.raises(Denied):
        l.plan(None,[],target.model_copy(update={"service_ids":["999"]}),detail,item,old)
    with pytest.raises(Denied):
        l.plan(None,[],target,{},item,old)
    with pytest.raises(Denied):
        l.options(None,[],target.model_copy(update={"platform":"lazada"}),detail)
    if platform=="shopee":
        with pytest.raises(Denied):l.plan(None,[],target,detail,{**item,"weight":"invalid"},old)
    else:
        with pytest.raises(Denied):l.options(None,[],target,{**detail,"packageWeight":"invalid"})
        with pytest.raises(Denied):l.plan(None,[],target,{**detail,"packageWeight":"500"},{**item},{**old,"packageWeight":"500"})

def test_media_contract(monkeypatch):
    assert m.gallery_urls("shopee",[B,A],[A],[])==[B,A]
    assert m.gallery_urls("tiktok",[T],[],[])==[T]
    for urls in ([A,A],["http://bad.invalid/a"],["https://bad.invalid/a"]):
        with pytest.raises(Denied):m.gallery_urls("shopee",urls,[],[])
    old={"standardiseTierVariation":[{"variationId":0,"variationName":"Warna","variationGroupId":0,"variationOptionList":[
        {"variationOptionId":0,"variationOptionName":"Putih","imageId":"sg-abc","imageUrl":A},
        {"variationOptionId":0,"variationOptionName":"Hitam","imageId":None,"imageUrl":None}]}]}
    detail={"standardiseTierVariation":deepcopy(old["standardiseTierVariation"]),"itemName":"Product","categoryId":"101175"}
    item={**shopee()[2],"itemNum":""}
    target=p.AttributeChange(**TARGET,attribute="sku_image",variation_option=[0,0],variation_image=B)
    monkeypatch.setattr(p,"product_xhr",lambda *a,**kw:{"result":"success","itemList":[{**item,"oldValue":old}]})
    result=p.attribute_plan(None,[],target,"PLATFORM",detail)
    assert result["new"]["standardiseTierVariation"][0]["variationOptionList"][0]["imageId"]=="sg-def"
    removal=m.sku_image_plan(target.model_copy(update={"variation_image":""}),detail,item,old,[])[2]
    assert removal["standardiseTierVariation"][0]["variationOptionList"][0]["imageUrl"]==""
    assert "imageId" not in removal["standardiseTierVariation"][0]["variationOptionList"][0]
    with pytest.raises(Denied):m.sku_image_plan(target,{},item,old,[])
    with pytest.raises(Denied):m.sku_image_plan(target.model_copy(update={"variation_option":[0,99]}),detail,item,old,[])
    gallery_target=p.AttributeChange(**TARGET,attribute="gallery",image_urls=[B])
    monkeypatch.setattr(p,"product_xhr",lambda *a,**kw:{"result":"success","itemList":[{**item,"oldValue":{"imgUrls":[A]}}]})
    assert p.attribute_plan(None,[],gallery_target,"PLATFORM",{"imageUrls":[A],"itemName":"Product"})["new"]=={"imgUrls":[B]}

def test_upload_and_options_dashboard(product_mock,monkeypatch):
    env,session,state=product_mock
    original=env.broker._transport
    requests=[]
    old,detail,item,choices=shopee()
    def handler(req):
        path=req.url.path
        if path.endswith("imageUpload"):
            requests.append(req)
            assert b'uploadImgFile' in req.content and b'product.png' in req.content
            assert IMG in req.content
            return httpx.Response(200,json={"result":"success","newImageUrl":A})
        if path.endswith("getShopLogisticOptionsList"):
            return httpx.Response(200,json=choices)
        if path.endswith("getItemDetail"):
            return httpx.Response(200,json={"result":"success","itemDetail":{"platformItemId":"PLATFORM",**detail}})
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    c=session("admin")
    args={"mime_type":"image/png","image_base64":base64.b64encode(IMG).decode(),"confirm":True}
    assert post(c,"photo-upload",**args).json()=={"image_url":A,"product_changed":False}
    assert len(requests)==1 and not state["saves"]
    assert post(c,"detail",include_logistics=True).json()["detail"]["logisticsOptions"][0]["id"]=="8003"
    assert post(session("staff"),"photo-upload",**args).status_code==403
    assert post(c,"photo-upload",**{**args,"confirm":False}).status_code==422
    assert post(c,"photo-upload",**{**args,"image_base64":"invalid!!!!!!!!"}).status_code==403
    assert post(c,"photo-upload",**{**args,"image_base64":base64.b64encode(b"not an image").decode()}).status_code==403
    original_access=p.access
    calls=0
    def changed_session(*a,**kw):
        nonlocal calls
        calls+=1
        context,ciphertext=original_access(*a,**kw)
        return context,ciphertext+"changed" if calls==3 else ciphertext
    monkeypatch.setattr(p,"access",changed_session)
    assert post(c,"photo-upload",**args).status_code==403
    assert len(requests)==1 and not state["saves"]

def test_upload_platform_validation(monkeypatch):
    from seller import mcp_read
    target=p.PhotoUpload(**TARGET,mime_type="image/png",image_base64=base64.b64encode(IMG).decode(),confirm=True)
    def request(*a,**kw):
        assert a[4]["imgScene"]=="1"
        return {"result":"success","picturePath":T}
    monkeypatch.setattr(mcp_read,"request_json",request)
    assert m.upload(None,[],target.model_copy(update={"platform":"tiktok"}))==T
    with pytest.raises(Denied):m.upload(None,[],target.model_copy(update={"platform":"lazada"}))
    monkeypatch.setattr(mcp_read,"request_json",lambda *a,**kw:{"result":"fail"})
    with pytest.raises(Denied):m.upload(None,[],target)


def test_native_variant_reorder_preserves_models(product_mock,monkeypatch):
    import json
    from urllib.parse import parse_qs
    from seller import product_variants as variants
    env,session,state=product_mock
    detail={"platformItemId":"PLATFORM","shopId":"A","site":"ID","isCnsc":False,"salePropType":"multiple","categoryId":"101175","promotionId":None,"itemName":"Exact title",
            "standardiseTierVariation":[{"variationId":0,"variationName":"Custom","variationGroupId":0,"variationOptionList":[{"variationOptionId":0,"variationOptionName":"One"},{"variationOptionId":0,"variationOptionName":"Two"}]}],
            "logisticList":[{"logisticId":1,"enabled":True,"estimatedShippingFee":100}],
            "modelList":[{"modelId":i,"modelSku":i,"tierIndexList":[j],"priceInfo":{"originalPrice":100+j},"stockInfo":{"currentStock":8-j,"reservedStock":0}} for j,i in enumerate(("SKU","SKU2"))]}
    original=deepcopy(detail)
    transport=env.broker._transport
    writes=[]
    reads=[]
    def handler(req):
        nonlocal detail
        path=req.url.path
        args=parse_qs(req.content.decode(),keep_blank_values=True)
        if path.endswith("getItemDetail"):
            reads.append(1)
            fresh=deepcopy(detail)
            if len(reads)%2:fresh["modelList"].reverse()
            fresh["backupOssPath"]="fresh-"+str(len(reads))
            fresh["logisticList"][0]["estimatedShippingFee"]=len(reads)*100
            return httpx.Response(200,json={"result":"success","itemDetail":fresh})
        if path.endswith("getVariationTree"):
            return httpx.Response(200,json={"result":"success","standardiseVariationList":[{"variationName":"Standard","variationId":11,"variationGroupList":[{"variationGroupId":12,"variationOptionList":[{"variationOptionId":13,"variationOptionName":"One"},{"variationOptionId":14,"variationOptionName":"Two"}]}]}]})
        if path.endswith("saveEditItem"):
            assert args["shopId"]==["A"] and args["platformItemId"]==["PLATFORM"]
            detail=json.loads(args["itemDetailJson"][0]);writes.append(deepcopy(detail))
            return httpx.Response(200,json={"result":"success","failDataModules":[]})
        return transport.handle_request(req)
    env.broker._transport=httpx.MockTransport(handler)
    c=session("admin")
    axis={"source_index":0,"name":"Custom Renamed","options":[{"source_index":1,"name":"Second"},{"source_index":0,"name":"First"}]}
    args={"attribute":"variants","variant_axes":[axis]}
    dry=post(c,"attribute",**args)
    assert dry.status_code==200,dry.text
    assert writes==[]
    assert post(c,"attribute",**args,text="extra").status_code==403
    assert post(c,"attribute",attribute="weight",weight_kg="1",variant_axes=[axis]).status_code==403
    assert post(c,"attribute",attribute="variants",variant_axes=[{**axis,"name":"Standard"}]).status_code==403
    assert post(c,"attribute",attribute="variants",variant_axes=[{**axis,"options":axis["options"][:1]}]).status_code==403
    applied=post(c,"attribute",**args,dry_run=False,confirm=True,intent_token=dry.json()["intent_token"])
    assert applied.status_code==200 and applied.json()["applied"],applied.text
    assert len(writes)==1
    assert variants.stable(detail)["logisticList"]==variants.stable(original)["logisticList"]
    assert {k:v for k,v in detail.items() if k not in ("modelList","standardiseTierVariation","backupOssPath","logisticList")}=={k:v for k,v in original.items() if k not in ("modelList","standardiseTierVariation","backupOssPath","logisticList")}
    assert {m["modelId"]:m["tierIndexList"] for m in detail["modelList"]}=={"SKU":[1],"SKU2":[0]}
    assert {m["modelId"]:{k:v for k,v in m.items() if k!="tierIndexList"} for m in detail["modelList"]}=={m["modelId"]:{k:v for k,v in m.items() if k!="tierIndexList"} for m in original["modelList"]}
    for bad in ({**original,"modelList":[]},{**original,"standardiseTierVariation":[]},{**original,"modelList":[original["modelList"][0]]*2}):
        with pytest.raises(Denied):variants.snapshot(bad,[])
    detail=deepcopy(original)
    detail["standardiseTierVariation"]=[{"variationId":11,"variationName":"Standard","variationGroupId":12,"variationOptionList":[{"variationOptionId":13,"variationOptionName":"One"},{"variationOptionId":14,"variationOptionName":"Two"}]}]
    standard_axis={"source_index":0,"name":"Standard","options":[{"source_index":1,"name":"Two"},{"source_index":0,"name":"One"}]}
    args={"attribute":"variants","variant_axes":[standard_axis]}
    dry=post(c,"attribute",**args)
    assert dry.status_code==200,dry.text
    assert post(c,"attribute",attribute="variants",variant_axes=[{**standard_axis,"name":"Renamed"}]).status_code==403
    assert post(c,"attribute",attribute="variants",variant_axes=[{**standard_axis,"options":[{"source_index":1,"name":"Other"},{"source_index":0,"name":"One"}]}]).status_code==403
    applied=post(c,"attribute",**args,dry_run=False,confirm=True,intent_token=dry.json()["intent_token"])
    assert applied.status_code==200 and applied.json()["applied"],applied.text
    assert [o["variationOptionId"] for o in detail["standardiseTierVariation"][0]["variationOptionList"]]==[14,13]
    assert detail["standardiseTierVariation"][0]["variationGroupId"]==12
    assert {m["modelId"]:m["tierIndexList"] for m in detail["modelList"]}=={"SKU":[1],"SKU2":[0]}
    variants.verify_standard({"variationId":11,"variationName":"Standard","variationOptionList":[{"variationOptionId":0,"variationOptionName":"Custom"}]},[{"variationId":11,"variationName":"Standard"}],[])
