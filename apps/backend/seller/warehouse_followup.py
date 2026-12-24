"""Single-slot and stocktake forms captured in authenticated EasyBoss UI sources.

No arbitrary request body, implicit stock adjustments or automatic submission.
"""
from seller.easyboss import BrokerError, Denied
from seller.mcp_read import xhr, request_json, project
from seller.retail_shelf_actions import shelf_list, fingerprint, one
from seller.warehouse_catalog_extra import slot_query
from types import SimpleNamespace

ROOT="/api/warehouse/setting/"
TAKE="/api/warehouse/warehouse_take_stock/"
ACTIONS={"slot_create","slot_rename","slot_delete","slot_recycle","stocktake_create","stocktake_submit","stocktake_complete"}

def stocktake_counts(broker,cookies):
    return xhr(broker,cookies,"warehouse_stocktake_counts",{})["counts"]

def no_active_stocktake(broker,cookies):
    counts=stocktake_counts(broker,cookies)
    if counts["taking"] or counts["wait_confirm"]:
        raise Denied("Ada stock opname aktif/menunggu konfirmasi; perubahan slot ditahan")
    return counts

def all_slots(broker,cookies,warehouse_id):
    records=[]
    expected=None
    for page in range(1,51):
        result=slot_query(broker,cookies,SimpleNamespace(warehouse_id=warehouse_id,page=page,page_size=20))
        if expected is None:
            expected=result["total"]
        if result["total"]!=expected or expected>1000:
            raise Denied("Daftar slot berubah atau terlalu besar untuk verifikasi menyeluruh")
        records.extend(result["rows"])
        if result["complete"]:
            break
    if len(records)!=expected or len({r["warehouseShelfCellId"] for r in records})!=len(records):
        raise BrokerError("Daftar slot belum lengkap atau ambigu")
    return records

def empty_slot(row):
    if any(type(row.get(k)) not in (int,str) or str(row[k])!="0" for k in ("stockNum","stuffCount")) or row.get("useStatus") not in ("normal","stock_empty"):
        raise Denied("Slot masih berisi stok/barang atau status belum terverifikasi")

