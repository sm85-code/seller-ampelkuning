# Product, sales and store reports — 24 December 2026 WIB
Observed UI pages /stat/item/summary, /stat/item/sale, /stat/order/shop, exact POST endpoints:
- /api/stat/order/getStatItemStatusDtList: dateType=day. Live statItemStatusDtList and trendStatItemStatusDtList, seven rows each.
- /api/stat/order/getOrderItemCountRateList: statDimension=spu, itemFilter[title] empty, itemFilter[titleRp]=ss, itemSplitType=shop. Nine rateList rows.
- /api/stat/order/getStatOrderItemList: same title filter and statDimension, pageNo=1/pageSize=20 (no itemSplitType). Twenty statOrderItemList rows, sumStat, total and latestStatDate.
- /api/stat/order/getShopStatOrderList: shopStatOrderList.
Common UI form: filterDays=7, gmtDateFrom=2026-12-16, gmtDateTo=2026-12-22, shopFilterType=shopId, shopIds indexed array. UI selected 27 entities; only 25 matched the verified Shopee/TikTok/Lazada store lists. All four exact reads replayed successfully using only those 25 IDs; store report returned 25 rows and returned shop IDs matched. Remaining two entities not exposed until identified; no arbitrary caller-supplied store IDs. Additional read-only comparison proved filterDays=7 overrides supplied historical dates: both Dec 16–22 and Dec 1–7 returned Dec 17–23 on Dec 24 WIB. Thus the tool exposes only native rolling last seven days, supplies the UI date fields from Jakarta calendar and does not claim a caller-selected historical range. Other date modes and exports held. No business mutation. Typed MCP SA-only, safe field projection, exact account and returned shop checks.

## Package unavailable
Fresh official UI check: TikTok Hot Sale, Shopee Hot Sale, Lazada Hot Sale each display "This Function Is Exclusive to Paid Users. If You Want to View It, Please Order the Resource Packs First." and Subscribe. No purchase, no entitlement bypass. Rows 5/6/7 separated from Held. Inventory: 101 fully held, 29 partial, 3 package unavailable, 133 total.
