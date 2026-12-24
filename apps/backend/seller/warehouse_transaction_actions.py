"""Exact confirmed UI forms for existing transfer and manual in/out applications."""
from seller.easyboss import Denied
from seller.warehouse_details import target

ROOT="/api/warehouse/"
ACTIONS={
    "transfer_delete":("warehouse_transfers","allocateStorageOrderId",ROOT+"allocate_storage_order/deleteAllocateStorageOrder"),
    "transfer_out":("warehouse_transfers","allocateStorageOrderId",ROOT+"allocate_storage_order/allocateOutStorage"),
    "stock_in_delete":("warehouse_stock_in","goodsSkuWarehouseOutInApplyOrderId",ROOT+"goods_out_in/deleteInApplyOrder"),
    "stock_in_execute":("warehouse_stock_in","goodsSkuWarehouseOutInApplyOrderId",ROOT+"goods_out_in/executeInApplyOrder"),
    "stock_out_delete":("warehouse_stock_out","goodsSkuWarehouseOutInApplyOrderId",ROOT+"goods_out_in/deleteOutApplyOrder"),
    "stock_out_execute":("warehouse_stock_out","goodsSkuWarehouseOutInApplyOrderId",ROOT+"goods_out_in/executeOutApplyOrder"),
}
def detail(broker,cookies,args):
    key,identity={"transfer":("warehouse_transfers","allocateStorageOrderId"),"stock_in":("warehouse_stock_in","goodsSkuWarehouseOutInApplyOrderId"),"stock_out":("warehouse_stock_out","goodsSkuWarehouseOutInApplyOrderId")}[args.kind]
    row=target(broker,cookies,args,key,identity)
    if "lines" not in row:
        raise Denied("Rincian barang belum tersedia")
    return {"record_id":args.record_id,"kind":args.kind,"record":row,"evidence":"official_ui_schema_no_populated_live_response"}

def plan(broker,cookies,action,args):
    key,identity,path=ACTIONS[action]
    row=target(broker,cookies,args,key,identity)
    if key=="warehouse_transfers":
        if row.get("originStatus")!="wait_out_storage":
            raise Denied("Transfer tidak menunggu stok keluar")
    elif row.get("applyOrderStatus")!="pending_processing":
        raise Denied("Pengajuan stok tidak menunggu proses")
    if not row.get("lines"):
        raise Denied("Rincian barang kosong atau belum terverifikasi")
    for line in row["lines"]:
        if not line.get("goodsSkuOuterId") or not line.get("cells"):
            raise Denied("Rincian SKU atau lokasi belum terverifikasi")
        for cell in line["cells"]:
            quantity=cell.get("allocateQuantity") if key=="warehouse_transfers" else cell.get("quantity")
            if type(quantity) is not int or quantity<=0:
                raise Denied("Jumlah barang belum terverifikasi")
    fields={identity:args.record_id}
    if action.endswith("_execute"):
        fields["note"]=args.note
    return path,fields,row

DRAFT_ACTIONS={"stock_in_draft","stock_out_draft","transfer_draft","transfer_receive"}
TYPE_READ="easyboss_native_stock_movement_types"

def movement_types(broker,cookies):
    from seller.mcp_read import request_json
    from seller.operational_followup import checked
    result=checked(request_json(broker,cookies,"GET",ROOT+"goods/getManualOutInTypeAndBizCodeOptionsMap",None))
    options=result.get("manualOutInTypeAndBizCodeOptionsMap")
    if not isinstance(options,dict) or set(options)!={"in","out"} or any(not isinstance(v,list) or any(not isinstance(r,dict) or not isinstance(r.get("value"),str) or not isinstance(r.get("label"),str) for r in v) for v in options.values()):
        raise Denied("Jenis mutasi native belum terverifikasi")
    return {k:[{"value":r["value"],"label":r["label"]} for r in v] for k,v in options.items()}

