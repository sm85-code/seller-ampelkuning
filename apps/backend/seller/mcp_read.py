"""Account-bound read executor. Bounded session recovery; no raw response or arbitrary URL."""
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from hashlib import sha256
import math
import re
import time
import httpx
from urllib.parse import urlencode
from sqlalchemy import select, func
from seller.easyboss import AccountContext, ReadGuard, Denied, BrokerError, IdentityMismatch, SessionExpired, ORIGIN, MAX_BYTES, session_expired_response, RateLimited, check_rate_limit, HTTP_TIMEOUT, network_budget
from seller.crypto import SecretError
from seller.models import EasyBossAccount, Session, now
from seller.mcp_oauth import expired
from seller.mcp_catalog import resolve, TrackingDetail, DETAIL_REPORT_KEYS, DRAFT_STATUSES, AutomationOrders

STORE_FIELDS=("shopId","shopName","platformShopName","platform","site","status","platformShopId","authStatus","platformStatus")
PRODUCT_FIELDS=("itemId","platformItemId","itemTitle","title","shopId","status","price","stock","currency",
                "skuCount","salePrice","originalPrice","platformPromotionId","skus","platform","site","platformStatus","picUrl",
                "maxSkuOriginalPrice","maxSkuSalePrice","minSkuStock","maxSkuStock","weight","cid","brandName","breadcrumb",
                "itemNum","sellCnt","ratingStar","isPreSell","saleAttrNames","packageDimensionUnit","gmtPlatformCreate","gmtPlatformModified")
SKU_FIELDS=("itemSkuId","platformSkuId","skuSubName","outerSkuId","salePrice","originalPrice","stock","picUrl",
            "saleAttrValues","reservedStock","status","packageLength","packageWidth","packageHeight","packageWeight")
COLLECT_ITEM_FIELDS=("shopId","platform","commonCollectBoxDetailId","title","sourceItemId","source","price","minSkuPrice","maxSkuPrice",
                     "salePrice","minSkuSalePrice","maxSkuSalePrice","currency","stock","status","gmtCreate")
WAREHOUSE_FIELDS=("warehouseId","warehouseName","isDefault","isNegativeInventory","isDefaultReturnWarehouse","sort","gmtCreate","gmtModified")
WAREHOUSE_PROVIDER_FIELDS=("thirdWarehouseProviderId","providerCode","providerName","isRecommend","isEnablePushGoods","isPlatformWarehouse","providerPlatform","status","isThirdWarehouseLogistics")
WAREHOUSE_GOODS_FIELDS=("goodsSkuId","goodsName","goodsSkuSubName","goodsSkuOuterId","goodsSkuCustomCode","goodsMode","goodsStatus","goodsGroupName","purchasePrice","stockNum","availableStockNum","faultyStockNum","lockedStockNum","onWayNum","onPlanNum","weight","length","width","height")
SOURCE_FIELDS=("shopId","source","sourceName","platform","site","name")
ORDER_FIELDS=("opOrderPackageId","shopId","appPackageOperateStatus","gmtLastDelivery","shopName","platformShopName",
              "platformPackageId","appPackageNo","platformPackageNo","logisticsNo","logisticsCompany","logisticsMethod",
              "deliveryOption","itemQuantity","itemVariety","gmtPrintWaybill","gmtDelivery","gmtFinish","gmtReadyToShip",
              "isOnHoldOrder","isPendingStatus","isShipped","appPackageStatusText")
ORDER_INFO_FIELDS=("platformOrderSn","platform","platformOrderStatus","orderAmount","gmtOrderStart","gmtLastDelivery",
                   "currency","productAmount","discountAmount","estimatedShippingFee","actualShippingCost","payAmount",
                   "escrowAmount","commissionFee","refundAmount","paymentMethod","isCod","trackingNo","shippingMethod",
                   "logisticsChannel","buyerMessage","sellerNote","gmtPay","gmtRefund","gmtSettlement","gmtOrderModified",
                   "cancelBy","cancelReason","site")
ORDER_STATUS_FIELDS=("platformPackageStatus","cancelOrder","returnOrder")

# EasyBoss workflow status is NOT the marketplace order lifecycle.
STATUS_GROUPS = {
    "unpaid": {"unpaid","pending_payment","awaiting_payment","unpaid_order","unpay"},
    "to_process": {"ready_to_ship","awaiting_shipment","pending","to_ship","awaiting_pickup"},
    "to_ship": {"processed","packed","awaiting_collection","ready_to_dispatch"},
    "shipping": {"shipped","in_transit","to_confirm_receive","delivered","partially_shipping"},
    "hold": {"on_hold","hold"},
    "completed": {"completed","finished","confirmed","success"},
    "cancelled": {"cancelled","canceled","in_cancel","cancel"},
    "return": {"return","returned","returning","refund","refunded","return_refund","return_to_seller","to_return","shipped_back_success","shipped_back","return_to_sender"},
}
STATUS_MAP = {status: group for group, statuses in STATUS_GROUPS.items() for status in statuses}
TAB_STATUS = {"waitProcess":"to_process","waitShip":"to_ship","submitPlatform":"to_ship",
              "waitReceiverConfirm":"shipping","finished":"completed"}

