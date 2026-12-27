"""Explicit, reviewed read bindings. No inference from HTTP verb or route name.

Observed XHR source sha256: 12990c545c2eb92c9465a87bf840aa189df267dbdbe05027606e3ef935091237.
POST payload contracts: source-only Gio /opt/ai-ops/easyboss-mcp/server.py,
_shops, eb_pesanan_list/detail, eb_produk_list, _bill.
All other observed endpoints are held until typed replay evidence exists.
"""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from seller.easyboss import Denied
from seller.remaining_reads import REMAINING_READS, EMPTY_LIVE as REMAINING_EMPTY_LIVE, remaining_payload
from seller.product_marketing_reads import PRODUCT_READS, EMPTY_LIVE as PRODUCT_EMPTY_LIVE, product_payload
from seller.order_system_reads import CONFIG_READS, EMPTY_LIVE as CONFIG_EMPTY_LIVE, config_payload
from seller.warehouse_catalog_extra import LISTS as EXTRA_LISTS, READS as EXTRA_READS, ROOT as EXTRA_ROOT
from seller.warehouse_operations import LISTS as WAREHOUSE_LISTS, COUNTS as WAREHOUSE_COUNTS, DESCRIPTIONS as WAREHOUSE_DESCRIPTIONS

class Args(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

# Typed shipping choices shared by dashboard and MCP. Order-targeted reads and
# mutations stay in order_actions; they are not generic readonly XHR bindings.
class ShippingSelection(Args):
    method: Literal["platform_default", "pickUp", "dropOff"] = Field("platform_default", description="Bawaan Seller: dropOff untuk Shopee/TikTok, provider platform untuk Lazada. Pickup wajib eksplisit.")
    pickup_time_id: str | None = Field(None, min_length=1, max_length=100, description="ID slot pickup dari opsi Shopee.")
    address_id: str | None = Field(None, min_length=1, max_length=100, description="ID alamat pickup dari opsi Shopee.")
    slug: str | None = Field(None, min_length=1, max_length=100, description="Slug drop-off dari opsi Shopee.")
    branch_id: str | None = Field(None, min_length=1, max_length=100, description="ID cabang drop-off dari opsi Shopee.")
    tracking_no: str | None = Field(None, min_length=1, max_length=100, description="Nomor resi Shopee non-integrated.")


class Empty(Args):
    pass

Platform = Literal["shopee","tiktok","lazada"]
class Stores(Args):
    platform: Platform = "shopee"

class Page(Args):
    page: int = Field(1,ge=1,le=1000)
    page_size: int = Field(20,ge=1,le=50)

class WarehouseGoods(Page):
    page_size: Literal[20] = 20

class WarehouseGoodsModes(WarehouseGoods):
    goods_mode: Literal["all","single","bundle","multi"] = "single"

class WarehouseStocktakesPage(WarehouseGoods):
    status: Literal["wait","taking","wait_confirm","complete","cancel"] = "wait"

class PurchaseOrdersPage(WarehouseGoods):
    tab: Literal["all","inDraft","waitAudit","hasSend","finish","cancelAndReturn"] = "all"

class CancellationPage(WarehouseGoods):
    cancel_status: Literal["in_cancel","cancelled"] = "in_cancel"

class ShopeeVoucherPage(WarehouseGoods):
    status: Literal["all","upcoming","ongoing","expired"] = "all"

class TikTokDiscountPage(WarehouseGoods):
    status: Literal["all","upcoming","ongoing","expired","terminated"] = "all"

class TikTokVoucherPage(WarehouseGoods):
    status: Literal["all","upcoming","ongoing","expired","terminated"] = "all"

PRODUCT_PAGE_ARGS={"vouchers_shopee":ShopeeVoucherPage,"discounts_tiktok":TikTokDiscountPage,"vouchers_tiktok":TikTokVoucherPage}

class ShopCategoryPage(WarehouseGoods):
    shop_id: str = Field(min_length=1,max_length=100)

class OtherMarketplacePage(WarehouseGoods):
    platform: Literal["daraz","akulaku","tokopediaTk","tokopedia"]

class ShopGroups(Args):
    platform: Literal["shopee","daraz","akulaku","tokopediaTk","tokopedia"]

class OfflineShop(Args):
    platform: Literal["manual","retail"]

class WarehouseReport(Args):
    warehouse_id: str = Field(min_length=1,max_length=100,pattern=r"^[A-Za-z0-9_-]+$")

REMAINING_ARGS={"warehouse_report":WarehouseReport,"empty":Empty,"page":WarehouseGoods,"other_page":OtherMarketplacePage,"groups":ShopGroups,"offline":OfflineShop,"shop_page":ShopCategoryPage}

class CommissionSettings(Args):
    platform: Literal["lazada","tiktok","tokopediaTk"]

class CollectBoxItems(Page):
    page_size: Literal[20] = 20
    tab: Literal["all","noClaimed","claimed","collectFail"] = "all"

class Orders(Page):
    platform: Literal["","shopee","tiktok","lazada"] = ""
    tab: Literal["waitProcess","waitShip","submitPlatform","waitReceiverConfirm","finished","closed","all"] = "all"

class AutomationOrders(Orders):
    page: int = Field(1,ge=1)
    platform: Platform
    tab: Literal["waitProcess"] = "waitProcess"

class Tracking(Page):
    status: Literal["normal","pause"] = "normal"
    format: Literal["rows","csv"] = "rows"
    order_number: str = Field("",max_length=100,pattern=r"^[A-Za-z0-9_-]*$")

class TrackingDetail(Args):
    order_number: str = Field(min_length=1,max_length=100,pattern=r"^[A-Za-z0-9_-]+$")
    store_id: str = Field(min_length=1,max_length=100)

class OrderCounts(Args):
    platform: Platform = "shopee"
    tab: Literal["waitProcess","waitShip","submitPlatform","waitReceiverConfirm","finished","closed","all"] = "all"

class OrderDetail(Args):
    order_number: str = Field(min_length=1,max_length=100,pattern=r"^[A-Za-z0-9_-]+$")

def native_product_status(status):
    """Seller's legacy offline selector is EasyBoss's actual forsale tab."""
    return "forsale" if status=="offline" else "onsale"

class Products(Page):
    platform: Platform = "shopee"
    status: Literal["onsale","offline"] = "onsale"
    keyword: str = Field("",max_length=100)

class DetailedReport(Args):
    platform: Literal["all","shopee","tiktok","lazada"] = "all"
    store_id: str = Field("",max_length=100,pattern=r"^[A-Za-z0-9_-]*$")
    days: Literal[0,1,7,30] = 7
    date_from: str | None = Field(None,pattern=r"^\d{4}-\d{2}-\d{2}$")
    date_to: str | None = Field(None,pattern=r"^\d{4}-\d{2}-\d{2}$")
    format: Literal["rows","csv"] = "rows"

    @model_validator(mode="after")
    def report_scope(self):
        if self.store_id and self.platform=="all":
            raise ValueError("Pilih marketplace untuk filter satu toko")
        if self.days==0:
            if self.date_from is None or self.date_to is None:
                raise ValueError("Tanggal awal dan akhir wajib")
            start,end=date.fromisoformat(self.date_from),date.fromisoformat(self.date_to)
            yesterday=datetime.now(ZoneInfo("Asia/Jakarta")).date()-timedelta(days=1)
            if not yesterday-timedelta(days=179)<=start<=end<=yesterday or (end-start).days>30:
                raise ValueError("Rentang khusus maksimal 31 hari selesai dalam 180 hari terakhir")
        elif self.date_from is not None or self.date_to is not None:
            raise ValueError("Tanggal khusus membutuhkan days=0")
        return self
class DetailedProductSales(DetailedReport):
    page: int = Field(1,ge=1,le=1000)
    page_size: Literal[20] = 20

DETAIL_REPORT_KEYS=("report_product_status","report_sales_distribution","report_product_sales","report_store_sales")

DraftStatus = Literal["unpublished","timingPublish","publishing","publishSuccess","publishFail"]
DRAFT_STATUSES=("unpublished","timingPublish","publishing","publishSuccess","publishFail")
class DraftCounts(Args):
    platform: Platform
class DraftList(DraftCounts):
    status: DraftStatus = "unpublished"
    page: int = Field(1,ge=1,le=1000)
    page_size: Literal[20] = 20

class RealTimeDay(Args):
    day: Literal["today","yesterday"] = "today"

class Reports(Args):
    platform: Platform = "shopee"
    date_from: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    date_to: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    basis: Literal["start","settlement"] = "start"

    @model_validator(mode="after")
    def check_range(self):
        start,end = date.fromisoformat(self.date_from),date.fromisoformat(self.date_to)
        if end==date.max or not 0 <= (end-start).days <= 31:
            raise ValueError("Rentang tanggal maksimal 32 hari")
        return self

@dataclass(frozen=True)
class Binding:
    method: str
    path: str
    args: type[Args]
    domain: str
    description: str

CATALOG = {
    **{key:Binding(spec.method,spec.path,CancellationPage if key=="cancel_requests" else REMAINING_ARGS[spec.arg_kind],spec.domain,spec.description) for key,spec in REMAINING_READS.items()},
    **{key:Binding(spec.method,spec.path,PRODUCT_PAGE_ARGS.get(key,ShopCategoryPage if spec.shop_filter=="shopId" else WarehouseGoods if spec.mode=="page" else Empty),"products",spec.description) for key,spec in PRODUCT_READS.items()},
    **{key:Binding("GET",spec[0],WarehouseGoods if spec[2]=="page" else CommissionSettings if spec[2]=="commission" else Empty,"orders" if key.startswith("order_") else "system",spec[-1]) for key,spec in CONFIG_READS.items()},
    **{key:Binding(spec[0],EXTRA_ROOT+spec[1],PurchaseOrdersPage if key=="purchase_orders" else WarehouseGoods,"purchase" if key.startswith("purchase_") else "warehouse",spec[-1]) for key,spec in EXTRA_LISTS.items()},
    **{key:Binding(spec[0],EXTRA_ROOT+spec[1],Empty,"purchase" if key.startswith("purchase_") else "warehouse",spec[-1]) for key,spec in EXTRA_READS.items()},
    **{key:Binding(spec[0],spec[1],WarehouseStocktakesPage if key=="warehouse_stocktakes" else WarehouseGoods,"warehouse",WAREHOUSE_DESCRIPTIONS[key]) for key,spec in WAREHOUSE_LISTS.items()},
    **{key:Binding("GET",spec[0],Empty,"warehouse",WAREHOUSE_DESCRIPTIONS[key]) for key,spec in WAREHOUSE_COUNTS.items()},
    "tracking":Binding("POST","/api/order/logistics_trace/searchLogisticsTrace",Tracking,"orders","Pelacakan logistik EasyBoss normal/terhenti"),
    "stores":Binding("POST","/api/auth/shop/getShopList",Stores,"stores","Daftar toko per platform"),
    "orders":Binding("POST","/api/order/package/searchOrderPackageList",Orders,"orders","Daftar pesanan per tab"),
    "order_counts":Binding("POST","/api/order/package/getShopAndOrderCountMap",OrderCounts,"orders","Jumlah pesanan per toko dan tab"),
    "order_detail":Binding("POST","/api/order/package/searchOrderPackageList",OrderDetail,"orders","Cari nomor pesanan persis"),
    "products_shopee":Binding("POST","/api/platform/shopee/item/item/searchItemList",Products,"products","Daftar produk Shopee"),
    "products_tiktok":Binding("POST","/api/platform/tiktok/item/item/searchItemList",Products,"products","Daftar produk TikTok"),
    "products_lazada":Binding("POST","/api/platform/lazada/item/item/searchItemList",Products,"products","Daftar produk Lazada"),
    "realtime_order_summary":Binding("GET","/api/stat/order/getTodayOrderData",RealTimeDay,"reports","Ringkasan transaksi native hari ini atau kemarin"),
    "realtime_hourly_sales":Binding("GET","/api/stat/order/getGoodsSkuSaleData",Empty,"reports","Tren penjualan per jam hari ini"),
    "realtime_platform_ranking":Binding("GET","/api/stat/order/getTopFiveOrderAmountPlatformDataList",Empty,"reports","Peringkat penjualan platform dan tren harian"),
    "report_product_status":Binding("POST","/api/stat/order/getStatItemStatusDtList",DetailedReport,"reports","Laporan produk dan tren status harian"),
    "report_sales_distribution":Binding("POST","/api/stat/order/getOrderItemCountRateList",DetailedReport,"reports","Distribusi penjualan produk per toko"),
    "report_product_sales":Binding("POST","/api/stat/order/getStatOrderItemList",DetailedProductSales,"reports","Laporan penjualan produk per toko"),
    "report_store_sales":Binding("POST","/api/stat/order/getShopStatOrderList",DetailedReport,"reports","Laporan transaksi per toko"),
    **{f"drafts_{platform}":Binding("POST",f"/api/platform/{platform}/move/collect_box/searchCollectBoxDetail",DraftList,"products",f"Daftar draft/publikasi produk {platform}") for platform in ("shopee","tiktok","lazada")},
    **{f"draft_counts_{platform}":Binding("POST",f"/api/platform/{platform}/move/collect_box/getCollectBoxStatusAndCntMap",DraftCounts,"products",f"Jumlah per status draft/publikasi {platform}") for platform in ("shopee","tiktok","lazada")},
    "reports":Binding("POST","/api/order/bill/getOrderTotalBillStat",Reports,"reports","Ringkasan profit atau settlement per tanggal"),
    "collect_box_items":Binding("POST","/api/move/common_collect_box/searchDetailList",CollectBoxItems,"collect_box","Daftar item Collect Box per tab"),
    "collect_box_sources":Binding("GET","/api/move/common_collect_box/getCollectedSourceList",Empty,"collect_box","Daftar sumber koleksi; bukan daftar item"),
    "collect_box_quota":Binding("GET","/api/move/common_collect_box/getCommonCollectBoxCurrentCntAndMaxLimit",Empty,"collect_box","Jumlah produk dan kapasitas Collect Box"),
    "collect_box_month":Binding("GET","/api/move/common_collect_box/getCurrMonthCollectInfo",Empty,"collect_box","Kuota Collect Box bulan berjalan"),
    "lazada_choice_count":Binding("GET","/api/order/package/getWaitProcessLazadaChoiceOrderCount",Empty,"orders","Jumlah pesanan Lazada Choice menunggu proses"),
    "warehouse_list":Binding("GET","/api/warehouse/setting/getWarehouseList",Empty,"warehouse","Daftar gudang internal"),
    "warehouse_shelf_lookup":Binding("GET","/api/warehouse/setting/getWarehouseShelf",Empty,"warehouse","Referensi rak gudang"),
    "warehouse_provider_list":Binding("GET","/api/warehouse/third_warehouse/getThirdWarehouseProviderList",Empty,"warehouse","Direktori penyedia gudang pihak ketiga"),
    "warehouse_goods_single":Binding("POST","/api/warehouse/goods/searchGoodsSkuList",WarehouseGoodsModes,"warehouse","Daftar SKU gudang: semua, tunggal, kombinasi, atau varian"),
    "warehouse_goods_counts":Binding("POST","/api/warehouse/goods/getGoodsModeAndGoodsCountMap",Empty,"warehouse","Jumlah barang gudang per mode"),
    "warehouse_unauthorized_count":Binding("GET","/api/warehouse/third_warehouse/getProviderAuthUserAuthStatusUnauthorizedCount",Empty,"warehouse","Jumlah otorisasi gudang pihak ketiga bermasalah"),
}

def metadata(key):
    b=CATALOG[key]
    return {"endpoint_id":key,"method":b.method,"host":"www.easyboss.com","path":b.path,
            "domain":b.domain,"description":b.description,"input_schema":b.args.model_json_schema(),
            "evidence":"ui_schema_empty_live_verified_2026_12_24" if key in WAREHOUSE_LISTS or key in EXTRA_LISTS or key in CONFIG_EMPTY_LIVE or key in PRODUCT_EMPTY_LIVE or key in REMAINING_EMPTY_LIVE or key=="warehouse_authorized_providers" or key in ("collect_box_items","warehouse_goods_single","warehouse_shelf_lookup","drafts_tiktok","drafts_lazada") else "live_verified_2026_12_23" if key=="tracking" else "live_verified_2026_12_24"}

def resolve(key, arguments):
    if key=="_automation_orders":
        b=Binding(CATALOG["orders"].method,CATALOG["orders"].path,AutomationOrders,"orders","Antrean internal otomasi")
    else:
        if key not in CATALOG:
            raise Denied("Endpoint tidak diizinkan")
        b=CATALOG[key]
    try:
        a=b.args.model_validate(arguments)
    except ValidationError:
        raise Denied("Parameter tidak valid") from None
    if isinstance(a,Products) and key!="products_"+a.platform:
        raise Denied("Platform tidak sesuai binding")
    if isinstance(a,DraftCounts) and key not in (f"drafts_{a.platform}",f"draft_counts_{a.platform}"):
        raise Denied("Platform tidak sesuai binding draf")
    return b,a

def payload(key,a,shop_ids=()):
    if key in REMAINING_READS:
        return remaining_payload(key,a,shop_ids)
    if key in PRODUCT_READS:
        return product_payload(key,a,shop_ids)
    if key in CONFIG_READS:
        return config_payload(key,a)
    if key in EXTRA_LISTS:
        spec=EXTRA_LISTS[key]
        return {spec[-2]:a.page,"pageSize":a.page_size,**spec[3],**({"tab":a.tab} if key=="purchase_orders" else {})}
    if key in EXTRA_READS:
        return EXTRA_READS[key][2]
    if key in WAREHOUSE_LISTS:
        return {"page":a.page,"pageSize":a.page_size,**WAREHOUSE_LISTS[key][3],**({"status":a.status} if key=="warehouse_stocktakes" else {})}
    if key=="tracking":
        return {"pageSize":a.page_size,"page":a.page,"appPackageNosRp":"eq","platformOrderSnsRp":"eq",
                "logisticsKeywordRp":"eq","status":a.status,"sortType":"desc","sortField":"gmtReadyToShip",
                **({"platformOrderSns":a.order_number} if a.order_number else {})}
    if key=="stores":
        return {"platform":a.platform,"pageNo":1,"pageSize":1000}
    if key in ("orders","_automation_orders"):
        return {"pageSize":a.page_size,"page":a.page,"appPackageTab":a.tab,"platform":a.platform,
                "sortField":"gmtOrderStart","sortType":"desc"}
    if key=="order_counts":
        return {"appPackageTab":a.tab,"platform":a.platform,"isShopGroup":0}
    if key=="order_detail":
        return {"pageSize":5,"page":1,"appPackageTab":"all","platformOrderSns":a.order_number}
    if key.startswith("products_"):
        return {"status":native_product_status(a.status),"sortType":"desc","sortField":"platformCreate","keywordType":"title",
                "keywordContent":a.keyword,"shopId":list(shop_ids),"pageNo":a.page,"pageSize":a.page_size}
    if key in ("warehouse_goods_single","warehouse_goods_counts"):
        filters={"platformOuterSkuIdRp":"ss","goodsMode":"single","sortField":"gmtCreate","sortType":"desc"}
        return {**filters,"goodsMode":"" if a.goods_mode=="all" else a.goods_mode,"page":a.page,"pageSize":a.page_size} if key=="warehouse_goods_single" else filters
    if key=="collect_box_items":
        return {"pageNo":a.page,"pageSize":a.page_size,"filter":{"tabPaneName":a.tab,"sortType":"desc"}}
    if key=="realtime_order_summary":
        return {"statDay":a.day,"isExcludeMarketingOrder":"0"}
    if key=="realtime_hourly_sales":
        return {"statDay":"today","isExcludeMarketingOrder":"0"}
    if key=="realtime_platform_ranking":
        return {"dateType":"day","isExcludeMarketingOrder":"0"}
    if key.startswith(("drafts_","draft_counts_")):
        common={"shopIds":list(shop_ids),"status":a.status if isinstance(a,DraftList) else "unpublished","sortField":"","sortType":"","keywordType":"title","keywordContentRp":"ss"}
        return {**common,"pageNo":a.page,"pageSize":a.page_size} if isinstance(a,DraftList) else common
    if key in DETAIL_REPORT_KEYS:
        end=datetime.now(ZoneInfo("Asia/Jakarta")).date()-timedelta(days=1)
        start_str,end_str=(a.date_from,a.date_to) if a.days==0 else ((end-timedelta(days=a.days-1)).isoformat(),end.isoformat())
        common={"filterDays":str(a.days),"gmtDateFrom":start_str,"gmtDateTo":end_str,"shopFilterType":"shopId","shopIds":list(shop_ids)}
        if key=="report_product_status":
            return {**common,"dateType":"day"}
        if key in ("report_sales_distribution","report_product_sales"):
            common.update(statDimension="spu",itemFilter={"title":"","titleRp":"ss"})
            if key=="report_sales_distribution":
                return {**common,"itemSplitType":"shop"}
            return {**common,"pageNo":a.page,"pageSize":a.page_size}
        return common
    if key=="reports":
        return {"platform":a.platform,"currency":"IDR","orderGmtType":a.basis,"dataDimension":"order",
                "gmtStartFrom":a.date_from+" 01:00:00",
                "gmtStartTo":(date.fromisoformat(a.date_to)+timedelta(days=1)).isoformat()+" 01:00:00",
                "page":1,"pageSize":20,**({"shopIds":list(shop_ids)} if shop_ids else {})}
    return None

def check_binding(key, method, path, arguments, shop_ids=()):
    b,a=resolve(key,arguments)
    if method!=b.method or path!=b.path:
        raise Denied("Metode atau path tidak diizinkan")
    return payload(key,a,shop_ids)


# Private account-bound product actions, deliberately NOT in generic readonly CATALOG.
# The only writer is execute_product, after policy, confirmation and a committed intent.
PRODUCT_ACTION_PATHS = {
    (platform, action): f"/api/platform/{platform}/item/{suffix}"
    for platform in ("shopee", "tiktok", "lazada")
    for action, suffix in (("detail", "item/getItemDetail"),
                           ("build", "batch/buildBatchItemList"),
                           ("save", "batch/saveBatchItemListNewValue"))
}

def product_action_binding(platform, action):
    path = PRODUCT_ACTION_PATHS.get((platform, action))
    if path is None:
        raise Denied("Binding produk tidak diizinkan")
    return "POST", path
