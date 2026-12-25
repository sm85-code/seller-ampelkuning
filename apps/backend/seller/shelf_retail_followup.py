"""Native shelf inventory and transfer task, plus multi-SKU retail settlement."""
from urllib.parse import urlencode
from types import SimpleNamespace
from seller.easyboss import Denied,BrokerError
from seller.mcp_read import request_json,rows,project,string_ids,page_info,xhr
from seller.operational_followup import checked,quantity,warehouse
from seller.warehouse_followup import all_slots,no_active_stocktake
from seller.retail_shelf_actions import one,retail_list
from seller.offline_orders import options,amount,ROOT as ORDER_ROOT

ROOT="/api/warehouse/setting/"
INVENTORY="easyboss_native_shelf_inventory"
TASK="easyboss_native_shelf_move_task"
ACTIONS={"shelf_move_stock","retail_order_multi"}

def inventory(b,c,a):
    slot=one(all_slots(b,c,a.warehouse_id),"warehouseShelfCellId",a.slot_id)
    z=checked(request_json(b,c,"POST",ROOT+"searchWarehouseShelfCellStorageGoodsSkuList",{"warehouseShelfCellId":a.slot_id,"page":a.page,"pageSize":20}))
    # The native POST returns explicit null/null for an empty slot. Do not
    # confuse this with GET's unscoped/default list or accept missing fields.
    if z.get("goodsSkuList",[]) is None and z.get("total",0) is None:
        if any(type(slot.get(k)) not in (int,str) or str(slot[k])!="0" for k in ("stockNum","stuffCount")):
            raise BrokerError("Inventaris slot kosong belum terverifikasi")
        from seller.warehouse_catalog_extra import INV_FILTERS
        warehouse_inventory=checked(request_json(b,c,"POST","/api/warehouse/goods/searchGoodsSkuWarehouseList",{
            **INV_FILTERS,"warehouseId":a.warehouse_id,"page":1,"pageSize":20}))
        if type(warehouse_inventory.get("total")) is not int or warehouse_inventory["total"]!=0 or warehouse_inventory.get("goodsSkuWarehouseList")!=[]:
            raise BrokerError("Inventaris gudang kosong belum terverifikasi")
        return {"slot":slot,"rows":[],"total":0,**page_info(0,a),"evidence":"native_null_empty_confirmed_warehouse"}
    out=[]; secrets=[x["value"] for x in c]
    for r in rows(z,"goodsSkuList"):
        item=string_ids(project(r,("goodsSkuWarehouseId","goodsSkuWarehouseStorageId","stockNum","lockedStockNum","availableStockNum"),secrets),("goodsSkuWarehouseId","goodsSkuWarehouseStorageId"))
        goods=r.get("goodsSkuInfo")
        if not item.get("goodsSkuWarehouseId") or not isinstance(goods,dict) or not goods.get("goodsSkuId"):
            raise BrokerError("Identitas inventaris slot belum terverifikasi")
        item["goods"]=string_ids(project(goods,("goodsSkuId","goodsSkuOuterId","goodsName","goodsSkuSubName"),secrets),("goodsSkuId","goodsSkuOuterId"))
        out.append(item)
    total=z.get("total")
    if type(total) is not int or total<0 or len(out)!=min(20,max(0,total-(a.page-1)*20)) or len({x["goodsSkuWarehouseId"] for x in out})!=len(out):
        raise BrokerError("Pagination inventaris slot berubah")
    return {"slot":slot,"rows":out,"total":total,**page_info(total,a)}

def task(b,c,a):
    z=checked(request_json(b,c,"GET",ROOT+"getChangeWarehouseShelfCellTaskInfo?"+urlencode({"taskId":a.task_id}),None))
    info=z.get("info")
    if not isinstance(info,dict) or info.get("status") not in ("wait","waiting","pending","processing","running","success","fail"):
        raise BrokerError("Status task pindah slot belum terverifikasi")
    return {"task_id":a.task_id,"status":info["status"],"completion_verified":info["status"]=="success"}