def normalized_status(item, tab):
    # Only explicit affirmative flags; string "0" is not true.
    if str(item.get("returnOrder")).lower() in ("true","1"):
        return "return"
    if str(item.get("cancelOrder")).lower() in ("true","1"):
        return "cancelled"
    # The platform order status takes priority over EasyBoss workflow; Lazada
    # may have a more precise package state when its order is pending.
    order = STATUS_MAP.get(str(item.get("platformOrderStatus")).strip().lower())
    package = STATUS_MAP.get(str(item.get("platformPackageStatus")).strip().lower())
    if order in ("return","cancelled","unpaid"):
        return order
    if package in ("return","cancelled","unpaid"):
        return package
    # A booked Shopee shipment is not actionable even if the internal queue lags.
    from seller.order_lifecycle import shopee_booked
    if shopee_booked(item):
        return "to_ship"
    # Without positive booking evidence retain the internal process distinction.
    if item.get("platform") == "shopee" and order == "to_ship" and item.get("appPackageOperateStatus") == "wait_audit":
        return "to_process"
    if item.get("platform") == "tiktok" and str(item.get("platformOrderStatus")).lower() == "delivered" and (package == "completed" or tab == "finished"):
        return "completed"
    if item.get("platform") == "lazada":
        if str(item.get("platformPackageStatus") or item.get("platformOrderStatus")).lower() == "ready_to_ship":
            return "to_ship"
        if str(item.get("platformPackageStatus") or item.get("platformOrderStatus")).lower() == "delivered":
            return "completed"
        if package is not None:
            return package
    if order is not None:
        return order
    if package is not None:
        return package
    # closed can include returns, cancellations and other states. ship_success
    # spans both in-transit and completed orders. Never guess on the all tab.
    return TAB_STATUS.get(tab,"unknown")
REALTIME_METRICS=("payOrderDistributeCount","accountCurrencyPayOrderDistributeAmount","refundOrderDistributeCount",
                  "accountCurrencyRefundOrderDistributeAmount","buyerCount","orderCount","accountCurrencyOrderAmount",
                  "payOrderCount","accountCurrencyPayOrderAmount","accountCurrencyPaidOrderAmount","refundBuyerCount",
                  "refundOrderCount","accountCurrencyRefundOrderAmount","payBuyerCount","accountCurrencyEscrowAmount",
                  "accountCurrencyProfit","profitRate","entireOrderRefundCount","cancelCount","accountCurrencyCancelAmount")
REPORT_FIELDS=("orderCount","exchangedOrderAmount","exchangedOrderProfit","exchangedOrderAlreadySettledAmountTotal",
               "exchangedOrderUnSettledAmountTotal","exchangedCostAmount","exchangedRefundAmount","exchangedEscrowAmount")
DEADLINE=25.0  # wall-clock seconds for one upstream read, however slowly the body trickles in
QUOTA_FIELDS={"collect_box_quota":("currentCnt","maxLimit"),"collect_box_month":("totalNum","usedNum"),
              "lazada_choice_count":("count",),"warehouse_unauthorized_count":("unauthorizedCount",)}

def safe_value(value,secrets,max_length=512):
    if value is None or type(value) in (int,bool) or (type(value) is float and math.isfinite(value)):
        return value
    if isinstance(value,str) and len(value)<=max_length and not any(v and v in value for v in secrets) and not any(0xD800<=ord(c)<=0xDFFF for c in value):
        if not re.search(r"(?i)(bearer\s|(?:password|passwd|cookie|token|secret|authorization|api[_-]?key)\s*[:=])",value):
            return value
    return None

def project(row,fields,secrets):
    if not isinstance(row,dict):
        raise BrokerError("Skema upstream berubah")
    return {k:safe_value(row[k],secrets) for k in fields if k in row}

def string_ids(row,fields):
    # Preserve exact marketplace IDs across JSON/JavaScript, including >2**53.
    for key in fields:
        if type(row.get(key)) is int:
            row[key]=str(row[key])
    return row

def rows(result,key):
    value=result.get(key)
    if not isinstance(value,list) or len(value)>1000:
        raise BrokerError("Skema upstream berubah")
    return value

def page_info(total,a):
    complete=type(total) is int and a.page*a.page_size>=total
    return {"page":a.page,"page_size":a.page_size,"complete":complete,
            "next_page":a.page+1 if not complete and (a.page<1000 or isinstance(a,AutomationOrders)) else None}

