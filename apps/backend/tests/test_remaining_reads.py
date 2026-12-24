"""Bounded read contracts captured from official UI, with exact wire tests."""
from urllib.parse import parse_qs
import httpx
import pytest
from seller.easyboss import BrokerError, Denied
from seller.mcp_catalog import REMAINING_ARGS
from seller.remaining_reads import REMAINING_READS, remaining_payload
from seller.mcp_read import output
from seller.shipping_contract import form_fields
from test_mcp import mcp_env, login, call
from test_foundation import db

def arguments(key,account="A",page=1):
    kind=REMAINING_READS[key].arg_kind
    if kind=="warehouse_report":
        return {"warehouse_id":"W"+account}
    return {"page":page,"shop_id":account} if kind=="shop_page" else {"platform":"daraz","page":page} if kind=="other_page" else {"platform":"shopee"} if kind=="groups" else {"platform":"manual"} if kind=="offline" else {"page":page} if kind=="page" else {}

def fixture(key,account="A",page=1,platform=None):
    spec=REMAINING_READS[key]
    mode=spec.mode
    if mode in ("goods_sales_summary","packaging_summary"):
        return {spec.group:{k:"0" if k in ("goodsSkuCount","packagingCount") else None if mode=="packaging_summary" else 0 for k in spec.fields},"latestStatDate":"2026-12-22"}
    if mode=="stock_movement_count":
        return {spec.group:[],"total":0,"latestStatDate":False}
    if mode=="count_page":
        return {spec.group:[{}],("appResourceOrderTotal" if key=="resource_purchase_count" else "total"):1}
    if mode=="list_count":
        return {spec.group:[{}]}
    if mode=="rates":
        return {spec.group:[{"label":"Store","rate":0.5,"private":"hidden"}]}
    if mode=="configured":
        return {spec.group:None}
    if mode=="strings":
        return {spec.group:["IDR","CNY"]}
    if mode in ("counts","settings"):
        row={k:"1" for k in spec.fields}
        return {spec.group:row} if spec.group else row
    if mode=="daily":
        return {spec.group:[{"date":"2026-12-23","currency":"CNY","clicks":2,"private":"hidden"}],"dailyPerformanceStatInfo":{"clicks":2,"private":"hidden"}}
    if mode=="health":
        return {spec.group:{"summary":{k:1 for k in spec.fields},"shopStatList":[{"shopName":"Store","overallPerformance":"normal","private":"hidden"}]}}
    if mode=="country":
        return {spec.group:{"Indonesia":{"orderCount":2,"orderAmount":100,"private":"hidden"}},"totalOrderCount":2,"totalOrderAmount":100}
    if mode=="account_options":
        return {**{k:[{"label":"Label","value":"ID","private":"hidden"}] for k in ("supportedCountryList","supportedCurrencyList","supportedTimezoneList")},"defaultOptions":{"country":"ID","currency":"IDR","timezone":"Asia/Jakarta","private":"hidden"}}
    row={spec.fields[0]:9007199254740993,"private":"hidden","password":"hidden","accessToken":"hidden"}
    if "shopId" in spec.fields:
        row["shopId"]=account
    if spec.arg_kind in ("other_page","groups","offline"):
        row["platform"]=platform or arguments(key)["platform"]
    elif key=="shopee_returns":
        row["platform"]="shopee"
    elif spec.scope=="tiktok_one":
        row["platform"]="tiktok"
    if mode=="addresses":
        row["addressTypeAndAddressInfoMap"]={"address":"hidden"}
    return {spec.group:[] if page==2 else [row],**({"total":1} if mode=="page" else {})}

