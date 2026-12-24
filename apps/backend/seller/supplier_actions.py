"""Official EasyBoss supplier forms captured with upstream writes blocked."""
from urllib.parse import urlencode
from seller.easyboss import BrokerError, Denied
from seller.mcp_read import request_json,rows,project
from seller.warehouse_details import target

ROOT="/api/warehouse/goods_supplier/"
DELETE=ROOT+"batchDelete"
ACTIONS={"supplier_delete","supplier_create","supplier_rename"}
OPTIONAL_FIELDS=("homeUrl","purchaseUrl","arrivalDays","accountNote","address","contactName","contactPhone",
    "companyPhone","wangwang","email","qq","bankName","bankCardNumber","bankCardOwnerName")

def name_available(broker,cookies,name):
    data=request_json(broker,cookies,"POST",ROOT+"checkSupplierShopNameExists",{"shopName":name})
    if data.get("result") not in ("success",True) or type(data.get("isExists")) is not int or data["isExists"] not in (0,1):
        raise BrokerError("Pemeriksaan nama pemasok belum terverifikasi")
    if data["isExists"]:
        raise Denied("Nama pemasok sudah dipakai")

def prepare(broker,cookies,action,args):
    if action=="supplier_delete":
        return plan(broker,cookies,args)
    name_available(broker,cookies,args.name)
    if action=="supplier_create":
        return ROOT+"addSupplier",{"shopName":args.name,"source":"other","settlementMethod":"payBeforeDelivery","paymentMethod":"bank",
            **{k:"" for k in OPTIONAL_FIELDS}},{"name":args.name,"source":"other","settlement_method":"payBeforeDelivery"}
    raw=request_json(broker,cookies,"GET",ROOT+"getSupplierList?"+urlencode({"page":args.page,"pageSize":20,"source":"","sortField":"gmtCreate","sortType":"descending"}),None)
    if raw.get("result") not in ("success",True):
        raise BrokerError("Daftar pemasok belum terverifikasi")
    matches=[r for r in rows(raw,"list") if isinstance(r,dict) and str(r.get("goodsSupplierId"))==args.record_id]
    if len(matches)!=1:
        raise Denied("Pemasok tidak ditemukan atau ambigu")
    row=matches[0]
    # This narrow rename path preserves the captured minimal form only. Never
    # resend populated contacts, banking details, or unrecognized form fields.
    allowed={"goodsSupplierId","shopName","source","sourceName","settlementMethod","paymentMethod","gmtCreate","gmtLastPurchase",
             "goodsNum","purchaseNum","printSort","returnRate","abnormalRate","deliveryTimeliness",*OPTIONAL_FIELDS}
    if (set(row)-allowed or row.get("source")!="other" or row.get("settlementMethod") not in ("payBeforeDelivery","cash")
        or any(row.get(k) not in (None,"") for k in OPTIONAL_FIELDS)
        or any(type(row.get(k)) not in (int,str) or str(row[k])!="0" for k in ("goodsNum","purchaseNum"))):
        raise Denied("Rename hanya untuk pemasok Other yang belum dipakai dan tanpa detail tambahan")
    fields=project(row,("goodsSupplierId","shopName","source","settlementMethod","paymentMethod",*OPTIONAL_FIELDS),[c["value"] for c in cookies])
    if not fields.get("shopName") or any(fields[k] is None and row[k] is not None for k in fields):
        raise BrokerError("Identitas pemasok belum terverifikasi")
    return ROOT+"saveSupplier",{**fields,"shopName":args.name},{"record_id":args.record_id,"previous_name":fields["shopName"],"name":args.name,"before":fields}


def plan(broker,cookies,args):
    row=target(broker,cookies,args,"purchase_suppliers","goodsSupplierId")
    # Do not infer that missing counters mean zero. Only an unused supplier is eligible.
    if any(type(row.get(k)) not in (int,str) or str(row[k])!="0" for k in ("goodsNum","purchaseNum")):
        raise Denied("Pemasok terkait barang/pembelian atau penghitung belum terverifikasi")
    return DELETE,{"goodsSupplierIds":[args.record_id]},row