def output(key,result,a,secrets, *, dashboard_detail=False):
    from seller.remaining_reads import REMAINING_READS, remaining_output
    if key in REMAINING_READS:
        return remaining_output(key,result,a,secrets)
    from seller.product_marketing_reads import PRODUCT_READS, output_product
    if key in PRODUCT_READS:
        return output_product(key,result,a,secrets)
    from seller.order_system_reads import CONFIG_READS, output_config
    if key in CONFIG_READS:
        return output_config(key,result,a,secrets)
    from seller.warehouse_catalog_extra import LISTS as EXTRA_LISTS, READS as EXTRA_READS, output_extra
    if key in EXTRA_LISTS or key in EXTRA_READS:
        return output_extra(key,result,a,secrets)
    from seller.warehouse_operations import LISTS, COUNTS, project_operations
    if key in LISTS or key in COUNTS:
        return project_operations(key,result,a,secrets)
    from seller.display_data import enrich_order, enrich_product
    if key=="tracking":
        from seller.tracking import tracking_rows
        return tracking_rows(result,a,secrets)
    if key=="stores":
        stores=[string_ids(project(r,STORE_FIELDS,secrets),("shopId","platformShopId")) for r in rows(result,"shopList")]
        total=safe_value(result.get("total"),secrets)
        return {"stores":stores,"total":total,"complete":type(total) is int and total==len(stores)}
    if key=="order_counts":
        counts=[]
        seen=set()
        for row in rows(result,"shopAndCountMap"):
            item=string_ids(project(row,("shopId","platform","orderCount"),secrets),("shopId",))
            if (not item.get("shopId") or item["shopId"] in seen or item.get("platform")!=a.platform
                    or type(item.get("orderCount")) is not int or item["orderCount"]<0):
                raise BrokerError("Skema jumlah pesanan berubah")
            seen.add(item["shopId"])
            counts.append(item)
        return {"stores":counts,"total":len(counts),"complete":True}
    if key in ("orders","order_detail","_automation_orders"):
        data=[]
        for r in rows(result,"packageList"):
            item=project(r,ORDER_FIELDS,secrets)
            info=project(r.get("orderInfo"),ORDER_INFO_FIELDS,secrets)
            if key=="order_detail" and info.get("platformOrderSn")!=a.order_number:
                continue
            item.update(info)
            item.update(project(r,ORDER_STATUS_FIELDS,secrets))
            item["order_status"] = normalized_status(item,getattr(a,"tab","all"))
            enrich_order(item,r,secrets,detail=key=="order_detail",recipient=dashboard_detail)
            if item.get("platformOrderSn") is None or item.get("shopId") is None:
                raise BrokerError("Skema pesanan berubah")
            data.append(item)
        if key=="order_detail" and len(data)!=1:
            raise BrokerError("Pesanan tidak ditemukan atau nomor ambigu")
        if key=="order_detail":
            return {"orders":data,"total":len(data),"detail_level":"list_projection"}
        total=safe_value(result.get("total"),secrets)
        return {"orders":data,"total":total,**page_info(total,a)}
    if key.startswith("products_"):
        products=[]
        for row in rows(result,"itemList"):
            from seller.mcp_catalog import native_product_status
            if row.get("status")!=native_product_status(a.status):
                raise BrokerError("Status produk native tidak sesuai filter")
            item=string_ids(project(row,PRODUCT_FIELDS,secrets),("itemId","platformItemId","shopId"))
            if "skus" in row:
                item["skus"]=[string_ids(project(s,SKU_FIELDS,secrets),("itemSkuId","platformSkuId","outerSkuId"))
                              for s in rows(row,"skus")] if isinstance(row["skus"],list) else None
            enrich_product(item,row,secrets)
            products.append(item)
        if any(p.get("itemId") is None and p.get("platformItemId") is None for p in products):
            raise BrokerError("Skema produk berubah")
        total=safe_value(result.get("total"),secrets)
        return {"products":products,"total":total,**page_info(total,a)}
    if key=="realtime_order_summary":
        data=result.get("data")
        if not isinstance(data,dict) or not {"orderCount","accountCurrencyOrderAmount"}<=data.keys():
            raise BrokerError("Skema laporan realtime berubah")
        return {"day":a.day,"exclude_marketing_orders":False,"metrics":{
            field:project(data[field],("today","yesterday","percentFromYesterday"),secrets)
            for field in REALTIME_METRICS if field in data}}
    if key=="realtime_hourly_sales":
        return {"day":"today","exclude_marketing_orders":False,"hours":[
            project(row,("dtHour","saleAmount","totalSaleAmount"),secrets)
            for row in rows(result,"dtHourStatDataList")],"sku_breakdown_available":False}
    if key=="realtime_platform_ranking":
        platforms=[]
        for row in rows(result,"dataList"):
            item=project(row,("platform","platformName","accountCurrencyPayOrderAmount"),secrets)
            item["orderAmountTrendData"]=[project(point,("label","value"),secrets)
                                         for point in rows(row,"orderAmountTrendData")]
            platforms.append(item)
        return {"date_type":"day","exclude_marketing_orders":False,"platforms":platforms}
    if key=="warehouse_list":
        return {"warehouses":[string_ids(project(row,WAREHOUSE_FIELDS,secrets),("warehouseId",))
                              for row in rows(result,"warehouseList")],"scope":"internal"}
    if key=="warehouse_shelf_lookup":
        return {"shelves":[string_ids(project(row,("warehouseShelfId","shelfName"),secrets),("warehouseShelfId",))
                           for row in rows(result,"warehouseShelfList")]}
    if key=="warehouse_provider_list":
        return {"providers":[string_ids(project(row,WAREHOUSE_PROVIDER_FIELDS,secrets),("thirdWarehouseProviderId",))
                             for row in rows(result,"list")],"scope":"provider_directory"}
    if key=="warehouse_goods_counts":
        counts=project(result.get("goodsModeAndGoodsCountMap"),("single","multi","bundle","all"),secrets)
        if set(counts)!={"single","multi","bundle","all"} or any(type(v) is not int or v<0 for v in counts.values()):
            raise BrokerError("Skema jumlah barang gudang berubah")
        return {"counts":counts}
    if key=="warehouse_goods_single":
        goods=[]
        seen=set()
        for row in rows(result,"goodsSkuList"):
            item=string_ids(project(row,WAREHOUSE_GOODS_FIELDS,secrets),("goodsSkuId","goodsSkuOuterId","goodsSkuCustomCode"))
            identifier=item.get("goodsSkuId")
            if not isinstance(identifier,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}",identifier) or identifier in seen:
                raise BrokerError("Identitas SKU gudang tidak valid")
            seen.add(identifier)
            goods.append(item)
        total=result.get("total")
        if type(total) is not int or total<0 or len(goods)!=min(a.page_size,max(0,total-(a.page-1)*a.page_size)):
            raise BrokerError("Pagination barang gudang tidak konsisten")
        return {"goods":goods,"total":total,"goods_mode":getattr(a,"goods_mode","single"),**page_info(total,a)}
    if key.startswith("draft_counts_"):
        counts=project(result.get("statusAndCntMap"),DRAFT_STATUSES,secrets)
        if set(counts)!=set(DRAFT_STATUSES):
            raise BrokerError("Skema jumlah draf berubah")
        for k,v in counts.items():
            if isinstance(v,str) and re.fullmatch(r"[0-9]{1,12}",v):
                counts[k]=int(v)
            elif type(v) is not int or v<0:
                raise BrokerError("Skema jumlah draf berubah")
        return {"counts":counts,"platform":a.platform}
    if key.startswith("drafts_"):
        fields=("collectBoxDetailId","commonCollectBoxDetailId","platform","itemNum","source","sourceSite","sourceItemId","shopId","title","price","minSkuPrice","maxSkuPrice","minSkuSalesPrice","maxSkuSalesPrice","stock","originCurrency","minSkuStock","maxSkuStock","skuCount","gmtCreate","gmtModified","gmtPublish","platformItemId","collectBoxGroupName","collectBoxDetailSkuCount")
        data=[];seen=set()
        for row in rows(result,"detailList"):
            item=string_ids(project(row,fields,secrets),("collectBoxDetailId","commonCollectBoxDetailId","sourceItemId","shopId","platformItemId"))
            identifier=item.get("collectBoxDetailId")
            if not isinstance(identifier,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}",identifier) or identifier in seen or item.get("platform")!=a.platform:
                raise BrokerError("Identitas draf tidak valid")
            seen.add(identifier);data.append(item)
        total=result.get("total")
        if type(total) is not int or total<0 or len(data)!=min(a.page_size,max(0,total-(a.page-1)*a.page_size)):
            raise BrokerError("Pagination draf berubah")
        return {"drafts":data,"total":total,"platform":a.platform,"status":a.status,**page_info(total,a)}
    if key in DETAIL_REPORT_KEYS:
        latest=safe_value(result.get("latestStatDate"),secrets)
        if key=="report_product_status":
            fields=("dt","dtDisplay","itemCount","onSaleItemCount","orderItemCount","onSaleItemIncCount")
            return {"rows":[project(x,fields,secrets) for x in rows(result,"statItemStatusDtList")],
                    "trend":[project(x,fields,secrets) for x in rows(result,"trendStatItemStatusDtList")],"latest_stat_date":latest}
        if key=="report_sales_distribution":
            return {"distribution":[project(x,("label","rate"),secrets) for x in rows(result,"rateList")]}
        if key=="report_product_sales":
            fields=("platformItemId","shopId","saleCount","accountCurrencySaleAmount","payOrderCount","refundOrderCount","refundItemCount","accountCurrencyRefundOrderAmount","refundItemRate","platform","title","platformItemNum","shopName")
            data=[string_ids(project(x,fields,secrets),("shopId","platformItemId")) for x in rows(result,"statOrderItemList")]
            total=result.get("total")
            if type(total) is not int or total<0 or len(data)!=min(a.page_size,max(0,total-(a.page-1)*a.page_size)):
                raise BrokerError("Pagination laporan penjualan berubah")
            return {"products":data,"total":total,**page_info(total,a),"latest_stat_date":latest,
                    "summary":project(result.get("sumStat"),("itemCount","saleCount","accountCurrencySaleAmount","payOrderCount","refundOrderCount","accountCurrencyRefundOrderAmount","refundItemCount"),secrets)}
        fields=("shopId","shopName","buyerCount","orderCount","accountCurrencyOrderAmount","payBuyerCount","payOrderCount","accountCurrencyPayOrderAmount","accountCurrencyPaidOrderAmount","refundBuyerCount","refundOrderCount","accountCurrencyRefundOrderAmount","validOrderCount")
        return {"stores":[string_ids(project(x,fields,secrets),("shopId",)) for x in rows(result,"shopStatOrderList")],"latest_stat_date":latest}
    if key=="collect_box_items":
        items=[]
        seen=set()
        for row in rows(result,"detailList"):
            item=string_ids(project(row,COLLECT_ITEM_FIELDS,secrets),("commonCollectBoxDetailId","sourceItemId","shopId"))
            identifier=item.get("commonCollectBoxDetailId")
            if not isinstance(identifier,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}",identifier) or identifier in seen:
                raise BrokerError("Identitas item Collect Box tidak valid")
            seen.add(identifier)
            items.append(item)
        total=result.get("total")
        if type(total) is not int or total<0 or len(items)!=min(a.page_size,max(0,total-(a.page-1)*a.page_size)):
            raise BrokerError("Pagination Collect Box tidak konsisten")
        return {"items":items,"total":total,"tab":a.tab,**page_info(total,a)}
    if key=="collect_box_sources":
        values=rows(result,"collectedSourceList")
        return {"sources":[project(v,SOURCE_FIELDS,secrets) if isinstance(v,dict) else safe_value(v,secrets) for v in values],
                "source_count":len(values),"item_listing_available":True}
    fields=REPORT_FIELDS if key=="reports" else QUOTA_FIELDS[key]
    result=project(result,fields,secrets)
    if not result:
        raise BrokerError("Skema upstream berubah")
    return result

