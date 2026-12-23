"""Bounded native purchase/warehouse reads captured from official EasyBoss UI."""
from seller.easyboss import BrokerError,Denied

ROOT="/api/warehouse/"
PO_FILTERS={**{k:"" for k in ("gmtCustomCreateStart","gmtCustomCreateEnd","goodsName","waybillCode","purchaseBuyerOrSubAccountName","goodsSkuOuterIds","goodsNo","warehouseId","goodsSupplierId","gmtCreateStart","gmtCreateEnd","accountNote","hasWaybillCode","applyPaymentStatus","paymentStatus","arrivalGoodsStatus","remainArrivalDays","goodsPurchaseOrderNumValue")},
            "waybillCodeRp":"ss","goodsSkuOuterIdsRp":"ss","goodsPurchaseOrderNumField":"goodsPurchaseOrderInternalSn","goodsPurchaseOrderNumRp":"ss"}
MOD_FILTERS={"goodsCodeField":"goodsSkuOuterId","goodsNameField":"goodsName","purchaseBuyerField":"subAccountId","goodsPurchaseOrderModifySnRp":"ss","goodsPurchaseOrderInternalSnRp":"ss","goodsCodeRp":"ss"}
INV_FILTERS={**{k:"" for k in ("foreignGoodsName","goodsMode","goodsStatus","minNum","maxNum","gmtCreateStart","gmtCreateEnd","gmtModifiedStart","gmtModifiedEnd","goodsSkuCustomCodes","warehouseShelfCellCode","sortField","sortType")},
             "goodsSkuOuterIdsRp":"ss","goodsSkuCustomCodesRp":"ss","warehouseShelfCellCodeRp":"ss","searchNumType":"availableStockNum"}
