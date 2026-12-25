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
    mode={"wrong":False,"bad_page":False,"days":7}
    def handler(req):
        if req.url.path not in PATHS:
            return original.handle_request(req)
        key=PATHS[req.url.path]
        account=req.headers["cookie"][-1]
        assert req.method=="POST" and req.url.host=="www.easyboss.com"
        form=parse_qs(req.content.decode(),keep_blank_values=True)
        end=datetime.now(ZoneInfo("Asia/Jakarta")).date()-timedelta(days=1)
        days=mode["days"]
        expected={"filterDays":[str(days)],"gmtDateFrom":[mode["from"] if days==0 else (end-timedelta(days=days-1)).isoformat()],
                  "gmtDateTo":[mode["to"] if days==0 else end.isoformat()],"shopFilterType":["shopId"],"shopIds[0]":[account]}
        if key=="report_product_status":
            assert form=={**expected,"dateType":["day"]}
            row={"dt":1,"itemCount":2,"private":"hidden"}
            data={"statItemStatusDtList":[row],"trendStatItemStatusDtList":[row],"latestStatDate":"2026-12-22"}
        elif key=="report_sales_distribution":
            assert form=={**expected,"statDimension":["spu"],"itemFilter[title]":[""],"itemFilter[titleRp]":["ss"],"itemSplitType":["shop"]}
            data={"rateList":[{"label":"A","rate":0.5,"private":"hidden"}]}
        elif key=="report_product_sales":
            assert form=={**expected,"statDimension":["spu"],"itemFilter[title]":[""],"itemFilter[titleRp]":["ss"],"pageNo":["1"],"pageSize":["20"]}
            data={"statOrderItemList":[{"shopId":"other" if mode["wrong"] else account,"platformItemId":9007199254740993,"saleCount":2,"title":"=SYNTHETIC","private":"hidden"}],"total":2 if mode["bad_page"] else 1,"sumStat":{"saleCount":2}}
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
    for days in (1,30):
        mode["days"]=days
        for tool in TOOLS:
            report=call(env.client,access,tool,{**ARGS,"days":days,"platform":"shopee","store_id":"A","format":"csv"})["structuredContent"]
            assert report["period"]==f"native_last_{days}_days" and report["store_id"]=="A"
            assert report["row_count"]==1 and "hidden" not in report["csv"] and report["columns"]
            if tool==TOOLS[2]:
                assert "'=SYNTHETIC" in report["csv"] and "9007199254740993" in report["csv"]
    yesterday=datetime.now(ZoneInfo("Asia/Jakarta")).date()-timedelta(days=1)
    mode.update(days=0,**{"from":str(yesterday-timedelta(days=2)),"to":str(yesterday)})
    custom={"days":0,"date_from":mode["from"],"date_to":mode["to"]}
    report=call(env.client,access,TOOLS[0],{**ARGS,**custom})["structuredContent"]
    assert report["period"]=="native_custom" and report["date_from"]==custom["date_from"]
    for invalid in ({"days":0},{"days":0,"date_from":"2027-02-31","date_to":"2027-02-31"},
                    {**custom,"date_from":"2000-01-01"},{"store_id":"A"},{"platform":"shopee","store_id":"other"}):
        assert call(env.client,access,TOOLS[0],{**ARGS,**invalid})["isError"]
    mode["days"]=7
    mode["wrong"]=True
    for tool in TOOLS[2:]:
        assert call(env.client,access,tool,ARGS)["isError"]
    mode["wrong"]=False;mode["bad_page"]=True
    assert call(env.client,access,TOOLS[2],ARGS)["isError"]
    env.mode["error"]="partial-shops"
    assert call(env.client,access,TOOLS[0],ARGS)["isError"]
    env.mode["error"]="empty-shops"
    assert call(env.client,access,TOOLS[0],ARGS)["isError"]