def xhr(broker,cookies,key,arguments,shop_ids=(), *, dashboard_detail=False):
    binding,a=resolve(key,arguments)
    data=ReadGuard.check_mcp(key,binding.method,binding.path,arguments,shop_ids)
    path=binding.path
    if binding.method=="GET" and data is not None:
        path+="?"+urlencode(data,doseq=True)
        data=None
    result=request_json(broker,cookies,binding.method,path,data)
    if result.get("result") is not True and result.get("result")!="success":
        raise BrokerError("EasyBoss menolak query")
    return output(key,result,a,[c["value"] for c in cookies],dashboard_detail=dashboard_detail)

def request_json(broker,cookies,method,path,data,*,files=None):
    """Internal transport; callers must resolve an exact binding before calling."""
    jar=broker._jar(cookies)
    if data is not None:
        from seller.shipping_contract import form_fields
        data=form_fields(data)
    stop=time.monotonic()+DEADLINE
    try:
        with network_budget(broker), httpx.Client(cookies=jar,transport=broker._transport,trust_env=False,follow_redirects=False,timeout=HTTP_TIMEOUT) as client:
            with client.stream(method,ORIGIN+path,data=data,files=files,headers={
                "Accept":"application/json","X-Requested-With":"XMLHttpRequest","User-Agent":"Mozilla/5.0"}) as res:
                check_rate_limit(status=res.status_code,retry_after=res.headers.get("Retry-After"))
                if res.status_code in (401,403):
                    raise SessionExpired("Sesi kedaluwarsa")
                if res.status_code!=200 or "application/json" not in res.headers.get("content-type","").lower():
                    raise BrokerError("EasyBoss tidak tersedia")
                raw=bytearray()
                for part in res.iter_bytes():
                    raw.extend(part)
                    if len(raw)>MAX_BYTES:
                        raise BrokerError("Respons terlalu besar")
                    if time.monotonic()>=stop:
                        raise BrokerError("Respons terlalu lambat")
                result=json.loads(raw)
    except BrokerError:
        raise
    except Exception:
        raise BrokerError("Permintaan EasyBoss gagal") from None
    if not isinstance(result,dict):
        raise BrokerError("EasyBoss menolak query")
    check_rate_limit(data=result)
    if session_expired_response(result):
        raise SessionExpired("Sesi EasyBoss kedaluwarsa")
    return result

