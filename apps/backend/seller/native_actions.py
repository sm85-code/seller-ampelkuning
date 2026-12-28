"""Exact native sync/requery bindings captured in EasyBoss UI with writes blocked."""
from datetime import datetime, timedelta
from hashlib import sha256
from time import time
from typing import Annotated, Literal
from zoneinfo import ZoneInfo
from pydantic import Field
from sqlalchemy.exc import IntegrityError
from seller.crypto import SecretError
from seller.auth import audit
from seller.easyboss import AccountContext, BrokerError, Denied, SessionExpired
from seller.mcp_catalog import Args, Platform
from seller.mcp_oauth import expired
from seller.mcp_read import request_json, xhr, project
from seller.models import EasyBossAccount, NativeDispatch, Session, User
from seller.store_operations import require_tiktok_active
from seller import collect_box_actions as collect
from seller import packaging_actions as packaging
from seller import warehouse_details as warehouse
from seller import warehouse_transaction_actions as transactions
from seller import supplier_actions as suppliers
from seller import retail_shelf_actions as retail_shelf
from seller import price_move_actions as price_move
from seller import promotion_extension as promotion
from seller import promotion_details as promo_details
from seller import warehouse_followup as followup
from seller import product_lifecycle as lifecycle
from seller import draft_editor,voucher_actions,offline_orders,scan_returns,sku_matching,other_draft_editor,marketing_operations,aftersales_operations,shelf_retail_followup
from seller import operational_followup as operations
from seller import shopee_price_template as shopee_template
from seller import logistics_rule_actions as logistics_rules
from seller import order_export,finance_detail,sku_sales_ranking,top_picks_actions,shopee_campaign_detail
from seller.mcp_catalog import Reports, DetailedReport
from seller.warehouse_catalog_extra import slot_query
from seller.order_work_stats import work_query, outbound_options
import json

ORDER_SYNC = "/api/order/purchase/rsyncOpOrderByRange"
ORDER_STATUS = "/api/order/purchase/getRsyncOpOrderResult"
ORDER_NUMBER_SYNC = "/api/order/purchase/rsyncOpOrderByPlatformOrderSn"
PRODUCT_SYNC = "/api/item/item/rsyncFullItem"
PRODUCT_STATUS = "/api/item/item/getShopFullItemRsycingInfoMap"
TRACKING_REQUERY = "/api/order/logistics_trace/rsyncLogisticsTrace"
TRACKING_REACTIVATE = "/api/order/logistics_trace/batchActiveTrace"
ID_PATTERN = r"^[A-Za-z0-9_-]+$"


class NativeAccount(Args):
    account_id: str = Field(min_length=1,max_length=36,pattern=ID_PATTERN)


class NativeConfirmation(NativeAccount):
    dry_run: bool = True
    confirm: bool = False
    intent_token: str | None = Field(None,max_length=4096)


class NativeMarketingList(NativeAccount):
    kind: Literal["shopee_discount","shopee_addon","shopee_bundle","shopee_top_picks","lazada_voucher"]
    store_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    page: int = Field(1,ge=1,le=1000)
    page_size: Literal[20] = 20

class NativeMarketingChange(NativeMarketingList,NativeConfirmation):
    record_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    operation: Literal["stop","delete"]
    acknowledge_promotion: bool = False

class NativeShopeeCampaignDetail(NativeAccount):
    store_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    record_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    page: int = Field(1,ge=1,le=1000)

class NativeShopeeAdDetail(NativeShopeeCampaignDetail):
    date_from: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    date_to: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")

class NativeTopPicksDetail(NativeAccount):
    store_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    record_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)

class NativeTopPicksCreate(NativeConfirmation):
    store_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    name: str = Field(min_length=1,max_length=24,pattern=r"^\S(?:.*\S)?$")
    product_ids: list[Annotated[str,Field(min_length=1,max_length=100,pattern=ID_PATTERN)]] = Field(min_length=4,max_length=8)
    product_page: int = Field(1,ge=1,le=1000)
    keyword: str = Field("",max_length=100)
    acknowledge_promotion: bool = False

class NativeTopPicksEdit(NativeTopPicksCreate):
    record_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    expected_snapshot_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

class NativeTikTokPromotion(NativeAccount):
    store_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    promotion_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)

class NativeTikTokPromotionItems(NativeTikTokPromotion):
    page: int = Field(1,ge=1,le=1000)

class NativeTikTokPromotionStop(NativeTikTokPromotion,NativeConfirmation):
    acknowledge_end_promotion: bool = False

class NativeShopeeShopBoost(NativeConfirmation):
    store_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    page: int = Field(1,ge=1,le=1000)
    enabled: bool
    acknowledge_boost_change: bool = False

class NativeOrderSync(NativeConfirmation):
    days: Literal[0,1,3,7,15,30] = 7
    start_modified: str | None = Field(None,pattern=r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
    end_modified: str | None = Field(None,pattern=r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")


class NativeStore(NativeAccount):
    platform: Platform
    store_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)


class NativeOrderNumberSync(NativeStore,NativeConfirmation):
    order_numbers: list[Annotated[str,Field(min_length=1,max_length=100,pattern=ID_PATTERN)]] = Field(min_length=1,max_length=20)

class NativeSkuMatchList(NativeStore):
    page: int = Field(1,ge=1,le=1000)
    page_size: Literal[20] = 20
    match_status: Literal["","no_match","has_match","wait_check"] = ""

class NativeSkuUnmatch(NativeSkuMatchList,NativeConfirmation):
    record_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    acknowledge_matching: bool = False

class NativeSkuMatch(NativeSkuUnmatch):
    goods_sku_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    sku_page: int = Field(1,ge=1,le=1000)

class NativeProductSync(NativeStore,NativeConfirmation):
    pass


class NativeTrackingRetry(NativeConfirmation):
    order_number: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    store_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    trace_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)


class NativeCollectTarget(NativeAccount):
    detail_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    page: int = Field(1,ge=1,le=1000)
    tab: Literal["all","noClaimed","claimed","collectFail"] = "all"

class NativeCollectDelete(NativeCollectTarget,NativeConfirmation):
    pass

class NativeCollectClaim(NativeCollectTarget,NativeStore,NativeConfirmation):
    pass

class NativePackagingFields(NativeConfirmation):
    name: str = Field(min_length=1,max_length=100,pattern=r"^\S(?:.*\S)?$")
    price: int = Field(ge=0,le=1000000000)
    length_cm: int = Field(ge=0,le=100000)
    width_cm: int = Field(ge=0,le=100000)
    height_cm: int = Field(ge=0,le=100000)
    weight_g: int = Field(ge=0,le=1000000000)
    remark: str = Field("",max_length=200)

class NativePackagingTarget(NativeConfirmation):
    packaging_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    page: int = Field(1,ge=1,le=1000)

class NativePackagingEdit(NativePackagingFields,NativePackagingTarget):
    pass

class NativePackagingStock(NativePackagingTarget):
    stock: int = Field(ge=0,le=1000000000)
    remark: str = Field("",max_length=200)

class NativePackagingDelete(NativePackagingTarget):
    acknowledge_product_reference_removal: bool = False

class NativeWarehouseRecord(NativeAccount):
    record_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    page: int = Field(1,ge=1,le=1000)

class ScanLine(Args):
    sku: str = Field(min_length=1,max_length=200)
    quantity: int = Field(ge=1,le=100000)

class NativeScan(NativeAccount):
    keyword: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    scanned: list[ScanLine] = Field(default_factory=list,max_length=100)

class NativeAftersalesList(NativeAccount):
    platform: Literal["shopee","tiktok","lazada"]
    tab: Literal["refunding","wait_process","wait_send_refund","has_send_refund"]
    page: int = Field(1,ge=1,le=1000)
    page_size: Literal[20] = 20

class NativeReturnNote(NativeWarehouseRecord,NativeConfirmation):
    note: str = Field(max_length=100)
    acknowledge_return_update: bool = False

class NativeReturnTracking(NativeWarehouseRecord,NativeConfirmation):
    logistics_company: str = Field(min_length=1,max_length=100)
    logistics_no: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    acknowledge_return_update: bool = False

class NativeReturnReceive(NativeWarehouseRecord,NativeConfirmation):
    line_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    warehouse_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    slot_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    quantity: int = Field(ge=1,le=100000)
    acknowledge_return: bool = False

class NativeWarehouseLog(NativeWarehouseRecord):
    log_page: int = Field(1,ge=1,le=1000)

class NativeWarehouseAction(NativeWarehouseRecord,NativeConfirmation):
    pass

class NativeBatchAdjust(NativeWarehouseAction):
    stock: int = Field(ge=0,le=1000000000)
    note: str = Field("",max_length=200)

