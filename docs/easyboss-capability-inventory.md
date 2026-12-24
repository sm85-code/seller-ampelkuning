# EasyBoss page-level capability inventory

Source: read-only audit 11 December 2026, 133 page dispositions, 351 observed XHR. Source SHA-256: 5e469b2efa04942ccade0e389c186a60962bf956b96721c43f4f100be0ffcf87.
UI status is observation, not verified wire contract. Proposed operations below are historical proposals, not executable tools. Unless explicitly supported in the final column, they are held. No raw payloads, credentials, customer data or arbitrary endpoints are included.

| # | Domain | Page / variant | UI status | Proposed read | Proposed write | Seller/MCP contract coverage |
|---:|---|---|---|---|---|---|
| 1 | HOME | /welcome | verified | schedule_get, notices_list, sales_summary, shortcuts_list | schedule_update | Local Seller overview (partial; not native schedule/notices) |
| 2 | PRODUCTS | /common_collect_box/index (Scrape Products) | empty | list, detail, preview_link, preview_keyword | scrape_link, scrape_keyword, scrape_extension, scrape_store, delete, claim | Collect Box source/quota/month/list and editor detail, single-item claim/delete (UI request captured with synthetic row; positive response schema UI-derived); populated live validation, scrape/edit and other mutations held |
| 3 | PRODUCTS | /common_collect_box/collect_setting (Scrape Products) | verified | get | update | Native scrape form options and template list; saved settings and updates held |
| 4 | PRODUCTS | /common_collect_box/claim_setting (Scrape Products) | verified | get, keywords_list, groups_list | update, keywords_update, groups_update | Native Shopee upload template list; details/settings and updates held |
| 5 | PRODUCTS | /common/selecting_products_tiktok (Scrape Products) | paid | list, entitlement_get | — | Tidak tersedia di paket saat ini; UI paid-user resource pack required, 24 Dec 2026 WIB; no purchase |
| 6 | PRODUCTS | /common/selecting_products_shopee (Scrape Products) | paid | list, entitlement_get | — | Tidak tersedia di paket saat ini; UI paid-user resource pack required, 24 Dec 2026 WIB; no purchase |
| 7 | PRODUCTS | /common_collect_box/selecting_products_lazada (Scrape Products) | paid | list, entitlement_get | — | Tidak tersedia di paket saat ini; UI paid-user resource pack required, 24 Dec 2026 WIB; no purchase |
| 8 | PRODUCTS | /common_collect_box/product_template (General Functions) | empty | list, detail | create, update, delete | Native Shopee template list; other platforms/detail/actions held |
| 9 | PRODUCTS | /common_collect_box/product_move (General Functions) | verified | list, preview | copy, copy_store, sync | Native Shopee copy groups and task counts; product selection/detail/copy/actions held |
| 10 | PRODUCTS | /common_collect_box/price_template/index (General Functions) | empty | list, detail, calculate_preview | create, update, delete | Native Shopee price template list; detail/calculation/actions held |
| 11 | PRODUCTS | /common_collect_box/watermark/index (General Functions) | empty | list, detail, groups_list | create, update, delete, groups_update | Native watermark groups; templates and mutations held |
| 12 | PRODUCTS | /picture/index (General Functions) | empty | list, detail, download, recycle_bin_list, groups_list, capacity_get | upload, bulk_delete, groups_update, restore, purge, upgrade | Native picture system list and categories; other types/download/capacity/actions held |
| 13 | PRODUCTS | /common_collect_box/price_warning/index (General Functions) | verified | get | update | Native calculator (live success; numeric profit omitted by source); confirmed get-or-initialize and full-config update with hash guard (official source contract; init/save not executed live) |
| 14 | PRODUCTS | /common_collect_box/item_info_united/index (General Functions) | empty | list, detail | create, update, delete | Native linkage platform/shop choice counts; group list/detail/actions held |
| 15 | PRODUCTS | /lazada/collect_box/items (Lazada (Products)) | empty | list, detail | create, update, delete, publish, unlist, bulk_update, sync | Native five-tab draft/publication list and counts; detail, creation, update, delete, publish and other actions held |
| 16 | PRODUCTS | /lazada/item/item (Lazada (Products)) | verified | list, detail | create, update, delete, publish, unlist, bulk_update, sync | List/detail/price/stock/title/typed attributes/local sync; native per-store full sync/status; lifecycle and creation held |
| 17 | PRODUCTS | /lazada/marketing/voucher (Lazada (Products)) | verified | list, detail | create, update, auto_continue, sync | Native voucher auto-extension status/settings and guarded selected-shop update; list/detail/other actions held |
| 18 | PRODUCTS | /shopee/collect_box/items (Shopee (Products)) | empty | list, detail | create, update, delete, publish, unlist, bulk_update, sync | Native five-tab draft/publication list and counts; detail, creation, update, delete, publish and other actions held |
| 19 | PRODUCTS | /shopee/item/item (Shopee (Products)) | verified | list, detail | create, update, delete, publish, unlist, bulk_update, sync | List/detail/price/stock/title/typed attributes/local sync; native per-store full sync/status; lifecycle and creation held |
| 20 | PRODUCTS | /shopee/item/shop_category/index (Shopee (Products)) | empty | list, detail, preview | create, auto_categorize_update, bulk_update, sort, sync | Native category/rule list; verified shop scope; details/actions held |
| 21 | PRODUCTS | /shopee/item/unsalable (Shopee (Products)) | empty | list, detail, export | bulk_process, lock, unlock | Native last analysis task presence only; results/detail/actions held |
| 22 | PRODUCTS | /shopee/marketing/discount (Shopee (Products)) | empty | list, detail | create, update, auto_continue, sync | Native discount auto-extension status/settings and guarded selected-shop update; list/detail/other actions held |
| 23 | PRODUCTS | /shopee/marketing/boost (Shopee (Products)) | verified | list, detail | bulk_auto_boost, sync | Native boost config and shop list; product detail/actions held |
| 24 | PRODUCTS | /shopee/marketing/top_picks (Shopee (Products)) | empty | list, detail | create, update, delete | Native Top Picks list; details/actions held |
| 25 | PRODUCTS | /shopee/marketing/voucher (Shopee (Products)) | empty | list, detail, analysis | create, update, auto_continue, sync | Native voucher list and auto-extension status/settings and guarded selected-shop update; detail/analytics/actions held |
| 26 | PRODUCTS | /shopee/marketing/add_on_deal (Shopee (Products)) | empty | list, detail, analysis | create, update, auto_continue, sync | Native add-on deal list/count and auto-extension status/settings and guarded selected-shop update; detail/analytics/actions held |
| 27 | PRODUCTS | /shopee/marketing/bundle_deal (Shopee (Products)) | empty | list, detail, analysis | create, update, auto_continue, sync | Native bundle deal list/count and auto-extension status/settings and guarded selected-shop update; detail/analytics/actions held |
| 28 | PRODUCTS | /shopee/marketing/advertisement_activity (Shopee (Products)) | verified | list, detail, entitlement_get | — | Native campaign list and status counts; detail and other filters held |
| 29 | PRODUCTS | /shopee/marketing/advertisement (Shopee (Products)) | verified | list, detail, entitlement_get | — | Native eight-day daily advertising performance (CNY); other analytics held |
| 30 | PRODUCTS | /shopee/marketing/flash_sale (Shopee (Products)) | empty | list, detail | create, update, auto_continue, sync | Native flash sale list/count and extension state; details/actions held |
| 31 | PRODUCTS | /tiktok/collect_box/items (TikTok (Products)) | empty | list, detail | create, update, delete, publish, unlist, bulk_update, sync | Native five-tab draft/publication list and counts; detail, creation, update, delete, publish and other actions held |
| 32 | PRODUCTS | /tiktok/item/item (TikTok (Products)) | verified | list, detail | create, update, delete, publish, unlist, bulk_update, sync | List/detail/price/stock/title/typed attributes/local sync; native per-store full sync/status; lifecycle and creation held |
| 33 | PRODUCTS | /tiktok/marketing/discount (TikTok (Products)) | empty | list, detail | create, update, auto_continue, sync | Native discount page promotion list and auto-extension status/settings and guarded selected-shop update; detail/actions held |
| 34 | PRODUCTS | /tiktok/marketing/flashSale (TikTok (Products)) | empty | list, detail | create, update, auto_continue, sync | Native flash sale list/count and auto-extension status/settings and guarded selected-shop update; detail/actions held |
| 35 | PRODUCTS | /tiktok/marketing/voucher (TikTok (Products)) | verified | list, detail | create, update, auto_continue, sync | Native voucher list/count and sync status; detail/actions held |
| 36 | PRODUCTS | /auth_shop/index?platform=daraz (Other platform shop auth (reached from Products menu "Other platforms"):) | empty | list, detail, groups_list | authorize, groups_update, bulk_set_groups, sort | Native platform store/group reads; authorization/actions held |
| 37 | PRODUCTS | /auth_shop/index?platform=akulaku (Other platform shop auth (reached from Products menu "Other platforms"):) | empty | list, detail, groups_list | authorize, groups_update, bulk_set_groups, sort | Native platform store/group reads; authorization/actions held |
| 38 | PRODUCTS | /auth_shop/index?platform=tokopediaTk (Other platform shop auth (reached from Products menu "Other platforms"):) | empty | list, detail, groups_list | authorize, groups_update, bulk_set_groups, sort | Native platform store/group reads; authorization/actions held |
| 39 | PRODUCTS | /auth_shop/index?platform=tokopedia (Other platform shop auth (reached from Products menu "Other platforms"):) | empty | list, detail, groups_list | authorize, groups_update, bulk_set_groups, sort | Native platform store/group reads; authorization/actions held |
| 40 | ORDERS | /order/package/index | verified | list, detail, count, filter_get, export, print_subproduct | filter_update, collection_update, refresh_rule, import_logistics, sync, accept, ship, bulk_accept, bulk_ship | List/count/detail/options/confirmed arrange/label/local sync; native account-wide fixed-day sync/status; other actions held |
| 41 | ORDERS | /order/package/all | verified | list, detail, count, filter_get, export, print_subproduct | filter_update, sync | List/count/detail/options/confirmed arrange/label/local sync; native account-wide fixed-day sync/status; other actions held |
| 42 | ORDERS | /order/scan_inspection | empty | lookup, settings_get | inspect, settings_update | Native configuration presence; inspection and settings updates held |
| 43 | ORDERS | /order/scanShipment | empty | lookup, records_list, settings_get, print_receipt | ship, settings_update | Native configuration presence; scan/ship/records and settings updates held |
| 44 | ORDERS | /order/cancel_order_list | empty | list, detail, export, print_label | approve, reject | Native pending cancellation requests and counts; no approval/rejection/automatic cancellation |
| 45 | ORDERS | /order/manual_order | verified | form_get, detail | create, update, ship | Native manual store/currency options; form detail and creation held |
| 46 | ORDERS | /order/retail_order | verified | form_get, sku_lookup, print_receipt | create, upload_voucher | Native retail store options; SKU lookup and creation held |
| 47 | ORDERS | /stat/profit_statistics/detail | verified | list, detail | — | Profit summary only; detailed list/export held |
| 48 | ORDERS | /order/commission_rate_setting | verified | get | update | Native commission settings list for Lazada, TikTok and Tokopedia Shop; category detail and updates held |
| 49 | ORDERS | /purchase/after_sale_order | verified | list, detail, export | return_stock_in, notes_update, tag_update, sync | Native Shopee refunding list and counts; other platforms/actions held |
| 50 | ORDERS | /order/setting/logistics_agent | verified | get, templates_list | update, template_update | Native logistics agent list without credentials; templates/actions held |
| 51 | ORDERS | /order/setting/pickup_address | verified | get | update | Native pickup configuration presence; address detail/actions held |
| 52 | ORDERS | /order/logistics_tracking | verified | list, detail, export | start_tracking, stop_tracking | List/detail/local sync; native normal trace retry and paused trace Activate Again; manual stop not exposed in current UI, export held |
| 53 | ORDERS | /order/customer_management/customer_list | empty | list, detail | create, update | Native default-filter customer total; list row projection, detail and mutations held |
| 54 | ORDERS | /order/setting/package_auto_arrange | verified | list, detail | create, update, delete | Native auto pack rule list with bounded rule content; full detail and actions held |
| 55 | ORDERS | /order/setting/package_logistics_rule | empty | list, detail | create, update, delete, priority_update | Native enabled logistics rule list and status counts; other filters, details and actions held |
| 56 | ORDERS | /order/setting/package_warehouse_rule | empty | list, detail | create, update, delete | Native warehouse allocation rule list; details and actions held |
| 57 | ORDERS | /order/setting/package_marking_rule | empty | list, detail | create, update, delete | Native marking rule list; details and actions held |
| 58 | ORDERS | /order/package_gift_rule/index | empty | list, detail | create, update, delete | Native gift rule list; detail/counts and actions held |
| 59 | ORDERS | /order/setting/print_setting | empty | get, templates_list, preview | update, template_create, template_update | Native first-page template count only; row projection, preview and mutations held |
| 60 | ORDERS | /order/setting/stock_setting | verified | get | update | Native inventory/process setting projection; updates held |
| 61 | ORDERS | /order/setting/process_setting | verified | get, operation_log | update | Native process and TikTok setting projection; logs and updates held |
| 62 | ORDERS | /order/hosting_platform_order/lazada_purchase_order | empty | list, detail | pack, sync, ship | Lazada Choice count only |
| 63 | PURCHASE | /purchase/suggest | empty | list, detail, export, settings_get | generate_po, defer, quantity_update, supplier_update, settings_update | Native out-of-stock suggestions, configuration and running status; other filters/actions held |
| 64 | PURCHASE | /purchase/goods | empty | list, detail, export, print | create, update, import, submit, approve, reject, cancel | Native PO list and counts; detail, other filters and actions held |
| 65 | PURCHASE | /purchase/modify_orders | empty | list, detail | create, approve, reject, resubmit | Native modification list and counts; detail and actions held |
| 66 | PURCHASE | /warehouse/warehousing | verified | pending_list, lookup | receive | Native purchase_orders tab=hasSend captured via Find Pending Receipt; receive and exact lookup held |
| 67 | PURCHASE | /warehouse/logs | empty | list, detail | — | Native list (empty live; UI-derived scalar projection); detail and other actions held |
| 68 | PURCHASE | /purchase/supplier | empty | list, detail, export | create, update, import, delete, sort | Native supplier list excluding contacts and account details; minimal Other create and unused minimal supplier rename; single zero-goods/zero-purchases deletion (blocked UI capture, synthetic tests); full forms/import/sort/detail and populated live verification held |
| 69 | WAREHOUSE | /warehouse/goods/index | empty | list, detail, groups_list, export | create, update, group_update, bulk_update, import | Single-mode goods list (empty live, official UI schema) and counts; detail, groups, other modes and mutations held |
| 70 | WAREHOUSE | /warehouse/goods/match | verified | list, detail | auto_map, import, sync, map, unmap | Native TikTok SKU mapping list scoped to one store; other platforms/details/actions held |
| 71 | WAREHOUSE | /warehouse/packaging | empty | list, detail | create, update | Native list, log and single packaging add/edit/fixed stock/delete (UI capture; synthetic only); other detail held |
| 72 | WAREHOUSE | /warehouse/goods_storage_rsync | empty | list, detail, records_list | create, update, delete, sync | Native internal stock-sync rule list and source counts; records and actions held |
| 73 | WAREHOUSE | /warehouse/move_goods | verified | form_get, preview | import | Native ERP source options, local structural XLSX preview (256 KiB, up to 3000 rows), and confirmed import by exact file hash; upstream import validation held pending actual authorized file; legacy XLS excluded |
| 74 | WAREHOUSE | /warehouse/retail_goods | empty | list, detail | create, update | Native retail SKU list/candidate list and single SKU quantity-tier prices create/update/clear; live list empty, confirmed writes held for populated validation |
| 75 | WAREHOUSE | /warehouse/distribution/start_using | locked | get | enable | Account unavailable: distribution not enabled; confirmed 24 Dec 2026; activation not attempted |
| 76 | WAREHOUSE | /warehouse/checklist | empty | list, detail, print | stock_in, import, bulk_update | Native inventory list, totals and safety warning; detail and actions held |
| 77 | WAREHOUSE | /warehouse/batch_storage | empty | list, detail, export | — | Native list, change log and unlocked non-defective batch stock adjustment (UI capture; synthetic only); bin relocation/export held |
| 78 | WAREHOUSE | /warehouse/outbound | empty | list, detail, export | stock_out, stock_in | Partial; native transaction option groups; list filters, details, export and writes held pending exact capture |
| 79 | WAREHOUSE | /warehouse/setting | verified | list, detail | create, update | Internal warehouse list; detail and mutations held |
| 80 | WAREHOUSE | /warehouse/shelf_management/shelf_cellList | verified | list, detail, export, print_barcode | create, update, import | Native warehouse-scoped slot list/counts, single-slot create/rename/empty delete/recycle with no active count; other detail, export, occupied transfer and bulk actions held |
| 81 | WAREHOUSE | /warehouse/print_template/index | empty | list, detail, preview | create, update | Native goods barcode template list; preview, other types and actions held |
| 82 | WAREHOUSE | /warehouse/transfer | empty | list, detail | create, update, submit, approve | Native list/detail projection and confirmed pending delete/execute (UI capture; synthetic only); creation/edit/import/export and other actions held |
| 83 | WAREHOUSE | /warehouse/warehouse_take_stock | empty | list, detail, print | create, update, submit, approve | Native waiting list, counts, detail/start/delete, full-warehouse nonzero located inventory draft creation and fully counted submit/complete (UI source; synthetic only); targeted creation, edit/count entry and other actions held |
| 84 | WAREHOUSE | /warehouse/pda_work | verified | app_info, equipment_info | buy_equipment | Information-only: audited PDA/Android and WeChat Mini Program, equipment info; no purchase |
| 85 | WAREHOUSE | /warehouse/in_out_management/in | empty | list, detail, export, print | create, import, submit | Native list/detail projection and confirmed pending delete/execute (UI capture; synthetic only); creation/edit/import/export and other actions held |
| 86 | WAREHOUSE | /warehouse/return_goods/index | empty | list, detail, lookup | bulk_receive, scan_receive, sync | Native list (empty live; UI-derived scalar projection); detail and other actions held |
| 87 | WAREHOUSE | /warehouse/in_out_management/out | empty | list, detail, export, print | create, submit | Native list/detail projection and confirmed pending delete/execute (UI capture; synthetic only); creation/edit/import/export and other actions held |
| 88 | WAREHOUSE | /warehouse/third_warehouse/goods | empty | list, detail | map, unmap | Native third-party price configuration; inventory/map/unmap held |
| 89 | WAREHOUSE | /warehouse/push_products | empty | list, detail | push | Account unavailable for push: no authorized third-party provider on 24 Dec; list/detail contract not verified |
| 90 | WAREHOUSE | /warehouse/third_warehouse/bundle_goods | empty | list, detail | create, map | Account unavailable for mapping: no authorized third-party provider on 24 Dec; list/detail contract not verified |
| 91 | WAREHOUSE | /warehouse/third_warehouse/stock_order | empty | list, detail | create, update, submit, approve | Native third-party replenishment order list; detail and actions held |
| 92 | WAREHOUSE | /warehouse/third_warehouse/auth_list | verified | providers_list, authorized_list | authorize | Native authorized provider list (no credentials/contact), unauthorized count and provider directory; authorization held |
| 93 | WAREHOUSE | /warehouse/third_warehouse/stock_up_suggest | empty | list, detail, export, settings_get | generate_order, quantity_update, safety_stock_update, settings_update, merchant_update | Native third-party stocking suggestions, config and running status; other filters/actions held |
| 94 | DATA | /stat/summary | verified | summary, ranking | — | Native today/yesterday order metrics, today hourly trend, daily platform ranking/trend; SKU ranking and additional filters held |
| 95 | DATA | /stat/data_large_screen | empty | summary, ranking, trend | — | Native country totals and screen access setting; other rankings/trends held |
| 96 | DATA | /stat/profit_statistics/overview | verified | summary | — | Profit summary only |
| 97 | DATA | /stat/profit_statistics/detail | verified | list, detail | — | Profit summary only; detailed list/export held |
| 98 | DATA | /stat/item/summary | verified | list, export | — | Native seven-day product indicators/trend; export and additional filters held |
| 99 | DATA | /stat/item/sale | verified | list, export | — | Native seven-day product sales/distribution; export and additional filters held |
| 100 | DATA | /stat/order/summary | error | list, export | — | Native seven-day order distribution from successful rate-list XHR; primary order-stat request failed and remains Held, export held |
| 101 | DATA | /stat/order/shop | verified | list, export | — | Native seven-day store report; export and additional filters held |
| 102 | DATA | /stat/warehouse/goods_sale | empty | list, export, records_export | — | Native H-2 sales summary for verified warehouse/all account stores; row detail and exports held |
| 103 | DATA | /stat/warehouse/warehouse_out_and_in | empty | list, export, records_export | — | Native H-2 record count for verified warehouse; populated row schema and exports held |
| 104 | DATA | /stat/packaging | empty | list, export | — | Native H-2 packaging usage summary across verified stores; row detail and exports held |
| 105 | DATA | /stat/platform/settlement | verified | list, detail, export | — | Settlement summary only; detailed list/export held |
| 106 | DATA | /stat/order_work/statistics | verified | list | — | Partial; native seven-day work statistics with verified warehouse/store/operator scope; export and column configuration held |
| 107 | SYSTEM | /auth_shop/index | verified | list, detail, groups_list | authorize, groups_update, bulk_set_groups, sync, sort | Store list and local sync only |
| 108 | SYSTEM | /auth_detail/index | verified | summary | — | Native all marketplace store status; other details held |
| 109 | SYSTEM | /stat/shop-health | verified | list, detail | — | Native Shopee shop health summary/list and sync state; other platforms/detail held |
| 110 | SYSTEM | /account/users | verified | list, detail | create, update, disable | Native members list; excludes login identifiers/IP, nested roles, detail and actions held |
| 111 | SYSTEM | /account/roles | verified | list, detail | create, update, delete | Native roles list; permissions detail and actions held |
| 112 | SYSTEM | /account/resource_package | verified | list, detail, entitlement_get | buy | Native service catalog; buying excluded |
| 113 | SYSTEM | /account/buy_history | empty | list, detail | — | Native valid service history total; list rows and detail held |
| 114 | PRODUCTS | /common_collect_box/claim_setting?platform=shopee (Upload Settings Shopee) | verified | get, keywords_list, groups_list | update, keywords_update, groups_update | Native Shopee upload template list; details/settings and updates held |
| 115 | SYSTEM | /auth_shop/index?platform=shopee (Stores Authorization Shopee) | verified | list, detail, groups_list | authorize, groups_update, bulk_set_groups, sort | Store list and local sync only |
| 116 | HEADER | unknown (APP) | verified | info | — | Information-only: audited APP/Android and WeChat Mini Program popover; no QR scan |
| 117 | HEADER | unknown (Language) | verified | options_list | update | Audited language options exposed as information; update held |
| 118 | HEADER | unknown (Sync) | partial | status | sync | Local Seller sync status only; native global sync held |
| 119 | HEADER | /en-us/help_center/index.html (Help Center) | verified | directory, search, article_get | — | Information-only: official English help link and observed categories |
| 120 | HEADER | /id/help_center/index.html (Help Center Indonesia) | verified | directory, search, article_get | — | Information-only: official Indonesian help link and observed categories |
| 121 | HEADER | unknown (User icon/account settings) | verified | profile_get, preferences_get | profile_update, preferences_update, password_change | Audited menu information exposed; account detail and mutations held |
| 122 | SYSTEM | https://www.askchat.com/ (Customer Service) | verified | link_get | — | Information-only: audited external AskChat link; no external navigation |
| 123 | HOME | https://www.topwms.com/ (TopWMS) | verified | link_get | — | Information-only: audited external TopWMS link; no external navigation |
| 124 | SYSTEM | /account/setting/exchange_rate (Account settings) | empty | list | create, update, delete | Native account exchange rate list and currency codes; actions held |
| 125 | WAREHOUSE | /warehouse/third_warehouse/warehouse_list (Third-party warehouse) | empty | list | — | Native authorized provider list with warehouse projection; other detail held |
| 126 | SYSTEM | /account/setting (Account settings) | verified | get | preferences_update, password_reset | Native account settings options/defaults; preference/password actions held |
| 127 | SYSTEM | /account/setting/tax_setting (Account settings) | verified | list | update | Native tax configuration groups, entry counts and country/tax-type options; HTTP 200 live, empty setting map; identifiers, populated setting detail and update held |
| 128 | WAREHOUSE | /warehouse/shelf_management/shelf_list (Private warehouse) | empty | list | create, update, delete | Native shelf list with cells, create, rename, empty complete-grid expansion and empty unused shelf delete; live list empty, shrink/renumber/occupied resize and populated write validation held |
| 129 | SYSTEM | /auth_shop/index (Store authorization variant) | verified | list | — | Store list and local sync only |
| 130 | SYSTEM | /auth_shop/index (Store authorization variant) | verified | list | — | Store list and local sync only |
| 131 | SYSTEM | /auth_shop/index (Store authorization variant) | empty | list | — | Store list and local sync only |
| 132 | SYSTEM | /auth_shop/index (Store authorization variant) | verified | list | — | Store list and local sync only |
| 133 | SYSTEM | /auth_shop/index (Store authorization variant) | verified | list | — | Store list and local sync only |

Stage 7 (24 Dec 2026 WIB), tax settings batch: authenticated UI captured GET /api/logistics/tax_setting/getShopTaxSetting (no query/body), HTTP 200, result success, one setting group with empty shopSettingMap, 221 country options, three tax type options. MCP exposes only group key/name, entry counts and allowlisted option value/label. No tax identifiers or raw shopSettingMap; no save request or tax mutation performed. Populated setting-map details and updates remain held. The other four Held pages remain unchanged.
