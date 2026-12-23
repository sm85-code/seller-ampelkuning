"""Official UI wire bindings with synthetic responses, including account isolation."""
from urllib.parse import parse_qs
import httpx
import pytest
from seller.easyboss import BrokerError, Denied
from seller.mcp_catalog import Empty, WarehouseGoods, ShopCategoryPage
from seller.mcp_read import output
from seller.product_marketing_reads import PRODUCT_READS, product_payload
from test_mcp import mcp_env, login, call
from test_foundation import db

def args_for(key,page=1,account="A"):
    spec=PRODUCT_READS[key]
    if spec.shop_filter=="shopId":
        return ShopCategoryPage(page=page,shop_id=account)
    return WarehouseGoods(page=page) if spec.mode=="page" else Empty()

def fixture(key,account="A"):
    spec=PRODUCT_READS[key]
    if spec.mode=="options":
        return {f:{"trueValue":"1","falseValue":"0","private":"hidden"} for f in spec.fields}
    if spec.mode in ("settings","counts","toggle","bool"):
        value={f:True if spec.mode=="bool" else 1 if spec.mode=="counts" else "1" for f in spec.fields}
        return {spec.group:value} if spec.group else value
    if spec.mode=="tasks":
        return {"itemMoveTaskIds":["task"],"itemMoveTaskProgressInfoList":[{}]}
    if spec.mode=="presence":
        return {spec.group:{"private":"hidden"}}
    if spec.mode=="mapcounts":
        return {spec.group:{"shopee":[{"private":"hidden"}]}}
    row={spec.fields[0]:9007199254740993,"private":"hidden","accessToken":"hidden"}
    if "shopId" in spec.fields:
        row["shopId"]=account
    if spec.row_platform:
        row["platform"]=spec.row_platform
    data={spec.group:[row]}
    if spec.mode=="page":
        data[spec.total_key]=1
    return data

