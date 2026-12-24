"""Typed actions from official EasyBoss PO, pack, price-template and boost forms.

All dispatches use the shared native confirmation. PO creation is draft-only;
receipt is bounded to one verified SKU and slot. No shipping/cancellation changes.
"""
from datetime import datetime
from types import SimpleNamespace
from seller import product_lifecycle
from seller.easyboss import BrokerError, Denied
from seller.mcp_read import request_json, xhr, rows, project, string_ids
from seller.retail_shelf_actions import fingerprint, one
from seller.warehouse_followup import no_active_stocktake, all_slots

PO="/api/warehouse/goods_purchase/"
PACK="/api/order/package_auto_arrange_rule/"
BOOST="/api/platform/shopee/marketing/boost_item/"
TEMPLATE="/api/platform/shopee/move/price_template/"
ACTIONS={"draft_copy","po_create_draft","po_edit_draft","po_submit","po_approve","po_receive","pack_disable","pack_delete","price_template_delete","boost_toggle"}

def checked(result):
    if result.get("result") not in (True,"success") or result.get("errors"):
        raise BrokerError("Respons operasi native belum terverifikasi")
    return result

def warehouse(broker,cookies,wid):
    return one(xhr(broker,cookies,"warehouse_list",{})["warehouses"],"warehouseId",wid)

def quantity(v):
    if type(v) is int and v>=0:
        return v
    if isinstance(v,str) and v.isascii() and v.isdigit() and len(v)<=10:
        return int(v)
    raise Denied("Jumlah barang tidak terverifikasi")

PO_DETAIL="easyboss_native_purchase_order_detail"

def purchase_lookup(broker,cookies,args,tab):
    from seller.warehouse_catalog_extra import PO_FILTERS
    raw=checked(request_json(broker,cookies,"POST",PO+"searchGoodsPurchaseOrderList",{**PO_FILTERS,"tab":tab,"page":args.page,"pageSize":20}))
    data=rows(raw,"list")
    total=raw.get("total")
    if type(total) is not int or len(data)!=min(20,max(0,total-(args.page-1)*20)):
        raise BrokerError("Pagination PO tidak konsisten")
    matches=[r for r in data if isinstance(r,dict) and str(r.get("goodsPurchaseOrderId") or "")==args.record_id]
    if len(matches)!=1:
        raise Denied("PO tidak ditemukan atau ambigu pada halaman akun ini")
    return matches[0]

def purchase_detail(broker,cookies,args):
    row=purchase_lookup(broker,cookies,args,args.tab)
    secrets=[c["value"] for c in cookies]
    values=string_ids(project(row,("goodsPurchaseOrderId","goodsPurchaseOrderInternalSn","status","createType","customCurrency","gmtCustomCreate","gmtPredictArrival","accountNote","goodsPurchaseOrderAmount","shippingFee","otherFee","goodsPurchaseTotalNum","receiveNum"),secrets),("goodsPurchaseOrderId",))
    for key,fields in (("warehouse",("warehouseId","warehouseName")),("goodsPurchaseOrderSupplier",("goodsSupplierId","shopName"))):
        if isinstance(row.get(key),dict):
            values[key]=string_ids(project(row[key],fields,secrets),(fields[0],))
    lines=[string_ids(project(v,("goodsPurchaseOrderSkuId","goodsSkuId","goodsSkuOuterId","goodsName","purchaseNum","receiveNum","returnNum","purchasePrice","customPurchasePrice","totalPurchasePrice","boxSn"),secrets),("goodsPurchaseOrderSkuId","goodsSkuId")) for v in rows(row,"goodsPurchaseOrderSkuList")]
    return {"record_id":args.record_id,"detail":values,"lines":lines,"line_count":len(lines),"evidence":"official_ui_schema_no_populated_live_response"}