def plan(broker,cookies,action,args):
    if action=="stocktake_create":
        warehouses=xhr(broker,cookies,"warehouse_list",{})["warehouses"]
        if sum(str(r.get("warehouseId"))==args.warehouse_id for r in warehouses)!=1:
            raise Denied("Gudang tidak terverifikasi")
        counts=no_active_stocktake(broker,cookies)
        if counts["wait"]:
            raise Denied("Selesaikan atau hapus tugas menunggu sebelum membuat stock opname seluruh gudang")
        result=request_json(broker,cookies,"POST","/api/warehouse/goods/searchGoodsSkuWarehouseList",{
            "warehouseId":args.warehouse_id,"goodsMode":["single","multi"],"isSkipZeroStock":"1","isSKipNoCell":1})
        total=result.get("total")
        if result.get("result") not in ("success",True) or type(total) is not int or total<=0:
            raise Denied("Tidak ada inventaris berstok dan berlokasi yang terverifikasi")
        if not args.acknowledge_full_warehouse:
            raise Denied("Stock opname seluruh gudang memerlukan persetujuan cakupan")
        return TAKE+"createTask",{"warehouseTakeStockTaskId":"","warehouseId":args.warehouse_id,"name":args.name,
            "type":"all","isSkipZeroStock":"1","gmtStart":"","gmtEnd":"","goodsSkuIds":[],"warehouseShelfCellIds":[]},{
            "warehouse_id":args.warehouse_id,"inventory_count":total,"counts":counts,"scope":"all_nonzero_located_inventory"}
    if action in ("stocktake_submit","stocktake_complete"):
        result=request_json(broker,cookies,"POST",TAKE+"getTaskDetail",{"warehouseTakeStockTaskId":args.record_id})
        task=result.get("taskDetail")
        if result.get("result") not in ("success",True) or not isinstance(task,dict) or str(task.get("warehouseTakeStockTaskId"))!=args.record_id:
            raise Denied("Identitas stock opname belum terverifikasi")
        expected="taking" if action=="stocktake_submit" else "wait_confirm"
        stats=task.get("takeStatInfo")
        if task.get("status")!=expected or not isinstance(stats,dict) or type(stats.get("waitTakeCount")) is not int or stats["waitTakeCount"]!=0 or type(stats.get("hasTakeCount")) is not int or stats["hasTakeCount"]<=0:
            raise Denied("Stock opname belum selesai dihitung atau status tidak sesuai")
        if not args.acknowledge_stock_adjustment:
            raise Denied("Konfirmasi dampak penyesuaian stok wajib")
        return TAKE+("submitTask" if action=="stocktake_submit" else "completeTask"),{"warehouseTakeStockTaskId":args.record_id},{
            "record_id":args.record_id,"status":expected,"counts":project(stats,("waitTakeCount","hasTakeCount"),[c["value"] for c in cookies]),
            "task_digest":fingerprint(task)}
    shelves=shelf_list(broker,cookies,args.warehouse_id)
    records=all_slots(broker,cookies,args.warehouse_id)
    counts=no_active_stocktake(broker,cookies)
    proof={"slots_digest":fingerprint(records),"counts":counts}
    if action=="slot_create":
        one(shelves,"warehouseShelfId",args.shelf_id)
        if any(str(r.get("warehouseShelfCellCode","")).casefold()==args.code.casefold() for r in records):
            raise Denied("Kode slot sudah dipakai")
        return ROOT+"saveWarehouseShelfCell",{"warehouseShelfId":args.shelf_id,"warehouseShelfCellCode":args.code,"warehouseShelfCellId":"","cellType":args.cell_type},proof
    row=one(records,"warehouseShelfCellId",args.record_id)
    if row.get("warehouseShelfId") in (None,"","0"):
        raise Denied("Slot bawaan/tanpa rak tidak boleh diubah atau dihapus")
    empty_slot(row)
    proof["slot"]=row
    if action=="slot_rename":
        if str(row.get("cellType")) not in ("1","2") or not row.get("warehouseShelfId"):
            raise Denied("Tipe atau rak asal slot belum terverifikasi")
        one(shelves,"warehouseShelfId",row["warehouseShelfId"])
        if any(r["warehouseShelfCellId"]!=args.record_id and str(r.get("warehouseShelfCellCode","")).casefold()==args.code.casefold() for r in records):
            raise Denied("Kode slot sudah dipakai")
        return ROOT+"saveWarehouseShelfCell",{"warehouseShelfId":row["warehouseShelfId"],"warehouseShelfCellCode":args.code,"warehouseShelfCellId":args.record_id,"cellType":str(row["cellType"])},proof
    if not args.acknowledge_removal:
        raise Denied("Konfirmasi penghapusan/daur ulang slot wajib")
    if action=="slot_recycle" and row.get("useStatus")!="stock_empty":
        raise Denied("Daur ulang hanya untuk slot berstatus stock_empty")
    return ROOT+("deleteWarehouseShelfCells" if action=="slot_delete" else "recycleStockEmptyWarehouseShelfCell"),{"warehouseShelfCellIds":[args.record_id]},proof

def check_response(action,response):
    # Native UI reports partial failures separately from generic result=success.
    if action in ("slot_delete","slot_recycle","stocktake_create") and (
        type(response.get("successCount")) is not int or response["successCount"]!=1
        or response.get("failCount",0)!=0 or response.get("skipCount",0)!=0):
        raise BrokerError("Hasil operasi belum tuntas; periksa keadaan sebelum mencoba kembali")
    if action in ("stocktake_submit","stocktake_complete") and response.get("takeNumLessLockNumSkuList"):
        raise BrokerError("Ada jumlah hitung di bawah stok terkunci; tidak dilewati otomatis")
