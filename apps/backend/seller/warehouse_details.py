"""Official warehouse UI contracts captured with every action request blocked."""
from urllib.parse import urlencode
from seller.easyboss import BrokerError,Denied
from seller.mcp_read import xhr,request_json,project,rows,string_ids

DETAILS={
    "easyboss_native_packaging_log":("warehouse_packaging","packagingId"),
    "easyboss_native_batch_log":("warehouse_batches","goodsSkuWarehouseBatchStorageId"),
    "easyboss_native_stocktake_detail":("warehouse_stocktakes","warehouseTakeStockTaskId"),
}
ACTIONS={
    "batch_adjust":("warehouse_batches","goodsSkuWarehouseBatchStorageId","/api/warehouse/goods_sku_warehouse_batch_storage/updateGoodsSkuWarehouseBatchStorage"),
    "stocktake_start":("warehouse_stocktakes","warehouseTakeStockTaskId","/api/warehouse/warehouse_take_stock/startTakeTask"),
    "stocktake_delete":("warehouse_stocktakes","warehouseTakeStockTaskId","/api/warehouse/warehouse_take_stock/batchDeleteTask"),
}

def target(broker,cookies,args,key,identity):
    listing=xhr(broker,cookies,key,{"page":args.page,"page_size":20})
    matches=[r for r in listing["rows"] if r.get(identity)==args.record_id]
    if len(matches)!=1:
        raise Denied("Transaksi tidak ditemukan atau ambigu dalam akun ini")
    return matches[0]

def detail(broker,cookies,name,args):
    key,identity=DETAILS[name]
    target(broker,cookies,args,key,identity)
    secrets=[c["value"] for c in cookies]
    if name=="easyboss_native_packaging_log":
        path="/api/warehouse/packaging/searchPackagingStockLog?"+urlencode({"pageSize":20,"page":args.log_page,"packagingId":args.record_id})
        result=request_json(broker,cookies,"GET",path,None)
        field="packagingList"
        fields=("gmtCreate","bizCode","beforeAvailableStockNum","changeNum","afterAvailableStockNum","remark")
    elif name=="easyboss_native_batch_log":
        result=request_json(broker,cookies,"POST","/api/warehouse/goods_sku_warehouse_batch_log/searchGoodsSkuWarehouseBatchLogPage",
                            {"pageSize":20,"page":args.log_page,"gmtField":"gmtCreate","bizNoListRp":"ss","goodsSkuWarehouseBatchStorageId":args.record_id})
        field="goodsSkuWarehouseBatchLogList"
        fields=("goodsSkuWarehouseBatchLogId","bizCodeText","purchasePrice","orderGoodsCostText","beforeStockNum","changeStockNum","afterStockNum","note","gmtCreate")
    else:
        result=request_json(broker,cookies,"POST","/api/warehouse/warehouse_take_stock/getTaskDetail",{"warehouseTakeStockTaskId":args.record_id})
        if result.get("result") not in ("success",True):
            raise BrokerError("Detail stock opname tidak tersedia")
        task=result.get("taskDetail")
        if not isinstance(task,dict) or not {"name","type","warehouseId","searchGoodsCondition","takeStatInfo"}<=task.keys():
            raise BrokerError("Skema detail stock opname berubah")
        if "warehouseTakeStockTaskId" in task and str(task["warehouseTakeStockTaskId"])!=args.record_id:
            raise BrokerError("Identitas stock opname berubah")
        value=string_ids(project(task,("warehouseTakeStockTaskId","warehouseTakeStockTaskSn","name","type","status","warehouseId","warehouseName"),secrets),("warehouseTakeStockTaskId","warehouseId"))
        value["searchGoodsCondition"]=project(task["searchGoodsCondition"],("gmtStart","gmtEnd","isSkipZeroStock"),secrets)
        value["takeStatInfo"]=project(task["takeStatInfo"],("hasTakeCount","waitTakeCount"),secrets)
        return {"record_id":args.record_id,"detail":value,"evidence":"official_ui_schema_no_populated_live_response"}
    if result.get("result") not in ("success",True):
        raise BrokerError("Log gudang tidak tersedia")
    items=[string_ids(project(row,fields,secrets),("goodsSkuWarehouseBatchLogId",)) for row in rows(result,field)]
    total=result.get("total")
    if type(total) is not int or total<0 or len(items)!=min(20,max(0,total-(args.log_page-1)*20)):
        raise BrokerError("Skema pagination log berubah")
    value={"record_id":args.record_id,"rows":items,"total":total,"page":args.log_page,"page_size":20,"complete":args.log_page*20>=total,"next_page":args.log_page+1 if args.log_page*20<total and args.log_page<1000 else None,"evidence":"official_ui_schema_no_populated_live_response"}
    if name=="easyboss_native_packaging_log":
        value["totals"]=project(result,("totalWarehouseIn","totalWarehouseOut"),secrets)
    return value

def plan(broker,cookies,action,args):
    key,identity,path=ACTIONS[action]
    row=target(broker,cookies,args,key,identity)
    if action=="batch_adjust":
        # Restrict to unambiguous, unlocked, non-defective batches.
        if type(row.get("availableStockNum")) is not int or row["availableStockNum"]<0 or type(row.get("lockedStockNum")) is not int or row["lockedStockNum"]!=0 or type(row.get("faultyStockNum")) is not int or row["faultyStockNum"]!=0:
            raise Denied("Batch terkunci, rusak, atau stok belum terverifikasi")
        fields={identity:args.record_id,"newStockNum":str(args.stock),"note":args.note}
    else:
        if row.get("status")!="wait":
            raise Denied("Hanya stock opname menunggu")
        if action=="stocktake_start":
            if not args.acknowledge_stock_lock:
                raise Denied("Mulai stock opname mengunci stok barang terkait")
            fields={identity:args.record_id}
        else:
            fields={"warehouseTakeStockTaskIds":[args.record_id]}
    return path,fields,row