# method, endpoint suffix, row key, observed filters, projection, identity, page key, description
LISTS={
 "purchase_suggestions":("POST","goods_purchase_suggest/searchGoodsPurchaseSuggestList","list",{"goodsSkuOuterIdsRp":"ss","status":"normal","type":"outOfStock"},("goodsPurchaseSuggestId","goodsSkuOuterId","goodsName","goodsSkuSubName","warehouseName","totalStockNum","lockedStockNum","onPlanNum","onWayNum","safeStockNum","orderNeedNum","suggestNum","customerPurchaseNum","minTriggerSuggestNum","defaultGoodsSupplierId"),"goodsPurchaseSuggestId","page","Rekomendasi pembelian kehabisan stok"),
 "purchase_orders":("POST","goods_purchase/searchGoodsPurchaseOrderList","list",{**PO_FILTERS,"tab":"all"},("goodsPurchaseOrderId","goodsPurchaseOrderInternalSn","status","customCurrency","gmtCreate","gmtCustomCreate","gmtPredictArrival","goodsPurchaseOrderAmount","goodsPurchaseTotalNum","receiveNum","hasException","hasSuccessModify"),"goodsPurchaseOrderId","page","Daftar pesanan pembelian"),
 "purchase_modifications":("GET","goods_purchase/searchGoodsPurchaseOrderModifyList","list",{**MOD_FILTERS,"modifyStatus":""},("goodsPurchaseOrderModifyId","goodsPurchaseOrderInternalSn","gmtCreate"),"goodsPurchaseOrderModifyId","page","Daftar perubahan pesanan pembelian"),
 "purchase_suppliers":("GET","goods_supplier/getSupplierList","list",{"source":"","sortField":"gmtCreate","sortType":"descending"},("goodsSupplierId","shopName","sourceName","settlementMethod","gmtCreate","gmtLastPurchase","goodsNum","purchaseNum","printSort"),"goodsSupplierId","page","Daftar pemasok tanpa kontak atau rekening"),
 "warehouse_sync_rules":("POST","goods_storage_rsync/searchSelfStorageRsyncRuleList","storageRsyncRuleList",{"goodsSkuOuterIdListRp":"ss","thirdGoodsSkuOuterIdListRp":"ss","platformOuterSkuIdListRp":"ss"},("storageRsyncRuleId","ruleName","goodsSkuOuterId","platform","shopNick","statusText","gmtCreate"),"storageRsyncRuleId","page","Aturan sinkronisasi stok gudang internal"),
 "warehouse_inventory":("POST","goods/searchGoodsSkuWarehouseList","goodsSkuWarehouseList",INV_FILTERS,("goodsSkuWarehouseId","goodsName","goodsSkuOuterId","warehouseName","stockNum","availableStockNum","lockedStockNum","faultyStockNum","onPlanNum","onWayNum","safeStockNum","purchasePrice","goodsSkuRecentSaleNumDt7","goodsSkuRecentSaleNumDt30","goodsSkuRecentSaleNumDt60","goodsSkuRecentSaleNumDt90"),"goodsSkuWarehouseId","page","Daftar inventaris gudang"),
 "warehouse_print_templates":("GET","print_template/searchBarcodeTemplateList","barcodeTemplateList",{"type":"goods"},("goodsBarcodeTemplateId","name","size"),"goodsBarcodeTemplateId","pageNo","Template barcode barang"),
 "warehouse_third_stock_orders":("POST","third_warehouse_stock_order/searchStockOrderList","list",{"tab":"","goodsSkuOuterIdRp":"ss","isStockout":"","isAuditFail":"","thirdWarehouseStockOrderSnRp":"ss","thirdGoodsSkuOuterIdRp":"ss","thirdWarehouseUserId":""},("thirdWarehouseStockOrderId","thirdWarehouseStockOrderSn","gmtPredictArrival","gmtExpectSend","headLogisticsFee"),"thirdWarehouseStockOrderSn","page","Daftar replenishment gudang pihak ketiga"),
 "warehouse_third_suggestions":("POST","third_warehouse_goods_stock_up_suggest/searchThirdWarehouseGoodsStockUpSuggestList","list",{"status":"normal","thirdWarehouseGoodsKeywordsType":"goodsSkuOuterId","thirdWarehouseGoodsKeywordsRp":"ss","goodsKeywordsType":"goodsSkuOuterId","goodsKeywordsRp":"ss","stockOrSalesType":"availableStockNum","suggestOrPurchaseNumType":"suggestNum"},("thirdWarehouseGoodsStockUpSuggestId","goodsName","selfGoodsSkuOuterId","warehouseName","thirdWarehouseProviderAuthNickname","availableStockNum","onPlanStockNum","prepareStockNum","safeStockNum","waitShelfSockNum","waitSubmitStockNum","recentSaleNumDt7","recentSaleNumDt15","recentSaleNumDt30","suggestNum","customerPurchaseNum","estimatedAvailableSaleDays"),"thirdWarehouseGoodsStockUpSuggestId","page","Rekomendasi stok gudang pihak ketiga"),
}
# method, endpoint suffix, observed params, result group, allowlisted scalar fields, mode, description
READS={
 "purchase_suggest_config":("GET","goods_purchase_suggest/getSuggestConfig",None,"config",("isUseMinTriggerSuggestNum","stockUpSaleCountType","isShowZeroStockUpSuggest","isShowZeroOutOfStockSuggest"),"config","Konfigurasi rekomendasi pembelian"),
 "purchase_suggest_running":("POST","goods_purchase_suggest/getIsRunningAccountSuggestTask",{"type":"outOfStock"},None,("isRunning",),"bool","Status task rekomendasi pembelian"),
 "purchase_order_counts":("GET","goods_purchase/getTabAndOrderCountMap",PO_FILTERS,"tabAndOrderCountMap",("all","inDraft","waitAudit","hasSend","finish","cancelAndReturn"),"counts","Jumlah PO per status"),
 "purchase_modify_counts":("GET","goods_purchase/getGoodsPurchaseOrderModifyCountMap",MOD_FILTERS,"cntMap",("audit_success","audit_wait","audit_fail"),"counts","Jumlah perubahan PO per status"),
 "warehouse_sync_rule_counts":("GET","goods_storage_rsync/getRuleSourceAndCountMap",None,"getRuleSourceAndCountMap",("self","third"),"counts","Jumlah aturan sinkronisasi stok"),
 "warehouse_safety_warning":("GET","goods/getSafetyStockWarning",None,"data",("deadline","goodsTotal"),"metrics","Peringatan safety stock"),
 "warehouse_inventory_totals":("POST","goods/getGoodsSkuWarehouseListStatInfo",{"page":1,"pageSize":20,**INV_FILTERS},None,("totalStockNum","totalPurchasePrice"),"metrics","Total inventaris gudang native"),
 "warehouse_third_config":("GET","third_warehouse_goods_stock_up_suggest/getThirdWarehouseGoodsStockUpSuggestConfig",None,"config",("computeAvailableStockNum","computeWaitShelfSockNum","computePrepareStockNum","computeOnPlanStockNum","computeWaitSubmitStockNum","showZeroSuggestNum"),"config","Konfigurasi rekomendasi stok pihak ketiga"),
 "warehouse_third_suggest_running":("POST","third_warehouse_goods_stock_up_suggest/isThirdWarehouseGoodsStockUpSuggestTaskRunning",{},None,("isRunning",),"bool","Status task rekomendasi pihak ketiga"),
 "warehouse_authorized_providers":("GET","third_warehouse/getAuthWarehouseProviderList",None,"list",(),"providers","Daftar provider gudang terotorisasi tanpa kontak atau kredensial"),
}