def account_status(db,a):
    s=db.get(Session,a.id)
    return {"id":a.id,"label":a.alias,"state":a.state,"session_status":"available" if s and not (s.expires_at and expired(s)) else "unavailable",
            "read_enabled":a.read_enabled,"write_enabled":a.write_enabled,"configured_write_enabled":a.write_enabled}

def list_accounts(db):
    return [account_status(db,a) for a in db.scalars(select(EasyBossAccount).where(EasyBossAccount.state=="active").order_by(EasyBossAccount.id))]

def _overview_data(broker, cookies):
    """Fixed, read-only requests with the same already verified account identity.

    Workers never touch the database, session state or credential recovery. A rejected
    session propagates to the single bounded recovery in run_account.
    """
    jobs = [(platform, key) for platform in ("shopee", "tiktok", "lazada")
            for key in ("stores", "orders")]
    def probe(job):
        platform, key = job
        args = {"platform": platform}
        if key == "orders":
            args.update(tab="waitProcess", page=1, page_size=1)
        try:
            if key == "orders" and platform == "shopee":
                from seller.operational_orders import collect_shopee_active, active_counts
                data = {"total":active_counts(collect_shopee_active(lambda query: xhr(broker,cookies,"orders",query)))["to_process"]}
            else:
                data = xhr(broker, cookies, key, args)
            if key == "stores" and platform == "tiktok":
                from seller.store_operations import enrich_tiktok_stores
                data = enrich_tiktok_stores(broker, cookies, data)
            return data
        except SessionExpired:
            raise
        except BrokerError:
            return None
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(jobs, pool.map(probe, jobs)))