def test_native_remaining_reads(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    seen=[]
    state={"shops":"normal","warehouses":"normal","wrong_shop":False,"missing_row_shop":False}
    def handler(req):
        account=req.headers["cookie"][-1]
        params=parse_qs(req.url.query.decode() if req.method=="GET" else req.content.decode(),keep_blank_values=True)
        if req.url.path=="/api/auth/shop/getShopList" and "platform" in params and params["platform"][0] in ("shopee","tiktok"):
            if state["shops"]!="normal":
                return httpx.Response(200,json={"result":"success","shopList":[{}] if state["shops"]=="missing" else [],"total":1 if state["shops"]!="empty" else 0})
            return original.handle_request(req)
        if req.url.path=="/api/warehouse/setting/getWarehouseList":
            assert req.method=="GET" and not req.content
            warehouse={"warehouseId":"W"+account}
            data=[] if state["warehouses"]=="empty" else [warehouse,warehouse] if state["warehouses"]=="duplicate" else [warehouse]
            return httpx.Response(200,json={"result":"success","warehouseList":data})
        candidates=[(k,s) for k,s in REMAINING_READS.items() if s.path==req.url.path]
        if not candidates:
            return original.handle_request(req)
        assert len(candidates)==1
        key,spec=candidates[0]
        assert req.method==spec.method and req.url.host=="www.easyboss.com"
        page=int(params.get(spec.page_key,["1"])[0])
        provided=arguments(key,account,page)
        if spec.arg_kind in ("offline","groups","other_page"):
            provided["platform"]=params["platform"][0]
        args=REMAINING_ARGS[spec.arg_kind].model_validate(provided)
        expected=remaining_payload(key,args,[account]) or {}
        if key=="packaging_usage_summary":
            expected_params={k:[str(v) for v in val] if isinstance(val,list) else [str(val)] for k,val in expected.items()}
        else:
            expected_params={k:[str(v)] for k,v in form_fields(expected).items()}
        assert params==expected_params
        data=fixture(key,account,page,provided.get("platform"))
        if state["wrong_shop"]:
            data[spec.group][0]["shopId"]="FOREIGN"
        if state["missing_row_shop"]:
            data[spec.group][0].pop("shopId")
        seen.append((account,key))
        return httpx.Response(200,json={"result":"success",**data})
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    for account in ("A","B"):
        for key,spec in REMAINING_READS.items():
            args={"account_id":account,**arguments(key,account)}
            value=call(env.client,access,"easyboss_native_"+key,args)["structuredContent"]
            assert value["operation"]==key and "hidden" not in str(value)
            if spec.mode=="page":
                assert value["total"]==1
                second=call(env.client,access,"easyboss_native_"+key,{**args,"page":2})["structuredContent"]
                assert second["rows"]==[] and second["complete"]
    assert set(seen)=={(a,k) for a in ("A","B") for k in REMAINING_READS}
    before=len(seen)
    for key in ("warehouse_goods_sales_summary","warehouse_stock_movement_count"):
        assert call(env.client,access,"easyboss_native_"+key,{"account_id":"A","warehouse_id":"WB"})["isError"]
    for mode in ("empty","duplicate"):
        state["warehouses"]=mode
        for key in ("warehouse_goods_sales_summary","warehouse_stock_movement_count"):
            assert call(env.client,access,"easyboss_native_"+key,{"account_id":"A","warehouse_id":"WA"})["isError"]
    state["warehouses"]="normal"
    assert len(seen)==before
    name="easyboss_native_tiktok_sku_mapping"
    args={"account_id":"A","shop_id":"A"}
    n=len(seen)
    assert call(env.client,access,name,{**args,"shop_id":"B"})["isError"]
    for mode in ("partial","missing","empty"):
        state["shops"]=mode
        assert call(env.client,access,name,args)["isError"]
    assert len(seen)==n
    state["shops"]="normal"
    state["wrong_shop"]=True
    assert call(env.client,access,name,args)["isError"]
    state["wrong_shop"]=False
    state["missing_row_shop"]=True
    for key in ("shopee_ad_campaigns","shopee_flash_sales","tiktok_sku_mapping"):
        assert call(env.client,access,"easyboss_native_"+key,{"account_id":"A",**arguments(key)})["isError"]

def test_consolidated_observed_forms():
    cases=(
        ("watermark_groups","POST","/api/watermark/watermark/getWatermarkGroupList",{},{}),
        ("shopee_ad_campaigns","POST","/api/platform/shopee/ads/ads/searchProductCampaignList",{"page":2},{"campaignStatus":"","pageNo":"2","pageSize":"20","shopIds[0]":"A","shopIds[1]":"B"}),
        ("shopee_ad_counts","POST","/api/platform/shopee/ads/ads/getProductCampaignStatusCntMap",{},{"campaignStatus":"","shopIds[0]":"A","shopIds[1]":"B"}),
        ("shopee_flash_counts","POST","/api/platform/shopee/marketing/flash_sale/state_run_status",{},{"keywordType":"title","keywordContentRp":"ss","shopIds[0]":"A","shopIds[1]":"B"}),
        ("shopee_flash_extension","GET","/api/platform/shopee/marketing/flash_sale/get_auto_extension",{},{}),
        ("shopee_flash_sales","POST","/api/platform/shopee/marketing/flash_sale/search",{"page":2},{"pageNo":"2","pageSize":"20","filter[shopIds][0]":"A","filter[shopIds][1]":"B","filter[runStatus]":"","filter[keywordType]":"title","filter[keywordContentRp]":"ss"}),
    )
    for key,method,path,params,expected in cases:
        spec=REMAINING_READS[key]
        assert (spec.method,spec.path)==(method,path)
        args=REMAINING_ARGS[spec.arg_kind].model_validate(params)
        assert form_fields(remaining_payload(key,args,["A","B"]) or {})==expected
    for platform in ("daraz","akulaku","tokopediaTk","tokopedia"):
        key="other_marketplace_stores"
        spec=REMAINING_READS[key]
        args=REMAINING_ARGS[spec.arg_kind].model_validate({"platform":platform,"page":2})
        assert form_fields(remaining_payload(key,args))=={"platform":platform,"site":"","keyword":"","isCnsc":"","onlyReauthorization":"0","isAuthInvalid":"","pageNo":"2","pageSize":"20"}
    for platform in ("shopee","daraz","akulaku","tokopediaTk","tokopedia"):
        key="marketplace_shop_groups"
        spec=REMAINING_READS[key]
        args=REMAINING_ARGS[spec.arg_kind].model_validate({"platform":platform})
        assert remaining_payload(key,args)=={"platform":platform}

@pytest.mark.parametrize("key",list(REMAINING_READS))
def test_remaining_shapes(key):
    spec=REMAINING_READS[key]
    args=REMAINING_ARGS[spec.arg_kind].model_validate(arguments(key))
    data=fixture(key)
    value=output(key,data,args,[])
    assert value["operation"]==key and "hidden" not in str(value)
    with pytest.raises(BrokerError):
        output(key,{},args,[])
    if spec.scope and spec.scope!="warehouse":
        with pytest.raises(Denied):
            remaining_payload(key,args,[])
    if spec.scope=="tiktok_one":
        with pytest.raises(Denied):
            remaining_payload(key,args,["B"])
    if spec.mode in ("page","list","addresses"):
        with pytest.raises(BrokerError):
            output(key,{spec.group:[{}],"total":1},args,[])
    if spec.mode in ("goods_sales_summary","packaging_summary"):
        from copy import deepcopy
        assert value["metrics"][spec.fields[0]]==0
        for bad in (False,"-1","1.2",None):
            malformed=deepcopy(data);malformed[spec.group][spec.fields[0]]=bad
            with pytest.raises(BrokerError):
                output(key,malformed,args,[])
        malformed=deepcopy(data);malformed[spec.group][spec.fields[-1]]=True
        with pytest.raises(BrokerError):
            output(key,malformed,args,[])
        with pytest.raises(BrokerError):
            output(key,{**data,"latestStatDate":False},args,[])
        for missing in ("","--"):
            assert output(key,{**data,"latestStatDate":missing},args,[])["latest_stat_date"] is None
            nonempty=deepcopy(data);nonempty[spec.group][spec.fields[0]]="1"
            with pytest.raises(BrokerError):
                output(key,{**nonempty,"latestStatDate":missing},args,[])
    elif spec.mode=="stock_movement_count":
        assert value["total"]==0 and not value["details_available"]
        assert output(key,{spec.group:[{}],"total":1,"latestStatDate":"2026-12-22"},args,[])["total"]==1
        for bad in ({**data,"total":False},{**data,"total":1},{**data,spec.group:[1],"total":1},{**data,"latestStatDate":True}):
            with pytest.raises(BrokerError):
                output(key,bad,args,[])
    elif spec.mode in ("count_page","list_count"):
        assert not value["details_available"]
        with pytest.raises(BrokerError):
            output(key,{spec.group:[{}]*21},args,[])
        if spec.mode=="count_page":
            total_key="appResourceOrderTotal" if key=="resource_purchase_count" else "total"
            assert value["total"]==1
            for bad in (False,-1,2):
                with pytest.raises(BrokerError):
                    output(key,{spec.group:[{}],total_key:bad},args,[])
        else:
            assert value["returned_count"]==1 and not value["total_known"]
    elif spec.mode=="rates":
        assert value["rows"]==[{"label":"Store","rate":0.5}]
        for invalid in ({"label":"","rate":0.5},{"label":"Store","rate":"bad"},{"label":"Store","rate":True}):
            with pytest.raises(BrokerError):
                output(key,{spec.group:[invalid]},args,[])
    elif spec.mode=="configured":
        assert not value["configured"]
        assert output(key,{spec.group:{}},args,[])["configured"]
        with pytest.raises(BrokerError):
            output(key,{spec.group:[]},args,[])
    elif spec.mode=="strings":
        with pytest.raises(BrokerError):
            output(key,{spec.group:[""]},args,[])
    elif spec.mode=="counts":
        data[spec.group][spec.fields[0]]=-1
        with pytest.raises(BrokerError):
            output(key,data,args,[])
    elif spec.mode=="country":
        for bad in ({**data,spec.group:[]},{**data,spec.group:{"":{}}}):
            with pytest.raises(BrokerError):
                output(key,bad,args,[])
    elif spec.mode=="health":
        with pytest.raises(BrokerError):
            output(key,{spec.group:[]},args,[])
    elif spec.mode in ("page","list","addresses"):
        with pytest.raises(BrokerError):
            output(key,{spec.group:[{spec.fields[0]:False}],"total":1},args,[])
        if spec.mode=="page":
            with pytest.raises(BrokerError):
                output(key,{spec.group:[],"total":1},args,[])
        if spec.mode=="addresses":
            del data[spec.group][0]["addressTypeAndAddressInfoMap"]
            with pytest.raises(BrokerError):
                output(key,data,args,[])
        if spec.arg_kind in ("other_page","groups","offline") or key=="shopee_returns" or spec.scope=="tiktok_one":
            data[spec.group][0]["platform"]="wrong"
            with pytest.raises(BrokerError):
                output(key,data,args,[])
