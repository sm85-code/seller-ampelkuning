import json
from urllib.parse import parse_qs
import httpx
from seller import other_draft_editor as e
from test_mcp import mcp_env,login,call
from test_foundation import db

def test_other_draft_editor(mcp_env,monkeypatch):
    env=mcp_env;_,auth=login(env.client);original=env.broker._transport
    shop={"site":"ID"};monkeypatch.setattr(e.product_lifecycle,"shop",lambda *a:shop)
    brands=[{"brandId":"0","brandName":"No Brand"}]
    monkeypatch.setattr(e,"require_tiktok_active",lambda *a:brands)
    tree={"1":{"cid":"1","name":"Parent","isLastLevel":"0","children":{"2":{"cid":"2","name":"Category","isLastLevel":"1"},"3":{"cid":"3","name":"Disabled","isLastLevel":"1","disabled":True}}}}
    config={"isSizeChartMandatory":"0","productCertifications":[],"isSuppCod":True}
    attrs=[{"attrId":"1","name":"Material","isMandatory":True,"attributeType":3,"isMultipleSelected":False,"values":[{"id":"V","name":"Wood"}]}]
    sale=[{"name":"Color","attrId":"1","isCustomized":True}]
    rules=[{"name":"brand","group":"subProp","inputType":"singleSelect","isMandatory":1,"isKeyProp":0,"options":[{"brandId":"0","name":"No Brand"}]},
           {"name":"color","group":"subProp","inputType":"multiSelect","isMandatory":1,"isKeyProp":0,"options":[{"name":"Red"}]},
           {"name":"price","group":"skuProp","inputType":"numeric","isMandatory":1,"options":[]},
           {"name":"weight","group":"baseProp","inputType":"numeric","isMandatory":1,"options":[]}]
    wh=[{"shopId":"S","warehouseId":"W","warehouseName":"ID","status":"enable","warehouseEffectStatus":"1"}]
    state={"repeat":[],"warning":[],"timing":"0","quota":10}
    monkeypatch.setattr(e,"xhr",lambda *a,**k:{"drafts":[{"collectBoxDetailId":"D","shopId":"S","title":"Example product"}]})
    sent=[]
    original_detail={"collectBoxDetailId":"D","shopId":"S","title":"Example product","site":"ID","cid":"2","notes":"Original description","skuMap":{";;":{"itemNum":"M","price":10000,"stock":2}}}
    current_detail=dict(original_detail)
    def handler(req):
        n=req.url.path.rsplit("/",1)[-1]
        if n=="getCategoryTreeBySite":return httpx.Response(200,json={"result":"success","cateTree":tree})
        if n=="getCategoryMetadata":return httpx.Response(200,json={"result":"success","categoryMetadata":{"categoryConfig":config,"categoryProductAttrList":attrs,"categorySaleAttrList":sale}})
        if n=="getShopWarehouseListMap":return httpx.Response(200,json={"result":"success","shopIdWarehouseListMap":{"S":wh}})
        if n=="getAttributeRuleList":return httpx.Response(200,json={"result":"success","attributeRuleList":rules})
        if n=="getCollectItemInfo":
            detail={**current_detail,"collectBoxDetailId":"D2","title":"Example second product"} if req.url.params.get("detailId")=="D2" else current_detail
            return httpx.Response(200,json={"result":"success","collectItemInfo":detail})
        if n=="getMoveCollectSetting":return httpx.Response(200,json={"result":"success","moveCollectSetting":{"isTiming":state["timing"],"intervalMinute":"0","itemStatus":state.get("item_status","NORMAL"),"mainImageIsShopNameWatermark":"0","siteAndSettingMap":[]}})
        if n=="getCurrMonthPublishInfo":return httpx.Response(200,json={"result":"success","totalNum":state["quota"],"usedNum":0})
        if n=="checkRepeatMoveCollectBoxDetail":return httpx.Response(200,json={"result":"success","repeatMoveCollectBoxDetailList":state["repeat"]})
        if n=="checkMoveCollectBoxDetailByPriceWarning":return httpx.Response(200,json={"result":"success","priceWarningMoveCollectBoxDetailList":state["warning"]})
        if n in ("createCollectBoxItem","saveMoveCollectTask","saveCollectItemInfo"):
            fields=parse_qs(req.content.decode());sent.append((n,fields))
            if n=="saveCollectItemInfo" and not state.get("skip_save"):current_detail.update(json.loads(fields.get("collectItemInfoJson",fields.get("collectItemInfo"))[0]))
            return httpx.Response(200,json={"result":"success","collectBoxDetailId":"D"})
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    def run(name,a):return call(env.client,auth["access_token"],"easyboss_native_"+name,{"account_id":"A","store_id":"S",**a})
    base={"platform":"tiktok","category_id":"2","title":"Example product","description":"A sample description for mock contract","sku":"M","brand_id":"0","attribute_values":{"1":["V"]},"price":10000,"stock":2,"weight_kg":1,"length_cm":10,"width_cm":10,"height_cm":10,"warehouse_id":"W","image_urls":["https://p16-oec-sg.ibyteimg.com/tos-abc"],"acknowledge_draft":True}
    assert run("other_draft_options",{"platform":"tiktok","category_id":"2"})["structuredContent"]["warehouses"][0]["id"]=="W"
    assert run("other_draft_options",{"platform":"lazada","category_id":"2"})["structuredContent"]["attributes"][0]["id"]=="brand"
    name="create_other_product_draft"
    for bad in ({"acknowledge_draft":False},{"category_id":"3"},{"attribute_values":{}},{"warehouse_id":"X"},{"variant_axes":[{"name":"Color","options":["A","B"]}]},{"image_urls":["https://example.com/a"]}):
        assert run(name,{**base,**bad})["isError"]
    def execute(n,a):
        p=run(n,a)["structuredContent"];assert not p["upstream_dispatched"]
        r=run(n,{**a,"dry_run":False,"confirm":True,"intent_token":p["intent_token"]})
        assert r["structuredContent"]["dispatch_status"]=="accepted"
    execute(name,base)
    axes=[{"name":"Color","options":["A","B"]}]
    variants=[{"options":[x],"sku":x,"price":10000,"stock":1} for x in ["A","B"]]
    assert run(name,{**base,"variant_axes":axes,"variants":variants[:1]})["isError"]
    execute(name,{**base,"variant_axes":axes,"variants":variants})
    assert len(json.loads(sent[-1][1]["collectItemInfo"][0])["skuMap"])==2
    laz={**base,"platform":"lazada","attribute_values":{"color":["Red"]},"image_urls":["https://id-test-11.slatic.net/a.png"],"warehouse_id":""}
    assert run(name,{**laz,"image_urls":["https://example.com/a"]})["isError"]
    assert run(name,{**laz,"variant_axes":axes,"variants":variants})["isError"]
    assert run(name,{**laz,"attribute_values":{}})["isError"]
    execute(name,laz)
    rules.append({"name":"Color","group":"saleProp","inputType":"enumInput","isMandatory":0,"options":[{"name":"A"},{"name":"B"}]})
    assert run(name,{**laz,"variant_axes":axes,"variants":variants[:1]})["isError"]
    assert run(name,{**laz,"variant_axes":[{"name":"Color","options":["A","C"]}],"variants":[variants[0],{**variants[1],"options":["C"]}]})["isError"]
    execute(name,{**laz,"variant_axes":axes,"variants":variants})
    payload=json.loads(sent[-1][1]["collectItemInfo"][0])
    assert len(payload["skuMap"])==2 and payload["saleAttributeConfigList"][0]["name"]=="Color"
    edit={"record_id":"D","expected_title":"Example product","title":"Updated example product","description":"Updated description for mock test","acknowledge_draft":True}
    assert run("edit_other_product_draft",{**edit,"platform":"tiktok","acknowledge_draft":False})["isError"]
    for platform,key in (("tiktok","collectItemInfoJson"),("lazada","collectItemInfo"),("shopee","collectItemInfo")):
        current_detail.clear();current_detail.update(original_detail)
        target={"record_id":"D","expected_title":"Example product","platform":platform}
        read=run("product_draft_detail",target)["structuredContent"]
        assert read["variants"][0]["itemNum"]=="M" and read["description"]=="Original description"
        edit_tool="edit_shopee_product_draft" if platform=="shopee" else "edit_other_product_draft"
        assert run(edit_tool,{**edit,**target,"expected_snapshot_sha256":"0"*64})["isError"]
        execute(edit_tool,{**edit,**target,"expected_snapshot_sha256":read["snapshot_sha256"]})
        assert sent[-1][0]=="saveCollectItemInfo" and json.loads(sent[-1][1][key][0])["title"]==edit["title"]
        assert current_detail["skuMap"]==original_detail["skuMap"] and current_detail["notes"]==edit["description"]
        assert ("collectBoxDetailId" in sent[-1][1])==(platform!="shopee")
    # Existing variant prices/stocks, not the combinations or product identity.
    from copy import deepcopy
    from seller.retail_shelf_actions import fingerprint
    for platform in ("tiktok","lazada"):
        current_detail.clear();current_detail.update(deepcopy(original_detail))
        current_detail.update(salePropType="multiple",originCurrency="IDR",
            skuMap={";1;":{"itemNum":"A","price":10000,"systemPrice":10000,"stock":2},
                    ";2;":{"itemNum":"B","price":"20000","systemPrice":"20000","stock":"3"}},
            skuPropertyList=[{"attrId":"1","attrValueList":[{"attrValue":"A"},{"attrValue":"B"}]}],
            saleAttributeConfigList=[{"name":"Color"}],saleAttributeValueMap={"Color":{"1":{"name":"A"},"2":{"name":"B"}}})
        target={"record_id":"D","expected_title":"Example product","platform":platform,"acknowledge_draft":True,
                "sku_updates":[{"sku":"A","price":12000},{"sku":"B","stock":0}]}
        tool="edit_other_product_draft"
        def guarded(**kw):
            return {**target,"expected_snapshot_sha256":fingerprint(current_detail),**kw}
        assert run(tool,target)["isError"]
        for updates in ([{"sku":"X","price":1}],[{"sku":"A"}],[{"sku":"A","price":10000}],
                        [{"sku":"A","price":1},{"sku":"A","stock":1}]):
            assert run(tool,guarded(sku_updates=updates))["isError"]
        old=deepcopy(current_detail)
        for field,value in (("price",10000),("salePropType","singleItem")):
            current_detail[field]=value
            assert run(tool,guarded())["isError"]
            current_detail.clear();current_detail.update(deepcopy(old))
        for field,value in (("stock",None),("systemPrice",999),("specialPrice",1)):
            current_detail["skuMap"][";1;"][field]=value
            assert run(tool,guarded())["isError"]
            current_detail.clear();current_detail.update(deepcopy(old))
        execute(tool,guarded())
        assert current_detail["skuMap"][";1;"]["price"]==12000 and current_detail["skuMap"][";1;"]["systemPrice"]==12000
        assert current_detail["skuMap"][";2;"]["stock"]==0
        assert current_detail["skuMap"][";2;"]["price"]==old["skuMap"][";2;"]["price"]
        for k in ("skuPropertyList","saleAttributeConfigList","saleAttributeValueMap"):
            assert current_detail[k]==old[k]
        state["skip_save"]=True
        request=guarded(sku_updates=[{"sku":"A","price":13000}])
        preview=run(tool,request)["structuredContent"]
        assert run(tool,{**request,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]})["isError"]
        state["skip_save"]=False
    current_detail.clear();current_detail.update(original_detail)
    pub={"platform":"lazada","record_id":"D","expected_title":"Example product","acknowledge_publish":True}
    for field,value,restore in (("repeat",[{}],[]),("warning",[{}],[]),("timing","1","0"),("quota",0,10)):
        state[field]=value;assert run("publish_other_product_draft",pub)["isError"];state[field]=restore
    assert run("publish_other_product_draft",{**pub,"expected_title":"Other"})["isError"]
    execute("publish_other_product_draft",pub)
    assert sent[-1][0]=="saveMoveCollectTask"
    # Reuse the native editor fixture to exercise only the additional bulk path.
    from seller import draft_editor as draft
    selected=[{"collectBoxDetailId":"D","shopId":"S","title":"Example product"},
              {"collectBoxDetailId":"D2","shopId":"S","title":"Example second product"}]
    monkeypatch.setattr(draft,"xhr",lambda *a,**k:{"drafts":selected})
    bulk={"platform":"shopee","drafts":[{"record_id":v["collectBoxDetailId"],"expected_title":v["title"]} for v in selected],
          "acknowledge_publish":True}
    tool="publish_product_drafts_batch"
    assert run(tool,{**bulk,"acknowledge_publish":False})["isError"]
    assert run(tool,{**bulk,"drafts":[bulk["drafts"][0]]*2})["isError"]
    for field,value,restore in (("quota",1,10),("repeat",[{}],[]),("warning",[{}],[]),
                                ("timing","1","0"),("item_status","INVALID","NORMAL")):
        state[field]=value;assert run(tool,bulk)["isError"];state[field]=restore
    selected[1]["shopId"]="OTHER"
    assert run(tool,bulk)["isError"]
    selected[1]["shopId"]="S"
    current_detail["promotionId"]="P"
    assert run(tool,bulk)["isError"]
    current_detail.pop("promotionId")
    for platform in ("shopee","tiktok","lazada"):
        execute(tool,{**bulk,"platform":platform})
        assert sent[-1][0]=="saveMoveCollectTask"
        assert sent[-1][1]["detailIds[0]"]==["D"] and sent[-1][1]["detailIds[1]"]==["D2"]
        assert sent[-1][1]["isCheckPriceWarning"]==["1"]