def exact_counts(raw,fields,secrets):
    from seller.mcp_read import project
    data=project(raw,fields,secrets)
    if set(data)!=set(fields) or any(type(v) is not int or v<0 for v in data.values()):
        raise BrokerError("Skema jumlah native berubah")
    return data

def output_extra(key,result,args,secrets):
    from seller.mcp_read import project,rows,string_ids,page_info
    if key in LISTS:
        _,_,field,_,fields,identity,_,_=LISTS[key]
        items=[]
        for raw in rows(result,field):
            item=string_ids(project(raw,fields,secrets),tuple(k for k in fields if k.endswith("Id")))
            if not isinstance(item.get(identity),str) or not item[identity]:
                raise BrokerError("Identitas baris native berubah")
            items.append(item)
        total=result.get("total")
        if type(total) is not int or total<0 or len(items)>args.page_size or total<len(items):
            raise BrokerError("Skema pagination native berubah")
        return {"rows":items,"total":total,**page_info(total,args),"operation":key,"row_projection":"official_ui_fields"}
    _,_,_,group,fields,mode,_=READS[key]
    if mode=="providers":
        data=[]
        for row in rows(result,group):
            item=string_ids(project(row,("thirdWarehouseUserId","providerCode","providerName","name"),secrets),("thirdWarehouseUserId",))
            if not item.get("thirdWarehouseUserId"):
                raise BrokerError("Identitas provider berubah")
            item["warehouses"]=[string_ids(project(w,("thirdWarehouseId","warehouseName"),secrets),("thirdWarehouseId",)) for w in rows(row,"warehouseList")]
            data.append(item)
        return {"providers":data,"total":len(data),"operation":key}
    raw=result if group is None else result.get(group)
    if mode=="counts":
        value=exact_counts(raw,fields,secrets)
        data={"counts":value,"operation":key}
        if key=="purchase_order_counts":
            data["draft_counts"]=exact_counts(result.get("inDraftTabAndOrderCountMap"),("all","mergeAble","inDraft","auditFail"),secrets)
        return data
    value=project(raw,fields,secrets)
    if set(value)!=set(fields) or any(v is None for v in value.values()):
        raise BrokerError("Skema konfigurasi native berubah")
    if mode=="bool" and type(value["isRunning"]) is not bool:
        raise BrokerError("Skema status task berubah")
    return {mode:value,"operation":key}

def slot_query(broker,cookies,args,counts=False):
    from urllib.parse import urlencode
    from seller.mcp_read import xhr,request_json,project,rows,string_ids,page_info
    warehouses=xhr(broker,cookies,"warehouse_list",{})
    if sum(str(w.get("warehouseId"))==args.warehouse_id for w in warehouses["warehouses"])!=1:
        raise Denied("Gudang tidak terverifikasi")
    secrets=[c["value"] for c in cookies]
    filters={"warehouseShelfCellCodeRp":"ss","goodsSkuOuterIdsRp":"ss"}
    if counts:
        result=request_json(broker,cookies,"GET",ROOT+"setting/getTabAndWarehouseShelfCellCountMap?"+urlencode({**filters,"warehouseIds[]":args.warehouse_id}),None)
    else:
        result=request_json(broker,cookies,"POST",ROOT+"setting/searchWarehouseShelfCellList",{**filters,"page":args.page,"pageSize":20,"tab":"all","warehouseIds":[args.warehouse_id]})
    if result.get("result") not in ("success",True):
        raise BrokerError("Slot rak tidak tersedia")
    if counts:
        return {"warehouse_id":args.warehouse_id,"counts":exact_counts(result.get("tabAndWarehouseShelfCellCountMap"),("all","normal","used","stock_empty"),secrets)}
    items=[]
    for raw in rows(result,"warehouseShelfCellList"):
        item=string_ids(project(raw,("warehouseShelfCellId","warehouseShelfId","warehouseId","warehouseShelfCellCode","shelfPrefix","shelfRow","shelfColumn","stockNum","useStatus","cellType","stuffCount","cellTypeText","useStatusText","shelfName","gmtCreate","gmtModified"),secrets),("warehouseShelfCellId","warehouseShelfId","warehouseId"))
        if item.get("warehouseId")!=args.warehouse_id or not item.get("warehouseShelfCellId"):
            raise BrokerError("Identitas slot rak berubah")
        items.append(item)
    total=result.get("total")
    if type(total) is not int or total<0 or len(items)!=min(20,max(0,total-(args.page-1)*20)):
        raise BrokerError("Skema pagination slot berubah")
    return {"warehouse_id":args.warehouse_id,"rows":items,"total":total,**page_info(total,args)}
