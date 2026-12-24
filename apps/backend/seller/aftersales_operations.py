"""Explicit read and local bookkeeping of aftersales; never cancels or refunds."""
from urllib.parse import urlencode
from seller.easyboss import Denied,BrokerError
from seller.mcp_read import request_json,rows,project,string_ids,page_info
from seller.remaining_reads import RETURN,RETURN_PARAMS
from seller.scan_returns import ROOT,return_row
from seller.operational_followup import checked
from seller.retail_shelf_actions import one,fingerprint

LIST="easyboss_native_aftersales_list"
RECORDS="easyboss_native_return_receipt_records"
ACTIONS={"return_note","return_tracking"}
HEADER=tuple("warehouseReturnOrderId returnSn appPackageNo status statusText logisticsNo logisticsCompany note".split())

def listing(b,c,a):
    allowed=("refunding",) if a.platform=="shopee" else ("wait_process","wait_send_refund","has_send_refund")
    if a.tab not in allowed:
        raise Denied("Tab purnajual tidak cocok dengan marketplace")
    params={**dict(RETURN_PARAMS),"platform":a.platform,"tab":a.tab,"page":a.page,"pageSize":20}
    z=checked(request_json(b,c,"POST","/api/order/return/searchOrderReturnList",params))
    secrets=[x["value"] for x in c]
    data=[]
    for raw in rows(z,"returnList"):
        if raw.get("platform")!=a.platform or not raw.get("shopId") or not raw.get("opOrderId"):
            raise BrokerError("Identitas purnajual tidak terverifikasi")
        data.append(string_ids(project(raw,tuple(RETURN.split())+("platformOrderStatus","appOrderStatusText","appReturnStatusText"),secrets),("opOrderReturnId","opOrderId","shopId")))
    total=z.get("total")
    if type(total) is not int or total<0 or len(data)!=min(20,max(0,total-(a.page-1)*20)):
        raise BrokerError("Pagination purnajual berubah")
    return {"platform":a.platform,"tab":a.tab,"rows":data,"total":total,**page_info(total,a)}

def records(b,c,a):
    r=return_row(b,c,a)
    z=checked(request_json(b,c,"GET",ROOT+"getWarehouseReturnOrderInStorageRecordList?"+urlencode({"warehouseReturnOrderId":a.record_id}),None))
    secrets=[x["value"] for x in c]
    # Receipt records are projected; never return buyer or contact information.
    items=[project(x,tuple("warehouseReturnOrderId warehouseReturnOrderGoodsId goodsSkuId goodsSkuOuterId goodsName warehouseId warehouseName warehouseShelfCellId warehouseShelfCellCode quantity returnedQuantity gmtCreate".split()),secrets) for x in rows(z,"list")]
    return {"return":project(r,HEADER,secrets),"records":items,"record_count":len(items)}

def plan(b,c,action,a):
    r=return_row(b,c,a)
    if not a.acknowledge_return_update:
        raise Denied("Persetujuan perubahan catatan retur diperlukan")
    if action=="return_note":
        path="saveNote"; fields={"warehouseReturnOrderId":a.record_id,"note":a.note}
    else:
        if r.get("status") not in ("waitIn","partIn"):
            raise Denied("Retur tidak menunggu penerimaan")
        path="saveLogisticsInfo";fields={"warehouseReturnOrderId":a.record_id,"logisticsCompany":a.logistics_company,"logisticsNo":a.logistics_no}
    return ROOT+path,fields,{"return":project(r,HEADER,[x["value"] for x in c]),"snapshot_sha256":fingerprint(r)}

def verify(b,c,action,a):
    r=return_row(b,c,a)
    ok=r.get("note")==a.note if action=="return_note" else r.get("logisticsCompany")==a.logistics_company and r.get("logisticsNo")==a.logistics_no
    if not ok:
        raise BrokerError("Catatan retur belum terbaca ulang; periksa native sebelum mengulang")
