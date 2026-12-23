"""Exact native Real-Time Data GET queries; no mutations or raw provider objects."""
import httpx
import pytest
from seller.easyboss import BrokerError
from seller.mcp_catalog import CATALOG,RealTimeDay,Empty
from seller.mcp_read import output
from test_mcp import mcp_env,login,call
from test_foundation import db

PATHS={CATALOG[k].path:k for k in ("realtime_order_summary","realtime_hourly_sales","realtime_platform_ranking")}

def test_realtime_native_reads(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    seen=[]
    def handler(req):
        if req.url.path not in PATHS:
            return original.handle_request(req)
        assert req.method=="GET" and req.url.host=="www.easyboss.com" and not req.content
        p=dict(req.url.params)
        assert p.pop("isExcludeMarketingOrder")=="0"
        key=PATHS[req.url.path]
        account=req.headers["cookie"][-1]
        seen.append((account,key,p))
        if key=="realtime_order_summary":
            assert p in ({"statDay":"today"},{"statDay":"yesterday"})
            data={"data":{"orderCount":{"today":1,"yesterday":2,"private":"hidden"},"accountCurrencyOrderAmount":{"today":100},"profitRate":{"today":"1%"},"unknown":{"today":99}}}
        elif key=="realtime_hourly_sales":
            assert p=={"statDay":"today"}
            data={"dtHourStatDataList":[{"dtHour":"00","saleAmount":2,"totalSaleAmount":2,"secret":"hidden"}],"goodsSkuStatDataList":[{"unknown":"hidden"}]}
        else:
            assert p=={"dateType":"day"}
            data={"dataList":[{"platform":"shopee","platformName":"Shop "+account,"accountCurrencyPayOrderAmount":100,"orderAmountTrendData":[{"label":"2026-12-24","value":100,"private":"hidden"}]}]}
        return httpx.Response(200,json={"result":"success",**data})
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    for account in ("A","B"):
        for day in ("today","yesterday"):
            data=call(env.client,access,"easyboss_native_realtime_orders",{"account_id":account,"day":day})["structuredContent"]
            assert data["day"]==day and data["metrics"]["orderCount"]=={"today":1,"yesterday":2}
            assert not data["exclude_marketing_orders"] and "unknown" not in str(data)
        data=call(env.client,access,"easyboss_native_hourly_sales",{"account_id":account})["structuredContent"]
        assert data["hours"]==[{"dtHour":"00","saleAmount":2,"totalSaleAmount":2}] and not data["sku_breakdown_available"]
        data=call(env.client,access,"easyboss_native_platform_ranking",{"account_id":account})["structuredContent"]
        assert data["platforms"]==[{"platform":"shopee","platformName":"Shop "+account,"accountCurrencyPayOrderAmount":100,"orderAmountTrendData":[{"label":"2026-12-24","value":100}]}]
    assert len(seen)==8
    assert call(env.client,access,"easyboss_native_realtime_orders",{"account_id":"A","day":"lastweek"})["isError"]
    assert call(env.client,access,"easyboss_native_hourly_sales",{"account_id":"A","exclude_marketing_orders":True})["isError"]
    assert len(seen)==8

def test_realtime_report_rejects_unknown_shape():
    for data in ({},{"data":[]},{"data":{"orderCount":{"today":1}}},{"data":{"orderCount":0,"accountCurrencyOrderAmount":{}}}):
        with pytest.raises(BrokerError):
            output("realtime_order_summary",data,RealTimeDay(),[])
    for key,data in (("realtime_hourly_sales",{"dtHourStatDataList":{}}),
                     ("realtime_platform_ranking",{"dataList":[{"platform":"shopee","orderAmountTrendData":{}}]})):
        with pytest.raises(BrokerError):
            output(key,data,Empty(),[])