def test_native_product_marketing_reads(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    state={"shops":"normal","wrong_row":False}
    seen=[]
    def handler(req):
        account=req.headers["cookie"][-1]
        if req.url.path=="/api/auth/shop/getShopList" and state["shops"]!="normal":
            data={"result":"success","shopList":[],"total":0}
            if state["shops"]=="partial":
                data["total"]=1
            if state["shops"]=="missing_id":
                data.update(shopList=[{}],total=1)
            return httpx.Response(200,json=data)
        candidates=[(k,s) for k,s in PRODUCT_READS.items() if s.path==req.url.path]
        if not candidates:
            return original.handle_request(req)
        assert req.url.host=="www.easyboss.com"
        params=parse_qs(req.url.query.decode() if req.method=="GET" else req.content.decode(),keep_blank_values=True)
        candidates=[(k,s) for k,s in candidates if all(params.get(f)==[str(v)] for f,v in s.params)]
        if not candidates and req.url.path=="/api/auth/shop/getShopList":
            # Existing verified-store lookup for other marketplace-bound tools.
            assert params.get("platform") in (["shopee"],["tiktok"],["lazada"]) and params.get("pageSize")==["1000"]
            return original.handle_request(req)
        if "erpPromotionType" in params:
            candidates=[(k,s) for k,s in candidates if "erpPromotionType" in dict(s.params)]
        assert len(candidates)==1
        key,spec=candidates[0]
        assert req.method==spec.method
        page=int(params.get("pageNo",["1"])[0])
        args=args_for(key,page,account)
        expected=product_payload(key,args,[account]) or {}
        exact={}
        for k,v in expected.items():
            if isinstance(v,list) and spec.method=="POST":
                exact.update({f"{k}[{i}]":[str(x)] for i,x in enumerate(v)})
            else:
                exact[k]=[str(x) for x in v] if isinstance(v,list) else [str(v)]
        assert params==exact
        seen.append((account,key))
        data=fixture(key,account)
        if spec.mode=="page" and page==2:
            data[spec.group]=[]
        if state["wrong_row"]:
            data[spec.group][0]["shopId"]="UNVERIFIED"
        return httpx.Response(200,json={"result":"success",**data})
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    for account in ("A","B"):
        for key,spec in PRODUCT_READS.items():
            args={"account_id":account}
            if spec.shop_filter=="shopId":
                args["shop_id"]=account
            value=call(env.client,access,"easyboss_native_"+key,args)["structuredContent"]
            assert value["operation"]==key and "hidden" not in str(value)
            if spec.mode=="page":
                assert value["total"]==1 and value["page"]==1
                empty=call(env.client,access,"easyboss_native_"+key,{**args,"page":2})["structuredContent"]
                assert empty["rows"]==[] and empty["complete"] and empty["total"]==1
    assert set(seen)=={(a,k) for a in ("A","B") for k in PRODUCT_READS}
    category="easyboss_native_shop_categories_shopee"
    args={"account_id":"A","shop_id":"A"}
    n=len(seen)
    assert call(env.client,access,category,{**args,"shop_id":"B"})["isError"]
    assert call(env.client,access,category,{**args,"page_size":50})["isError"]
    for mode in ("partial","missing_id","empty"):
        state["shops"]=mode
        assert call(env.client,access,category,args)["isError"]
    assert len(seen)==n
    state["shops"]="normal"
    state["wrong_row"]=True
    assert call(env.client,access,category,args)["isError"]

@pytest.mark.parametrize("key",list(PRODUCT_READS))
def test_shape_and_projection(key):
    spec=PRODUCT_READS[key]
    args=args_for(key)
    data=fixture(key)
    value=output(key,data,args,[])
    assert value["operation"]==key and "hidden" not in str(value)
    if spec.shop_filter:
        with pytest.raises(Denied):
            product_payload(key,args,[])
    if spec.mode=="options":
        for bad in ({},{**data,spec.fields[0]:{"trueValue":True,"falseValue":"0"}}):
            with pytest.raises(BrokerError):output(key,bad,args,[])
    elif spec.mode in ("settings","counts","toggle","bool"):
        with pytest.raises(BrokerError):output(key,{},args,[])
        values=data[spec.group] if spec.group else data
        if spec.mode=="counts":
            values[spec.fields[0]]="2"
            assert output(key,data,args,[])["values"][spec.fields[0]]==2
            for bad in (True,-1,"bad"):
                values[spec.fields[0]]=bad
                with pytest.raises(BrokerError):output(key,data,args,[])
        elif spec.mode in ("toggle","bool"):
            values[spec.fields[0]]=42
            with pytest.raises(BrokerError):output(key,data,args,[])
    elif spec.mode=="tasks":
        assert value["task_count"]==1 and value["progress_record_count"]==1
        with pytest.raises(BrokerError):output(key,{},args,[])
    elif spec.mode in ("presence","mapcounts"):
        with pytest.raises(BrokerError):output(key,{spec.group:[]},args,[])
        if spec.mode=="mapcounts":
            with pytest.raises(BrokerError):output(key,{spec.group:{"shopee":False}},args,[])
    else:
        with pytest.raises(BrokerError):output(key,{spec.group:[{}],spec.total_key:1},args,[])
        empty={spec.group:[],spec.total_key:0}
        assert output(key,empty,args,[])["rows"]==[]
        if spec.mode=="page":
            with pytest.raises(BrokerError):output(key,{spec.group:[],spec.total_key:1},args,[])
            with pytest.raises(BrokerError):output(key,{spec.group:[],spec.total_key:False},args,[])


def test_pr49_exact_observed_forms_and_projection():
    cases = {
        "watermark_groups": ("POST", "/api/watermark/watermark/getWatermarkGroupList", {}),
        "ad_campaigns_shopee": ("POST", "/api/platform/shopee/ads/ads/searchProductCampaignList", {"campaignStatus":"", "pageNo":2, "pageSize":20, "shopIds":["A","B"]}),
        "ad_campaign_counts_shopee": ("POST", "/api/platform/shopee/ads/ads/getProductCampaignStatusCntMap", {"campaignStatus":"", "shopIds":["A","B"]}),
        "flash_sale_counts_shopee": ("POST", "/api/platform/shopee/marketing/flash_sale/state_run_status", {"keywordType":"title", "keywordContentRp":"ss", "shopIds":["A","B"]}),
        "flash_sale_extension_shopee": ("GET", "/api/platform/shopee/marketing/flash_sale/get_auto_extension", None),
    }
    for key, (method,path,payload) in cases.items():
        spec=PRODUCT_READS[key]
        assert (spec.method,spec.path)==(method,path)
        assert product_payload(key,args_for(key,page=2),["A","B"])==payload
    row={"shopeeAdsProductCampaignId":9007199254740993,"shopId":"A","adName":"Synthetic","expense":"100","broadRoi":"2","accessToken":"private","customerName":"private"}
    projected=output("ad_campaigns_shopee",{"promotionList":[row],"total":1},args_for("ad_campaigns_shopee"),[])["rows"][0]
    assert projected=={"shopeeAdsProductCampaignId":"9007199254740993","shopId":"A","adName":"Synthetic","expense":"100","broadRoi":"2"}


def test_pr50_observed_auth_and_nested_flash_forms():
    from seller.product_marketing_reads import OTHER_AUTH_PLATFORMS
    from seller.shipping_contract import form_fields
    for platform in OTHER_AUTH_PLATFORMS:
        key=f"authorized_stores_{platform}"
        spec=PRODUCT_READS[key]
        assert (spec.method,spec.path)==("POST","/api/auth/shop/getShopList")
        assert product_payload(key,args_for(key,page=2))=={"platform":platform,"site":"","keyword":"","isCnsc":"","onlyReauthorization":"0","isAuthInvalid":"","pageNo":2,"pageSize":20}
        value=fixture(key);value["shopList"][0]["platform"]="foreign"
        with pytest.raises(BrokerError):output(key,value,args_for(key),[])
    for platform in (*OTHER_AUTH_PLATFORMS,"shopee"):
        key=f"store_groups_{platform}"
        spec=PRODUCT_READS[key]
        assert (spec.method,spec.path)==("GET","/api/auth/account/getShopGroupList")
        assert product_payload(key,args_for(key))=={"platform":platform}
        value=fixture(key);value["shopGroupList"][0]["platform"]="foreign"
        with pytest.raises(BrokerError):output(key,value,args_for(key),[])
    key="flash_sales_shopee"
    spec=PRODUCT_READS[key]
    assert (spec.method,spec.path)==("POST","/api/platform/shopee/marketing/flash_sale/search")
    assert form_fields(product_payload(key,args_for(key,page=2),["A","B"]))=={"pageNo":"2","pageSize":"20","filter[shopIds][0]":"A","filter[shopIds][1]":"B","filter[runStatus]":"","filter[keywordType]":"title","filter[keywordContentRp]":"ss"}
