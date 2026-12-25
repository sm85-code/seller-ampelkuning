"""Contract-focused finance report tests without live transaction changes."""
from seller import finance_detail as f
from test_mcp import mcp_env,login,call
from test_foundation import db

def test_finance_detail(mcp_env,monkeypatch):
    e=mcp_env;_,auth=login(e.client)
    shops={"complete":True,"stores":[{"shopId":"S","platform":"shopee"}]}
    monkeypatch.setattr(f,"xhr",lambda *a:shops)
    row={"shopId":"S","platformOrderSn":123,"platform":"shopee","gmtOrderStart":"2026-12-25 01:00:00",
         "gmtSettlement":"2026-12-25 12:00:00","exchangedOrderProfit":"123.25","consigneeName":"private"}
    source={"result":"success","total":1,"orderProfitInfoList":[row]}
    seen=[]
    def request(b,c,m,p,data):
        seen.append((m,p,data))
        return source
    monkeypatch.setattr(f,"request_json",request)
    def run(**kw):
        return call(e.client,auth["access_token"],f.TOOL,{"account_id":"A","platform":"shopee","date_from":"2026-12-25","date_to":"2026-12-25",**kw})
    a=run()["structuredContent"]
    assert a["rows"][0]["platformOrderSn"]=="123" and a["rows"][0]["gmtOrderStart"]=="2026-12-25 00:00:00"
    assert a["rows"][0]["exchangedOrderProfit"]=="123.25" and "private" not in str(a)
    assert "exchangedGoodsCostAmount" not in a["rows"][0]
    assert seen[-1][1]=="/api/order/bill/searchOrderList" and seen[-1][2]["shopIds"]==["S"]
    a=run(basis="settlement",store_id="S",format="csv")["structuredContent"]
    assert "123.25" in a["csv"] and "private" not in a["csv"] and seen[-1][2]["orderGmtType"]=="settlement"
    assert run(store_id="X")["isError"]
    shops["complete"]=False
    assert run()["isError"]
    shops["complete"]=True
    source["result"]="fail"
    assert run()["isError"]
    source["result"]="success"
    row["shopId"]="X"
    assert run()["isError"]
    row["shopId"]="S";row["gmtSettlement"]="2026-12-24 12:00:00"
    assert run(basis="settlement")["isError"]
    source["total"]=2
    assert run()["isError"]


def test_sku_ranking(mcp_env,monkeypatch):
    from seller import sku_sales_ranking as sku
    e=mcp_env;_,auth=login(e.client)
    shops={"complete":True,"stores":[{"shopId":"S","platform":"shopee"}]}
    monkeypatch.setattr(sku,"xhr",lambda *a:shops)
    row={"shopId":"S","platformItemId":1,"platformSkuId":2,"platform":"shopee","saleCount":5,
         "accountCurrencySaleAmount":"20000","payOrderCount":3,"title":"=SYNTHETIC","private":"ignored"}
    source={"result":"success","total":2,"statOrderSkuList":[row,{**row,"platformSkuId":3,"saleCount":4}]}
    seen=[]
    def request(b,c,m,p,data):
        seen.append((m,p,data))
        return source
    monkeypatch.setattr(sku,"request_json",request)
    def run(**kw):
        return call(e.client,auth["access_token"],sku.TOOL,{"account_id":"A","platform":"shopee",**kw})
    a=run()["structuredContent"]
    assert a["rows"][0]["platformSkuId"]=="2" and a["rows"][1]["position"]==2
    assert "ignored" not in str(a) and seen[-1][1].endswith("getStatOrderSkuList")
    assert seen[-1][2]["orderBy"]=="saleCountDesc"
    a=run(days=30,metric="sales_amount",store_id="S",format="csv")["structuredContent"]
    assert "'=SYNTHETIC" in a["csv"] and seen[-1][2]["filterDays"]=="30"
    assert seen[-1][2]["orderBy"]=="accountCurrencySaleAmountDesc"
    assert run(metric="paid_orders")["structuredContent"]["metric"]=="paid_orders"
    from datetime import datetime,timedelta
    from zoneinfo import ZoneInfo
    yesterday=datetime.now(ZoneInfo("Asia/Jakarta")).date()-timedelta(days=1)
    start=(yesterday-timedelta(days=5)).isoformat()
    end=yesterday.isoformat()
    single=run(days=1)["structuredContent"]
    assert single["date_from"]==single["date_to"]==end and seen[-1][2]["filterDays"]=="1"
    custom=run(days=0,date_from=start,date_to=end,format="csv")["structuredContent"]
    assert custom["date_from"]==start and custom["date_to"]==end and "csv" in custom
    assert seen[-1][2]["filterDays"]=="0" and seen[-1][2]["gmtDateFrom"]==start and seen[-1][2]["gmtDateTo"]==end
    for invalid in ({"days":0},{"days":0,"date_from":"2000-01-01","date_to":end},{"days":0,"date_from":end,"date_to":start},
                    {"days":7,"date_from":start,"date_to":end},{"platform":"all"}):
        assert run(**invalid)["isError"]
    assert run(store_id="X")["isError"]
    shops["complete"]=False
    assert run()["isError"]
    shops["complete"]=True
    source["result"]="fail"
    assert run()["isError"]
    source["result"]="success"
    row["shopId"]="X"
    assert run()["isError"]
    row["shopId"]="S";row["saleCount"]=1
    assert run()["isError"]
    row["saleCount"]=None
    assert run()["isError"]
    row["saleCount"]=-1
    assert run()["isError"]
    row["saleCount"]=5
    source["total"]=3
    assert run()["isError"]
