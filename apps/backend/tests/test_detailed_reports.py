"""Exact UI report form replay, scoped to verified marketplace stores."""
import httpx
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import pytest
from urllib.parse import parse_qs
from seller.mcp_catalog import CATALOG,DETAIL_REPORT_KEYS
from test_mcp import mcp_env,login,call
from test_foundation import db

PATHS={CATALOG[k].path:k for k in DETAIL_REPORT_KEYS}
TOOLS=("easyboss_native_product_report","easyboss_native_sales_distribution","easyboss_native_product_sales","easyboss_native_store_report")
ARGS={"account_id":"A"}

def test_detailed_reports(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    seen=[]
    mode={"wrong":False,"bad_page":False}
    def handler(req):
        if req.url.path not in PATHS:
            return original.handle_request(req)
        key=PATHS[req.url.path]
        account=req.headers["cookie"][-1]
        assert req.method=="POST" and req.url.host=="www.easyboss.com"
        form=parse_qs(req.content.decode(),keep_blank_values=True)
        end=datetime.now(ZoneInfo("Asia/Jakarta")).date()-timedelta(days=1)
        expected={"filterDays":["7"],"gmtDateFrom":[(end-timedelta(days=6)).isoformat()],"gmtDateTo":[end.isoformat()],"shopFilterType":["shopId"],"shopIds[0]":[account]}
        if key=="report_product_status":
            assert form=={**expected,"dateType":["day"]}
            row={"dt":1,"itemCount":2,"private":"hidden"}
            data={"statItemStatusDtList":[row],"trendStatItemStatusDtList":[row],"latestStatDate":"2026-12-22"}
        elif key=="report_sales_distribution":
            assert form=={**expected,"statDimension":["spu"],"itemFilter[title]":[""],"itemFilter[titleRp]":["ss"],"itemSplitType":["shop"]}
            data={"rateList":[{"label":"A","rate":0.5,"private":"hidden"}]}
        elif key=="report_product_sales":
            assert form=={**expected,"statDimension":["spu"],"itemFilter[title]":[""],"itemFilter[titleRp]":["ss"],"pageNo":["1"],"pageSize":["20"]}
            data={"statOrderItemList":[{"shopId":"other" if mode["wrong"] else account,"platformItemId":9007199254740993,"saleCount":2,"private":"hidden"}],"total":2 if mode["bad_page"] else 1,"sumStat":{"saleCount":2}}
        else:
            assert form==expected
            data={"shopStatOrderList":[{"shopId":"other" if mode["wrong"] else account,"orderCount":2,"private":"hidden"}]}
        seen.append(key)
        return httpx.Response(200,json={"result":"success",**data})
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    for account in ("A","B"):
        for tool in TOOLS:
            result=call(env.client,access,tool,{**ARGS,"account_id":account})["structuredContent"]
            assert result["scope"]=="verified_marketplace_stores" and result["period"]=="native_last_7_days" and result["store_count"]==1 and "hidden" not in str(result)
        assert call(env.client,access,TOOLS[2],{**ARGS,"account_id":account,"platform":"shopee"})["structuredContent"]["products"][0]["platformItemId"]=="9007199254740993"
    for args in ({"date_to":"2026-12-23"},{"shop_ids":["other"]},{"platform":"manual"}):
        assert call(env.client,access,TOOLS[0],{**ARGS,**args})["isError"]
    mode["wrong"]=True
    for tool in TOOLS[2:]:
        assert call(env.client,access,tool,ARGS)["isError"]
    mode["wrong"]=False;mode["bad_page"]=True
    assert call(env.client,access,TOOLS[2],ARGS)["isError"]
    env.mode["error"]="partial-shops"
    assert call(env.client,access,TOOLS[0],ARGS)["isError"]
    env.mode["error"]="empty-shops"
    assert call(env.client,access,TOOLS[0],ARGS)["isError"]