class NativeStocktakeStart(NativeWarehouseAction):
    acknowledge_stock_lock: bool = False

class NativeWarehouseTransactionDetail(NativeWarehouseRecord):
    kind: Literal["transfer","stock_in","stock_out"]

class NativeWarehouseExecute(NativeWarehouseAction):
    note: str = Field("",max_length=200)

class NativeWarehouseSlotAccount(NativeAccount):
    warehouse_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)

class NativeShelfInventory(NativeWarehouseSlotAccount):
    slot_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    page: int = Field(1,ge=1,le=1000)
    page_size: Literal[20] = 20

class NativeShelfMove(NativeShelfInventory,NativeConfirmation):
    target_slot_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    goods_warehouse_ids: list[Annotated[str,Field(min_length=1,max_length=100,pattern=ID_PATTERN)]] = Field(min_length=1,max_length=20)
    acknowledge_stock_move: bool = False

class NativeShelfMoveTask(NativeAccount):
    task_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)

class NativeRetailLine(Args):
    goods_sku_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    sku_page: int = Field(1,ge=1,le=1000)
    retail_page: int = Field(1,ge=1,le=1000)
    quantity: int = Field(gt=0,le=100000)
    unit_price: int = Field(gt=0,le=1000000000)

class NativeRetailMulti(NativeWarehouseSlotAccount,NativeConfirmation):
    store_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    items: list[NativeRetailLine] = Field(min_length=2,max_length=20)
    payment_method: Literal["cash","transfer"]
    discount: int = Field(0,ge=0,le=1000000000)
    pay_amount: int = Field(ge=0,le=100000000000000)
    acknowledge_order: bool = False

class NativeOfflineOptions(NativeAccount):
    order_type: Literal["manual","retail"]

class NativeOfflineBase(NativeWarehouseSlotAccount,NativeConfirmation):
    store_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    goods_sku_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    sku_page: int = Field(1,ge=1,le=1000)
    quantity: int = Field(gt=0,le=100000)
    unit_price: int = Field(gt=0,le=1000000000)
    discount: int = Field(0,ge=0,le=1000000000)
    acknowledge_order: bool = False

class NativeOfflineManual(NativeOfflineBase):
    order_number: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    order_time: str = Field(pattern=r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
    payment_method: Literal["COD","Prepaid"]
    recipient_name: str = Field(min_length=1,max_length=100)
    phone: str = Field(pattern=r"^[0-9]{8,15}$")
    country_area_id: str = Field(min_length=1,max_length=30,pattern=ID_PATTERN)
    zipcode: str = Field(pattern=r"^[0-9]{5}$")
    address: str = Field(min_length=10,max_length=500)
    shipping_fee: int = Field(0,ge=0,le=1000000000)

class NativeOfflineRetail(NativeOfflineBase):
    payment_method: Literal["cash","transfer"]
    retail_page: int = Field(1,ge=1,le=1000)
    pay_amount: int = Field(ge=0,le=100000000000000)

class NativeMovementBase(NativeWarehouseSlotAccount,NativeConfirmation):
    goods_sku_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    slot_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    quantity: int = Field(gt=0,le=1000000)
    acknowledge_movement: bool = False

class NativeMovementDraft(NativeMovementBase):
    sku_page: int = Field(1,ge=1,le=1000)
    unit_cost: int = Field(ge=0,le=1000000000)
    note: str = Field(min_length=1,max_length=200)
    biz_code: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)

class NativeTransferDraft(NativeMovementBase):
    sku_page: int = Field(1,ge=1,le=1000)
    unit_cost: int = Field(ge=0,le=1000000000)
    note: str = Field(min_length=1,max_length=200)
    target_warehouse_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)

class NativeTransferReceive(NativeMovementBase,NativeWarehouseRecord):
    pass

class NativeWarehouseSlots(NativeWarehouseSlotAccount):
    page: int = Field(1,ge=1,le=1000)
    page_size: Literal[20] = 20

class NativeRetailList(NativeAccount):
    page: int = Field(1,ge=1,le=1000)
    page_size: Literal[20] = 20
    registered: bool = True
    sku: str = Field("",max_length=100,pattern=r"^[^,\r\n]*$")
    name_query: str = Field("",max_length=100)
    exact: bool = False

class RetailTier(Args):
    max_quantity: int | None = Field(None,ge=1,le=1000000000)
    price: str = Field(pattern=r"^(0|[1-9][0-9]{0,9})(\.[0-9]{1,2})?$")

class NativeRetailPrices(NativeRetailList,NativeConfirmation):
    record_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    tiers: list[RetailTier] = Field(max_length=20)
    acknowledge_clear: bool = False

class RetailPriceLine(Args):
    sku: str = Field(min_length=1,max_length=100,pattern=r"^[^,\r\n]+$")
    record_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    registered: bool
    tiers: list[RetailTier] = Field(max_length=20)
    acknowledge_clear: bool = False

class NativeRetailBatch(NativeConfirmation):
    items: list[RetailPriceLine] = Field(min_length=2,max_length=10)

class NativeShelfCreate(NativeWarehouseSlotAccount,NativeConfirmation):
    name: str = Field(min_length=1,max_length=100,pattern=r"^\S(?:.*\S)?$")
    prefix: str = Field(min_length=1,max_length=5,pattern=r"^[A-Za-z0-9_-]+$")
    connector: str = Field("-",min_length=1,max_length=5,pattern=r"^[A-Za-z0-9_-]+$")
    rows: int = Field(ge=1,le=100)
    columns: int = Field(ge=1,le=100)
    cell_type: Literal["1","2"] = "1"

class NativeShelfTarget(NativeWarehouseSlotAccount,NativeConfirmation):
    record_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)

class NativeSupplierCreate(NativeConfirmation):
    name: str = Field(min_length=1,max_length=100,pattern=r"^\S(?:.*\S)?$")

class NativeSupplierRename(NativeWarehouseAction):
    name: str = Field(min_length=1,max_length=100,pattern=r"^\S(?:.*\S)?$")

class NativeShelfExpand(NativeShelfTarget):
    rows: int = Field(ge=1,le=100)
    columns: int = Field(ge=1,le=100)

class NativeShelfReconfigure(NativeShelfTarget):
    name: str = Field(min_length=1,max_length=100,pattern=r"^\S(?:.*\S)?$")
    prefix: str = Field(min_length=1,max_length=5,pattern=r"^[A-Za-z0-9_-]+$")
    connector: str = Field("-",min_length=1,max_length=5,pattern=r"^[A-Za-z0-9_-]+$")
    rows: int = Field(ge=1,le=100)
    columns: int = Field(ge=1,le=100)
    acknowledge_reconfigure: bool = False

class NativeShelfRename(NativeShelfTarget):
    name: str = Field(min_length=1,max_length=100,pattern=r"^\S(?:.*\S)?$")

class NativeShelfDelete(NativeShelfTarget):
    acknowledge_delete: bool = False

class PriceWarningSettings(Args):
    status: Literal["normal","pause"]
    warning_way: Literal["popupWindow","banOperate"]
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    default_origin_price: float = Field(ge=0,le=100000000000)
    more_cost: bool
    platform_charge_percent: float = Field(ge=0,le=100)
    wastage_charge_percent: float = Field(ge=0,le=100)
    withdraw_charge_percent: float = Field(ge=0,le=100)
    other_charge_amount: float = Field(ge=0,le=100000000000)
    logistics_fixed_charge: int = Field(ge=0,le=100000000000)
    profit_percent: float = Field(ge=0,le=100)

class NativePriceCalculate(NativeAccount):
    settings: PriceWarningSettings
    sale_price: float = Field(gt=0,le=100000000000)
    source_origin_price: float = Field(gt=0,le=100000000000)

class NativePriceInitialize(NativeConfirmation):
    acknowledge_initialization: bool = False

class NativePriceSave(NativeConfirmation):
    expected_config_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    settings: PriceWarningSettings

class NativeMoveImport(NativeConfirmation):
    source: Literal["bs","jl","qy","dxm","jst","ms","mbhw"]
    operation: Literal["goods","match","storage","shelf"]
    goods_mode: Literal["single","bundle"] | None = None
    currency: str | None = Field(None,pattern=r"^[A-Z]{3}$")
    file_base64: str = Field(min_length=1,max_length=price_move.MAX_BASE64)

class NativePurchaseImport(NativeWarehouseSlotAccount,NativeConfirmation):
    file_base64: str = Field(min_length=1,max_length=price_move.MAX_BASE64)
    acknowledge_purchase_import: bool = False

class NativePromotionExtension(NativeAccount):
    platform: Literal["shopee","tiktok","lazada"]
    biz_type: Literal["discount","voucher","addOnDeal","bundleDeal","flashSale"]