def _read_verified(db, broker, a, s, cookies, key, arguments, dashboard_detail=False):
    if key in ("_erp_product_capabilities","_erp_product_edit_plan","_erp_product_display"):
        from seller.erp_read_contract import Binding
        from seller.erp_product_read import read_capabilities, read_edit_plan, read_display_detail
        from seller.store_directory import policy
        binding=Binding(arguments["platform"],arguments["store_id"],arguments["marketplace_shop_id"])
        if policy(db,a.id).missing(binding.easyboss_id,binding.platform):
            raise Denied("Toko sudah tidak terdaftar di EasyBoss")
        if key=="_erp_product_display":
            return read_display_detail(db,broker,cookies,a.id,binding,arguments["item_id"])
        if key=="_erp_product_edit_plan":
            return read_edit_plan(db,broker,cookies,a.id,binding,arguments["item_id"],
                                  arguments["kind"],arguments["value"],arguments["model_id"])
        return read_capabilities(db,broker,cookies,a.id,binding,arguments["item_id"])
    if key in ("_erp_order_detail","_erp_order_capabilities","_erp_order_tracking"):
        from seller.erp_read_contract import Binding, read_detail
        from seller.store_directory import policy
        binding = Binding(arguments["platform"], arguments["store_id"], arguments["marketplace_shop_id"])
        if policy(db,a.id).missing(binding.easyboss_id,binding.platform):
            raise Denied("Toko sudah tidak terdaftar di EasyBoss")
        if key == "_erp_order_detail":
            return read_detail(broker,cookies,binding,arguments["order_number"])
        from seller.erp_operations_read import read_capabilities, read_tracking
        reader = read_capabilities if key == "_erp_order_capabilities" else read_tracking
        return reader(broker,cookies,binding,arguments["order_number"])
    if key == "_dashboard_product_catalog":
        from seller.product_catalog import live_catalog
        return live_catalog(broker,cookies,arguments)
    if key == "_dashboard_sales_report":
        from seller.sales_report import native_finance
        return native_finance(db,a.id,broker,cookies,arguments)
    if key == "_dashboard_order_number":
        from seller.order_period import read_number
        return read_number(broker,cookies,arguments)
    if key == "_dashboard_period_orders":
        from seller.order_period import read_period
        return read_period(broker,cookies,arguments)
    if key == "_dashboard_shopee_active":
        from seller.operational_orders import collect_shopee_active
        return collect_shopee_active(lambda query: xhr(broker,cookies,"orders",query))
    if key == "_dashboard_overview":
        data = _overview_data(broker, cookies)
        s.verified_at = now()
        return data
    if key == "status":
        s.verified_at = now()
        return {**account_status(db, a), "session_status": "verified"}
    if key == "tracking_detail":
        from seller.tracking import trace_details
        from seller.store_directory import policy
        if policy(db,a.id).missing(arguments["store_id"]):
            raise Denied("Toko sudah tidak terdaftar di EasyBoss")
        return trace_details(broker,cookies,TrackingDetail.model_validate(arguments))
    _, args = resolve(key, arguments)
    from seller.remaining_reads import REMAINING_READS, verified_remaining_read
    if key in REMAINING_READS and REMAINING_READS[key].scope:
        return verified_remaining_read(broker,cookies,key,args,arguments)
    from seller.product_marketing_reads import PRODUCT_READS, verified_product_read
    if key in PRODUCT_READS and PRODUCT_READS[key].platform:
        return verified_product_read(broker,cookies,key,args,arguments)
    if key=="stores" and args.platform=="tiktok":
        from seller.store_operations import enrich_tiktok_stores
        return enrich_tiktok_stores(broker,cookies,xhr(broker,cookies,key,arguments))
    if key.startswith(("drafts_","draft_counts_")):
        shops=xhr(broker,cookies,"stores",{"platform":args.platform})
        if not shops["complete"] or any(not row.get("shopId") for row in shops["stores"]):
            raise BrokerError("Daftar toko belum lengkap")
        ids={str(row["shopId"]) for row in shops["stores"]}
        if not ids:
            raise Denied("Tidak ada toko marketplace terverifikasi")
        data=xhr(broker,cookies,key,arguments,sorted(ids))
        if key.startswith("drafts_") and any(x.get("shopId") not in ids for x in data["drafts"]):
            raise BrokerError("Identitas toko draf tidak sesuai")
        return data
    if key in DETAIL_REPORT_KEYS:
        ids=set()
        for platform in (("shopee","tiktok","lazada") if args.platform=="all" else (args.platform,)):
            data=xhr(broker,cookies,"stores",{"platform":platform})
            if not data["complete"] or any(not row.get("shopId") for row in data["stores"]):
                raise BrokerError("Daftar toko belum lengkap")
            ids.update(str(row["shopId"]) for row in data["stores"])
        if not ids:
            raise Denied("Tidak ada toko marketplace terverifikasi")
        if args.store_id:
            if args.store_id not in ids:
                raise Denied("Toko tidak termasuk akun/marketplace laporan")
            ids={args.store_id}
        data=xhr(broker,cookies,key,arguments,sorted(ids))
        if key in ("report_product_sales","report_store_sales") and any(x.get("shopId") not in ids for x in data["products" if key=="report_product_sales" else "stores"]):
            raise BrokerError("Identitas toko laporan tidak sesuai")
        period=f"native_last_{args.days}_days" if args.days else "native_custom"
        if args.format=="csv":
            from seller.report_csv import export_report
            data=export_report(key,data)
        return {**data,"scope":"verified_marketplace_stores","store_count":len(ids),"period":period,
                "platform":args.platform,"store_id":args.store_id or None,
                **({"date_from":args.date_from,"date_to":args.date_to} if args.days==0 else {}),
                "missing_values_not_assumed_zero":True}
    if key.startswith("products_"):
        shop_data = xhr(broker, cookies, "stores", {"platform": args.platform})
        if not shop_data["complete"] or any(row.get("shopId") is None for row in shop_data["stores"]):
            raise BrokerError("Daftar toko belum lengkap")
        ids = [str(row["shopId"]) for row in shop_data["stores"]]
        if not ids:
            return {"products": [], "total": 0, **page_info(0, args)}
        return xhr(broker, cookies, key, arguments, ids)
    return xhr(broker, cookies, key, arguments, dashboard_detail=dashboard_detail)


