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
    today=datetime.now(ZoneInfo("Asia/Jakarta")).date().isoformat()
    stats={"result":"success","totalStatMap":{"currentUsage":2,"orderAmount":"20000"},
           "dtStatMap":{today:{"sellCnt":2,"buyerCnt":1}}}
    report_row={"shopeeVoucherOpOrderId":123,"platformOrderSn":"=SYNTHETIC","currency":"IDR",
                "orderAmount":"10000","discountAmount":"2000","consigneeName":"private fixture"}
    orders={"result":"success","total":1,"voucherOrderStatList":[report_row]}
    edit_state={"save":True,"enabled":"0"}
    monkeypatch.setattr(v.promotion_extension,"read_config",lambda *a:({"toggle":edit_state["enabled"]},{"toggle":edit_state["enabled"]},[],0))
    def handler(req):
        n=req.url.path.rsplit("/",1)[-1]
        if n=="getLimitInfo":return httpx.Response(200,json={"result":"success",**limits})
        if n=="getVoucherInfo":return httpx.Response(200,json={"result":"success","voucher":row})
        if n=="getVoucherStat":
            assert req.url.params.get("shopeeVoucherId")=="V" and req.url.params.get("gmtEnd")==today
            return httpx.Response(200,json=stats)
        if n=="getVoucherOrderList":
            assert req.url.params.get("shopeeVoucherId")=="V" and req.url.params.get("pageNo")=="1"
            return httpx.Response(200,json=orders)
        if n in ("addMultiShopVoucher","batchEndVoucher","batchDelVoucher","updateVoucher"):
            data=parse_qs(req.content.decode())
            writes.append((n,data))
            if n=="updateVoucher" and edit_state["save"]:
                row.update(voucherName=data["voucherName"][0],gmtLocalEnd=data["gmtLocalEnd"][0])
            return httpx.Response(200,json={"result":"success","successCount":1,"failCount":0})
        return original.handle_request(req)
    monkeypatch.setattr(e.broker,"_transport",httpx.MockTransport(handler))
    def run(name,args={}):return call(e.client,auth["access_token"],"easyboss_native_"+name,{"account_id":"A","store_id":"S",**args})
    assert run("shopee_voucher_limits")["structuredContent"]["currency"]=="IDR"
    assert run("shopee_voucher_detail",{"voucher_id":"V"})["structuredContent"]["voucher"]["shopId"]=="S"
    query={"voucher_id":"V","date_from":today,"date_to":today}
    def analytics(**kw):
        return run("shopee_voucher_analysis",{**query,**kw})
    data=analytics()["structuredContent"]
    assert data["rows"][0]["shopeeVoucherOpOrderId"]=="123"
    assert data["daily"][0]["date"]==today and data["summary"]["currentUsage"]==2
    assert "private fixture" not in str(data) and "buyerCnt" not in data["summary"]
    assert "'=SYNTHETIC" in analytics(format="csv")["structuredContent"]["csv"]
    assert analytics(date_from="2027-02-31")["isError"]
    assert analytics(date_from="2000-01-01")["isError"]
    assert analytics(voucher_id="OTHER")["isError"]
    days=stats["dtStatMap"];stats["dtStatMap"]=[]
    assert analytics()["isError"];stats["dtStatMap"]={"2000-01-01":{}}
    assert analytics()["isError"];stats["dtStatMap"]=days
    report_row["currency"]="USD";assert analytics()["isError"];report_row["currency"]="IDR"
    orders["total"]=2;assert analytics()["isError"]
    orders.update(total=0,voucherOrderStatList=[])
    assert analytics()["structuredContent"]["rows"]==[]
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
    row.update(voucherCode="ABCDABC",voucherType="1",rewardType="1",platformItemIds=[],
               gmtLocalStart=a["start_at"],gmtLocalEnd=a["end_at"],gmtLocalDisplayStart="",
               displayChannelList=[1],discountAmount=5000,minBasketPrice=20000,usageQuantity=10,percentage="",maxPrice=0)
    edit={"voucher_id":"V","new_name":"Updated Example","acknowledge_promotion":True}
    name="edit_shopee_voucher"
    assert run(name,{**edit,"acknowledge_promotion":False})["isError"]
    assert run(name,{**edit,"new_name":None})["isError"]
    assert run(name,{**edit,"new_name":" "})["isError"]
    assert run(name,{**edit,"end_at":"2027-02-31 00:00:00"})["isError"]
    assert run(name,{**edit,"end_at":a["start_at"]})["isError"]
    edit_state["enabled"]="1"
    assert run(name,edit)["isError"]
    edit_state["enabled"]="0"
    row["displayChannelList"]=[3]
    assert run(name,edit)["isError"]
    row["displayChannelList"]=[1];row["minBasketPrice"]=None
    assert run(name,edit)["isError"]
    row["minBasketPrice"]=20000
    result=execute(name,{**edit,"end_at":(now+timedelta(days=3)).strftime("%Y-%m-%d %H:%M:%S")})["structuredContent"]
    assert result["completion_verified"] and result["budget_unchanged"]
    assert writes[-1][0]=="updateVoucher" and writes[-1][1]["voucherCode"]==["ABC"]
    assert writes[-1][1]["discountAmount"]==["5000"] and writes[-1][1]["usageQuantity"]==["10"]
    row.update(rewardType="2",percentage=10,maxPrice=5000,discountAmount="")
    assert execute(name,{**edit,"new_name":"Percent Example"})["structuredContent"]["completion_verified"]
    edit_state["save"]=False
    assert execute(name,{**edit,"new_name":"Not Saved"})["isError"]
    with raises(BrokerError):v.verify_edit(None,[],None,{},None,None,{"failCount":1})
    from seller.easyboss import Denied
    with raises(Denied):v.voucher_time("2027-1-1 00:00:00")