class NativePromotionExtensionUpdate(NativeConfirmation):
    platform: Literal["shopee","tiktok","lazada"]
    biz_type: Literal["discount","voucher","addOnDeal","bundleDeal","flashSale"]
    expected_config_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    enabled: bool
    shop_ids: list[Annotated[str,Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")]] = Field(default_factory=list,max_length=50)

class NativeSlotCreate(NativeWarehouseSlotAccount,NativeConfirmation):
    shelf_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{1,50}$")
    cell_type: Literal["1","2"] = "1"

class NativeSlotTarget(NativeWarehouseSlotAccount,NativeConfirmation):
    record_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)

class NativeSlotRename(NativeSlotTarget):
    code: str = Field(pattern=r"^[A-Za-z0-9_-]{1,50}$")

class NativeSlotRemoval(NativeSlotTarget):
    acknowledge_removal: bool = False

class NativeStocktakeCreate(NativeWarehouseSlotAccount,NativeConfirmation):
    name: str = Field(min_length=1,max_length=50,pattern=r"^\S(?:.*\S)?$")
    acknowledge_full_warehouse: bool = False

class NativeStocktakeCount(NativeWarehouseAction):
    goods_sku_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    slot_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    counted_quantity: int = Field(ge=0,le=1000000000,strict=True)
    note: str = Field("",max_length=200)
    acknowledge_physical_count: bool = False

class NativeStocktakeFinish(NativeWarehouseAction):
    acknowledge_stock_adjustment: bool = False

class NativeLifecycleList(NativeStore):
    current_status: Literal["onsale","forsale"]
    keyword: str = Field("",max_length=100)
    page: int = Field(1,ge=1,le=1000)
    page_size: Literal[20] = 20

class NativeLifecycleAction(NativeLifecycleList,NativeConfirmation):
    product_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    operation: Literal["list","delist","delete"]
    acknowledge_delete: bool = False

class NativeLifecycleBatch(NativeLifecycleList,NativeConfirmation):
    product_ids: list[Annotated[str,Field(min_length=1,max_length=100,pattern=ID_PATTERN)]] = Field(min_length=2,max_length=20)
    operation: Literal["list","delist"]
    acknowledge_batch: bool = False


class NativeShopeeVoucher(NativeAccount):
    store_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)

class NativeShopeeVoucherDetail(NativeShopeeVoucher):
    voucher_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)

class NativeShopeeVoucherAnalysis(NativeShopeeVoucherDetail):
    date_from: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    date_to: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    page: int = Field(1,ge=1,le=1000)
    page_size: int = Field(20,ge=1,le=50)
    format: Literal["rows","csv"] = "rows"


class NativeShopeeVoucherCreate(NativeShopeeVoucher,NativeConfirmation):
    name: str = Field(min_length=1,max_length=100)
    code: str = Field(pattern=r"^[A-Z0-9]{1,5}$")
    start_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
    end_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
    discount_amount: int = Field(gt=0,le=1000000000)
    min_basket: int = Field(gt=0,le=1000000000)
    quantity: int = Field(gt=0,le=200000)
    acknowledge_promotion: bool = False

class NativeShopeePercentageVoucherCreate(NativeShopeeVoucher,NativeConfirmation):
    name: str = Field(min_length=1,max_length=100)
    code: str = Field(pattern=r"^[A-Z0-9]{1,5}$")
    start_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
    end_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
    percentage: int = Field(ge=1,le=99)
    max_price: int = Field(gt=0,le=1000000000)
    min_basket: int = Field(gt=0,le=1000000000)
    quantity: int = Field(gt=0,le=200000)
    acknowledge_promotion: bool = False


