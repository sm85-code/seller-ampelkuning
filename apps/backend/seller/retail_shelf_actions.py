"""Exact retail SKU and shelf contracts from the official EasyBoss page modules.

All upstream mutations are planned here and dispatched only by execute_native
after its existing actor/account/session/parameter-bound confirmation.
"""
from hashlib import sha256
from urllib.parse import urlencode
import json
import re

from seller.easyboss import BrokerError, Denied
from seller.mcp_read import request_json, xhr, project, rows, string_ids, page_info

SHELF_ROOT="/api/warehouse/setting/"
RETAIL_LIST="/api/warehouse/goods/searchGoodsSkuList"
RETAIL_SAVE="/api/warehouse/goods/batchSetGoodsSkuQuantitySectionPrice"
READS={"easyboss_native_shelf_list","easyboss_native_retail_goods"}
ACTIONS={"shelf_add","shelf_rename","shelf_delete","shelf_expand","retail_prices"}
SHELF_FIELDS=("warehouseShelfId","warehouseId","shelfName","shelfPrefix","shelfRows","shelfColumns","shelfConnector","cellType")
CELL_FIELDS=("warehouseShelfCellId","warehouseShelfCellCode","stockNum","useStatus","cellType","stuffCount")
SKU_FIELDS=("goodsSkuId","goodsSkuOuterId","goodsName","goodsSkuSubName","goodsMode","goodsStatus")

def checked(result):
    if result.get("result") not in ("success",True) or result.get("errors"):
        raise BrokerError("Respons retail/rak tidak tersedia")
    return result

def fingerprint(value):
    return sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()

def shelf_list(broker,cookies,warehouse_id):
    warehouses=xhr(broker,cookies,"warehouse_list",{})["warehouses"]
    if sum(str(w.get("warehouseId"))==warehouse_id for w in warehouses)!=1:
        raise Denied("Gudang tidak terverifikasi")
    data=checked(request_json(broker,cookies,"GET",SHELF_ROOT+"getWarehouseShelf?"+urlencode(
        {"warehouseId":warehouse_id,"warehouseShelfId":"","needCell":"true"}),None))
    secrets=[c["value"] for c in cookies]
    result=[]
    for raw in rows(data,"warehouseShelfList"):
        item=string_ids(project(raw,SHELF_FIELDS,secrets),("warehouseShelfId","warehouseId"))
        if item.get("warehouseId")!=warehouse_id or not item.get("warehouseShelfId"):
            raise BrokerError("Identitas rak berubah")
        cells=raw.get("cells")
        if not isinstance(cells,list) or len(cells)>10000:
            raise BrokerError("Skema slot rak berubah")
        item["cells"]=[string_ids(project(c,CELL_FIELDS,secrets),("warehouseShelfCellId",)) for c in cells]
        result.append(item)
    return result

def retail_list(broker,cookies,args):
    data=checked(request_json(broker,cookies,"POST",RETAIL_LIST,{"page":args.page,"pageSize":20,
        "sortField":"gmtCreate","sortType":"desc","goodsSkuOuterIds":"","goodsSkuOuterIdsRp":"ss",
        "goodsName":"","goodsNameRp":"ss","isOfflineRetailGoodsSku":"1" if args.registered else "0"}))
    secrets=[c["value"] for c in cookies]
    result=[]
    for raw in rows(data,"goodsSkuList"):
        item=string_ids(project(raw,SKU_FIELDS,secrets),("goodsSkuId","goodsSkuOuterId"))
        if not item.get("goodsSkuId") or not item.get("goodsSkuOuterId"):
            raise BrokerError("Identitas SKU retail berubah")
        tiers=raw.get("quantitySectionPriceList",[])
        if not isinstance(tiers,list) or len(tiers)>100:
            raise BrokerError("Skema harga retail berubah")
        item["quantitySectionPriceList"]=[project(t,("min","max","price"),secrets) for t in tiers]
        if args.registered and not item["quantitySectionPriceList"]:
            raise BrokerError("Harga SKU retail belum terverifikasi")
        result.append(item)
    total=data.get("total")
    if type(total) is not int or total<0 or len(result)!=min(20,max(0,total-(args.page-1)*20)):
        raise BrokerError("Pagination retail berubah")
    return {"rows":result,"total":total,"registered":args.registered,**page_info(total,args)}

def status(broker,cookies,name,args):
    if name=="easyboss_native_shelf_list":
        shelves=shelf_list(broker,cookies,args.warehouse_id)
        return {"warehouse_id":args.warehouse_id,"shelves":shelves,"total":len(shelves)}
    return retail_list(broker,cookies,args)

def one(records,key,value):
    matches=[r for r in records if r.get(key)==value]
    if len(matches)!=1:
        raise Denied("Target tidak ditemukan atau ambigu pada daftar akun ini")
    return matches[0]