def edit_draft(broker,cookies,args):
    row=purchase_lookup(broker,cookies,args,"inDraft")
    if (row.get("status")!="inDraft" or row.get("createType")!="sku"
        or any(row.get(k)!="IDR" for k in ("customCurrency","customShippingFeeCurrency","customOtherFeeCurrency"))
        or str(row.get("goodsShareFeeType"))!="1" or row.get("shippingList")!=[]
        or quantity(row.get("confirmPaymentAmount",0))!=0 or not args.acknowledge_draft):
        raise Denied("Hanya draft PO SKU IDR tanpa pengiriman/pembayaran, dengan persetujuan eksplisit")
    supplier=row.get("goodsPurchaseOrderSupplier")
    wh=row.get("warehouse")
    if not isinstance(supplier,dict) or not isinstance(wh,dict):
        raise Denied("Supplier atau gudang PO belum terverifikasi")
    sid=str(supplier.get("goodsSupplierId") or "")
    wid=str(wh.get("warehouseId") or "")
    one(xhr(broker,cookies,"purchase_suppliers",{"page":args.supplier_page})["rows"],"goodsSupplierId",sid)
    warehouse(broker,cookies,wid)
    account=checked(request_json(broker,cookies,"GET","/api/auth/account/getAccountInfo",None))
    if not isinstance(account.get("extConfig"),dict) or account["extConfig"].get("currency")!="IDR":
        raise Denied("Mata uang akun bukan IDR")
    lines=rows(row,"goodsPurchaseOrderSkuList")
    changes={v.goods_sku_id:v for v in args.lines}
    ids=[str(v.get("goodsSkuId") or "") for v in lines]
    if (not 1<=len(lines)<=10 or len(set(ids))!=len(ids) or len(changes)!=len(args.lines)
        or not set(changes)<=set(ids)):
        raise Denied("Hanya SKU unik yang sudah ada dalam satu draft PO")
    payload=[]
    pages={}
    for item,sku_id in zip(lines,ids):
        line_id=str(item.get("goodsPurchaseOrderSkuId") or "")
        if not sku_id or not line_id or item.get("boxSn") not in (None,"") or quantity(item.get("receiveNum"))!=0 or quantity(item.get("returnNum"))!=0:
            raise Denied("Baris PO tidak terverifikasi atau sudah diterima/diretur")
        qty=quantity(item.get("purchaseNum"))
        price=quantity(item.get("customPurchasePrice"))
        if sku_id in changes:
            change=changes[sku_id]
            if change.sku_page not in pages:
                pages[change.sku_page]=xhr(broker,cookies,"warehouse_goods_single",{"page":change.sku_page})["goods"]
            sku=one(pages[change.sku_page],"goodsSkuId",sku_id)
            if sku.get("goodsMode")!="single" or sku.get("goodsStatus") not in ("normal","1"):
                raise Denied("SKU perubahan bukan SKU tunggal aktif")
            qty,price=change.quantity,change.unit_price
        if not 1<=qty<=100000 or price>1000000000:
            raise Denied("Jumlah/harga baris PO di luar batas")
        payload.append({"goodsSkuId":sku_id,"goodsPurchaseOrderSkuId":line_id,"purchaseNum":qty,"purchasePrice":price,"customPurchasePrice":price,"boxSn":""})
    shipping=quantity(row.get("customShippingFeeCurrencyPrice",row.get("shippingFee")))
    other=quantity(row.get("customOtherFeeCurrencyPrice",row.get("otherFee")))
    note=row.get("accountNote")
    created=row.get("gmtCustomCreate")
    arrival=row.get("gmtPredictArrival")
    if not all(type(v) is str for v in (note,created,arrival)) or len(note)>200 or not created or not arrival or max(len(created),len(arrival))>40 or max(shipping,other)>1000000000:
        raise Denied("Metadata draft PO tidak lengkap; gunakan editor native")
    total=sum(v["purchaseNum"]*v["purchasePrice"] for v in payload)+shipping+other
    fields={"goodsPurchaseOrderId":args.record_id,"supplierId":sid,"warehouseId":wid,
            "shippingFee":shipping,"otherFee":other,"gmtPredictArrival":arrival,"accountNote":note if args.note is None else args.note,
            "modifyNote":"","customCurrency":"IDR","customShippingFeeCurrency":"IDR","customOtherFeeCurrency":"IDR",
            "goodsShareFeeType":"1","updateShippingInformationType":"0","shippingInfoList":[{"platformOrderSn":"","waybillCode":"","logisticsName":""}],
            "createType":"sku","gmtCustomCreate":created,"isFromGoodsSuggest":0,"saveOption":"save","goodsSkuList":payload,
            "customOtherFeeCurrencyPrice":other,"customShippingFeeCurrencyPrice":shipping,"customCurrencyPrice":total}
    return PO+"updateGoodsPurchaseOrder",fields,{"record_id":args.record_id,"draft_only":True,"po_sha256":fingerprint(row),"total":total,"currency":"IDR","lines":payload}

