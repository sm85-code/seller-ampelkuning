"""Native package scan and warehouse return operations. Never ships or refunds."""
from urllib.parse import urlencode
from collections import Counter
from seller.easyboss import Denied
from seller.mcp_read import request_json, rows, project, string_ids
from seller.operational_followup import checked, quantity, warehouse
from seller.warehouse_followup import all_slots, no_active_stocktake
from seller.retail_shelf_actions import one

SCAN="easyboss_native_scan_package"
RETURN="easyboss_native_return_detail"
ACTIONS={"return_receive"}
ROOT="/api/order/warehouse_return_order/"

def scan(b,c,args):
    z=checked(request_json(b,c,"POST","/api/order/scan_shipment/searchOrderPackageList",{"keyword":args.keyword,"logisticsCompanyList":[]}))
    matches=[r for r in rows(z,"orderPackageList") if args.keyword in [str(r.get(k) or "") for k in ("appPackageNo","platformPackageNo","logisticsNo")]+[str((r.get("orderInfo") or {}).get("trackingNo") or "")]]
    if len(matches)!=1:
        raise Denied("Paket tidak ditemukan atau ambigu")
    r=matches[0]; secrets=[x["value"] for x in c]
    header=string_ids(project(r,("opOrderPackageId","appPackageNo","platformPackageNo","platform","shopId","appPackageTab","appPackageStatus","isShipped"),secrets),("opOrderPackageId","shopId"))
    items=[]; expected=Counter(); missing=0
    for group in ("items","giftItems"):
        for i in rows({group:r.get(group) or []},group):
            q=quantity(i.get("quantity"))
            x=project(i,("platformOuterSkuId","goodsSkuOuterId","title","skuSubName","quantity"),secrets)
            sku=x.get("goodsSkuOuterId") or x.get("platformOuterSkuId")
            if not sku:missing+=q
            else:expected[str(sku)]+=q
            items.append(x)
    scanned=Counter()
    for i in args.scanned:
        scanned[i.sku]+=i.quantity
    return {"package":header,"items":items,"expected_sku_quantities":dict(expected),"unidentified_quantity":missing,
            "inspection_complete":bool(items) and not missing and scanned==expected,"shipment_dispatched":False}

def return_row(b,c,args):
    z=checked(request_json(b,c,"GET",ROOT+"searchWarehouseReturnOrderList?"+urlencode({"page":args.page,"pageSize":20}),None))
    return one(rows(z,"list"),"warehouseReturnOrderId",args.record_id)

def detail(b,c,args):
    r=return_row(b,c,args); secrets=[x["value"] for x in c]
    head=project(r,("warehouseReturnOrderId","returnSn","appPackageNo","status","statusText"),secrets)
    head["goods"]=[string_ids(project(i,("warehouseReturnOrderGoodsId","goodsSkuId","goodsSkuOuterId","goodsName","warehouseId","warehouseType","returnableQuantity","returnedQuantity"),secrets),("warehouseReturnOrderGoodsId","goodsSkuId","warehouseId")) for i in rows(r,"goodsList")]
    return head

def plan(b,c,action,args):
    if not args.acknowledge_return:
        raise Denied("Konfirmasi penerimaan fisik retur diperlukan")
    r=detail(b,c,args)
    if r.get("status")!="waitIn" or not r.get("returnSn"):
        raise Denied("Retur tidak menunggu penerimaan")
    i=one(r["goods"],"warehouseReturnOrderGoodsId",args.line_id)
    remaining=quantity(i.get("returnableQuantity"))
    if i.get("warehouseType")!="self" or i.get("warehouseId")!=args.warehouse_id or args.quantity>remaining:
        raise Denied("Gudang atau kuantitas retur tidak sesuai")
    warehouse(b,c,args.warehouse_id)
    counts=no_active_stocktake(b,c)
    slot=one(all_slots(b,c,args.warehouse_id),"warehouseShelfCellId",args.slot_id)
    if str(slot.get("cellType"))!="1":
        raise Denied("Lokasi barang baik belum terverifikasi")
    fields={"orders":[{"warehouseReturnOrderId":args.record_id,"returnSn":r["returnSn"],"goodsList":[{"warehouseReturnOrderGoodsId":args.line_id,"quantity":args.quantity,"warehouseShelfCellId":args.slot_id,"warehouseId":args.warehouse_id,"oldReturningQuantity":remaining}]}]}
    return ROOT+"batchInStorageWarehouseReturnOrder",fields,{"return":r,"slot":slot,"counts":counts}

def check_response(r):
    if r.get("successCount")!=1:
        raise Denied("Penerimaan retur belum terverifikasi; periksa daftar native")