def plan(broker,cookies,action,args):
    if action=="retail_prices":
        row=one(retail_list(broker,cookies,args)["rows"],"goodsSkuId",args.record_id)
        tiers=[]
        minimum=1
        if not args.tiers and (not args.registered or not args.acknowledge_clear):
            raise Denied("Hapus harga retail memerlukan konfirmasi dampak pada SKU terdaftar")
        for i,t in enumerate(args.tiers):
            if (t.max_quantity is None and i!=len(args.tiers)-1) or (t.max_quantity is not None and t.max_quantity<minimum):
                raise Denied("Rentang jumlah retail tidak berurutan")
            tiers.append({"min":minimum,"max":t.max_quantity if t.max_quantity is not None else "","price":t.price})
            minimum=(t.max_quantity or 0)+1
        return RETAIL_SAVE,{"goodsSkuQuantitySectionPriceList":[{"goodsSkuId":args.record_id,
            "goodsSkuOuterId":row["goodsSkuOuterId"],"quantitySectionPriceList":tiers}]},row
    shelves=shelf_list(broker,cookies,args.warehouse_id)
    if action=="shelf_add":
        if any(s.get("shelfName")==args.name or s.get("shelfPrefix")==args.prefix for s in shelves):
            raise Denied("Nama atau prefiks rak sudah dipakai")
        codes={f"{args.prefix}{r:02d}{args.connector}{c:02d}" for r in range(1,args.rows+1) for c in range(1,args.columns+1)}
        if any(c.get("warehouseShelfCellCode") in codes for s in shelves for c in s["cells"]):
            raise Denied("Kode slot rak bertabrakan")
        return SHELF_ROOT+"saveWarehouseShelf",{"warehouseId":args.warehouse_id,"warehouseShelfId":"",
            "shelfName":args.name,"shelfPrefix":args.prefix,"shelfRows":args.rows,"shelfColumns":args.columns,
            "shelfConnector":args.connector,"cellType":args.cell_type},{"shelves_digest":fingerprint(shelves),"new_cell_count":len(codes)}
    row=one(shelves,"warehouseShelfId",args.record_id)
    target={**{k:v for k,v in row.items() if k!="cells"},"cell_count":len(row["cells"]),"cells_digest":fingerprint(row["cells"])}
    if action=="shelf_expand":
        # The official edit form sends the existing identity/name/prefix/connector/type.
        # Only monotonically expand a complete, empty grid; no renumbering or shrinking.
        old_rows,old_columns=row.get("shelfRows"),row.get("shelfColumns")
        if any(type(v) not in (str,int) or not re.fullmatch(r"[1-9][0-9]{0,2}",str(v)) or int(v)>100 for v in (old_rows,old_columns)):
            raise BrokerError("Ukuran rak belum terverifikasi")
        old_rows,old_columns=int(old_rows),int(old_columns)
        if args.rows<old_rows or args.columns<old_columns or (args.rows,args.columns)==(old_rows,old_columns):
            raise Denied("Perluasan harus menambah baris/kolom tanpa pengurangan")
        name,prefix,connector,cell_type=(row.get(k) for k in ("shelfName","shelfPrefix","shelfConnector","cellType"))
        if (not isinstance(name,str) or not name or name.strip()!=name or len(name)>100
            or any(not isinstance(v,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,5}",v) for v in (prefix,connector))
            or str(cell_type) not in ("1","2")):
            raise BrokerError("Spesifikasi rak belum terverifikasi")
        old_codes={f"{prefix}{r:02d}{connector}{c:02d}" for r in range(1,old_rows+1) for c in range(1,old_columns+1)}
        actual=[c.get("warehouseShelfCellCode") for c in row["cells"]]
        if len(actual)!=len(old_codes) or set(actual)!=old_codes or any(
            type(c.get("stockNum")) not in (int,str) or str(c["stockNum"])!="0" or c.get("useStatus") not in ("normal","stock_empty")
            for c in row["cells"]):
            raise Denied("Perluasan hanya untuk rak kosong dengan grid lengkap")
        new_codes={f"{prefix}{r:02d}{connector}{c:02d}" for r in range(1,args.rows+1) for c in range(1,args.columns+1)}
        if any(c.get("warehouseShelfCellCode") in new_codes for other in shelves if other["warehouseShelfId"]!=args.record_id for c in other["cells"]):
            raise Denied("Kode slot rak bertabrakan")
        return SHELF_ROOT+"saveWarehouseShelf",{"warehouseId":args.warehouse_id,"warehouseShelfId":args.record_id,
            "shelfName":name,"shelfPrefix":prefix,"shelfRows":args.rows,"shelfColumns":args.columns,
            "shelfConnector":connector,"cellType":str(cell_type)},{**target,"shelves_digest":fingerprint(shelves),"additional_cells":len(new_codes-old_codes)}
    if action=="shelf_rename":
        if any(s["warehouseShelfId"]!=args.record_id and s.get("shelfName")==args.name for s in shelves):
            raise Denied("Nama rak sudah dipakai")
        return SHELF_ROOT+"updateWarehouseShelfName",{"warehouseShelfId":args.record_id,"shelfName":args.name},target
    if not args.acknowledge_delete or any(type(c.get("stockNum")) not in (int,str) or str(c["stockNum"])!="0" or c.get("useStatus") not in ("normal","stock_empty") for c in row["cells"]):
        raise Denied("Hanya rak tanpa stok dan tanpa slot terpakai; konfirmasi dampak wajib")
    return SHELF_ROOT+"deleteWarehouseShelf",{"warehouseShelfId":args.record_id},target