def draft_plan(broker,cookies,action,args):
    from seller.mcp_read import request_json,xhr,rows
    from seller.operational_followup import checked,warehouse,quantity
    from seller.warehouse_followup import all_slots,no_active_stocktake
    from seller.retail_shelf_actions import one
    if not args.acknowledge_movement:
        raise Denied("Konfirmasi dampak transaksi stok diperlukan")
    wh=warehouse(broker,cookies,args.warehouse_id)
    counts=no_active_stocktake(broker,cookies)
    slot=one(all_slots(broker,cookies,args.warehouse_id),"warehouseShelfCellId",args.slot_id)
    if str(slot.get("cellType"))!="1":
        raise Denied("Hanya lokasi barang baik yang terverifikasi")
    if action=="transfer_receive":
        row=target(broker,cookies,args,"warehouse_transfers","allocateStorageOrderId")
        if row.get("originStatus") not in ("in_transit","part_in_storage") or row.get("inStorageWarehouse",{}).get("warehouseId")!=args.warehouse_id:
            raise Denied("Transfer bukan sedang diterima di gudang tujuan ini")
        line=one(row.get("lines",[]),"goodsSkuId",args.goods_sku_id)
        if args.quantity>quantity(line.get("totalAllocateStorageQuantity"))-quantity(line.get("totalInStorageQuantity")):
            raise Denied("Jumlah melebihi sisa transfer")
        return ROOT+"allocate_storage_order/allocateInStorage",{"allocateStorageOrderId":args.record_id,"goodsSkuList":[{"goodsSkuId":args.goods_sku_id,"storageList":[{"warehouseShelfCellId":args.slot_id,"addStockNum":args.quantity}]}]},{"transfer":row,"slot":slot,"counts":counts}
    sku=one(xhr(broker,cookies,"warehouse_goods_single",{"page":args.sku_page,"goods_mode":"all"})["goods"],"goodsSkuId",args.goods_sku_id)
    if sku.get("goodsMode") not in ("single","multi") or sku.get("goodsStatus") not in ("normal","1") or not sku.get("goodsSkuOuterId"):
        raise Denied("SKU tunggal/varian belum terverifikasi")
    proof={"warehouse":wh,"sku":sku,"slot":slot,"counts":counts,"draft_only":True}
    storage_id=""
    if action!="stock_in_draft":
        data=checked(request_json(broker,cookies,"POST",ROOT+"goods/searchGoodsSkuWarehouseList",{"warehouseId":args.warehouse_id,"goodsSkuOuterIds":sku["goodsSkuOuterId"],"goodsSkuOuterIdsRp":"eq","isAttachSuggestOutWarehouseShelfCell":"1"}))
        matches=[r for r in rows(data,"goodsSkuWarehouseList") if str(r.get("goodsSkuId"))==args.goods_sku_id and str(r.get("warehouseId"))==args.warehouse_id]
        if len(matches)!=1:
            raise Denied("Inventaris SKU di gudang asal belum terverifikasi")
        storage=one([{**r,"warehouseShelfCellId":str(r.get("warehouseShelfCellId"))} for r in matches[0].get("storageList",[])],"warehouseShelfCellId",args.slot_id)
        if args.quantity>quantity(storage.get("availableStockNum")):
            raise Denied("Stok tersedia tidak cukup")
        storage_id=str(storage.get("goodsSkuWarehouseStorageId") or "")
        if not storage_id:
            raise Denied("Identitas inventaris lokasi tidak tersedia")
        proof["storage"]={"id":storage_id,"available":quantity(storage["availableStockNum"])}
    if action=="transfer_draft":
        if args.target_warehouse_id==args.warehouse_id:
            raise Denied("Gudang tujuan harus berbeda")
        proof["destination"]=warehouse(broker,cookies,args.target_warehouse_id)
        return ROOT+"allocate_storage_order/addAllocateStorageOrder",{"allocateStorageOrderId":"","outStorageWarehouseId":args.warehouse_id,"inStorageWarehouseId":args.target_warehouse_id,"shippingFee":"","otherFee":"","remark":args.note,"gmtEstimatedArrival":"","packageList":[{"logisticsName":"","waybillCode":""}],"goodsSkuList":[{"goodsSkuId":args.goods_sku_id,"goodsSkuCellList":[{"warehouseShelfCellId":args.slot_id,"allocateQuantity":args.quantity}],"allocatePrice":args.unit_cost}],"isAllocateOutStorage":0},proof
    direction="in" if action=="stock_in_draft" else "out"
    if args.biz_code not in {r["value"] for r in movement_types(broker,cookies)[direction]}:
        raise Denied("Jenis mutasi tidak tersedia")
    return ROOT+"goods_out_in/add"+direction.title()+"ApplyOrder",{"goodsSkuWarehouseOutInApplyOrderId":"","warehouseId":args.warehouse_id,"bizCode":args.biz_code,"note":args.note,"goodsSkuList":[{"goodsSkuId":args.goods_sku_id,"purchasePrice":args.unit_cost,"storageList":[{"warehouseShelfCellId":args.slot_id,"goodsSkuWarehouseStorageId":storage_id,"quantity":args.quantity}]}]},proof

def check_draft_response(action,response):
    if action in ("stock_in_draft","stock_out_draft") and not response.get("goodsSkuWarehouseOutInApplyOrderId"):
        raise Denied("ID pengajuan belum tersedia; periksa daftar sebelum mengulang")
