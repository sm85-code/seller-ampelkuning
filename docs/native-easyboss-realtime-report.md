# Native Real-Time Data report (24 December 2026 WIB)

Actual UI /stat/summary emitted three verified GET query contracts:
- /api/stat/order/getTodayOrderData?isExcludeMarketingOrder=0&statDay=today (and yesterday). Read-only replay 200 success, data with 20 named metrics, today/yesterday/percentFromYesterday values or profitRate string.
- /api/stat/order/getGoodsSkuSaleData?statDay=today&isExcludeMarketingOrder=0. Read-only replay 200 success; dtHourStatDataList had four rows, dtHour/saleAmount/totalSaleAmount. goodsSkuStatDataList and childGoodsSkuStatDataList empty, their row contracts remain held.
- /api/stat/order/getTopFiveOrderAmountPlatformDataList?dateType=day&isExcludeMarketingOrder=0. Read-only replay 200 success, three platform rows with accountCurrencyPayOrderAmount/platform/platformName and orderAmountTrendData with 30 label/value points each.
Only observed values supported; no guess of other filters. Query constructed from typed bindings, no arbitrary URL. Safe scalar projection, no raw provider objects, synthetic tests and actual read-only smoke. Account scope and Super Admin restriction inherited from MCP executor. No store mutation. Detailed SKU ranking, report export, and additional filters held. Page 94 becomes partially covered; fully held pages 110/133.
