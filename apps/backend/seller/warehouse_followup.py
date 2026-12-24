"""Single-slot and stocktake forms captured in authenticated EasyBoss UI sources.

No arbitrary request body, implicit stock adjustments or automatic submission.
"""
from seller.easyboss import BrokerError, Denied
from seller.mcp_read import xhr, request_json, project, rows, string_ids
from seller.retail_shelf_actions import shelf_list, fingerprint, one
from seller.warehouse_catalog_extra import slot_query
from types import SimpleNamespace

ROOT="/api/warehouse/setting/"
TAKE="/api/warehouse/warehouse_take_stock/"
ACTIONS={"slot_create","slot_rename","slot_delete","slot_recycle","stocktake_create","stocktake_submit","stocktake_complete","stocktake_count"}
COUNT_READ="easyboss_native_stocktake_items"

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

def stocktake_items(broker,cookies,args):
    result=request_json(broker,cookies,"POST",TAKE+"getTaskDetail",{"warehouseTakeStockTaskId":args.record_id})
    task=result.get("taskDetail")
    if result.get("result") not in ("success",True) or not isinstance(task,dict) or str(task.get("warehouseTakeStockTaskId"))!=args.record_id or task.get("status") not in ("wait","taking","wait_confirm","complete","cancel"):
        raise Denied("Tugas stock opname tidak terverifikasi")
    result=request_json(broker,cookies,"POST",TAKE+"searchTaskGoodsSkuList",{
        "warehouseTakeStockTaskId":args.record_id,"page":args.page,"pageSize":20,"sortField":"goodsName","sortType":"asc",
        "goodsSkuOuterIdRp":"ss","goodsNameRp":"ss","foreignGoodsNameRp":"ss","warehouseShelfCellCodeRp":"ss"})
    if result.get("result") not in ("success",True):
        raise BrokerError("Baris stock opname tidak tersedia")
    items=[]
    secrets=[c["value"] for c in cookies]
    for row in rows(result,"list"):
        goods=row.get("goodsSkuInfo")
        if not isinstance(goods,dict) or not goods.get("goodsSkuId") or not goods.get("goodsSkuOuterId") or row.get("warehouseShelfCellId") in (None,"","0"):
            raise BrokerError("Identitas SKU/slot stock opname belum terverifikasi")
        value=string_ids(project(row,("warehouseShelfCellId","warehouseShelfCellCode","cellType","currentStockNum","takeStockNum","appNote","takeResult","adjustResult"),secrets),("warehouseShelfCellId",))
        value["goodsSkuInfo"]=string_ids(project(goods,("goodsSkuId","goodsSkuOuterId","goodsName","goodsSkuSubName"),secrets),("goodsSkuId",))
        items.append(value)
    total=result.get("total")
    keys={(r["warehouseShelfCellId"],r["goodsSkuInfo"]["goodsSkuId"]) for r in items}
    if type(total) is not int or total<0 or len(items)!=min(20,max(0,total-(args.page-1)*20)) or len(keys)!=len(items):
        raise BrokerError("Pagination atau identitas baris stock opname berubah")
    return {"record_id":args.record_id,"status":task["status"],"rows":items,"total":total,"page":args.page,"page_size":20,
        "complete":args.page*20>=total,"task_digest":fingerprint(task),"evidence":"native_ui_contract_empty_live_account"}

def count_plan(broker,cookies,args):
    data=stocktake_items(broker,cookies,args)
    if data["status"]!="taking" or not args.acknowledge_physical_count:
        raise Denied("Hanya tugas sedang dihitung dengan konfirmasi hasil hitung fisik")
    matches=[r for r in data["rows"] if r["warehouseShelfCellId"]==args.slot_id and r["goodsSkuInfo"]["goodsSkuId"]==args.goods_sku_id]
    if len(matches)!=1:
        raise Denied("Baris SKU dan slot tidak ditemukan atau ambigu")
    row=matches[0]
    if type(row.get("currentStockNum")) not in (int,str) or not str(row["currentStockNum"]).isdigit():
        raise Denied("Jumlah stok sistem belum terverifikasi")
    return TAKE+"saveTakeTakeStorage",{"warehouseTakeStockTaskId":args.record_id,"dataList":[{
        "goodsSkuId":args.goods_sku_id,"goodsSkuOuterId":row["goodsSkuInfo"]["goodsSkuOuterId"],
        "warehouseShelfCellId":args.slot_id,"takeStockNum":args.counted_quantity,"appNote":args.note}]},{
        "record_id":args.record_id,"row":row,"task_digest":data["task_digest"],"counted_quantity":args.counted_quantity,
        "difference":args.counted_quantity-int(row["currentStockNum"]),"submit":False,"stock_adjustment":False}

def verify_count(broker,cookies,args):
    data=stocktake_items(broker,cookies,args)
    matches=[r for r in data["rows"] if r["warehouseShelfCellId"]==args.slot_id and r["goodsSkuInfo"]["goodsSkuId"]==args.goods_sku_id]
    if data["status"]!="taking" or len(matches)!=1 or str(matches[0].get("takeStockNum"))!=str(args.counted_quantity) or (matches[0].get("appNote") or "")!=args.note:
        raise BrokerError("Hasil hitung belum terverifikasi; periksa tugas sebelum mencoba ulang")
    return True

def plan(broker,cookies,action,args):
    if action=="stocktake_count":
        return count_plan(broker,cookies,args)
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
