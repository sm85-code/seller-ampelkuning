"""Bounded capability matrix, not a promise that every EasyBoss action is replayable."""
from seller.mcp_catalog import CATALOG

# UI inventory from the 11 Dec audit (133 dispositions, 351 observed XHR).
# These are page counts, not counts of verified executable endpoints.
DOMAINS = [
    {"domain":"HOME","pages":2,"supported":["local account overview via store/order reads"],"held":["schedule","notices","shortcuts","TopWMS link integration"]},
    {"domain":"PRODUCTS","pages":39,"supported":["list/detail Shopee TikTok Lazada","catalogue search and local sync","native per-store full product sync and status","native five-tab draft/publication list and counts for Shopee/TikTok/Lazada","price/stock/title","typed attribute edits","Collect Box source/quota/month, list, editor detail and single-item claim/delete (UI-derived contracts; empty live account)","native scrape form/options, Shopee claim/product/price templates, copy groups/task counts, picture categories/list, linkage choices, Shopee category/unsalable/boost/Top Picks/voucher/add-on/bundle reads, TikTok promotion/flash/voucher reads and selected auto-extension status","native watermark groups, Shopee ads campaign list/counts and flash-sale counts/auto-extension read","native Shopee flash-sale list and fixed other-platform authorization/group lists"],"held":["Collect Box populated live detail/write validation, scrape/edit/other mutations","create/delete/publish/unlist","variant structure changes","large photo upload in MCP","product copy/templates/watermarks","marketing/vouchers/ads","other marketplace authorization"]},
    {"domain":"ORDERS","pages":23,"supported":["list/count/detail","shipping options/confirmed arrange/label","tracking list/history/local sync and native normal trace retry and paused trace reactivation","native account-wide 1/3/7/15/30 day order sync and status","profit summary","Lazada Choice count","native process/inventory settings, TikTok settings, auto pack/logistics/warehouse/marking/gift rule lists and logistics counts, commission setting list (read-only)"],"held":["native order-number/custom-range/selected order sync","manual stop tracking not exposed in current UI; export held","cancel/return approval","manual/retail order creation","scan inspection/shipment","automatic shipping and routing rule details and mutations","after-sales operations and exports"]},
    {"domain":"PURCHASE","pages":6,"supported":["receiving records list (empty live; official UI fields)","purchase suggestion/config/status, PO list/counts, modification list/counts and supplier list"],"held":["purchase suggestion/order mutations and approval","supplier mutations","receiving and purchase record detail"]},
    {"domain":"WAREHOUSE","pages":27,"supported":["third-party warehouse unauthorized count and provider directory","internal warehouses and shelf reference","single-mode goods list and goods counts","read-only stock in/out, transfers, waiting stocktake, batch inventory, packaging and returns lists; transfer/stocktake/return counts","native single packaging add/edit/fixed stock/delete (UI capture, synthetic tests)","native packaging/batch logs, waiting stocktake detail/start/delete and unlocked non-defective batch stock adjustment (UI capture, synthetic tests)","transfer and manual in/out line details and confirmed pending delete/execute (UI capture, synthetic tests)","native inventory/totals/safety warning, stock sync rules/counts, goods barcode templates, authorized third-party providers, third-party replenishment/suggestions/config/status and verified warehouse slot list/counts"],"held":["multi/bundle goods lists, inventory mutations/matching/packaging","other warehouse receiving/outbound/transfer/stocktake mutations and detailed records","populated live warehouse detail/write validation, other stocktake and batch actions","shelf/PDA/print templates","third-party warehouse authorization and operations"]},
    {"domain":"DATA","pages":13,"supported":["profit/settlement summary per platform and date","native realtime order summary, hourly sales and daily platform ranking","native seven-day product status, sales distribution, product sales and store reports"],"held":["SKU ranking/breakdown and other trends","additional date filters, order/warehouse detailed analytics and exports"]},
    {"domain":"SYSTEM","pages":17,"supported":["store list/local sync","account identity/status","native account exchange rate list/currency codes, roles and members (read-only; excludes credentials and IP)"],"held":["native authorization/groups/shop health","EasyBoss native user/role mutations and remaining account settings","packages/purchase history","tax/exchange-rate mutations/preferences"]},
    {"domain":"HEADER","pages":6,"supported":["local sync status"],"held":["native global sync (remaining modes)","language/profile/password","help center and app links"]},
]

PACKAGE_UNAVAILABLE=[
    {"page":5,"feature":"TikTok Hot Sale","path":"/common/selecting_products_tiktok"},
    {"page":6,"feature":"Shopee Hot Sale","path":"/common/selecting_products_shopee"},
    {"page":7,"feature":"Lazada Hot Sale","path":"/common_collect_box/selecting_products_lazada"},
]

def inventory():
    return {"audit_date":"2026-12-11","page_dispositions":133,"observed_xhr":351,
            "runtime_read_bindings":len(CATALOG),"domains":DOMAINS,
            "held_pages":42,"partial_pages":88,"package_unavailable_pages":3,
            "package_unavailable":PACKAGE_UNAVAILABLE,
            "scope":"Super Admin only; Seller refresh is local, not a native marketplace mutation.",
            "coverage_note":"UI observation and proposed operations are not verified request contracts. Held capabilities are unavailable, not simulated.",
            "auto_cancel":False,"erp_integration":False}