class NativeShopeeVoucherEdit(NativeShopeeVoucherDetail,NativeConfirmation):
    new_name: str | None = Field(None,min_length=1,max_length=100)
    end_at: str | None = Field(None,pattern=r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
    acknowledge_promotion: bool = False


class NativeShopeeVoucherChange(NativeShopeeVoucherDetail,NativeConfirmation):
    operation: Literal["stop","delete"]
    acknowledge_promotion: bool = False

class NativeShopeeDraftOptions(NativeStore):
    platform: Literal["shopee"] = "shopee"
    category_id: str = Field(pattern=r"^[0-9]{1,30}$")
    brand_query: str = Field("",max_length=100)
    attribute_values: dict[str,list[str]] | None = Field(None,max_length=100)

class DraftVariantAxis(Args):
    name: str = Field(min_length=1,max_length=20,pattern=r"^[^;]+$")
    options: list[Annotated[str,Field(min_length=1,max_length=20,pattern=r"^[^;]+$")]] = Field(min_length=1,max_length=20)

class DraftVariantLine(Args):
    options: list[str] = Field(min_length=1,max_length=2)
    sku: str = Field(min_length=1,max_length=100)
    price: int = Field(gt=0,le=1000000000)
    stock: int = Field(ge=0,le=100000)

class NativeShopeeDraftCreate(NativeShopeeDraftOptions,NativeConfirmation):
    title: str = Field(min_length=10,max_length=100)
    description: str = Field(min_length=20,max_length=3000)
    sku: str = Field(min_length=1,max_length=100)
    brand_id: str = Field(pattern=r"^[0-9]{1,30}$")
    attribute_values: dict[str,list[str]] = Field(default_factory=dict,max_length=100)
    price: int = Field(gt=0,le=1000000000)
    stock: int = Field(ge=0,le=100000)
    weight_kg: float = Field(gt=0,le=10000)
    length_cm: int = Field(gt=0,le=10000)
    width_cm: int = Field(gt=0,le=10000)
    height_cm: int = Field(gt=0,le=10000)
    service_ids: list[str] = Field(min_length=1,max_length=20)
    image_urls: list[str] = Field(min_length=1,max_length=9)
    variant_axes: list[DraftVariantAxis] = Field(default_factory=list,max_length=2)
    variants: list[DraftVariantLine] = Field(default_factory=list,max_length=50)
    acknowledge_draft: bool = False
    intent_token: str | None = Field(None,max_length=16384)

class NativeShopeeDraftPublish(NativeStore,NativeConfirmation):
    platform: Literal["shopee"] = "shopee"
    record_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    page: int = Field(1,ge=1,le=1000)
    expected_title: str = Field(min_length=1,max_length=100)
    acknowledge_publish: bool = False

class DraftPublicationItem(Args):
    record_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    expected_title: str = Field(min_length=1,max_length=100)


class NativeDraftBatchPublish(NativeStore,NativeConfirmation):
    page: int = Field(1,ge=1,le=1000)
    drafts: list[DraftPublicationItem] = Field(min_length=2,max_length=10)
    acknowledge_publish: bool = False
    intent_token: str | None = Field(None,max_length=16384)


class NativeOtherDraftOptions(NativeStore):
    platform: Literal["tiktok","lazada"]
    category_id: str = Field(pattern=r"^[0-9]{1,30}$")

class NativeOtherDraftCreate(NativeShopeeDraftCreate):
    platform: Literal["tiktok","lazada"]
    service_ids: list[str] = Field(default_factory=list,max_length=0)
    warehouse_id: str = Field("",max_length=100)
    attribute_values: dict[str,list[str]] = Field(default_factory=dict,max_length=100)

class NativeOtherDraftPublish(NativeShopeeDraftPublish):
    platform: Literal["tiktok","lazada"]

class NativeDraftDetail(NativeStore):
    record_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    page: int = Field(1,ge=1,le=1000)
    expected_title: str = Field(min_length=1,max_length=100)

class NativeDraftEdit(NativeDraftDetail,NativeConfirmation):
    expected_snapshot_sha256: str | None = Field(None,pattern=r"^[a-f0-9]{64}$")
    title: str | None = Field(None,min_length=10,max_length=100)
    description: str | None = Field(None,min_length=20,max_length=3000)
    acknowledge_draft: bool = False

class DraftSkuUpdate(Args):
    sku: str = Field(min_length=1,max_length=100)
    price: int | None = Field(None,gt=0,le=1000000000)
    stock: int | None = Field(None,ge=0,le=100000)

class NativeOtherDraftEdit(NativeDraftEdit):
    platform: Literal["tiktok","lazada"]
    sku_updates: list[DraftSkuUpdate] = Field(default_factory=list,max_length=50)
    intent_token: str | None = Field(None,max_length=16384)

class NativeShopeeDraftEdit(NativeDraftEdit):
    platform: Literal["shopee"] = "shopee"

class NativeCrossPlatformDraftCopy(NativeLifecycleList,NativeConfirmation):
    target_platform: Platform
    target_store_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    product_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    acknowledge_draft_copy: bool = False

class NativeCrossPlatformDraftBatchCopy(NativeLifecycleList,NativeConfirmation):
    target_platform: Platform
    target_store_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    product_ids: list[Annotated[str,Field(min_length=1,max_length=100,pattern=ID_PATTERN)]] = Field(min_length=2,max_length=20)
    acknowledge_draft_copy: bool = False
    acknowledge_batch: bool = False
    intent_token: str | None = Field(None,max_length=16384)

class NativeProductCopyTasks(NativeAccount):
    platform: Platform

class NativePurchaseDraftBase(NativeWarehouseSlotAccount,NativeConfirmation):
    supplier_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    supplier_page: int = Field(1,ge=1,le=1000)
    shipping_fee: int = Field(0,ge=0,le=1000000000)
    other_fee: int = Field(0,ge=0,le=1000000000)
    currency: Literal["IDR"] = "IDR"
    created_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
    arrival_at: str = Field(pattern=r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
    note: str = Field("",max_length=200)
    acknowledge_draft: bool = False

class PurchaseDraftLine(Args):
    goods_sku_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    sku_page: int = Field(1,ge=1,le=1000)
    quantity: int = Field(ge=1,le=100000)
    unit_price: int = Field(ge=1,le=1000000000)

class NativePurchaseDraft(NativePurchaseDraftBase,PurchaseDraftLine):
    pass

class NativePurchaseDraftMulti(NativePurchaseDraftBase):
    lines: list[PurchaseDraftLine] = Field(min_length=2,max_length=10)
    intent_token: str | None = Field(None,max_length=16384)

class NativeOrderExport(NativeAccount):
    platform: Platform
    store_id: str = Field("",max_length=100,pattern=r"^[A-Za-z0-9_-]*$")
    date_from: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    date_to: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    tab: Literal["waitProcess","waitShip","submitPlatform","waitReceiverConfirm","finished","closed","all"] = "all"
    page: int = Field(1,ge=1,le=1000)
    page_size: int = Field(20,ge=1,le=50)
    format: Literal["rows","csv"] = "rows"


class NativeFinanceDetail(NativeAccount,Reports):
    store_id: str = Field("",max_length=100,pattern=r"^[A-Za-z0-9_-]*$")
    page: int = Field(1,ge=1,le=1000)
    page_size: int = Field(20,ge=1,le=50)
    format: Literal["rows","csv"] = "rows"


class NativeSkuSalesRanking(NativeAccount,DetailedReport):
    platform: Platform = Field(...)
    metric: Literal["units","sales_amount","paid_orders"] = "units"
    page: int = Field(1,ge=1,le=1000)
    page_size: Literal[20] = 20


class NativeLogisticsRuleList(NativeAccount):
    filter_status: Literal["all","enabled","disabled"] = "all"
    name_query: str = Field("",max_length=100)


class NativeLogisticsRuleSort(NativeConfirmation):
    rule_ids: list[Annotated[str,Field(min_length=1,max_length=100,pattern=ID_PATTERN)]] = Field(min_length=2,max_length=20)
    expected_snapshot_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    acknowledge_rule_change: bool = False


class NativeLogisticsRuleChange(NativeWarehouseAction):
    operation: Literal["enable","disable","delete"]
    expected_snapshot_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    acknowledge_rule_change: bool = False


class NativePurchaseDetail(NativeWarehouseRecord):
    tab: Literal["all","inDraft","waitAudit","hasSend","finish","cancelAndReturn"] = "all"

class NativePurchaseDraftEdit(NativeWarehouseAction):
    supplier_page: int = Field(1,ge=1,le=1000)
    lines: list[PurchaseDraftLine] = Field(min_length=1,max_length=10)
    note: str | None = Field(None,max_length=200)
    acknowledge_draft: bool = False
    intent_token: str | None = Field(None,max_length=16384)

class NativePurchaseReview(NativeWarehouseAction):
    operation: Literal["submit","approve","reject","delete"]
    reason: str = Field("",max_length=200)
    acknowledge_purchase: bool = False

class NativePurchaseCancel(NativeWarehouseAction):
    tab: Literal["hasSend"] = "hasSend"
    reason: Literal["outOfStock","exchangeGoods","dontWant","other"]
    note: str = Field("",max_length=200)
    acknowledge_purchase: bool = False

class NativePurchaseNote(NativeWarehouseAction):
    tab: Literal["all","inDraft","waitAudit","hasSend","finish","cancelAndReturn"] = "all"
    note: str = Field(max_length=200)
    acknowledge_purchase: bool = False

class NativePurchaseReceiveBase(NativeWarehouseSlotAccount,NativeConfirmation):
    record_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    order_number: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    acknowledge_stock_receipt: bool = False

class PurchaseReceiptLine(Args):
    goods_sku_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    slot_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    quantity: int = Field(ge=1,le=100000)

class NativePurchaseReceive(NativePurchaseReceiveBase,PurchaseReceiptLine):
    pass

class NativePurchaseReceiveMulti(NativePurchaseReceiveBase):
    lines: list[PurchaseReceiptLine] = Field(min_length=2,max_length=10)
    intent_token: str | None = Field(None,max_length=16384)

class NativePackRule(NativeWarehouseAction):
    operation: Literal["disable","delete"]
    acknowledge_rule_change: bool = False

class NativePriceTemplateDelete(NativeWarehouseAction):
    acknowledge_template_delete: bool = False

class ShopeePriceTemplateSettings(Args):
    name: str = Field(min_length=1,max_length=100,pattern=r"^\S(?:.*\S)?$")
    platform_charge_percent: float = Field(gt=0,lt=100)
    payment_charge_percent: float = Field(gt=0,lt=100)
    activity_charge_percent: float = Field(ge=0,lt=100)
    withdraw_charge_percent: float = Field(ge=0,lt=100)
    wastage_charge_percent: float = Field(ge=0,lt=100)
    other_charge_amount: int = Field(ge=0,le=1000000000)
    shipping_cost: int = Field(ge=0,le=1000000000)
    fixed_profit_amount: int = Field(gt=0,le=1000000000)
    discount_percent: float = Field(ge=0,lt=100)

class NativeShopeeTemplateCalculate(NativeAccount):
    settings: ShopeePriceTemplateSettings
    cost: int = Field(gt=0,le=1000000000)
    weight_kg: float = Field(gt=0,le=10000)
    length_cm: float = Field(gt=0,le=10000)
    width_cm: float = Field(gt=0,le=10000)
    height_cm: float = Field(gt=0,le=10000)

class NativeShopeeTemplateCreate(NativeShopeeTemplateCalculate,NativeConfirmation):
    acknowledge_template: bool = False

class NativeShopeeTemplateUpdate(NativeShopeeTemplateCreate,NativeWarehouseRecord):
    pass

class NativeDraftCopy(NativeWarehouseAction):
    source_store_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    target_store_id: str = Field(min_length=1,max_length=100,pattern=ID_PATTERN)
    acknowledge_draft_copy: bool = False

class NativeBoostToggle(NativeConfirmation):
    enabled: bool
    acknowledge_account_scope: bool = False

ACTIONS = {
    logistics_rules.TOOL: (logistics_rules.ACTION,NativeLogisticsRuleChange),
    logistics_rules.SORT_TOOL: (logistics_rules.SORT_ACTION,NativeLogisticsRuleSort),
    "easyboss_native_move_shelf_stock": ("shelf_move_stock",NativeShelfMove),
    "easyboss_native_create_retail_order_multi": ("retail_order_multi",NativeRetailMulti),
    "easyboss_native_update_return_note": ("return_note",NativeReturnNote),
    "easyboss_native_update_return_tracking": ("return_tracking",NativeReturnTracking),
    "easyboss_native_create_shopee_top_picks": (top_picks_actions.CREATE,NativeTopPicksCreate),
    "easyboss_native_edit_shopee_top_picks": (top_picks_actions.EDIT,NativeTopPicksEdit),
    "easyboss_native_change_marketing_campaign": ("marketing_campaign_change",NativeMarketingChange),
    "easyboss_native_create_other_product_draft": ("other_draft_create",NativeOtherDraftCreate),
    "easyboss_native_edit_shopee_product_draft": ("other_draft_edit",NativeShopeeDraftEdit),
    "easyboss_native_edit_other_product_draft": ("other_draft_edit",NativeOtherDraftEdit),
    "easyboss_native_publish_other_product_draft": ("other_draft_publish",NativeOtherDraftPublish),
    "easyboss_native_match_sku": ("sku_match",NativeSkuMatch),
    "easyboss_native_unmatch_sku": ("sku_unmatch",NativeSkuUnmatch),
    "easyboss_native_receive_return": ("return_receive",NativeReturnReceive),
    "easyboss_native_create_shopee_voucher": ("shopee_voucher_create",NativeShopeeVoucherCreate),
    "easyboss_native_create_shopee_percentage_voucher": ("shopee_voucher_percentage_create",NativeShopeePercentageVoucherCreate),
    "easyboss_native_edit_shopee_voucher": (voucher_actions.EDIT,NativeShopeeVoucherEdit),
    "easyboss_native_change_shopee_voucher": ("shopee_voucher_change",NativeShopeeVoucherChange),
    "easyboss_native_create_shopee_product_draft": ("shopee_draft_create",NativeShopeeDraftCreate),
    "easyboss_native_publish_shopee_product_draft": ("shopee_draft_publish",NativeShopeeDraftPublish),
    "easyboss_native_publish_product_drafts_batch": ("product_drafts_publish_batch",NativeDraftBatchPublish),
    price_move.PO_IMPORT_TOOL: ("purchase_import",NativePurchaseImport),
    "easyboss_native_copy_product_cross_platform": (lifecycle.COPY_ACTION,NativeCrossPlatformDraftCopy),
    "easyboss_native_copy_products_cross_platform_batch": (lifecycle.COPY_ACTION,NativeCrossPlatformDraftBatchCopy),
    "easyboss_native_stop_tiktok_promotion": ("tiktok_promotion_stop",NativeTikTokPromotionStop),
    "easyboss_native_set_shopee_shop_boost": ("shopee_shop_boost_toggle",NativeShopeeShopBoost),
    "easyboss_native_create_shopee_price_template": ("price_template_create",NativeShopeeTemplateCreate),
    "easyboss_native_update_shopee_price_template": ("price_template_update",NativeShopeeTemplateUpdate),
    "easyboss_native_copy_shopee_draft": ("draft_copy",NativeDraftCopy),
    "easyboss_native_edit_purchase_draft": ("po_edit_draft",NativePurchaseDraftEdit),
    "easyboss_native_create_purchase_draft_multi": ("po_create_draft",NativePurchaseDraftMulti),
    "easyboss_native_receive_purchase_order_multi": ("po_receive",NativePurchaseReceiveMulti),
    "easyboss_native_create_purchase_draft": ("po_create_draft",NativePurchaseDraft),
    "easyboss_native_review_purchase_order": ("po_review",NativePurchaseReview),
    "easyboss_native_receive_purchase_order": ("po_receive",NativePurchaseReceive),
    "easyboss_native_cancel_purchase_order": ("po_cancel",NativePurchaseCancel),
    "easyboss_native_update_purchase_note": ("po_note",NativePurchaseNote),
    "easyboss_native_change_auto_pack_rule": ("pack_change",NativePackRule),
    "easyboss_native_delete_price_template": ("price_template_delete",NativePriceTemplateDelete),
    "easyboss_native_toggle_shopee_boost": ("boost_toggle",NativeBoostToggle),
    "easyboss_native_change_product_lifecycle": (lifecycle.ACTION,NativeLifecycleAction),
    "easyboss_native_change_products_lifecycle_batch": (lifecycle.ACTION,NativeLifecycleBatch),
    "easyboss_native_create_shelf_slot": ("slot_create",NativeSlotCreate),
    "easyboss_native_rename_shelf_slot": ("slot_rename",NativeSlotRename),
    "easyboss_native_delete_shelf_slot": ("slot_delete",NativeSlotRemoval),
    "easyboss_native_recycle_shelf_slot": ("slot_recycle",NativeSlotRemoval),
    "easyboss_native_create_stocktake": ("stocktake_create",NativeStocktakeCreate),
    "easyboss_native_save_stocktake_count": ("stocktake_count",NativeStocktakeCount),
    "easyboss_native_submit_stocktake": ("stocktake_submit",NativeStocktakeFinish),
    "easyboss_native_complete_stocktake": ("stocktake_complete",NativeStocktakeFinish),
    "easyboss_native_update_promotion_extension": (promotion.ACTION,NativePromotionExtensionUpdate),
    "easyboss_native_price_warning_initialize": ("price_warning_init",NativePriceInitialize),
    "easyboss_native_price_warning_update": ("price_warning_save",NativePriceSave),
    price_move.IMPORT_TOOL: ("move_goods_import",NativeMoveImport),
    "easyboss_native_add_shelf": ("shelf_add",NativeShelfCreate),
    "easyboss_native_expand_shelf": ("shelf_expand",NativeShelfExpand),
    "easyboss_native_rename_shelf": ("shelf_rename",NativeShelfRename),
    "easyboss_native_delete_shelf": ("shelf_delete",NativeShelfDelete),
    "easyboss_native_set_retail_prices": ("retail_prices",NativeRetailPrices),
    "easyboss_native_set_retail_prices_batch": ("retail_prices_batch",NativeRetailBatch),
    "easyboss_native_reconfigure_empty_shelf": ("shelf_reconfigure",NativeShelfReconfigure),
    "easyboss_native_create_supplier": ("supplier_create",NativeSupplierCreate),
    "easyboss_native_rename_supplier": ("supplier_rename",NativeSupplierRename),
    "easyboss_native_delete_supplier": ("supplier_delete",NativeWarehouseAction),
    "easyboss_native_create_manual_order": ("offline_manual_create",NativeOfflineManual),
    "easyboss_native_create_retail_order": ("offline_retail_create",NativeOfflineRetail),
    "easyboss_native_create_stock_in_draft": ("stock_in_draft",NativeMovementDraft),
    "easyboss_native_create_stock_out_draft": ("stock_out_draft",NativeMovementDraft),
    "easyboss_native_create_transfer_draft": ("transfer_draft",NativeTransferDraft),
    "easyboss_native_receive_transfer": ("transfer_receive",NativeTransferReceive),
    "easyboss_native_delete_transfer": ("transfer_delete",NativeWarehouseAction),
    "easyboss_native_transfer_stock_out": ("transfer_out",NativeWarehouseAction),
    "easyboss_native_delete_stock_in": ("stock_in_delete",NativeWarehouseAction),
    "easyboss_native_execute_stock_in": ("stock_in_execute",NativeWarehouseExecute),
    "easyboss_native_delete_stock_out": ("stock_out_delete",NativeWarehouseAction),
    "easyboss_native_execute_stock_out": ("stock_out_execute",NativeWarehouseExecute),
    "easyboss_native_adjust_batch_stock": ("batch_adjust",NativeBatchAdjust),
    "easyboss_native_start_stocktake": ("stocktake_start",NativeStocktakeStart),
    "easyboss_native_delete_stocktake": ("stocktake_delete",NativeWarehouseAction),
    "easyboss_native_add_packaging": ("packaging_add",NativePackagingFields),
    "easyboss_native_edit_packaging": ("packaging_edit",NativePackagingEdit),
    "easyboss_native_set_packaging_stock": ("packaging_stock",NativePackagingStock),
    "easyboss_native_delete_packaging": ("packaging_delete",NativePackagingDelete),
    "easyboss_native_delete_collect_item": ("collect_delete",NativeCollectDelete),
    "easyboss_native_claim_collect_item": ("collect_claim",NativeCollectClaim),
    "easyboss_native_sync_orders": ("orders",NativeOrderSync),
    "easyboss_native_sync_order_numbers": ("order_numbers",NativeOrderNumberSync),
    "easyboss_native_sync_products": ("products",NativeProductSync),
    "easyboss_native_retry_tracking": ("tracking",NativeTrackingRetry),
    "easyboss_native_reactivate_tracking": ("tracking_reactivate",NativeTrackingRetry),
}
STATUS_TOOLS = {
    finance_detail.TOOL: NativeFinanceDetail,
    sku_sales_ranking.TOOL: NativeSkuSalesRanking,
    order_export.TOOL: NativeOrderExport,
    logistics_rules.LIST: NativeLogisticsRuleList,
    logistics_rules.DETAIL: NativeWarehouseRecord,
    shelf_retail_followup.INVENTORY: NativeShelfInventory,
    shelf_retail_followup.TASK: NativeShelfMoveTask,
    aftersales_operations.LIST: NativeAftersalesList,
    aftersales_operations.RECORDS: NativeWarehouseRecord,
    shopee_campaign_detail.DISCOUNT: NativeShopeeCampaignDetail,
    shopee_campaign_detail.FLASH: NativeShopeeCampaignDetail,
    shopee_campaign_detail.ADS: NativeShopeeAdDetail,
    top_picks_actions.READ: NativeTopPicksDetail,
    marketing_operations.READ: NativeMarketingList,
    other_draft_editor.OPTIONS: NativeOtherDraftOptions,
    other_draft_editor.DETAIL: NativeDraftDetail,
    sku_matching.READ: NativeSkuMatchList,
    scan_returns.SCAN: NativeScan,
    scan_returns.RETURN: NativeWarehouseRecord,
    voucher_actions.LIMITS: NativeShopeeVoucher,
    voucher_actions.DETAIL: NativeShopeeVoucherDetail,
    voucher_actions.ANALYSIS: NativeShopeeVoucherAnalysis,
    draft_editor.OPTIONS: NativeShopeeDraftOptions,
    lifecycle.COPY_READ: NativeProductCopyTasks,
    offline_orders.READ: NativeOfflineOptions,
    transactions.TYPE_READ: NativeAccount,
    followup.COUNT_READ: NativeWarehouseRecord,
    promo_details.DETAIL: NativeTikTokPromotion,
    promo_details.ITEMS: NativeTikTokPromotionItems,
    operations.PO_DETAIL: NativePurchaseDetail,
    operations.PO_CANCEL_REASONS: NativeAccount,
    shopee_template.READ: NativeShopeeTemplateCalculate,
    lifecycle.READ: NativeLifecycleList,
    promotion.READ: NativePromotionExtension,
    "easyboss_native_price_warning_calculate": NativePriceCalculate,
    "easyboss_native_move_goods_options": NativeAccount,
    "easyboss_native_shelf_list": NativeWarehouseSlotAccount,
    "easyboss_native_retail_goods": NativeRetailList,
    "easyboss_native_order_work_statistics": NativeWarehouseSlots,
    "easyboss_native_outbound_business_options": NativeAccount,
    "easyboss_native_warehouse_slots": NativeWarehouseSlots,
    "easyboss_native_warehouse_slot_counts": NativeWarehouseSlotAccount,
    "easyboss_native_warehouse_transaction_detail": NativeWarehouseTransactionDetail,
    "easyboss_native_packaging_log": NativeWarehouseLog,
    "easyboss_native_batch_log": NativeWarehouseLog,
    "easyboss_native_stocktake_detail": NativeWarehouseRecord,
    "easyboss_native_collect_item_detail": NativeCollectTarget,
    "easyboss_native_order_sync_status": NativeAccount,
    "easyboss_native_product_sync_status": NativeStore,
}


def access(db, actor_id, account_id, write):
    user=db.get(User,actor_id,populate_existing=True)
    a=db.get(EasyBossAccount,account_id,populate_existing=True)
    if (not user or not user.active or user.role!="super_admin" or not a or
        a.state!="active" or not a.read_enabled or not a.upstream_id or (write and not a.write_enabled)):
        raise Denied("Akun atau izin native tidak tersedia")
    s=db.get(Session,account_id,populate_existing=True)
    if not s or (s.expires_at and expired(s)):
        raise SessionExpired("Sesi tidak tersedia")
    result=(AccountContext(a.id,a.login_email,a.upstream_id),s.cookie_ciphertext)
    db.rollback()
    return result


def store_check(broker,cookies,args):
    stores=xhr(broker,cookies,"stores",{"platform":args.platform})
    matches=[s for s in stores["stores"] if str(s.get("shopId"))==args.store_id]
    if not stores["complete"] or len(matches)!=1 or matches[0].get("status")!="normal":
        raise Denied("Toko tidak terverifikasi atau tidak aktif")
    require_tiktok_active(broker,cookies,args.platform,args.store_id)


def ensure_success(result):
    if (result.get("result") is not True and result.get("result")!="success") or result.get("errors"):
        raise BrokerError("Respons native belum terverifikasi; periksa status sebelum mencoba lagi")


def status(broker,cookies,name,args):
    if name==sku_sales_ranking.TOOL:
        return sku_sales_ranking.ranking(broker,cookies,args)
    if name==finance_detail.TOOL:
        return finance_detail.detail(broker,cookies,args)
    if name==order_export.TOOL:
        return order_export.export(broker,cookies,args)
    if name==logistics_rules.LIST:
        return logistics_rules.listing(broker,cookies,args)
    if name==logistics_rules.DETAIL:
        return logistics_rules.detail(broker,cookies,args)
    if name==shelf_retail_followup.INVENTORY:
        return shelf_retail_followup.inventory(broker,cookies,args)
    if name==shelf_retail_followup.TASK:
        return shelf_retail_followup.task(broker,cookies,args)
    if name==aftersales_operations.LIST:
        return aftersales_operations.listing(broker,cookies,args)
    if name==aftersales_operations.RECORDS:
        return aftersales_operations.records(broker,cookies,args)
    if name in shopee_campaign_detail.READS:
        return shopee_campaign_detail.detail(broker,cookies,name,args)
    if name==top_picks_actions.READ:
        return top_picks_actions.detail(broker,cookies,args)
    if name==marketing_operations.READ:
        return marketing_operations.listing(broker,cookies,args)
    if name==other_draft_editor.DETAIL:
        return other_draft_editor.detail(broker,cookies,args)
    if name==other_draft_editor.OPTIONS:
        return other_draft_editor.options(broker,cookies,args)
    if name==sku_matching.READ:
        return sku_matching.listing(broker,cookies,args)
    if name==scan_returns.SCAN:
        return scan_returns.scan(broker,cookies,args)
    if name==scan_returns.RETURN:
        return scan_returns.detail(broker,cookies,args)
    if name==voucher_actions.ANALYSIS:
        return voucher_actions.analysis(broker,cookies,args)
    if name in (voucher_actions.LIMITS,voucher_actions.DETAIL):
        return voucher_actions.status(broker,cookies,name,args)
    if name==draft_editor.OPTIONS:
        return draft_editor.options(broker,cookies,args)
    if name==lifecycle.COPY_READ:
        return lifecycle.copy_tasks(broker,cookies,args)
    if name==followup.COUNT_READ:
        return followup.stocktake_items(broker,cookies,args)
    if name in (promo_details.DETAIL,promo_details.ITEMS):
        return promo_details.status(broker,cookies,name,args)
    if name==operations.PO_CANCEL_REASONS:
        return operations.cancellation_reasons(broker,cookies)
    if name==operations.PO_DETAIL:
        return operations.purchase_detail(broker,cookies,args)
    if name==shopee_template.READ:
        return shopee_template.calculate(broker,cookies,args)
    if name==lifecycle.READ:
        return lifecycle.status(broker,cookies,args)
    if name in price_move.READS:
        return price_move.status(broker,cookies,name,args)
    if name in retail_shelf.READS:
        return retail_shelf.status(broker,cookies,name,args)
    if name=="easyboss_native_order_work_statistics":
        return work_query(broker,cookies,args)
    if name=="easyboss_native_outbound_business_options":
        return outbound_options(broker,cookies)
    if name in ("easyboss_native_warehouse_slots","easyboss_native_warehouse_slot_counts"):
        return slot_query(broker,cookies,args,counts=name.endswith("_counts"))
    if name==offline_orders.READ:
        return offline_orders.options(broker,cookies,args)
    if name==transactions.TYPE_READ:
        return transactions.movement_types(broker,cookies)
    if name=="easyboss_native_warehouse_transaction_detail":
        return transactions.detail(broker,cookies,args)
    if name in warehouse.DETAILS:
        return warehouse.detail(broker,cookies,name,args)
    if name=="easyboss_native_collect_item_detail":
        return collect.detail(broker,cookies,args)
    secrets=[c["value"] for c in cookies]
    if name=="easyboss_native_order_sync_status":
        result=request_json(broker,cookies,"POST",ORDER_STATUS,{})
        ensure_success(result)
        progress=result.get("rsyncOpOrderPercentage")
        mapping=result.get("shopIdAndRsyncOpOrderResultMap")
        if type(progress) is not int or not 0<=progress<=100 or not isinstance(mapping,dict):
            raise BrokerError("Skema status sinkron pesanan berubah")
        return {"progress_percent":progress,"shops":[project(v,("result","percentage","gmtOpStart","gmtOpEnd","successCount","failCount","platformShopName"),secrets) for v in mapping.values()],"scope":"account","source":"EasyBoss native"}
    store_check(broker,cookies,args)
    result=request_json(broker,cookies,"POST",PRODUCT_STATUS,{"shopIds":[args.store_id]})
    ensure_success(result)
    mapping=result.get("shopFullItemRsycingInfoMap")
    if not isinstance(mapping,dict) or set(mapping)!={args.store_id}:
        raise BrokerError("Identitas status sinkron produk berubah")
    row=project(mapping[args.store_id],("shopId","isExistsRsyncQueue","gmtRsyncItemEnd"),secrets)
    if str(row.get("shopId"))!=args.store_id or type(row.get("isExistsRsyncQueue")) is not bool:
        raise BrokerError("Identitas status sinkron produk berubah")
    return {"store_id":args.store_id,"state":row,"source":"EasyBoss native"}


def plan(broker,cookies,action,args):
    if action in ("orders","order_numbers"):
        current=status(broker,cookies,"easyboss_native_order_sync_status",args)
        if 0<current["progress_percent"]<100:
            raise Denied("Sinkronisasi pesanan native sedang berlangsung")
        if action=="order_numbers":
            if len(set(args.order_numbers))!=len(args.order_numbers):
                raise Denied("Nomor pesanan harus unik")
            shop=lifecycle.shop(broker,cookies,args)
            shop_id=shop.get("platformShopId")
            if shop.get("site")!="ID" or not isinstance(shop_id,(str,int)) or not str(shop_id).strip() or len(str(shop_id))>100:
                raise Denied("Identitas toko platform ID belum terverifikasi")
            return ORDER_NUMBER_SYNC,{"platform":args.platform,"shopId":args.store_id,"platformShopId":str(shop_id),
                "isSip":"0","platformOrderSnList":",".join(args.order_numbers)}
        if args.days==0:
            try:
                start=datetime.strptime(args.start_modified or "","%Y-%m-%d %H:%M:%S")
                end=datetime.strptime(args.end_modified or "","%Y-%m-%d %H:%M:%S")
            except ValueError:
                raise Denied("Rentang waktu modifikasi wajib valid") from None
            if not (timedelta(0)<end-start<=timedelta(days=30)) or end>datetime.now(ZoneInfo("Asia/Jakarta")).replace(tzinfo=None):
                raise Denied("Rentang modifikasi maksimal 30 hari dan tidak boleh di masa depan")
            return ORDER_SYNC,{"rsyncDays":"0","gmtStartModified":args.start_modified,"gmtEndModified":args.end_modified}
        if args.start_modified is not None or args.end_modified is not None:
            raise Denied("Rentang kustom hanya dengan days=0")
        return ORDER_SYNC,{"rsyncDays":str(args.days)}
    if action=="products":
        current=status(broker,cookies,"easyboss_native_product_sync_status",args)
        if current["state"]["isExistsRsyncQueue"]:
            raise Denied("Sinkronisasi produk native sedang berlangsung")
        return PRODUCT_SYNC,{"shopIds":[args.store_id]}
    status_name="pause" if action=="tracking_reactivate" else "normal"
    data=xhr(broker,cookies,"tracking",{"status":status_name,"order_number":args.order_number,"page":1,"page_size":50})
    matches=[r for r in data["tracking"] if r["shopId"]==args.store_id and r["opOrderPackageLogisticsTraceId"]==args.trace_id]
    if not data["complete"] or len(matches)!=1:
        raise Denied("Pelacakan pada status yang diminta tidak ditemukan atau ambigu")
    return (TRACKING_REACTIVATE if action=="tracking_reactivate" else TRACKING_REQUERY),{"opOrderPackageLogisticsTraceIds":[args.trace_id]}


def execute_native(db,broker,user,name,args):
    from seller.erp_provider_fence import fenced_call
    store_id = getattr(args, "store_id", None)
    if name in ACTIONS and not args.dry_run and store_id:
        return fenced_call(args.account_id, store_id, "native_store_action",
                           lambda: access(db, user.id, args.account_id, True),
                           lambda: _execute_native_once(db, broker, user, name, args),
                           lambda result: result.get("upstream_dispatched") is True and result.get("status") == "ok")
    return _execute_native_once(db, broker, user, name, args)


def _execute_native_once(db,broker,user,name,args):
    actor_id=user.id
    is_write=name in ACTIONS
    if is_write and not args.dry_run and not args.confirm:
        raise Denied("Konfirmasi wajib")
    with broker._locked(args.account_id):
        context,cipher=access(db,actor_id,args.account_id,is_write)
        try:
            cookies=broker._box.open(cipher,purpose="cookie",account_id=args.account_id)
        except SecretError:
            raise Denied("Sesi tidak valid") from None
        broker._identity(context,cookies,"cookie")
        if not is_write:
            if name==promotion.READ:
                return promotion.status(broker,cookies,args,context.upstream_id)
            return status(broker,cookies,name,args)
        action=ACTIONS[name][0]
        from seller.erp_source_exclusions import require_store, require_account_order_pull
        if action == "orders":
            require_account_order_pull(args.account_id)
        if getattr(args, "store_id", None):
            require_store(args.account_id, args.store_id)
        if action in ("po_review","pack_change"):
            action=("po_" if action=="po_review" else "pack_")+args.operation
        target=None
        if action in ("collect_delete","collect_claim"):
            path,fields,target=collect.plan(broker,cookies,action,args,store_check)
        elif action in sku_matching.ACTIONS:
            path,fields,target=sku_matching.plan(broker,cookies,action,args)
        elif action in scan_returns.ACTIONS:
            path,fields,target=scan_returns.plan(broker,cookies,action,args)
        elif action in offline_orders.ACTIONS:
            path,fields,target=offline_orders.plan(broker,cookies,action,args)
        elif action in transactions.DRAFT_ACTIONS:
            path,fields,target=transactions.draft_plan(broker,cookies,action,args)
        elif action in transactions.ACTIONS:
            path,fields,target=transactions.plan(broker,cookies,action,args)
        elif action in warehouse.ACTIONS:
            path,fields,target=warehouse.plan(broker,cookies,action,args)
        elif action in packaging.PATHS:
            path,fields,target=packaging.plan(broker,cookies,action,args)
        elif action in promo_details.ACTIONS:
            path,fields,target=promo_details.plan(broker,cookies,action,args)
        elif action==promotion.ACTION:
            path,fields,target=promotion.plan(broker,cookies,args,context.upstream_id)
        elif action=="purchase_import":
            path,fields,target=price_move.purchase_import_plan(broker,cookies,args)
        elif action in price_move.ACTIONS:
            path,fields,target=price_move.plan(action,args)
        elif action in ("price_template_create","price_template_update"):
            path,fields,target=shopee_template.plan(broker,cookies,action,args)
        elif action==logistics_rules.ACTION:
            path,fields,target=logistics_rules.plan(broker,cookies,args)
        elif action==logistics_rules.SORT_ACTION:
            path,fields,target=logistics_rules.sort_plan(broker,cookies,args)
        elif action in operations.ACTIONS:
            path,fields,target=operations.plan(broker,cookies,action,args)
        elif action==voucher_actions.EDIT:
            path,fields,target=voucher_actions.edit_plan(broker,cookies,args,context.upstream_id)
        elif action in voucher_actions.ACTIONS:
            path,fields,target=voucher_actions.plan(broker,cookies,action,args)
        elif action in shelf_retail_followup.ACTIONS:
            path,fields,target=shelf_retail_followup.plan(broker,cookies,action,args)
        elif action in aftersales_operations.ACTIONS:
            path,fields,target=aftersales_operations.plan(broker,cookies,action,args)
        elif action in top_picks_actions.ACTIONS:
            path,fields,target=top_picks_actions.plan(broker,cookies,action,args)
        elif action in marketing_operations.ACTIONS:
            path,fields,target=marketing_operations.plan(broker,cookies,action,args)
        elif action in other_draft_editor.ACTIONS:
            path,fields,target=other_draft_editor.plan(broker,cookies,action,args)
        elif action in draft_editor.ACTIONS:
            path,fields,target=draft_editor.plan(broker,cookies,action,args)
        elif action==lifecycle.COPY_ACTION:
            path,fields,target=lifecycle.copy_plan(broker,cookies,args)
        elif action==lifecycle.ACTION:
            path,fields,target=lifecycle.plan(broker,cookies,args)
        elif action in followup.ACTIONS:
            path,fields,target=followup.plan(broker,cookies,action,args)
        elif action in retail_shelf.ACTIONS:
            path,fields,target=retail_shelf.plan(broker,cookies,action,args)
        elif action in suppliers.ACTIONS:
            path,fields,target=suppliers.prepare(broker,cookies,action,args)
        else:
            path,fields=plan(broker,cookies,action,args)
        parameters=args.model_dump(exclude={"dry_run","confirm","intent_token","file_base64"})
        proof={"actor":actor_id,"name":name,"args":parameters,"fields":fields,"session":sha256(cipher.encode()).hexdigest()}
        if action in offline_orders.ACTIONS:
            proof["args"]=sha256(json.dumps(parameters,sort_keys=True,separators=(",",":")).encode()).hexdigest()
            proof["fields"]=sha256(json.dumps(fields,sort_keys=True,separators=(",",":")).encode()).hexdigest()
            parameters={k:v for k,v in parameters.items() if k not in ("recipient_name","phone","address","zipcode")}

        if target is not None:
            proof["target"]=sha256(json.dumps(target,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest() if action in sku_matching.ACTIONS or action in scan_returns.ACTIONS or action in offline_orders.ACTIONS or action in transactions.DRAFT_ACTIONS or action in transactions.ACTIONS or action in retail_shelf.ACTIONS or action in price_move.ACTIONS or action=="purchase_import" or action==promotion.ACTION or action in followup.ACTIONS or action in draft_editor.ACTIONS or action in other_draft_editor.ACTIONS or action in top_picks_actions.ACTIONS or action in marketing_operations.ACTIONS or action in aftersales_operations.ACTIONS or action in shelf_retail_followup.ACTIONS or action in voucher_actions.ACTIONS or action in (lifecycle.ACTION,lifecycle.COPY_ACTION) or action==logistics_rules.ACTION or action in operations.ACTIONS or action in promo_details.ACTIONS or action in ("price_template_create","price_template_update") else target
        if action in other_draft_editor.ACTIONS or action in shelf_retail_followup.ACTIONS or action=="retail_prices_batch":
            proof={"digest":sha256(json.dumps(proof,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()}
        if args.dry_run:
            # Fixed-day native UI also includes a start/end timestamp. It sends
            # the previous day and current time even when selecting 7 days.
            date_fields={}
            if action=="orders" and args.days!=0:
                end=datetime.now(ZoneInfo("Asia/Jakarta"))
                date_fields={"gmtStartModified":(end-timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"),
                             "gmtEndModified":end.strftime("%Y-%m-%d %H:%M:%S")}
            token=broker._box.seal({"proof":proof,"date_fields":date_fields,"expires":int(time())+300},purpose="request",account_id=args.account_id)
            return {"dry_run":True,"scope":"single_shopee_top_picks" if action in top_picks_actions.ACTIONS else "logistics_rule_priorities" if action==logistics_rules.SORT_ACTION else "single_logistics_rule" if action==logistics_rules.ACTION else "native_business_operation" if action in operations.ACTIONS or action in ("price_template_create","price_template_update") else "single_promotion_or_boost_shop" if action in promo_details.ACTIONS else "single_shopee_voucher" if action in voucher_actions.ACTIONS else ("multiple_product_drafts" if action=="product_drafts_publish_batch" else "single_shopee_draft") if action in draft_editor.ACTIONS else ("multiple_cross_platform_drafts" if name=="easyboss_native_copy_products_cross_platform_batch" else "single_cross_platform_draft") if action==lifecycle.COPY_ACTION else ("multiple_marketplace_products" if name=="easyboss_native_change_products_lifecycle_batch" else "single_marketplace_product") if action==lifecycle.ACTION else "single_shelf_slot" if action.startswith("slot_") else "stocktake" if action in followup.ACTIONS else "promotion_extension_setting" if action==promotion.ACTION else "purchase_order_file_import" if action=="purchase_import" else "entire_account_import" if action=="move_goods_import" else "account_price_warning" if action in price_move.ACTIONS else "multiple_retail_skus" if action=="retail_prices_batch" else "single_retail_sku" if action=="retail_prices" else "single_warehouse_shelf" if action in retail_shelf.ACTIONS else "single_offline_order" if action in offline_orders.ACTIONS else "single_warehouse_record" if action in warehouse.ACTIONS or action in transactions.ACTIONS or action in transactions.DRAFT_ACTIONS else "single_packaging_material" if action in packaging.PATHS else "single_supplier" if action in suppliers.ACTIONS else "single_collect_item_store" if action=="collect_claim" else "single_collect_item" if action=="collect_delete" else "entire_account" if action=="orders" else "single_store_order_numbers" if action=="order_numbers" else "single_store" if action=="products" else "single_trace",
                    "parameters":parameters,"native_action":action,"intent_token":token,"upstream_dispatched":False,**({"target":target} if target is not None else {})}
        try:
            token=broker._box.open(args.intent_token or "",purpose="request",account_id=args.account_id)
        except SecretError:
            raise Denied("Dry run wajib") from None
        if not isinstance(token,dict) or token.get("proof")!=proof or type(token.get("expires")) is not int or token["expires"]<time():
            raise Denied("Konfirmasi kedaluwarsa atau parameter berubah")
        key=sha256(args.intent_token.encode()).hexdigest()
        db.add(NativeDispatch(token_hash=key,account_id=args.account_id,actor_id=actor_id,action=action,status="reserved"))
        audit(db,actor_id,name,"started",account=args.account_id,channel="mcp",store_id=getattr(args,"store_id",None),target_id=getattr(args,"trace_id",getattr(args,"detail_id",getattr(args,"packaging_id",getattr(args,"record_id",None)))),detail=parameters)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise Denied("Konfirmasi sudah digunakan; periksa status native") from None
        result_status="not_sent"
        try:
            if access(db,actor_id,args.account_id,True)!=(context,cipher):
                raise Denied("Sesi berubah")
            if action == "orders":
                require_account_order_pull(args.account_id)
            if getattr(args, "store_id", None):
                require_store(args.account_id, args.store_id)
            result_status="unknown"
            extra={}
            if action in offline_orders.ACTIONS:
                response,extra=offline_orders.dispatch(broker,cookies,action,path,fields)
            elif action=="purchase_import":
                response,extra=price_move.purchase_import_dispatch(broker,cookies,args,path,fields)
            elif action in price_move.ACTIONS:
                response,extra=price_move.dispatch(broker,cookies,action,args,path,fields)
            else:
                response=request_json(broker,cookies,"POST",path,{**fields,**token["date_fields"]})
            ensure_success(response)
            if action==logistics_rules.ACTION:
                extra.update(logistics_rules.verify(broker,cookies,args,target))
            if action==logistics_rules.SORT_ACTION:
                extra.update(logistics_rules.sort_verify(broker,cookies,target))
            if action in retail_shelf.ACTIONS:
                extra.update(retail_shelf.verify(broker,cookies,action,args,fields,target,response))
            if action in scan_returns.ACTIONS:
                scan_returns.check_response(response)
            if action in transactions.DRAFT_ACTIONS:
                transactions.check_draft_response(action,response)
            if action==voucher_actions.EDIT:
                extra.update(voucher_actions.verify_edit(broker,cookies,args,fields,target,context.upstream_id,response))
            elif action in voucher_actions.ACTIONS:
                voucher_actions.check_response(response)
            if action in shelf_retail_followup.ACTIONS:
                extra.update(shelf_retail_followup.check_response(action,response))
            if action in aftersales_operations.ACTIONS:
                aftersales_operations.verify(broker,cookies,action,args)
            if action in top_picks_actions.ACTIONS:
                extra.update(top_picks_actions.verify(broker,cookies,action,args))
            if action in marketing_operations.ACTIONS:
                marketing_operations.check_response(response)
            if action in other_draft_editor.ACTIONS:
                extra.update(other_draft_editor.check_response(action,response))
                if action=="other_draft_edit":extra.update(other_draft_editor.verify_edit(broker,cookies,args,fields))
            if action in draft_editor.ACTIONS:
                extra.update(draft_editor.check_response(action,response))
            if action in operations.ACTIONS:
                operations.check_response(action,response)
            if action=="po_edit_draft":
                operations.verify_draft_edit(broker,cookies,args,fields)
            if action in ("po_reject","po_delete","po_cancel","po_note"):
                extra["completion_verified"]=operations.verify_purchase_change(broker,cookies,action,args,fields,target)
            if action in promo_details.ACTIONS:
                promo_details.verify(broker,cookies,action,args)
            if action==lifecycle.ACTION:
                lifecycle.check_response(response,fields)
            if action in followup.ACTIONS:
                followup.check_response(action,response)
                if action=="stocktake_count":
                    followup.verify_count(broker,cookies,args)
            if action=="collect_claim":
                collect.check_claim_response(response)
            result_status="accepted"
            return {"dry_run":False,"native_action":action,"dispatch_status":"accepted","completion_verified":action in ("po_edit_draft","stocktake_count","other_draft_edit") or action in promo_details.ACTIONS or action in aftersales_operations.ACTIONS,
                    "parameters":parameters,"upstream_dispatched":True,**extra}
        finally:
            db.get(NativeDispatch,key).status=result_status
            if result_status in ("accepted","unknown") and (action==lifecycle.ACTION or action in ("shopee_draft_publish","other_draft_publish","product_drafts_publish_batch")):
                from seller.sync_engine import invalidate_product_snapshot
                invalidate_product_snapshot(db,args.account_id,args.platform)
            audit(db,actor_id,name,"ok" if result_status=="accepted" else "unknown" if result_status=="unknown" else "denied",account=args.account_id,channel="mcp",store_id=getattr(args,"store_id",None),target_id=getattr(args,"trace_id",getattr(args,"detail_id",getattr(args,"packaging_id",getattr(args,"record_id",None)))),detail={"dispatch_status":result_status})
            db.commit()
