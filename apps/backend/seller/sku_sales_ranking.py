"""Native marketplace SKU sales ranking, read-only and paginated."""
import csv
from datetime import date,datetime,timedelta
from decimal import Decimal,InvalidOperation
from io import StringIO
from zoneinfo import ZoneInfo
from seller.easyboss import BrokerError,Denied
from seller.mcp_read import xhr,request_json,rows,project,string_ids,page_info,safe_value
from seller.order_export import csv_cell

TOOL="easyboss_native_sku_sales_ranking"
METRICS={"units":"saleCount","sales_amount":"accountCurrencySaleAmount","paid_orders":"payOrderCount"}
FIELDS=("shopId","shopName","platform","platformItemId","platformSkuId","platformOuterSkuId","title","skuSubName",
        "saleCount","payOrderCount","accountCurrencyDiscountedPrice","accountCurrencySaleAmount",
        "refundOrderCount","refundItemCount","accountCurrencyRefundOrderAmount")
IDS=("shopId","platformItemId","platformSkuId","platformOuterSkuId")

def metric(row,field):
    try:
        value=Decimal(str(row[field]))
        if not value.is_finite() or value<0:
            raise ValueError()
        return value
    except (KeyError,ValueError,InvalidOperation):
        raise BrokerError("Nilai ranking SKU tidak tersedia atau tidak valid") from None

def ranking(b,c,a):
    stores=xhr(b,c,"stores",{"platform":a.platform})
    ids=[str(s["shopId"]) for s in stores["stores"] if s.get("shopId") and s.get("platform")==a.platform]
    if not stores["complete"] or len(ids)!=len(stores["stores"]) or len(set(ids))!=len(ids) or not ids:
        raise Denied("Daftar toko belum terverifikasi")
    if a.store_id:
        if a.store_id not in ids:
            raise Denied("Toko di luar akun atau marketplace")
        ids=[a.store_id]
    if a.days==0:
        start,end=date.fromisoformat(a.date_from),date.fromisoformat(a.date_to)
    else:
        end=datetime.now(ZoneInfo("Asia/Jakarta")).date()-timedelta(days=1)
        start=end-timedelta(days=a.days-1)
    sort=METRICS[a.metric]
    params={"filterDays":str(a.days),"gmtDateFrom":start.isoformat(),"gmtDateTo":end.isoformat(),
            "shopFilterType":"shopId","shopIds":ids,"statDimension":"sku",
            "itemFilter":{"title":"","titleRp":"ss"},"pageNo":a.page,"pageSize":a.page_size,
            "orderBy":sort+"Desc"}
    raw=request_json(b,c,"POST","/api/stat/order/getStatOrderSkuList",params)
    if raw.get("result") not in (True,"success") or raw.get("errors"):
        raise BrokerError("Statistik SKU ditolak EasyBoss")
    seen=set()
    output=[]
    last=None
    secrets=[x["value"] for x in c]
    for row in rows(raw,"statOrderSkuList"):
        value=string_ids(project(row,FIELDS,secrets),IDS)
        key=tuple(value.get(k) for k in ("shopId","platformItemId","platformSkuId"))
        if key[0] not in ids or not key[1] or not key[2] or key in seen or value.get("platform",a.platform)!=a.platform:
            raise BrokerError("Identitas SKU laporan tidak cocok")
        number=metric(value,sort)
        if last is not None and number>last:
            raise BrokerError("Urutan ranking native tidak sesuai")
        last=number
        seen.add(key)
        output.append({"position":(a.page-1)*a.page_size+len(output)+1,**value})
    total=raw.get("total")
    if type(total) is not int or total<0 or len(output)!=min(a.page_size,max(0,total-(a.page-1)*a.page_size)):
        raise BrokerError("Pagination ranking SKU berubah")
    result={"platform":a.platform,"store_id":a.store_id or None,"metric":a.metric,"date_from":start.isoformat(),
            "date_to":end.isoformat(),"latest_stat_date":safe_value(raw.get("latestStatDate"),secrets),
            "source":"native_sku_sales","total":total,"row_unit":"marketplace_sku_per_store",
            "ranking_scope":"selected_marketplace_and_stores","missing_amounts_not_assumed_zero":True,**page_info(total,a)}
    if a.format=="csv":
        stream=StringIO()
        columns=("position",*FIELDS)
        writer=csv.writer(stream)
        writer.writerow(columns)
        writer.writerows([csv_cell(r.get(k)) for k in columns] for r in output)
        result.update(csv=stream.getvalue(),columns=list(columns))
    else:
        result["rows"]=output
    return result
