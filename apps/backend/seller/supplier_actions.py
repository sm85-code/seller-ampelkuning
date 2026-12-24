"""Official EasyBoss supplier delete form captured with upstream write blocked."""
from seller.easyboss import Denied
from seller.warehouse_details import target

DELETE="/api/warehouse/goods_supplier/batchDelete"

def plan(broker,cookies,args):
    row=target(broker,cookies,args,"purchase_suppliers","goodsSupplierId")
    # Do not infer that missing counters mean zero. Only an unused supplier is eligible.
    if any(type(row.get(k)) not in (int,str) or str(row[k])!="0" for k in ("goodsNum","purchaseNum")):
        raise Denied("Pemasok terkait barang/pembelian atau penghitung belum terverifikasi")
    return DELETE,{"goodsSupplierIds":[args.record_id]},row
