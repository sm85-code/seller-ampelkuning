"""Read-only, paginated order export using the verified Seller date filter."""
import csv
from io import StringIO
from datetime import date,datetime,timedelta
from seller.easyboss import Denied
from seller.mcp_read import xhr,project,string_ids
from seller.order_period import read_period,period_range

TOOL="easyboss_native_export_orders"
FIELDS=("platform","shopId","platformOrderSn","opOrderPackageId","order_status","platformOrderStatus",
        "gmtOrderStart","orderAmount","currency","itemQuantity","logisticsCompany")
IDS=("shopId","platformOrderSn","opOrderPackageId")

def csv_cell(value):
    if isinstance(value,str) and value.lstrip().startswith(("=","+","-","@")):
        return "'"+value
    return value

def export(b,c,a):
    try:
        start,end=period_range("custom",date.fromisoformat(a.date_from),date.fromisoformat(a.date_to))
    except ValueError:
        raise Denied("Tanggal ekspor tidak valid") from None
    if (end-start).days>31:
        raise Denied("Rentang ekspor maksimal 32 hari")
    result=xhr(b,c,"stores",{"platform":a.platform})
    ids=[str(s["shopId"]) for s in result["stores"] if s.get("shopId") and s.get("platform")==a.platform]
    if not result["complete"] or len(ids)!=len(result["stores"]) or len(set(ids))!=len(ids) or not ids:
        raise Denied("Daftar toko belum terverifikasi")
    if a.store_id:
        if a.store_id not in ids:
            raise Denied("Toko tidak termasuk dalam akun/marketplace ini")
        ids=[a.store_id]
    page=read_period(b,c,{"query":{"platform":a.platform,"tab":a.tab,"page":a.page,"page_size":a.page_size},
                         "range":(start,end),"shop_ids":ids})
    records=[]
    for r in page["orders"]:
        row=string_ids(project(r,FIELDS,[x["value"] for x in c]),IDS)
        row["gmtOrderStart"]=(datetime.strptime(row["gmtOrderStart"],"%Y-%m-%d %H:%M:%S")-timedelta(hours=1)).isoformat(sep=" ")
        records.append(row)
    result={k:page[k] for k in ("total","page","page_size","complete","next_page","date_from","date_to")}
    result.update(platform=a.platform,store_id=a.store_id or None,tab=a.tab,timezone="Asia/Jakarta",row_count=len(records),
                  row_unit="package",buyer_personal_data_omitted=True)
    if a.format=="csv":
        stream=StringIO()
        writer=csv.writer(stream)
        writer.writerow(FIELDS)
        writer.writerows([csv_cell(row.get(k)) for k in FIELDS] for row in records)
        result.update(csv=stream.getvalue(),columns=list(FIELDS))
    else:
        result["rows"]=records
    return result
