"""Exact packaging UI mutations, with all real writes blocked during discovery."""
from urllib.parse import urlencode
from hashlib import sha256
import json
from seller.easyboss import Denied,BrokerError
from seller.mcp_catalog import WarehouseGoods
from seller.mcp_read import xhr,request_json
from seller.warehouse_operations import LISTS,project_operations

ROOT="/api/warehouse/packaging/"
PATHS={"packaging_add":ROOT+"addPackaging","packaging_edit":ROOT+"savePackaging",
       "packaging_stock":ROOT+"setPackagingStock","packaging_delete":ROOT+"deletePackaging"}

def plan(broker,cookies,action,args):
    if action=="packaging_add":
        # Search was observed in the official form. Fail closed on an incomplete
        # result or a matching name; never blindly create a duplicate.
        path=LISTS["warehouse_packaging"][1]+"?"+urlencode({"page":1,"pageSize":20,"packagingCodesRp":"ss","name":args.name})
        raw=request_json(broker,cookies,"GET",path,None)
        if raw.get("result") not in ("success",True):
            raise BrokerError("Pencarian kemasan gagal")
        data=project_operations("warehouse_packaging",raw,WarehouseGoods(),[c["value"] for c in cookies])
        if not data["complete"] or len(data["rows"])!=data["total"] or any(not isinstance(r.get("name"),str) or r["name"].casefold()==args.name.casefold() for r in data["rows"]):
            raise Denied("Nama kemasan sudah ada atau daftar pencarian belum lengkap")
        target={"matching_row_count":data["total"],"search_snapshot_sha256":sha256(json.dumps(data["rows"],sort_keys=True,separators=(",",":")).encode()).hexdigest()}
        packaging_id=""
    else:
        data=xhr(broker,cookies,"warehouse_packaging",{"page":args.page,"page_size":20})
        matches=[r for r in data["rows"] if r.get("packagingId")==args.packaging_id]
        if len(matches)!=1:
            raise Denied("Kemasan tidak ditemukan atau ambigu pada halaman akun ini")
        target=matches[0]
        packaging_id=args.packaging_id
    if action in ("packaging_add","packaging_edit"):
        fields={"packagingId":packaging_id,"name":args.name,"price":str(args.price),
                "length":str(args.length_cm),"width":str(args.width_cm),"height":str(args.height_cm),
                "weight":str(args.weight_g),"remark":args.remark}
    elif action=="packaging_stock":
        if type(target.get("availableStockNum")) is not int or target["availableStockNum"]<0:
            raise BrokerError("Jumlah stok kemasan belum terverifikasi")
        fields={"mode":"fixed","stockNum":str(args.stock),"addStockNum":"0","subStockNum":"0",
                "remark":args.remark,"packagingId":packaging_id}
    else:
        if not args.acknowledge_product_reference_removal:
            raise Denied("Penghapusan juga menghapus referensi kemasan pada produk")
        fields={"packagingIds":[packaging_id]}
    return PATHS[action],fields,target