def shelf_plan(b,c,a):
    if not a.acknowledge_stock_move or a.slot_id==a.target_slot_id or len(set(a.goods_warehouse_ids))!=len(a.goods_warehouse_ids):
        raise Denied("Konfirmasi perpindahan dan identitas unik wajib")
    counts=no_active_stocktake(b,c)
    source=inventory(b,c,a)
    dest=one(all_slots(b,c,a.warehouse_id),"warehouseShelfCellId",a.target_slot_id)
    if str(source["slot"].get("cellType")) not in ("1","2") or str(source["slot"].get("cellType"))!=str(dest.get("cellType")):
        raise Denied("Tipe slot asal dan tujuan berbeda")
    selected=[one(source["rows"],"goodsSkuWarehouseId",i) for i in a.goods_warehouse_ids]
    if any(quantity(r.get("stockNum"))<=0 or quantity(r.get("lockedStockNum"))!=0 for r in selected):
        raise Denied("Stok kosong atau terkunci tidak dapat dipindah")
    fields={"fromWarehouseShelfCellId":a.slot_id,"toWarehouseShelfCellId":a.target_slot_id,"goodsSkuWarehouseIds":a.goods_warehouse_ids}
    return ROOT+"createChangeWarehouseShelfCellTask",fields,{"source":source["slot"],"destination":dest,"selected":selected,"counts":counts}

def retail_plan(b,c,a):
    if not a.acknowledge_order or len({x.goods_sku_id for x in a.items})!=len(a.items):
        raise Denied("Persetujuan pesanan nyata dan SKU unik diperlukan")
    opts=options(b,c,SimpleNamespace(order_type="retail"))
    shop=one(opts["shops"],"shopId",a.store_id)
    if shop.get("platform")!="retail" or shop.get("status")!="normal" or shop.get("authStatus")!="valid" or shop.get("platformStatus")!="normal":
        raise Denied("Toko retail tidak aktif")
    warehouse(b,c,a.warehouse_id)
    counts=no_active_stocktake(b,c)
    goods=[]; proof=[]
    for line in a.items:
        sku=one(xhr(b,c,"warehouse_goods_single",{"page":line.sku_page,"goods_mode":"all"})["goods"],"goodsSkuId",line.goods_sku_id)
        if sku.get("goodsMode") not in ("single","multi") or sku.get("goodsStatus") not in ("normal","1") or not sku.get("goodsSkuOuterId"):
            raise Denied("SKU aktif belum terverifikasi")
        z=checked(request_json(b,c,"POST","/api/warehouse/goods/searchGoodsSkuWarehouseList",{"warehouseId":a.warehouse_id,"goodsSkuOuterIds":sku["goodsSkuOuterId"],"goodsSkuOuterIdsRp":"eq"}))
        matches=[r for r in rows(z,"goodsSkuWarehouseList") if str(r.get("goodsSkuId"))==line.goods_sku_id and str(r.get("warehouseId"))==a.warehouse_id]
        if len(matches)!=1 or line.quantity>quantity(matches[0].get("availableStockNum")):
            raise Denied("Stok gudang tidak cukup atau belum terverifikasi")
        registered=one(retail_list(b,c,SimpleNamespace(page=line.retail_page,page_size=20,registered=True))["rows"],"goodsSkuId",line.goods_sku_id)
        tiers=[t for t in registered["quantitySectionPriceList"] if quantity(t.get("min"))<=line.quantity and (t.get("max") in (None,"") or quantity(t["max"])>=line.quantity)]
        if len(tiers)!=1 or amount(tiers[0].get("price"))!=line.unit_price:
            raise Denied("Harga retail tidak sesuai tingkat kuantitas")
        goods.append({"goodsSkuId":line.goods_sku_id,"goodsSkuOuterId":sku["goodsSkuOuterId"],"goodsName":sku["goodsName"],"quantity":line.quantity,"price":line.unit_price})
        proof.append({"sku":goods[-1],"available_stock":quantity(matches[0]["availableStockNum"])})
    total=sum(x["quantity"]*x["price"] for x in goods)-a.discount
    if total<0 or a.pay_amount<total:
        raise Denied("Diskon atau pembayaran retail tidak sesuai")
    fields={"shopId":a.store_id,"warehouseId":a.warehouse_id,"currency":"IDR","goodsSkuList":goods,"discountAmount":a.discount,"paymentMethod":a.payment_method,"orderAmount":total,"payAmount":a.pay_amount,"customerId":"","sellerNote":"","isAutomatic":"0","printTicket":False,"automaticMoveInShipped":0,"automaticMoveInFinished":"0"}
    return ORDER_ROOT+"createOfflineRetailOrder",fields,{"items":proof,"counts":counts,"order_total":total,"change":a.pay_amount-total,"auto_ship":False,"auto_finish":False}

def plan(b,c,action,a):
    return shelf_plan(b,c,a) if action=="shelf_move_stock" else retail_plan(b,c,a)

def check_response(action,response):
    if action=="shelf_move_stock":
        if not response.get("taskId"):
            raise BrokerError("Task pindah slot belum terverifikasi")
        return {"task_id":str(response["taskId"])}
    if response.get("errorReason"):
        raise BrokerError("Pesanan retail perlu diperiksa native sebelum mengulang")
    return {"auto_ship":False,"auto_finish":False}
