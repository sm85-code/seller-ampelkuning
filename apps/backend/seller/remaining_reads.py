"""Read-only contracts captured from official EasyBoss UI, 24 December 2026.
No automatic sync, cancellation, purchasing, or external integrations.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from seller.easyboss import BrokerError, Denied

@dataclass(frozen=True)
class Read:
    method: str
    path: str
    group: str
    mode: str
    fields: tuple
    description: str
    domain: str
    params: tuple = ()
    page_key: str = ""
    scope: str = ""
    arg_kind: str = "empty"

def spec(method,path,group,mode,fields,description,domain,params=(),page_key="",scope="",arg_kind="empty"):
    return Read(method,path,group,mode,tuple(fields.split()),description,domain,params,page_key,scope,arg_kind)

ADS="/api/platform/shopee/ads/ads"
FLASH="/api/platform/shopee/marketing/flash_sale"
AUTH="/api/auth"
RET="/api/order/return"
SHOP="shopId platform platformShopName shopNick site status authStatus platformStatus gmtExpire gmtLastAuth"
RETURN="opOrderReturnId opOrderId platformReturnSn platformOrderSn shopId platform status platformReturnStatus refundAmount amountBeforeDiscount currency needsLogistics reverseType platformReverseType gmtCreateTime gmtUpdateTime gmtDueDate gmtReturnShipDueDate gmtReturnSellerDueDate gmtConfirmed gmtRefunded gmtCancelled site orderAmount productAmount discountAmount payAmount escrowAmount estimatedShippingFee logisticsCompany gmtOrderStart appOrderStatus"
SKU="itemSkuId shopId platform itemId platformItemId platformSkuId trimOuterSkuId skuSubName salePrice originalPrice stock status reservedStock packageLength packageWidth packageHeight packageWeight gmtPlatformCreate gmtPlatformModified gmtLastSale gmtCreate gmtModified site title itemNum matchStatus goodsSkuMatchShopItemId platformShopName shopNick platformOuterSkuId"
CANCEL_PARAMS=tuple((k,"ss") for k in ("remarkRp","appPackageNosRp","platformOrderSnsRp","goodsSkuOuterIdRp","platformOuterSkuIdRp","logisticsKeywordRp","skuSubNameRp","itemTitleRp","goodsNameRp","pickupCodesRp","consigneeZipCodeRp"))+(("purchaseSelectType","purchaseInfo"),("appPackageTab","cancelOrder"),("cancelStatus","in_cancel"),("sortField","gmtOrderStart"),("sortType","desc"))
RETURN_PARAMS=(("tab","refunding"),("subTab","all"),("platform","shopee"),("appReturnStatus",""),("orderGmtType","start"),("platformReturnSn",""),("timeSort","gmtReturnCreateTime_desc"),("sortType","desc"),("sortField","gmtReturnCreateTime"),("platformOrderSnsRp","ss"))
DAILY="date currency impression clicks broadOrder broadOrderAmount broadGmvCurrency expenseCurrency ctr broadRoi"
HEALTH="excellentShopCnt positiveShopCnt needToBeImprovedShopCnt negitiveShopCnt onPunishingShopCnt punishWarningShopCnt"
REMAINING_READS={
    "warehouse_goods_sales_summary":spec("POST","/api/stat/goods/getGoodsSaleSumData","sumData","goods_sales_summary","goodsSkuCount goodsSaleCount goodsSaleAmount goodsCostAmount orderRefundCount orderRefundAmount goodsRefundCount goodsRefundAmount","Ringkasan penjualan barang satu gudang dan seluruh toko akun, H-2","reports",(("goodsSkuOuterIds",""),("goodsSkuOuterIdsRp","ss"),("goodsName",""),("bundleGoodsSaleSearchType","subSkuCount"),("shopFilterType","shopId")),scope="warehouse_all",arg_kind="warehouse_report"),
    "warehouse_stock_movement_count":spec("POST","/api/stat/goods/getGoodsStockOutInDataList","goodsInOutList","stock_movement_count","","Jumlah catatan stok masuk/keluar satu gudang H-2; detail baris belum terverifikasi","reports",(("goodsSkuOuterIds",""),("goodsSkuOuterIdsRp","ss"),("goodsName",""),("sortField","endDtStockNum"),("sortType","desc"),("page",1),("pageSize",20)),scope="warehouse",arg_kind="warehouse_report"),
    "packaging_usage_summary":spec("GET","/api/stat/goods/getPackagingSumData","sumData","packaging_summary","packagingCount usedQuantityCount totalAmount","Ringkasan pemakaian kemasan seluruh toko akun H-2; nilai null bukan nol","reports",(("page",1),("pageSize",20),("sortField",""),("sortType",""),("packagingCodesRp","ss"),("packagingCodes",""),("name",""),("shopFilterType","shopId")),scope="all"),
    "customer_count":spec("POST","/api/account/customer/searchCustomerList","customerList","count_page","","Jumlah pelanggan pada filter default; tidak membuka kontak atau detail","orders",(("pageSize",20),("page",1),("sortField","gmtModified"),("sortType","asc"))),
    "logistics_print_templates_count":spec("GET","/api/logistics/agent/searchAccountLogisticsAgentPrintTemplateList","logisticsTemplateList","list_count","","Jumlah template cetak yang dikembalikan halaman pertama; bukan total seluruh halaman","orders",(("pageSize",20),("page",1))),
    "resource_purchase_count":spec("GET","/api/user/app_resource/searchAppResourceOrderList","appResourceOrderList","count_page","","Jumlah riwayat paket berstatus valid; tidak membeli paket","system",(("pageNo",1),("pageSize",20),("appResourceOrderUseStatus","valid"))),
    "order_report_distribution":spec("POST","/api/stat/order/getOrderCountRateList","rateList","rates","label rate","Distribusi jumlah pesanan per toko, tujuh hari hingga kemarin","reports",(("filterDays","7"),("dateType","day"),("shopFilterType","shopId"),("itemSplitType","shop")),scope="all"),
    "watermark_groups":spec("POST","/api/watermark/watermark/getWatermarkGroupList","group","list","watermarkGroupId name parentId level watermarkTotal","Grup watermark; template dan perubahan belum terverifikasi","products"),
    "shopee_ad_campaigns":spec("POST",ADS+"/searchProductCampaignList","promotionList","page","shopeeAdsProductCampaignId shopId platformCampaignId adType region biddingMethod campaignPlacement adName campaignStatus startTime endTime gmtStartTime gmtEndTime gmtLocalStartTime gmtLocalEndTime campaignBudget impression clicks ctr expense broadGmv broadOrder broadOrderAmount broadRoi broadCir cr cpc directOrder directOrderAmount directGmv directRoi directCir directCr cpdc gmtLastRsyncDailyPerformance showCampaignStatus currency","Kampanye iklan Shopee, data tersimpan; tidak memicu sinkron","products",(("campaignStatus",""),),"pageNo","shopee","page"),
    "shopee_ad_counts":spec("POST",ADS+"/getProductCampaignStatusCntMap","productCampaignStateCntMap","counts","paused scheduled ongoing ended","Jumlah status kampanye iklan Shopee","products",(("campaignStatus",""),),scope="shopee"),
    "shopee_ad_daily":spec("POST",ADS+"/getMultiShopProductCampaignDailyPerformanceStatDetail","dailyPerformanceStatList","daily",DAILY,"Performa iklan Shopee delapan hari hingga kemarin, CNY","products",scope="shopee"),
    "shopee_flash_sales":spec("POST",FLASH+"/search","flashSaleList","page","shopeeFlashSaleId flashSaleId platformFlashSaleId shopId timeslotId startTime endTime gmtStartTime gmtEndTime gmtLocalStartTime gmtLocalEndTime itemCount enableItemCount remindmeCount clickCount status gmtLastRsync gmtCreate gmtModified shopName failItemCount isEnabled runStatus isEnableAutoExtension","Daftar flash sale Shopee","products",page_key="pageNo",scope="shopee",arg_kind="page"),
    "shopee_flash_counts":spec("POST",FLASH+"/state_run_status","runStatusAndCountMap","counts","upcoming ongoing expired","Jumlah flash sale Shopee","products",(("keywordType","title"),("keywordContentRp","ss")),scope="shopee"),
    "shopee_flash_extension":spec("GET",FLASH+"/get_auto_extension","autoExtension","settings","shopeeFlashSaleAutoExtensionId isEnable selectType","Status auto-extension flash sale; tidak mengaktifkan","products"),
    "other_marketplace_stores":spec("POST",AUTH+"/shop/getShopList","shopList","page",SHOP,"Daftar toko Daraz/Akulaku/Tokopedia sesuai platform","stores",(("site",""),("keyword",""),("isCnsc",""),("onlyReauthorization","0"),("isAuthInvalid","")),"pageNo",arg_kind="other_page"),
    "marketplace_shop_groups":spec("GET",AUTH+"/account/getShopGroupList","shopGroupList","list","shopGroupId platform groupName gmtCreate gmtModified shopCount","Grup toko Shopee dan marketplace lainnya yang teramati","stores",arg_kind="groups"),
    "scan_inspection_configured":spec("GET","/api/order/scan_shipment/getScanCheckSetting","scanCheckSetting","configured","","Status konfigurasi scan inspeksi; tidak melakukan inspeksi","orders"),
    "scan_shipment_configured":spec("GET","/api/order/scan_shipment/getScanSetting","scanSetting","configured","","Status konfigurasi scan pengiriman; tidak mengirim pesanan","orders"),
    "cancel_request_counts":spec("POST","/api/order/cancel_order/getCancelOrderCancelStatusAndCountMap","cancelStatusAndCountMap","counts","in_cancel cancelled","Jumlah permintaan pembatalan; baca saja","orders",(("platform",""),)),
    "cancel_requests":spec("POST","/api/order/cancel_order/searchOrderPackageList","packageList","page","opOrderPackageId shopId appPackageNo platformPackageId platformPackageNo appPackageOperateStatus appPackageStatusText","Daftar permintaan pembatalan pending atau riwayat dibatalkan; tanpa aksi approve/reject","orders",CANCEL_PARAMS,"page",arg_kind="page"),
    "offline_order_shops":spec("POST",AUTH+"/shop/getOfflineOrderShopList","shopList","list",SHOP,"Pilihan toko manual/retail; tanpa membuat pesanan","orders",arg_kind="offline"),
    "manual_order_currencies":spec("POST","/api/order/offline_order/getManualOrderCurrencyList","currencyList","strings","","Pilihan mata uang pesanan manual","orders"),
    "shopee_returns":spec("POST",RET+"/searchOrderReturnList","returnList","page",RETURN,"Retur Shopee pada tab refunding, tanpa informasi pribadi pembeli","orders",RETURN_PARAMS,"page",arg_kind="page"),
    "shopee_return_counts":spec("GET",RET+"/getReturnTabOrderCountMap","tabAndOrderCountMap","counts","processing success fail all","Jumlah status retur Shopee","orders",(("platform","shopee"),)),
    "shopee_aftersales_counts":spec("GET",RET+"/getAfterSaleOrderTabOrderCountMap","tabAndOrderCountMap","counts","refunding","Jumlah after-sales Shopee","orders",(("platform","shopee"),)),
    "logistics_agents":spec("GET","/api/logistics/agent/getAgentList","logisticsAgentList","page","logisticsAgentId agentName agentCode sort status gmtLastRsyncProduct gmtCreate gmtModified authStatus","Daftar agen logistik tanpa kredensial dan kontak","orders",page_key="page",arg_kind="page"),
    "pickup_address_configured":spec("GET","/api/platform/shopee/order/package/getShopLogisticsAddressInfoList","shopShopeeLogisticsAddressInfoList","addresses","shopId platformShopName shopNick","Status konfigurasi alamat pickup Shopee tanpa alamat pribadi","orders",scope="shopee"),
    "tiktok_sku_mapping":spec("POST","/api/warehouse/goods/searchItemSkuList","itemSkuList","page",SKU,"Daftar pencocokan SKU satu toko TikTok terverifikasi","warehouse",(("matchStatus",""),("onlyShowThirtyDaysHasSale",""),("platform","tiktok"),("keywordType","platformOuterSkuId"),("keywordRp","ss")),"page","tiktok_one","shop_page"),
    "third_warehouse_price_settings":spec("POST","/api/warehouse/third_warehouse/getThirdWarehousePriceSetting","setting","settings","thirdWarehousePriceSettingId purchasePriceEditMethod headLogisticsFeeEditMethod headLogisticsFeeAllocationMethod gmtCreate gmtModified","Pengaturan harga gudang pihak ketiga; bukan otorisasi provider","warehouse"),
    "realtime_screen_settings":spec("GET","/api/stat/order/getLargerScreenSetting","config","settings","isHasLargeScreenDistributeDataPermission","Status akses layar realtime","reports"),
    "realtime_country":spec("GET","/api/stat/order/getTodayOrderStatCountryData","countryAndStatDataMap","country","orderCount orderAmount","Ringkasan pesanan per negara, tipe 2 native","reports",(("orderType","2"),)),
    "all_marketplace_status":spec("GET",AUTH+"/shop/getAllShop","shopList","list",SHOP,"Status seluruh toko marketplace native; tanpa kredensial","stores"),
    "shopee_shop_health":spec("POST","/api/stat/shop_health/getShopHealthData","shopHealthData","health",HEALTH,"Ringkasan dan status kesehatan toko Shopee","system",(("platform","shopee"),("performance",""),("shopFilterType","shopId")),scope="shopee"),
    "shopee_shop_health_sync_status":spec("GET","/api/stat/shop_health/getLastRsyncTask","","settings","isProcessingRsyncTask gmtLastTaskFinish","Status sinkron kesehatan toko Shopee; tidak memicu sinkron","system",(("platform","shopee"),)),
    "resource_packages":spec("GET","/api/user/app_resource/getAppResource","appResourceList","list","appResourceId appResourceCode appResourceName appResourceDesc minNum","Katalog paket layanan EasyBoss; tidak membeli","system"),
    "picture_space_quota":spec("GET",AUTH+"/account/getCurrentPictureSpaceInfo","","settings","giveNum paidNum usedNum pictureCount gmtPaidExpire","Kuota penyimpanan gambar akun","products"),
    "account_setting_options":spec("POST",AUTH+"/account/getAppAccountExtConfigOptions","","account_options","","Opsi negara, mata uang, zona waktu dan default akun; tanpa perubahan preferensi","system",(("isNeedDefaultOptions","false"),)),
}
EMPTY_LIVE={"warehouse_stock_movement_count","other_marketplace_stores","cancel_requests","customer_count","logistics_print_templates_count","resource_purchase_count"}

def remaining_payload(key,args,shop_ids=()):
    spec=REMAINING_READS[key]
    data=dict(spec.params)
    if key=="cancel_requests":
        data["cancelStatus"]=getattr(args,"cancel_status","in_cancel")
    if spec.page_key:
        data.update({spec.page_key:args.page,"pageSize":20})
    if spec.arg_kind in ("other_page","groups","offline"):
        data["platform"]=args.platform
    if spec.scope in ("warehouse","warehouse_all"):
        data["warehouseIds"]=[args.warehouse_id]
    if key in ("warehouse_goods_sales_summary","warehouse_stock_movement_count","packaging_usage_summary"):
        day=(datetime.now(ZoneInfo("Asia/Jakarta")).date()-timedelta(days=2)).isoformat()
        data.update(gmtStart=day,gmtEnd=day)
    if spec.scope and spec.scope!="warehouse":
        if not shop_ids:
            raise Denied("Tidak ada toko marketplace terverifikasi")
        if spec.scope=="tiktok_one":
            if args.shop_id not in shop_ids:
                raise Denied("Toko tidak terverifikasi pada akun ini")
            data.update(shopId=args.shop_id,statusList=["onsale","forsale","suspendSales","draft"])
        elif key=="shopee_flash_sales":
            data["filter"]={"shopIds":list(shop_ids),"runStatus":"","keywordType":"title","keywordContentRp":"ss"}
        elif spec.mode!="addresses":
            data["shopIds[]" if key=="packaging_usage_summary" else "shopIds"]=list(shop_ids)
    if key=="order_report_distribution":
        end=datetime.now(ZoneInfo("Asia/Jakarta")).date()-timedelta(days=1)
        data.update(gmtDateFrom=(end-timedelta(days=6)).isoformat(),gmtDateTo=end.isoformat())
    if key=="shopee_ad_daily":
        end=datetime.now(ZoneInfo("Asia/Jakarta")).date()-timedelta(days=1)
        data.update(startDate=(end-timedelta(days=7)).isoformat(),endDate=end.isoformat(),currency="CNY",performanceField="broadOrderAmount")
    return data if data or spec.method=="POST" else None

def remaining_output(key,result,args,secrets):
    from seller.mcp_read import project,rows,string_ids,safe_value,page_info
    spec=REMAINING_READS[key]
    base={"operation":key}
    def projection(raw,fields,required=()):
        item=string_ids(project(raw,fields,secrets),tuple(k for k in fields if k.endswith("Id")))
        if any(k not in item or item[k] is None for k in required):
            raise BrokerError("Skema proyeksi berubah")
        return item
    def array(group,fields,identity):
        values=[]
        for raw in rows(result,group):
            item=projection(raw,fields,(identity,))
            if not isinstance(item[identity],str) or not item[identity]:
                raise BrokerError("Identitas baris berubah")
            values.append(item)
        return values
    value=result.get(spec.group) if spec.group else result
    if spec.mode in ("goods_sales_summary","packaging_summary"):
        metrics=projection(value,spec.fields)
        if set(metrics)!=set(spec.fields) or type(result.get("latestStatDate")) is not str or safe_value(result["latestStatDate"],secrets,40)!=result["latestStatDate"]:
            raise BrokerError("Skema ringkasan statistik berubah")
        for k,v in metrics.items():
            if k in ("goodsSkuCount","packagingCount"):
                if type(v) is not str or not v.isascii() or not v.isdigit() or len(v)>18:
                    raise BrokerError("Skema jumlah statistik berubah")
                metrics[k]=int(v)
            elif not (type(v) in (int,float) or (spec.mode=="packaging_summary" and v is None and value[k] is None)):
                raise BrokerError("Skema nilai statistik berubah")
        latest=result["latestStatDate"]
        if latest in ("","--"):
            if any(v not in (0,None) for v in metrics.values()):
                raise BrokerError("Statistik berisi nilai tetapi tanggal pembaruan tidak tersedia")
            latest=None
        return {**base,"metrics":metrics,"latest_stat_date":latest,"period":"native_day_minus_2"}
    if spec.mode=="stock_movement_count":
        items=rows(result,spec.group)
        total=result.get("total")
        latest=result.get("latestStatDate")
        if type(total) is not int or total<0 or len(items)!=min(total,20) or any(not isinstance(r,dict) for r in items) or not (latest is False or (type(latest) is str and bool(latest) and safe_value(latest,secrets,40)==latest)):
            raise BrokerError("Skema laporan keluar masuk berubah")
        return {**base,"total":total,"latest_stat_date":latest,"details_available":False,"period":"native_day_minus_2"}
    if spec.mode in ("count_page","list_count"):
        data=rows(result,spec.group)
        if len(data)>20:
            raise BrokerError("Skema pagination berubah")
        if spec.mode=="list_count":
            return {**base,"returned_count":len(data),"page":1,"page_size":20,"total_known":False,"details_available":False}
        total=result.get("appResourceOrderTotal" if key=="resource_purchase_count" else "total")
        if type(total) is not int or total<0 or len(data)!=min(20,total):
            raise BrokerError("Skema jumlah halaman berubah")
        return {**base,"total":total,"details_available":False}
    if spec.mode=="rates":
        data=[projection(r,spec.fields,spec.fields) for r in rows(result,spec.group)]
        if any(type(r["label"]) is not str or not r["label"] or type(r["rate"]) not in (int,float) for r in data):
            raise BrokerError("Skema distribusi pesanan berubah")
        return {**base,"rows":data,"total":len(data),"complete":True,"period":"native_last_7_days"}
    if spec.mode=="configured":
        if spec.group not in result or (value is not None and not isinstance(value,dict)):
            raise BrokerError("Skema konfigurasi berubah")
        return {**base,"configured":value is not None}
    if spec.mode=="strings":
        data=rows(result,spec.group)
        if any(type(x) is not str or not x or safe_value(x,secrets,40)!=x for x in data):
            raise BrokerError("Skema opsi berubah")
        return {**base,"values":data}
    if spec.mode in ("settings","counts"):
        data=projection(value,spec.fields)
        if set(data)!=set(spec.fields):
            raise BrokerError("Skema konfigurasi berubah")
        if spec.mode=="counts":
            for k,v in data.items():
                if type(v) is str and v.isascii() and v.isdigit() and len(v)<=18:
                    v=int(v)
                if type(v) is not int or v<0:
                    raise BrokerError("Skema jumlah berubah")
                data[k]=v
        return {**base,"values":data}
    if spec.mode=="country":
        if not isinstance(value,dict) or len(value)>250:
            raise BrokerError("Skema negara berubah")
        countries={}
        for k,v in value.items():
            if not k or safe_value(k,secrets,100)!=k:
                raise BrokerError("Identitas negara berubah")
            countries[k]=projection(v,spec.fields,spec.fields)
        return {**base,"countries":countries,"totals":projection(result,("totalOrderCount","totalOrderAmount"),("totalOrderCount","totalOrderAmount"))}
    if spec.mode=="health":
        if not isinstance(value,dict):
            raise BrokerError("Skema kesehatan toko berubah")
        fields=tuple("overallPerformance shopName shopHealthStatusName warningLevel maxPreOrderRate curPreOrderRate".split())
        shops=[projection(r,fields,("shopName",)) for r in rows(value,"shopStatList")]
        return {**base,"summary":projection(value.get("summary"),spec.fields,spec.fields),"shops":shops}
    if spec.mode=="account_options":
        options={}
        for group in ("supportedCountryList","supportedCurrencyList","supportedTimezoneList"):
            options[group]=[projection(r,("label","value"),("label","value")) for r in rows(result,group)]
        return {**base,"options":options,"defaults":projection(result.get("defaultOptions"),("country","currency","timezone"),("country","currency","timezone"))}
    if spec.mode=="daily":
        data=[projection(r,spec.fields,("date","currency")) for r in rows(result,spec.group)]
        return {**base,"rows":data,"total":len(data),"totals":projection(result.get("dailyPerformanceStatInfo"),tuple(DAILY.split()[2:])+("broadGmv","expense")),"currency":"CNY"}
    data=array(spec.group,spec.fields,spec.fields[0])
    if spec.mode=="addresses":
        for item,raw in zip(data,rows(result,spec.group)):
            if "addressTypeAndAddressInfoMap" not in raw or (raw["addressTypeAndAddressInfoMap"] is not None and not isinstance(raw["addressTypeAndAddressInfoMap"],dict)):
                raise BrokerError("Skema alamat berubah")
            item["address_configured"]=bool(raw["addressTypeAndAddressInfoMap"])
    expected_platform = args.platform if spec.arg_kind in ("other_page","groups","offline") else "shopee" if key=="shopee_returns" else "tiktok" if spec.scope=="tiktok_one" else None
    if expected_platform and any(row.get("platform")!=expected_platform for row in data):
        raise BrokerError("Platform tidak sesuai")
    if spec.mode=="page":
        total=result.get("total")
        if type(total) is not int or total<0 or len(data)!=min(20,max(0,total-(args.page-1)*20)):
            raise BrokerError("Skema pagination berubah")
        return {**base,"rows":data,"total":total,**page_info(total,args)}
    return {**base,"rows":data,"total":len(data),"complete":True}

def verified_remaining_read(broker,cookies,key,args,arguments):
    from seller.mcp_read import xhr
    spec=REMAINING_READS[key]
    if spec.scope in ("warehouse","warehouse_all"):
        warehouses=xhr(broker,cookies,"warehouse_list",{})["warehouses"]
        if sum(r.get("warehouseId")==args.warehouse_id for r in warehouses)!=1:
            raise Denied("Gudang tidak terverifikasi pada akun ini")
        if spec.scope=="warehouse":
            return xhr(broker,cookies,key,arguments)
    if spec.scope in ("all","warehouse_all"):
        listings=[xhr(broker,cookies,"all_marketplace_status",{})]
        listings.extend(xhr(broker,cookies,"offline_order_shops",{"platform":p}) for p in ("manual","retail"))
        shops={"complete":all(x["complete"] for x in listings),"stores":[r for x in listings for r in x["rows"]]}
    else:
        platform="tiktok" if spec.scope=="tiktok_one" else "shopee"
        shops=xhr(broker,cookies,"stores",{"platform":platform})
    if not shops["complete"] or any(not row.get("shopId") for row in shops["stores"]):
        raise BrokerError("Daftar toko belum lengkap")
    ids={str(row["shopId"]) for row in shops["stores"]}
    if not ids:
        raise Denied("Tidak ada toko marketplace terverifikasi")
    if spec.scope=="tiktok_one":
        if args.shop_id not in ids:
            raise Denied("Toko tidak terverifikasi pada akun ini")
        ids={args.shop_id}
    data=xhr(broker,cookies,key,arguments,sorted(ids))
    if "shopId" in spec.fields and any(r.get("shopId") not in ids for r in data.get("rows",[])):
        raise BrokerError("Identitas toko tidak sesuai")
    return data