def verify_draft_edit(broker,cookies,args,fields):
    row=purchase_lookup(broker,cookies,args,"inDraft")
    expected={v["goodsSkuId"]:(v["goodsPurchaseOrderSkuId"],v["purchaseNum"],v["customPurchasePrice"]) for v in fields["goodsSkuList"]}
    actual={str(v.get("goodsSkuId") or ""):(str(v.get("goodsPurchaseOrderSkuId") or ""),quantity(v.get("purchaseNum")),quantity(v.get("customPurchasePrice"))) for v in rows(row,"goodsPurchaseOrderSkuList")}
    if row.get("status")!="inDraft" or row.get("accountNote")!=fields["accountNote"] or actual!=expected:
        raise BrokerError("Perubahan draft belum terverifikasi; jangan ulangi sebelum memeriksa PO")
    return True

def po_row(broker,cookies,args):
    from seller.warehouse_catalog_extra import PO_FILTERS
    expected="inDraft" if args.operation=="submit" else "waitAudit"
    raw=checked(request_json(broker,cookies,"POST",PO+"searchGoodsPurchaseOrderList",{**PO_FILTERS,"tab":expected,"page":args.page,"pageSize":20}))
    data=rows(raw,"list")
    total=raw.get("total")
    if type(total) is not int or len(data)!=min(20,max(0,total-(args.page-1)*20)):
        raise BrokerError("Pagination PO tidak konsisten")
    row=one(data,"goodsPurchaseOrderId",args.record_id)
    if row.get("status")!=expected:
        raise Denied("Status PO tidak sesuai")
    lines=rows(row,"goodsPurchaseOrderSkuList")
    if not lines or any(quantity(v.get("purchaseNum"))==0 for v in lines):
        raise Denied("Rincian PO belum terverifikasi")
    return row,expected

