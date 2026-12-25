"""Catalog-backed category editing, with synthetic mutation and rollback only."""
from copy import deepcopy
import json
from urllib.parse import parse_qs
import httpx
import pytest
from seller import product_categories as cat
from seller.easyboss import Denied
from test_product_actions import product_mock,TARGET,post
from test_dashboard import dashboard
from test_mcp import mcp_env
from test_foundation import db

TREE={"10":{"cid":"10","name":"Home","isLastLevel":"0","children":{
    "11":{"cid":"11","name":"First","isLastLevel":"1"},
    "12":{"cid":"12","name":"Second","isLastLevel":"1"},
    "13":{"cid":"13","name":"Disabled","isLastLevel":"1","disabled":True}}}}
def catalogue(sh):
    if sh:
        return [{"attributeId":1,"attributeName":"Color","isMandatory":True,"inputType":"DROP_DOWN",
                 "values":[{"valueId":1,"originalValue":"Red"},{"valueId":2,"originalValue":"Blue"}]},
                {"attributeId":2,"attributeName":"Size","isMandatory":False,"inputType":"MULTIPLE_SELECT",
                 "values":[{"valueId":3,"originalValue":"Large"}]}]
    return [{"attrId":"1","name":"Color","isMandatory":True,"attributeType":3,"isMultipleSelected":False,
             "values":[{"id":"1","name":"Red"},{"id":"2","name":"Blue"}]},
            {"attrId":"2","name":"Size","isMandatory":False,"attributeType":3,"isMultipleSelected":True,
             "values":[{"id":"3","name":"Large"}]}]
BRANDS=[{"brandId":0,"brandName":"NoBrand"},{"brandId":9,"brandName":"Example"}]