_NOT_REJECTED = object()


def _refresh_guard(db, account_id):
    # Dashboard and MCP run in separate processes. A transaction-scoped,
    # nonblocking PostgreSQL advisory lock prevents simultaneous browser logins.
    # No row lock is held across browser/HTTP waits.
    if db.get_bind().dialect.name == "postgresql":
        lock_id = int.from_bytes(sha256(("easyboss-relogin:" + account_id).encode()).digest()[:8],
                                 "big", signed=True)
        if not db.scalar(select(func.pg_try_advisory_xact_lock(lock_id))):
            raise BrokerError("Pemulihan sesi akun sedang berlangsung")


@contextmanager
def _worker_refresh_guard(db, account_id):
    """Same advisory key as the API recovery guard, but without an idle DB
    transaction during the browser login. Release the session lock explicitly."""
    db.commit()
    engine = db.get_bind()
    if engine.dialect.name != "postgresql":
        yield
        return
    lock_id = int.from_bytes(sha256(("easyboss-relogin:" + account_id).encode()).digest()[:8],
                             "big", signed=True)
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        if not conn.scalar(select(func.pg_try_advisory_lock(lock_id))):
            raise BrokerError("Pemulihan sesi akun sedang berlangsung")
        try:
            yield
        finally:
            conn.scalar(select(func.pg_advisory_unlock(lock_id)))


def run_sync_account(db, broker, account_id, key, arguments):
    # Only the snapshot worker uses this path; auto-accept and API callers keep
    # their existing recovery and transaction contract.
    return run_account(db, broker, account_id, key, arguments, sync_worker=True)


def invalidate_rejected_read_session(db, account_id, rejected_cookie):
    """Stop repeated logins when a safe retry fails; don't clobber a newer session."""
    a = db.get(EasyBossAccount, account_id, populate_existing=True, with_for_update=True)
    s = db.get(Session, account_id, populate_existing=True)
    if a and a.state == "active" and (s.cookie_ciphertext if s else None) == rejected_cookie:
        a.state = "expired"
        a.cookie_ciphertext = None
        if s:
            db.delete(s)
    db.commit()


