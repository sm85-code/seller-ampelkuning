"""Price Warning and ERP migration contracts from the official UI modules.

The configuration getter can initialize state: it is deliberately a confirmed
write-scope action. File imports require a bounded, structurally validated XLSX,
and raw content is never persisted in confirmation proofs or audit parameters.
"""
import base64
import binascii
from hashlib import sha256
from decimal import Decimal, InvalidOperation
from io import BytesIO
import json
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile, BadZipFile
from seller.easyboss import BrokerError, Denied
from seller.mcp_read import request_json, project

PRICE_ROOT="/api/common/price_warning/"
MOVE_ROOT="/api/warehouse/goods_move/"
MAX_FILE_BYTES=256*1024
MAX_BASE64=((MAX_FILE_BYTES+2)//3)*4
IMPORT_TOOL="easyboss_native_move_goods_import"
PO_IMPORT_TOOL="easyboss_native_import_purchase_orders"
READS={"easyboss_native_price_warning_calculate","easyboss_native_move_goods_options"}
ACTIONS={"price_warning_init","price_warning_save","move_goods_import"}
SOURCE_MODES={
    "bs":["goods:single","match","storage"],
    "jl":["goods:single","goods:bundle","match","storage"],
    "qy":["goods:single","goods:bundle","match","shelf","storage"],
    "dxm":["goods:single","goods:bundle","shelf","storage"],
    "jst":["goods:single","goods:bundle","shelf","storage"],
    "ms":["goods:single","goods:bundle","storage"],
    "mbhw":["goods:single","goods:bundle","storage"],
}
IMPORT_PATHS={"goods":"importMoveGoods","match":"importMatchGoodsSku","storage":"importMoveGoodsStorage","shelf":"importWarehouseShelfCell"}
PRICE_FIELDS=("status","warningWay","currency","costType","defaultOriginPrice","isMoreCost","platformChargePercent",
    "wastageChargePercent","withdrawChargePercent","otherChargeAmount","logisticsFixedCharge","profitPercent")
# Metadata may be returned by the initializer and must be preserved unchanged.
PRICE_METADATA=("priceWarningConfigId","appAccountId","subAppAccountId","gmtCreate","gmtModified")
NS="{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"

def checked(result):
    if result.get("result") not in ("success",True) or result.get("errors"):
        raise BrokerError("Respons Price Warning/Move Goods belum terverifikasi")
    return result

def digest(data):
    return sha256(json.dumps(data,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()

def settings_fields(s):
    if s.status=="normal" and (s.default_origin_price<=0 or s.profit_percent<=0):
        raise Denied("Konfigurasi aktif memerlukan harga pokok dan margin positif")
    return {"status":s.status,"warningWay":s.warning_way,"currency":s.currency,"costType":"originPrice",
        "defaultOriginPrice":s.default_origin_price,"isMoreCost":"1" if s.more_cost else "0",
        "platformChargePercent":s.platform_charge_percent,"wastageChargePercent":s.wastage_charge_percent,
        "withdrawChargePercent":s.withdraw_charge_percent,"otherChargeAmount":s.other_charge_amount,
        "logisticsFixedCharge":s.logistics_fixed_charge,"profitPercent":s.profit_percent}

def equivalent_config(actual,expected):
    # The UI returns numeric fields as either JSON numbers or strings.
    numeric=set(PRICE_FIELDS)-{"status","warningWay","currency","costType","isMoreCost"}
    try:
        return all(Decimal(str(actual[k]))==Decimal(str(expected[k])) if k in numeric else str(actual[k])==str(expected[k]) for k in PRICE_FIELDS)
    except (InvalidOperation,KeyError):
        return False

def read_config(broker,cookies):
    raw=checked(request_json(broker,cookies,"GET",PRICE_ROOT+"getAndInitPriceWarningConfig",None)).get("priceWarningConfig")
    if not isinstance(raw,dict):
        raise BrokerError("Skema konfigurasi Price Warning berubah")
    secrets=[c["value"] for c in cookies]
    visible=project(raw,PRICE_FIELDS,secrets)
    if set(visible)!=set(PRICE_FIELDS) or any(v is None for v in visible.values()):
        raise BrokerError("Konfigurasi Price Warning belum lengkap")
    return raw,visible

def status(broker,cookies,name,args):
    if name=="easyboss_native_move_goods_options":
        return {"sources":SOURCE_MODES,"file_format":"xlsx","max_file_bytes":MAX_FILE_BYTES,
            "max_data_rows":3000,"qy_goods_max_data_rows":1000,"preview":"structural only; source columns not validated upstream",
            "requires_currency":["mbhw:goods:single"]}
    config=settings_fields(args.settings)
    raw=checked(request_json(broker,cookies,"POST",PRICE_ROOT+"calculateProfit",{
        "salePrice":args.sale_price,"sourceOriginPrice":args.source_origin_price,
        "priceWarningConfigInfo":json.dumps(config,separators=(",",":"),ensure_ascii=False)}))
    value=project(raw.get("calculateResult"),("profit","profitPercent","suggestedMinPrice","isWarning"),[c["value"] for c in cookies])
    if value.get("isWarning") not in (0,1,True,False):
        raise BrokerError("Skema hasil kalkulator berubah")
    missing=[k for k in ("profit","profitPercent","suggestedMinPrice") if value.get(k) is None]
    # Official CalculatorBox formula: sale - purchase - logistics - other
    # costs - sale * (platform commission + withdrawal + wastage); margin
    # is profit / purchase cost, not profit / sale. Keep the estimate separate
    # from native data; native responses in this account omit numeric fields.
    result={"calculation":value,"currency":args.settings.currency,"missing_fields":missing}
    if missing:
        d=lambda v:Decimal(str(v))
        sale,cost=d(args.sale_price),d(args.source_origin_price)
        rate=(d(args.settings.platform_charge_percent)+d(args.settings.withdraw_charge_percent)+d(args.settings.wastage_charge_percent))/100 if args.settings.more_cost else Decimal(0)
        fixed=d(args.settings.other_charge_amount)+d(args.settings.logistics_fixed_charge) if args.settings.more_cost else Decimal(0)
        profit=sale-cost-fixed-sale*rate
        margin=profit/cost*100
        minimum=(cost*(1+d(args.settings.profit_percent)/100)+fixed)/(1-rate) if rate<1 else None
        result["local_estimate"]={"profit":format(profit,".2f"),"profitPercent":format(margin,".2f"),"suggestedMinPrice":format(minimum,".2f") if minimum is not None else None,
            "isWarning":margin<d(args.settings.profit_percent),"source":"official UI formula; not native calculation result"}
    return result

def workbook(args, max_rows=None):
    try:
        data=base64.b64decode(args.file_base64,validate=True)
        if not data or len(data)>MAX_FILE_BYTES:
            raise ValueError()
        with ZipFile(BytesIO(data)) as book:
            entries=book.infolist()
            names={x.filename for x in entries}
            if (len(entries)!=len(names) or len(entries)>256 or sum(x.file_size for x in entries)>8*1024*1024
                or not {"[Content_Types].xml","xl/workbook.xml"}<=names
                or any(x.flag_bits&1 or x.filename.startswith("/") or ".." in x.filename.split("/") or "\\" in x.filename
                    or not x.filename.endswith((".xml",".rels","/")) or "externalLinks/" in x.filename for x in entries)):
                raise ValueError()
            sheets=sorted(n for n in names if re.fullmatch(r"xl/worksheets/sheet[1-9][0-9]*\.xml",n))
            if not sheets:
                raise ValueError()
            counts=[]
            # Reject unsafe document declarations and formula cells; do not echo cell data.
            for name in sorted(names):
                if name.endswith("/"):
                    continue
                raw=book.read(name)
                if b"\x00" in raw or b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
                    raise ValueError()
                root=ET.fromstring(raw)
                if any(e.get("TargetMode","").lower()=="external" for e in root.iter()):
                    raise ValueError()
                if name not in sheets:
                    continue
                if root.tag!=NS+"worksheet" or root.find(".//"+NS+"f") is not None:
                    raise ValueError()
                counts.append(max(0,len(root.findall(".//"+NS+"row"))-1))
            total=sum(counts)
            if total<1 or total>(max_rows if max_rows is not None else (1000 if args.source=="qy" and args.operation=="goods" else 3000)):
                raise ValueError()
    except (ValueError,TypeError,RuntimeError,NotImplementedError,BadZipFile,ET.ParseError,binascii.Error):
        raise Denied("Berkas XLSX tidak valid, berisi rumus/tautan eksternal, atau melampaui batas") from None
    return data,{"file_sha256":sha256(data).hexdigest(),"file_bytes":len(data),"data_rows":total,"worksheets":len(counts)}

def plan(action,args):
    if action=="price_warning_init":
        if not args.acknowledge_initialization:
            raise Denied("GET ini dapat menginisialisasi konfigurasi; konfirmasi dampak wajib")
        return PRICE_ROOT+"getAndInitPriceWarningConfig",{},{"may_initialize":True}
    if action=="price_warning_save":
        return PRICE_ROOT+"savePriceWarningConfig",settings_fields(args.settings),{"expected_config_sha256":args.expected_config_sha256}
    key="goods:"+str(args.goods_mode) if args.operation=="goods" else args.operation
    if (key not in SOURCE_MODES[args.source] or (args.operation!="goods" and args.goods_mode is not None)
        or (args.currency is not None)!=(args.source=="mbhw" and key=="goods:single")):
        raise Denied("Kombinasi ERP/jenis impor/mata uang tidak didukung oleh form resmi")
    data,meta=workbook(args)
    fields={"source":args.source}
    if args.goods_mode is not None:fields["goodsMode"]=args.goods_mode
    if args.currency is not None:fields["currency"]=args.currency
    return MOVE_ROOT+IMPORT_PATHS[args.operation],fields,{**meta,"preview":"local structural validation only"}

def dispatch(broker,cookies,action,args,path,fields):
    if action=="price_warning_init":
        raw,visible=read_config(broker,cookies)
        return {"result":"success"},{"config":visible,"config_sha256":digest(raw),"completion_verified":True}
    if action=="price_warning_save":
        raw,visible=read_config(broker,cookies)
        if digest(raw)!=args.expected_config_sha256 or visible["currency"]!=fields["currency"] or not set(raw)<=set(PRICE_FIELDS+PRICE_METADATA):
            raise Denied("Konfigurasi berubah atau memiliki field yang belum terverifikasi")
        # The UI submits the complete fetched configuration with edited known fields.
        secrets=[c["value"] for c in cookies]
        metadata=project(raw,PRICE_METADATA,secrets)
        if any(metadata[k] is None and raw[k] is not None for k in metadata):
            raise Denied("Metadata konfigurasi tidak valid")
        result=checked(request_json(broker,cookies,"POST",path,{**metadata,**fields}))
        saved,observed=read_config(broker,cookies)
        if not equivalent_config(observed,fields):
            raise BrokerError("Konfigurasi tersimpan belum sesuai; periksa native sebelum mengulang")
        return result,{"config":observed,"config_sha256":digest(saved),"completion_verified":True}
    data,meta=workbook(args)
    result=checked(request_json(broker,cookies,"POST",path,fields,files={"file":("import.xlsx",data,"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}))
    message=result.get("message")
    if not isinstance(message,dict) or not isinstance(message.get("reasonList"),list) or message["reasonList"]:
        raise BrokerError("Hasil impor belum tuntas atau berisi kegagalan; periksa gudang sebelum mencoba lagi")
    return result,{**meta,"native_error_count":len(message["reasonList"]),"completion_verified":False,
        "verification":"Native reports no row errors; imported objects require reconciliation in the destination list."}

def purchase_import_plan(broker,cookies,args):
    from seller.mcp_read import xhr
    from seller.retail_shelf_actions import one
    if not args.acknowledge_purchase_import:
        raise Denied("Impor dapat membuat PO nyata; persetujuan wajib")
    warehouse=one(xhr(broker,cookies,"warehouse_list",{})["warehouses"],"warehouseId",args.warehouse_id)
    data,meta=workbook(args,max_rows=1000)
    return "/api/warehouse/goods_purchase/importGoodsPurchaseOrder",{"warehouseId":args.warehouse_id},{
        **meta,"warehouse":warehouse,"preview":"local structural validation only; no upstream import","purchase_order_import":True}

def purchase_import_dispatch(broker,cookies,args,path,fields):
    data,meta=workbook(args,max_rows=1000)
    response=checked(request_json(broker,cookies,"POST",path,fields,files={
        "importFile":("purchase-orders.xlsx",data,"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")}))
    result=response.get("message",response)
    if not isinstance(result,dict) or result.get("reasonList")!=[] or result.get("failCnt")!=0 or type(result.get("successCnt")) is not int or result["successCnt"]<=0:
        raise BrokerError("Hasil impor PO belum terverifikasi atau sebagian gagal; periksa daftar sebelum mengulang")
    return response,{**meta,"reported_success_count":result["successCnt"],"reported_failure_count":0}
