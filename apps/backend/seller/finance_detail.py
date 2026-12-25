"""Native order profit / settlement lines; read-only and explicit field projection."""
from datetime import date,datetime,timedelta
from io import StringIO
import csv
from seller.easyboss import BrokerError,Denied
from seller.mcp_catalog import Reports,payload
from seller.mcp_read import request_json,xhr,rows,project,string_ids,page_info
from seller.order_period import native_bounds
from seller.order_export import csv_cell

TOOL="easyboss_native_finance_detail"
FIELDS=("platformOrderSn","opOrderId","shopId","platform","platformShopName","siteName","gmtOrderStart",
        "gmtSettlement","settStatus","paymentType","exchangedOrderAmount","exchangedPayAmount",
        "exchangedEscrowAmount","exchangedSettlementAmount","exchangedRefundAmount","exchangedGoodsCostAmount",
        "exchangedCommissionFee","exchangedPaymentFee","exchangedServiceFee","exchangedActualShippingCost",
        "exchangedOrderProfit","orderCostProfitRate","adCost","marketingCost","otherCost","packagingCost","forwarderFreight")
IDS=("platformOrderSn","opOrderId","shopId")

def detail(b,c,a):
    result=xhr(b,c,"stores",{"platform":a.platform})
    ids=[str(s["shopId"]) for s in result["stores"] if s.get("shopId") and s.get("platform")==a.platform]
    if not result["complete"] or len(ids)!=len(result["stores"]) or len(set(ids))!=len(ids) or not ids:
        raise Denied("Daftar toko belum terverifikasi")
    if a.store_id:
        if a.store_id not in ids:
            raise Denied("Toko di luar akun atau marketplace")
        ids=[a.store_id]
    report=Reports(platform=a.platform,date_from=a.date_from,date_to=a.date_to,basis=a.basis)
    bounds=native_bounds(date.fromisoformat(a.date_from),date.fromisoformat(a.date_to))
    params={**payload("reports",report),"shopIds":ids,"page":a.page,"pageSize":a.page_size}
    response=request_json(b,c,"POST","/api/order/bill/searchOrderList",params)
    if response.get("result") not in (True,"success") or response.get("errors"):
        raise BrokerError("Rincian keuangan ditolak EasyBoss")
    out=[]
    seen=set()
    for raw in rows(response,"orderProfitInfoList"):
        r=string_ids(project(raw,FIELDS,[x["value"] for x in c]),IDS)
        k=(r.get("shopId"),r.get("platformOrderSn"))
        if k[0] not in ids or not k[1] or k in seen or r.get("platform",a.platform)!=a.platform:
            raise BrokerError("Identitas pesanan laporan tidak cocok")
        seen.add(k)
        try:
            stamp=datetime.strptime(r.get("gmtOrderStart" if a.basis=="start" else "gmtSettlement"),"%Y-%m-%d %H:%M:%S")
            if not bounds[0]<=stamp<bounds[1]:
                raise ValueError()
            for f in ("gmtOrderStart","gmtSettlement"):
                if r.get(f):
                    r[f]=(datetime.strptime(r[f],"%Y-%m-%d %H:%M:%S")-timedelta(hours=1)).isoformat(sep=" ")
        except (TypeError,ValueError):
            raise BrokerError("Tanggal laporan tidak sesuai rentang atau skema berubah") from None
        out.append(r)
    total=response.get("total")
    if type(total) is not int or total<0 or len(out)!=min(a.page_size,max(0,total-(a.page-1)*a.page_size)):
        raise BrokerError("Pagination rincian keuangan berubah")
    result={"platform":a.platform,"store_id":a.store_id or None,"currency":"IDR","basis":a.basis,
            "date_from":a.date_from,"date_to":a.date_to,"timezone":"Asia/Jakarta","row_unit":"order",
            "total":total,"source":"native_profit_info","missing_amounts_not_assumed_zero":True,**page_info(total,a)}
    if a.format=="csv":
        stream=StringIO()
        writer=csv.writer(stream)
        writer.writerow(FIELDS)
        writer.writerows([csv_cell(r.get(k)) for k in FIELDS] for r in out)
        result.update(csv=stream.getvalue(),columns=list(FIELDS))
    else:
        result["rows"]=out
    return result
