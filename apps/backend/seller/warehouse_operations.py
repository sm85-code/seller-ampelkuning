"""Read-only warehouse operations captured from EasyBoss's official UI.

Every list was empty in the live account. Row projections are limited to
fields actually read by the corresponding UI bundle, not inferred schemas.
"""
from seller.easyboss import BrokerError

# method, path, response list key, exact default UI filters, visible scalar fields,
# UI identity field. Never accept arbitrary filters or raw paths.
LISTS = {
    "warehouse_receive_records": ("POST", "/api/warehouse/goods_purchase/searchGoodsPurchaseOrderReceiveList", "list",
        {"goodsPurchaseOrderInternalSnRp":"ss","goodsSkuOuterIdsRp":"ss","waybillCodeRp":"ss"},
        ("goodsPurchaseOrderInternalSn","gmtCreate"),"goodsPurchaseOrderInternalSn"),
    "warehouse_stock_in": ("POST", "/api/warehouse/goods_out_in/searchInApplyOrderList", "outInApplyOrderList",
        {"applyOrderStatus":"all","goodsNameRp":"ss","foreignGoodsNameRp":"ss","bizNoRp":"ss","goodsSkuOuterIdRp":"ss"},
        ("goodsSkuWarehouseOutInApplyOrderId","bizNo","bizCodeText","applyOrderStatus","warehouseId","warehouseName","gmtCreate","gmtExecute"),"goodsSkuWarehouseOutInApplyOrderId"),
    "warehouse_stock_out": ("POST", "/api/warehouse/goods_out_in/searchOutApplyOrderList", "outInApplyOrderList",
        {"applyOrderStatus":"all","goodsNameRp":"ss","foreignGoodsNameRp":"ss","bizNoRp":"ss","goodsSkuOuterIdRp":"ss"},
        ("goodsSkuWarehouseOutInApplyOrderId","bizNo","bizCodeText","applyOrderStatus","warehouseId","warehouseName","gmtCreate","gmtExecute"),"goodsSkuWarehouseOutInApplyOrderId"),
    "warehouse_transfers": ("POST", "/api/warehouse/allocate_storage_order/searchAllocateStorageOrderList", "list",
        {"allocateStorageOrderSnRp":"ss","goodsSkuOuterIdsRp":"ss","tab":""},
        ("allocateOrderSn","allocateStorageOrderId","originStatus","status","gmtCreate","gmtOutStorage"),"allocateOrderSn"),
    "warehouse_stocktakes": ("POST", "/api/warehouse/warehouse_take_stock/searchTaskList", "list",
        {"goodsNameRp":"ss","foreignGoodsNameRp":"ss","warehouseShelfCellCodeRp":"ss","warehouseTakeStockTaskSnRp":"ss","goodsSkuOuterIdRp":"ss","status":"wait"},
        ("warehouseTakeStockTaskId","warehouseTakeStockTaskSn","warehouseName","name","typeName","status"),"warehouseTakeStockTaskId"),
    "warehouse_batches": ("POST", "/api/warehouse/goods_sku_warehouse_batch_storage/searchGoodsSkuWarehouseBatchStoragePage", "goodsSkuWarehouseBatchStorageList",
        {"batchNoListRp":"ss","goodsSkuOuterIdListRp":"ss","isDisplayNoStockNum":0,"warehouseShelfCellCodeListRp":"ss","gmtField":"gmtCreate"},
        ("goodsSkuWarehouseBatchStorageId","warehouseShelfCellCode","warehouseName","purchasePrice","stockNum","availableStockNum","lockedStockNum","faultyStockNum","averageStockAge","batchNo","gmtFirstInStorage","gmtModified"),"goodsSkuWarehouseBatchStorageId"),
    "warehouse_packaging": ("GET", "/api/warehouse/packaging/searchPackagingList", "packagingList",
        {"packagingCodesRp":"ss"},("packagingId","packagingCode","name","price","length","width","height","weight","availableStockNum","remark"),"packagingId"),
    "warehouse_returns": ("GET", "/api/order/warehouse_return_order/searchWarehouseReturnOrderList", "list",
        {},("warehouseReturnOrderId","returnSn","appPackageNo","status","statusText"),"warehouseReturnOrderId"),
}
COUNTS = {
    "warehouse_transfer_counts": ("/api/warehouse/allocate_storage_order/getAllocateStorageOrderTabAndCountMap","tabAndCountMap",("all","wait_out_storage","in_transit","part_in_storage","completed","cancelled")),
    "warehouse_stocktake_counts": ("/api/warehouse/warehouse_take_stock/getTaskStatusCountMap","statusAndCountMap",("wait","taking","wait_confirm","complete","cancel")),
    "warehouse_return_counts": ("/api/order/warehouse_return_order/getTabAndCountMap","tabAndCountMap",("all","waitIn","finished","canceled")),
}
DESCRIPTIONS = {
    "warehouse_receive_records":"Riwayat penerimaan pembelian",
    "warehouse_stock_in":"Daftar pengajuan stok masuk",
    "warehouse_stock_out":"Daftar pengajuan stok keluar",
    "warehouse_transfers":"Daftar transfer stok",
    "warehouse_stocktakes":"Daftar stock opname sesuai status",
    "warehouse_batches":"Daftar inventaris batch",
    "warehouse_packaging":"Daftar bahan kemasan",
    "warehouse_returns":"Daftar retur gudang",
    "warehouse_transfer_counts":"Jumlah transfer per status",
    "warehouse_stocktake_counts":"Jumlah stock opname per status",
    "warehouse_return_counts":"Jumlah retur per status",
}

def project_operations(key,result,args,secrets):
    from seller.mcp_read import project,rows,string_ids,page_info
    if key in COUNTS:
        _,field,keys=COUNTS[key]
        counts=project(result.get(field),keys,secrets)
        if set(counts)!=set(keys) or any(type(v) is not int or v<0 for v in counts.values()):
            raise BrokerError("Skema jumlah operasi gudang berubah")
        return {"counts":counts,"operation":key}
    _,_,field,_,fields,identity=LISTS[key]
    items=[]
    for raw in rows(result,field):
        item=string_ids(project(raw,fields,secrets),tuple(k for k in fields if k.endswith("Id")))
        if not isinstance(item.get(identity),str) or not item[identity]:
            raise BrokerError("Identitas baris operasi gudang berubah")
        if key in ("warehouse_stock_in","warehouse_stock_out","warehouse_transfers"):
            from seller.warehouse_transaction_rows import enrich_transaction
            enrich_transaction(key,raw,item,secrets)
        items.append(item)
    total=result.get("total")
    if type(total) is not int or total<0 or len(items)>args.page_size or total<len(items):
        raise BrokerError("Skema pagination operasi gudang berubah")
    return {"rows":items,"total":total,**page_info(total,args),"operation":key,"row_projection":"official_ui_fields"}