@pytest.mark.parametrize("platform",["shopee","tiktok"])
def test_category_preview_save_rollback(product_mock,monkeypatch,platform):
    e,session,state=product_mock
    c=session("admin")
    sh=platform=="shopee"
    original=e.broker._transport
    cid="11"
    vals={"1":["1"],"2":["3"],"99":["4"]}
    brand=0
    writes=[]
    def oldrows(detail=False):
        rows=[]
        for aid,vs in vals.items():
            if sh:
                key="attributeValueList" if detail else "valueList"
                rows.append({"attributeId":int(aid),"attributeName":"Legacy" if aid=="99" else "Color" if aid=="1" else "Size",
                             key:[{"valueId":int(v),"valueUnit":"",**({"customValue":None} if detail else {"valueName":v})} for v in vs]})
            else:
                rows.append({"attributeId":aid,"attributeName":"Color","attributeValues":[{"valueId":v,"valueName":v} for v in vs]})
        return rows
    def handler(req):
        nonlocal cid,brand,vals
        path=req.url.path
        args=parse_qs(req.content.decode(),keep_blank_values=True)
        if path.endswith("getCategoryTreeBySite"):
            return httpx.Response(200,json={"result":"success","cateTree":TREE})
        if path.endswith("getCategoryAttributeList"):
            assert req.url.params["shopId"]=="A"
            return httpx.Response(200,json={"result":"success","attributeList":catalogue(True)})
        if path.endswith("getBrandList"):
            return httpx.Response(200,json={"result":"success","brandList":BRANDS})
        if path.endswith("getCategoryMetadata"):
            return httpx.Response(200,json={"result":"success","categoryMetadata":{"categoryConfig":{"isSuppSizechart":"0"},"categoryProductAttrList":catalogue(False)}})
        if path.endswith("getItemDetail"):
            detail={"categoryId":cid,"site":"ID","title":"Exact title"}
            if sh:detail.update(platformItemId="PLATFORM",attributeList=oldrows(True),brand=BRANDS[brand==9],modelList=[{"modelId":"SKU","priceInfo":{"originalPrice":100},"stockInfo":{"currentStock":8}}])
            else:detail.update(productId="PLATFORM",productAttributes=oldrows(),skus=[{"id":"SKU","price":100,"stock":8}])
            return httpx.Response(200,json={"result":"success","itemDetail":detail})
        if args.get("batchType")==["category" if sh else "productAttributes"]:
            key="attributeList" if sh else "productAttributes"
            old={"cid":cid,key:oldrows()}
            if sh:old["brand"]=BRANDS[brand==9]
            else:old.update(cidBreadcrumb="Home > First",site="ID",sizeChart=None,isSuppSizechart="0")
            if path.endswith("buildBatchItemList"):
                return httpx.Response(200,json={"result":"success","itemList":[{"shopId":"A","platformItemId":"PLATFORM","shopName":"Toko","site":"ID","oldValue":old}]})
            assert path.endswith("saveBatchItemListNewValue")
            assert args["_notDialog"]==["true"] and args["itemList[0][shopId]"]==["A"]
            new=json.loads(args["itemList[0][newValue]"][0])
            assert json.loads(args["itemList[0][oldValue]"][0])==old
            writes.append(new)
            cid=str(new["cid"])
            vals={str(a["attributeId"]):[str(v["valueId"]) for v in a["valueList" if sh else "attributeValues"]] for a in new[key]}
            vals={k:v for k,v in vals.items() if v}
            if sh:brand=new["brand"]["brandId"]
            return httpx.Response(200,json={"result":"success","successNum":1,"failNum":0,"errReasonMap":[]})
        return original.handle_request(req)
    monkeypatch.setattr(e.broker,"_transport",httpx.MockTransport(handler))
    res=post(c,"detail",platform=platform,include_categories=True,brand_query="nomatch")
    assert res.status_code==200,res.text
    options=res.json()["detail"]["categoryEditor"]
    assert {x["id"] for x in options["categories"]}=={"11","12"}
    assert options["attributes"][0]["current"]==[["1","",""]]
    if sh:assert options["brands"]==[{"id":"0","name":"NoBrand"}]
    if sh:
        original_catalogue=catalogue
        custom_attr={"attributeId":4,"attributeName":"Registration number","isMandatory":False,"inputType":"TEXT_FILED","attributeType":"STRING_TYPE","formatType":"NORMAL","attributeUnit":[],"parentAttributeList":[{"parentAttributeId":1,"parentValueId":1,"isMandatory":False}],"values":[]}
        monkeypatch.setitem(globals(),"catalogue",lambda sh:original_catalogue(sh)+[custom_attr])
        payload={"platform":platform,"attribute":"category","category_id":"11","category_values":{},"category_custom_values":{"4":{"value":"REG-EXAMPLE","unit":""}}}
        preview=post(c,"attribute",**payload)
        assert preview.status_code==200,preview.text
        assert preview.json()["changes"][0]["after"]["attribute"]["attributes"]["4"]==[["0","","REG-EXAMPLE"]]
        assert post(c,"attribute",**{**payload,"category_values":{"1":["2"]}}).status_code==403
        monkeypatch.setitem(globals(),"catalogue",original_catalogue)
    other=post(c,"detail",platform=platform,include_categories=True,category_lookup_id="12")
    assert other.status_code==200 and other.json()["detail"]["categoryEditor"]["attributes"][0]["current"]==[]
    def action(value,**kw):
        return post(c,"attribute",platform=platform,attribute="category",category_id=kw.pop("category_id","11"),category_values={"1":[value]},**kw)
    assert action("999").status_code==403
    assert action("2",category_id="12").status_code==403
    initial=action("2",**({"brand_id":"9"} if sh else {}))
    assert initial.status_code==200,initial.text
    assert initial.json()["dry_run"] and not writes
    applied=action("2",**({"brand_id":"9"} if sh else {}),dry_run=False,confirm=True,intent_token=initial.json()["intent_token"])
    assert applied.status_code==200 and applied.json()["applied"],applied.text
    assert vals=={"1":["2"],"2":["3"],"99":["4"]} and len(writes)==1
    revert=action("1",**({"brand_id":"0"} if sh else {}))
    assert revert.status_code==200,revert.text
    applied=action("1",**({"brand_id":"0"} if sh else {}),dry_run=False,confirm=True,intent_token=revert.json()["intent_token"])
    assert applied.status_code==200 and applied.json()["applied"],applied.text
    assert vals=={"1":["1"],"2":["3"],"99":["4"]} and brand==0 and len(writes)==2
    migration=action("2",category_id="12",confirm_category_change=True,**({"brand_id":"0"} if sh else {}))
    assert migration.status_code==200 and len(writes)==2,migration.text
    assert migration.json()["changes"][0]["after"]["attribute"]["attributes"]=={"1":[["2","",""]]}