def run_account(db, broker, account_id, key, arguments, *, rejected_cookie=_NOT_REJECTED, dashboard_detail=False, sync_worker=False):
    # Validate arguments before contacting EasyBoss or attempting authentication.
    if key in ("_erp_product_capabilities","_erp_product_edit_plan","_erp_product_display"):
        from seller.erp_read_contract import Binding, identity
        fields={"platform","store_id","marketplace_shop_id","item_id"}
        if key=="_erp_product_edit_plan":
            fields.update(("kind","value","model_id"))
        if set(arguments)!=fields:
            raise Denied("Invalid ERP product arguments")
        Binding(arguments["platform"],arguments["store_id"],arguments["marketplace_shop_id"])
        identity(arguments["item_id"])
    elif key in ("_erp_order_detail","_erp_order_capabilities","_erp_order_tracking"):
        from seller.erp_read_contract import Binding, identity
        if set(arguments) != {"platform","store_id","marketplace_shop_id","order_number"}:
            raise Denied("Invalid ERP detail arguments")
        Binding(arguments["platform"], arguments["store_id"], arguments["marketplace_shop_id"])
        identity(arguments["order_number"])
    elif key == "tracking_detail":
        TrackingDetail.model_validate(arguments)
    elif key == "_dashboard_sales_report":
        from seller.sales_report import report_queries
        report_queries(arguments)
    elif key == "_dashboard_order_number":
        resolve("orders", arguments["query"])
        resolve("order_detail", {"order_number":arguments["order_number"]})
    elif key == "_dashboard_period_orders":
        resolve("orders", arguments["query"])
    elif key == "_dashboard_product_catalog":
        resolve("products_"+arguments["query"]["platform"],arguments["query"])
    elif key not in ("status", "_dashboard_overview", "_dashboard_shopee_active"):
        resolve(key, arguments)
    with broker._locked(account_id), ExitStack() as recovery:
        a = db.get(EasyBossAccount, account_id, populate_existing=True)
        if not a or a.state != "active" or not a.read_enabled or not a.upstream_id:
            raise Denied("Akun tidak tersedia")
        s = db.get(Session, a.id, populate_existing=True)
        context = AccountContext(a.id, a.login_email, a.upstream_id)
        original = s.cookie_ciphertext if s else None
        credential = a.credential_ciphertext

        def current(*, lock=True, check_cookie=True):
            # No row lock during HTTP/browser waits. Lock only to persist a result;
            # never overwrite a connection changed by another process or an admin.
            db.refresh(a, with_for_update=lock)
            row = db.get(Session, a.id, populate_existing=True)
            if (a.state != "active" or not a.read_enabled or a.login_email != context.login_email
                    or a.upstream_id != context.upstream_id or a.credential_ciphertext != credential
                    or (check_cookie and (row.cookie_ciphertext if row else None) != original)):
                raise Denied("Koneksi akun berubah; ulangi permintaan")
            return row

        def disable(state):
            row = current()
            a.state = state
            a.cookie_ciphertext = None
            if row:
                db.delete(row)
            db.commit()

        try:
            try:
                if (not s or (s.expires_at and expired(s))
                        or (rejected_cookie is not _NOT_REJECTED and rejected_cookie == original)):
                    raise SessionExpired("Sesi tidak tersedia")
                cookies = broker._box.open(original, purpose="cookie", account_id=account_id)
                if sync_worker:
                    db.commit()
                broker._identity(context, cookies, "cookie")
                return _read_verified(db, broker, a, s, cookies, key, arguments, dashboard_detail)
            except SessionExpired:
                if sync_worker:
                    recovery.enter_context(_worker_refresh_guard(db, account_id))
                else:
                    _refresh_guard(db, account_id)
                latest = current(lock=False, check_cookie=False)
                if latest and latest.cookie_ciphertext != original and not (latest.expires_at and expired(latest)):
                    # Another process completed recovery before we acquired the guard.
                    original = latest.cookie_ciphertext
                    db.commit()
                    cookies = broker._box.open(original, purpose="cookie", account_id=account_id)
                    broker._identity(context, cookies, "cookie")
                    return _read_verified(db, broker, a, latest, cookies, key, arguments, dashboard_detail)
                original = latest.cookie_ciphertext if latest else None
                if sync_worker:
                    db.commit()
                # Exactly one fresh login using the account-bound encrypted credential.
                # The outer broker lock is already held (non-reentrant).
                try:
                    _, encrypted = broker._verify_easyboss_login_locked(
                        context, credential_ciphertext=credential, require_fresh_password=True)
                except (IdentityMismatch, SecretError, RateLimited):
                    raise
                except BrokerError as exc:
                    if getattr(exc,"code",None)=="rate_limited":
                        raise RateLimited(3600) from None
                    raise SessionExpired("Sesi EasyBoss tidak dapat dipulihkan") from None
                s = current()
                if s is None:
                    s = Session(account_id=a.id, cookie_ciphertext=encrypted)
                    db.add(s)
                a.cookie_ciphertext = encrypted
                s.cookie_ciphertext = encrypted
                s.verified_at = now()
                s.expires_at = None
                # Publish the replacement before releasing the per-account lock.
                db.commit()
                original = encrypted
                cookies = broker._box.open(encrypted, purpose="cookie", account_id=account_id)
                # Only read-only operations can be replayed. Never retry recursively.
                return _read_verified(db, broker, a, s, cookies, key, arguments, dashboard_detail)
        except (IdentityMismatch, SecretError):
            disable("quarantined")
            raise Denied("Identitas akun tidak cocok") from None
        except SessionExpired:
            disable("expired")
            raise
