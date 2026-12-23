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
