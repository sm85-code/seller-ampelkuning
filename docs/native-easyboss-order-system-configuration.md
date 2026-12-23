# Native order and system configuration reads

24 December 2026 WIB. Authenticated official UI navigation with all unverified network actions blocked. Exact observed GET contracts and actual successful response shapes, with only UI-visible scalar projections. No configuration or store writes.

- Order/inventory process settings: /api/order/op_setting/getOpSetting; TikTok /getOpSettingTiktok. No query params.
- Auto pack rule list: /api/order/package_auto_arrange_rule/searchRuleList (one populated live rule). Bounded scalar content and shop IDs; no mutation.
- Logistics rule list: /api/order/logistics_match_rule/searchLogisticsMatchRuleList, isEnabled=1; counts: /getLogisticsMatchRuleTabAndCountMap.
- Warehouse allocation, marking and gift rule lists: /api/order/package_warehouse_rule/searchOpOrderPackageWarehouseRuleList, /api/order/package_marking_rule/searchOpOrderPackageMarkingRuleList, /api/order/package_gift_rule/searchOpOrderPackageGiftRuleList.
- Commission settings: /api/order/op_setting/getCommissionSettingList with platform=lazada, tiktok or tokopediaTk. Explicitly exclude credential-bearing fields from native shop responses. Scalar shop-level commission projection; category detail held.
- Account exchange rate list and supported currency codes: /api/common/exchange_rate/getAccountExchangeRateList and /getCurrencyCodes.
- Roles and members: /api/auth/account/getRoleList and /getSubAccountList (page=1,pageSize=20, members fullName empty). Live populated results; excludes IP, account login identifiers, contacts, and credentials.
- Empty live lists: logistics, allocation, marking, gift, account exchange rates. Fields limited to UI bundles index-b471c925.js, index-5f7b71ef.js, index-1d05a57b.js, index-4522e2a5.js, exchange_rate-1914c8c8.js. Commission editor UI index-aed84d3b.js; no populated commission settings in observed rows.
- Eleven Held pages become partial, not fully complete. No gift counts (no captured successful response), rule editing, automation activation, cancellation, user/role or currency mutation, or ERP.