def test_catalogue_custom_value_guard():
    with pytest.raises(Denied):cat.ident("bad")
    base={"inputType":"TEXT_FILED","attributeType":"STRING_TYPE","formatType":"NORMAL","attributeUnit":[],"parentAttributeList":[]}
    spec=cat.custom_schema(base,[])
    assert cat.custom_row(spec,"120 x 20 x 200","",{},[],False)[0]["valueId"]==0
    assert cat.custom_row(spec,"","",{},[],False)==[]
    for change in ({"inputType":"DROP_DOWN"},{"attributeType":"DATE_TYPE"},{"formatType":"DATE"},{"attributeUnit":"cm"},{"attributeUnit":[""]},{"parentAttributeList":[{},{}]},{"parentAttributeList":[{}]}):
        assert cat.custom_schema({**base,**change},[]) is None
    for value,unit,required in (("x","cm",False),(" x","",False),("","",True),("x\n","",False)):
        with pytest.raises(Denied):cat.custom_row(spec,value,unit,{},[],required)
    with pytest.raises(Denied):cat.custom_row(None,"x","",{},[],False)
    numeric=cat.custom_schema({**base,"attributeType":"FLOAT_TYPE","formatType":"QUANTITATIVE","attributeUnit":["cm"]},[])
    assert cat.custom_row(numeric,"2.5","cm",{},[],False)[0]["valueUnit"]=="cm"
    with pytest.raises(Denied):cat.custom_row(numeric,"bad","cm",{},[],False)
    integer=cat.custom_schema({**base,"attributeType":"INT_TYPE"},[])
    assert cat.custom_row(integer,"2","",{},[],False)
    with pytest.raises(Denied):cat.custom_row(integer,"2.5","",{},[],False)
    parent=cat.custom_schema({**base,"parentAttributeList":[{"parentAttributeId":1,"parentValueId":2,"isMandatory":True}]},[])
    assert cat.custom_row(parent,"REG-EXAMPLE","",{"1":["2"]},[],False)
    with pytest.raises(Denied):cat.custom_row(parent,"REG-EXAMPLE","",{"1":["1"]},[],False)
    with pytest.raises(Denied):cat.custom_row(parent,"","",{"1":["2"]},[],False)
    assert cat.custom_row(parent,"","",{"1":["1"]},[],False)==[]
    multi=cat.custom_schema({**base,"parentAttributeList":[{"parentAttributeId":1,"parentValueId":2,"isMandatory":True},{"parentAttributeId":3,"parentValueId":4,"isMandatory":False}]},[])
    assert cat.custom_row(multi,"example","",{"3":["4"]},[],False)
    assert cat.custom_row(multi,"","",{"3":["4"]},[],False)==[]
    assert cat.parent_rules("invalid") is None
    assert cat.canonical_rows([{"attributeId":1,"attributeValueList":[{"valueId":0,"customValue":"custom","valueUnit":"cm"}]}],"shopee",True)=={"1":[["0","cm","custom"]]}
    assert cat.canonical_rows([{"attributeId":1,"valueList":[{"valueId":0,"valueName":"custom","valueUnit":"cm"}]}],"shopee")=={"1":[["0","cm","custom"]]}