def plan(broker,cookies,action,args):
    secrets=[c["value"] for c in cookies]
    if action=="draft_copy":
        if args.source_store_id==args.target_store_id or not args.acknowledge_draft_copy:
            raise Denied("Pilih dua toko berbeda dan setujui penyalinan draft")
        for store_id in (args.source_store_id,args.target_store_id):
            product_lifecycle.shop(broker,cookies,SimpleNamespace(platform="shopee",store_id=store_id))
        data=xhr(broker,cookies,"drafts_shopee",{"platform":"shopee","status":"unpublished","page":args.page,"page_size":20},[args.source_store_id])
        if any(row.get("shopId")!=args.source_store_id for row in data["drafts"]):
            raise Denied("Toko asal draft tidak terverifikasi")
        row=one(data["drafts"],"collectBoxDetailId",args.record_id)
        return "/api/platform/shopee/move/collect_box/copyCollectBoxDetail",{"targetShopIds":[args.target_store_id],"collectBoxDetailIds":[args.record_id]},{"source":row,"target_store_id":args.target_store_id,"draft_only":True}
    if action=="po_edit_draft":
        return edit_draft(broker,cookies,args)
    if action=="po_create_draft":
        if not args.acknowledge_draft:
            raise Denied("Konfirmasi pembuatan draft PO diperlukan")
        supplier=one(xhr(broker,cookies,"purchase_suppliers",{"page":args.supplier_page})["rows"],"goodsSupplierId",args.supplier_id)
        wh=warehouse(broker,cookies,args.warehouse_id)
        lines=getattr(args,"lines",None) or [args]
        if len({line.goods_sku_id for line in lines})!=len(lines):
            raise Denied("SKU PO tidak boleh duplikat")
        pages={}
        verified_skus=[]
        purchase_lines=[]
        for line in lines:
            if line.sku_page not in pages:
                pages[line.sku_page]=xhr(broker,cookies,"warehouse_goods_single",{"page":line.sku_page})["goods"]
            sku=one(pages[line.sku_page],"goodsSkuId",line.goods_sku_id)
            if sku.get("goodsMode")!="single" or sku.get("goodsStatus") not in ("normal","1"):
                raise Denied("SKU tunggal aktif belum terverifikasi")
            verified_skus.append(sku)
            purchase_lines.append({"goodsSkuId":line.goods_sku_id,"purchaseNum":line.quantity,"purchasePrice":line.unit_price,
                "customPurchasePrice":line.unit_price,"totalPurchasePrice":line.quantity*line.unit_price})
        account=checked(request_json(broker,cookies,"GET","/api/auth/account/getAccountInfo",None))
        if not isinstance(account.get("extConfig"),dict) or account["extConfig"].get("currency")!=args.currency:
            raise Denied("Gunakan mata uang akun native")
        try:
            for value in (args.created_at,args.arrival_at):
                if datetime.strptime(value,"%Y-%m-%d %H:%M:%S").strftime("%Y-%m-%d %H:%M:%S")!=value:
                    raise ValueError
            if args.arrival_at<args.created_at:
                raise ValueError
        except ValueError:
            raise Denied("Tanggal PO/estimasi tiba tidak valid") from None
        total=sum(line["totalPurchasePrice"] for line in purchase_lines)+args.shipping_fee+args.other_fee
        fields={"supplierId":args.supplier_id,"warehouseId":args.warehouse_id,"shippingFee":args.shipping_fee,"otherFee":args.other_fee,
            "gmtPredictArrival":args.arrival_at,"accountNote":args.note,"modifyNote":"","customCurrency":args.currency,
            "customShippingFeeCurrency":args.currency,"customOtherFeeCurrency":args.currency,"goodsShareFeeType":"1",
            "updateShippingInformationType":"0","shippingInfoList":[{"platformOrderSn":"","waybillCode":"","logisticsName":""}],
            "createType":"sku","gmtCustomCreate":args.created_at,"isFromGoodsSuggest":0,"saveOption":"save",
            "goodsSkuList":purchase_lines,
            "customOtherFeeCurrencyPrice":args.other_fee,"customShippingFeeCurrencyPrice":args.shipping_fee,"customCurrencyPrice":total}
        target={"supplier":supplier,"warehouse":wh,"total":total,"currency":args.currency,"draft_only":True}
        if getattr(args,"lines",None):
            target["skus"]=verified_skus
        else:
            target["sku"]=verified_skus[0]
        return PO+"addGoodsPurchaseOrder",fields,target
    if action in ("po_submit","po_approve"):
        row,expected=po_row(broker,cookies,args)
        if not args.acknowledge_purchase:
            raise Denied("Konfirmasi dampak pembelian diperlukan")
        fields={"goodsPurchaseOrderIds":[args.record_id]}
        if action=="po_approve":
            fields.update(pass_=1,reason="")
            fields["pass"]=fields.pop("pass_")
        return PO+("batchSubmitAuditGoodsPurchaseOrder" if action=="po_submit" else "batchAuditGoodsPurchaseOrder"),fields,{
            "record":project(row,("goodsPurchaseOrderId","goodsPurchaseOrderInternalSn","status","customCurrency","goodsPurchaseOrderAmount","goodsPurchaseTotalNum"),secrets),
            "status":expected,"line_count":len(row["goodsPurchaseOrderSkuList"]),"po_sha256":fingerprint(row)}
    if action=="po_receive":
        if not args.acknowledge_stock_receipt:
            raise Denied("Konfirmasi penerimaan stok diperlukan")
        no_active_stocktake(broker,cookies)
        raw=checked(request_json(broker,cookies,"POST",PO+"searchGoodsPurchaseOrderReceiveList",{"goodsPurchaseOrderInternalSnOrWaybillCode":args.order_number,"tab":"hasSend"}))
        candidates=[v for v in rows(raw,"list") if v.get("goodsPurchaseOrderInternalSn")==args.order_number]
        row=one(candidates,"goodsPurchaseOrderId",args.record_id)
        if row.get("status")!="hasSend" or row.get("createType")!="sku" or str(row.get("warehouse",{}).get("warehouseId"))!=args.warehouse_id:
            raise Denied("PO belum dikirim, bukan SKU biasa, atau gudang berbeda")
        lines=getattr(args,"lines",None) or [args]
        if len({line.goods_sku_id for line in lines})!=len(lines):
            raise Denied("SKU penerimaan tidak boleh duplikat")
        items=rows(row,"goodsPurchaseOrderSkuList")
        slots=all_slots(broker,cookies,args.warehouse_id)
        receipt_lines=[]
        verified_lines=[]
        for line in lines:
            item=one(items,"goodsSkuId",line.goods_sku_id)
            remaining=quantity(item.get("purchaseNum"))-quantity(item.get("receiveNum"))-quantity(item.get("returnNum"))
            if item.get("boxSn") not in (None,"") or remaining<line.quantity:
                raise Denied("Penerimaan melebihi sisa atau SKU memakai nomor boks")
            slot=one(slots,"warehouseShelfCellId",line.slot_id)
            if str(slot.get("cellType"))!="1" or slot.get("useStatus") not in ("normal","used","stock_empty"):
                raise Denied("Slot penerimaan tidak terverifikasi atau rusak")
            receipt_lines.append({"goodsSkuId":line.goods_sku_id,"storageList":[{"warehouseShelfCellId":line.slot_id,"receiveNum":line.quantity,"boxSn":""}]})
            verified_lines.append({"sku_id":line.goods_sku_id,"remaining":remaining,"receive":line.quantity,"slot":slot})
        target={"po_sha256":fingerprint(row)}
        if getattr(args,"lines",None):
            target["lines"]=verified_lines
        else:
            target.update(verified_lines[0])
        return PO+"batchReceiveGoodsPurchaseOrder",{"receiveGoodsPurchaseOrderList":[{
            "goodsPurchaseOrderId":args.record_id,"goodsPurchaseOrderInternalSn":args.order_number,
            "receiveSkuList":receipt_lines,"isPrintGoodsBarCode":"0"}]},target
    if action in ("pack_disable","pack_delete"):
        raw=checked(request_json(broker,cookies,"GET",PACK+"searchRuleList",None))
        data=rows(raw,"opOrderPackageAutoArrangeRuleList")
        if type(raw.get("total")) is not int or raw["total"]!=len(data):
            raise BrokerError("Daftar aturan auto-pack tidak lengkap")
        rule=one(data,"opOrderPackageAutoArrangeRuleId",args.record_id)
        if rule.get("isEnabled")!=("1" if action=="pack_disable" else "0") or not args.acknowledge_rule_change:
            raise Denied("Status aturan tidak sesuai atau persetujuan dampak belum diberikan")
        fields={"opOrderPackageAutoArrangeRuleId":args.record_id}
        if action=="pack_disable":
            fields["isEnabled"]="0"
        return PACK+("setRuleIsEnabled" if action=="pack_disable" else "deleteRule"),fields,{
            "rule":project(rule,("opOrderPackageAutoArrangeRuleId","ruleName","isEnabled","sort"),secrets),"rule_sha256":fingerprint(rule)}
    if action=="price_template_delete":
        row=one(xhr(broker,cookies,"price_templates_shopee",{"page":args.page})["rows"],"priceTemplateId",args.record_id)
        if not args.acknowledge_template_delete:
            raise Denied("Persetujuan penghapusan template diperlukan")
        return TEMPLATE+"deletePriceTemplate",{"priceTemplateIds":[args.record_id]},row
    cfg=xhr(broker,cookies,"boost_config_shopee",{})["values"]
    if (cfg.get("toggle") not in ("0","1") or cfg["toggle"]==("1" if args.enabled else "0")
        or cfg.get("itemRangeType") not in ("onSale","createDay","sellCnt") or cfg.get("createDaysValue") not in ("3","5","7")
        or cfg.get("sellCntOp") not in ("gt","lt") or quantity(cfg.get("sellCntValue"))>1000000 or not args.acknowledge_account_scope):
        raise Denied("Konfigurasi boost tidak valid, sama dengan saat ini, atau cakupan akun belum disetujui")
    return BOOST+"saveAccountBoostConfig",{"toggle":"1" if args.enabled else "0","itemRange":{k:cfg[k] for k in ("itemRangeType","createDaysValue","sellCntOp","sellCntValue")},"shopIdAndFixedPlatformItemIdsMapJson":"{}"},{"config":cfg,"enabled":args.enabled,"fixed_items_unchanged":True}

def check_response(action,response):
    if action=="draft_copy" and (not response.get("collectBoxCopyTaskId") or response.get("failCount")!=0 or response.get("totalCount")!=1):
        raise BrokerError("Hasil tugas salin draft belum terverifikasi; periksa daftar sebelum mengulang")
    if action=="po_create_draft" and not response.get("goodsPurchaseOrderInternalSn"):
        raise BrokerError("Nomor draft PO belum dikembalikan; jangan ulang sebelum memeriksa daftar")
    if action=="po_receive" and (response.get("successCount")!=1 or response.get("failCount",0)!=0):
        raise BrokerError("Hasil penerimaan belum terverifikasi; jangan ulang sebelum memeriksa stok")
