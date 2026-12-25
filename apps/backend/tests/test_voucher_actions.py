"""Mock native voucher requests only."""
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from urllib.parse import parse_qs
import httpx
from seller import voucher_actions as v
from test_mcp import mcp_env,login,call
from test_foundation import db

def test_voucher_operations(mcp_env,monkeypatch):
    e=mcp_env;_,auth=login(e.client)
    original=e.broker._transport
    monkeypatch.setattr(v,"shop",lambda *a:{"site":"ID"})
    limit={"minLimit":0,"maxLimit":1000000,"maxLimitWarnPercent":60}
    limits={k:{"ID":limit} for k in ("siteAndDiscountAmountLimitMap","siteAndMinBasketPriceLimitMap","siteAndPercentageLimitMap","siteAndMaxPriceLimitMap")}
    limits["usageQuantityLimit"]=limit
    row={"shopeeVoucherId":"V","shopId":"S","site":"ID","status":"success","activeStatus":"ongoing","voucherName":"Example"}
    writes=[]
    def handler(req):
        n=req.url.path.rsplit("/",1)[-1]
        if n=="getLimitInfo":return httpx.Response(200,json={"result":"success",**limits})
        if n=="getVoucherInfo":return httpx.Response(200,json={"result":"success","voucher":row})
        if n in ("addMultiShopVoucher","batchEndVoucher","batchDelVoucher"):
            writes.append((n,parse_qs(req.content.decode())))
            return httpx.Response(200,json={"result":"success","successCount":1,"failCount":0})
        return original.handle_request(req)
    monkeypatch.setattr(e.broker,"_transport",httpx.MockTransport(handler))
    def run(name,args={}):return call(e.client,auth["access_token"],"easyboss_native_"+name,{"account_id":"A","store_id":"S",**args})
    assert run("shopee_voucher_limits")["structuredContent"]["currency"]=="IDR"
    assert run("shopee_voucher_detail",{"voucher_id":"V"})["structuredContent"]["voucher"]["shopId"]=="S"
    now=datetime.now(ZoneInfo("Asia/Jakarta"))
    a={"name":"Example","code":"ABC","start_at":(now+timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"),"end_at":(now+timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S"),"discount_amount":5000,"min_basket":20000,"quantity":10,"acknowledge_promotion":True}
    def execute(n,a):
        preview=run(n,a)["structuredContent"];assert not preview["upstream_dispatched"]
        return run(n,{**a,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]})
    assert run("create_shopee_voucher",{**a,"acknowledge_promotion":False})["isError"]
    assert run("create_shopee_voucher",{**a,"start_at":"2027-02-31 00:00:00"})["isError"]
    assert execute("create_shopee_voucher",a)["structuredContent"]["dispatch_status"]=="accepted"
    b={"voucher_id":"V","operation":"stop","acknowledge_promotion":True}
    assert execute("change_shopee_voucher",b)["structuredContent"]["dispatch_status"]=="accepted"
    row["activeStatus"]="uncoming";b["operation"]="delete"
    assert execute("change_shopee_voucher",b)["structuredContent"]["dispatch_status"]=="accepted"
    assert [x[0] for x in writes]==["addMultiShopVoucher","batchEndVoucher","batchDelVoucher"]
    percent={k:v for k,v in a.items() if k!="discount_amount"}
    percent.update(percentage=10,max_price=5000)
    assert run("create_shopee_percentage_voucher",{**percent,"percentage":61})["isError"]
    assert run("create_shopee_percentage_voucher",{**percent,"max_price":1000})["isError"]
    preview=run("create_shopee_percentage_voucher",percent)["structuredContent"]
    assert preview["target"]["maximum_discount_budget"]==50000
    assert execute("create_shopee_percentage_voucher",percent)["structuredContent"]["dispatch_status"]=="accepted"
    assert writes[-1][0]=="addMultiShopVoucher" and writes[-1][1]["rewardType"]==["2"]
    assert writes[-1][1]["percentage"]==["10"] and writes[-1][1]["maxPrice"]==["5000"]
    assert run("create_shopee_voucher",{**a,"discount_amount":1000001})["isError"]
    from pytest import raises
    from seller.easyboss import BrokerError
    with raises(BrokerError):v.check_response({"successCount":0})
