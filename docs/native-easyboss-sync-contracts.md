# Native EasyBoss synchronization — verified request contract, 24 Dec 2026 WIB

This is distinct from Seller snapshot refresh. The account identity was verified before browsing the live EasyBoss UI. Browser interception allowed an exact list of known/observed read endpoints and static assets. All unverified action requests were aborted before network dispatch. No native sync/requery action was sent upstream during verification.

| Native UI action | Observed method/path | Observed body |
|---|---|---|
| Orders > Order Processing > Sync Orders > Sync Store Orders > update time > Start synchronization | POST /api/order/purchase/rsyncOpOrderByRange | rsyncDays=7, gmtStartModified and gmtEndModified in YYYY-MM-DD HH:mm:ss; live dialog offered 1/3/7/15/30 days and custom range |
| Header Sync > Sync Products > per-store Sync, Shopee/TikTok/Lazada | POST /api/item/item/rsyncFullItem | shopIds[0]=store ID |
| Logistics Tracking > Normal Tracking > Search Again | POST /api/order/logistics_trace/rsyncLogisticsTrace | opOrderPackageLogisticsTraceIds[0]=trace ID |
| Order progress polling (live JS UI and read verified) | POST /api/order/purchase/getRsyncOpOrderResult | empty form |
| Product sync progress (live UI and read verified) | POST /api/item/item/getShopFullItemRsycingInfoMap | shopIds[0]=store ID |

The order progress response was result=success, rsyncOpOrderPercentage=100, shopIdAndRsyncOpOrderResultMap containing 25 entries with percentage, gmtOpStart, gmtOpEnd, successCount, failCount, platformShopName and result. Product status was result=success, shopFullItemRsycingInfoMap keyed by the exact requested shop ID, with shopId, boolean isExistsRsyncQueue and string gmtRsyncItemEnd; verified read-only across all three marketplaces. Runtime projection returns only these reviewed fields. Raw provider responses, store names/IDs from capture, credentials and original JS are not committed.

## Safety and scope
- Five typed MCP tools, Super Admin only. Native writes require the full OAuth scope, an active read/write account, verified session identity, explicit dry run and identical one-time confirmation valid for five minutes. Product sync is one active store in the named platform; TikTok inactive stores blocked. Tracking requery requires one verified normal trace matching exact account/store/order/trace ID. Account-wide order sync is explicitly disclosed; no cancellation, dispatch, ERP or automatic job.
- Confirmation is consumed in a committed DB reservation (0012_native_dispatches) before dispatch. Identical token replay cannot dispatch twice even when outcome is unknown. Permission/session rechecked; no automatic retry or relogin for writes. Native order progress between 1 and 99 and product queue=true block another dispatch. A deliberate new preview after an uncertain result requires operator reconciliation via status/readback. Do not treat accepted as completed; write response is not tested against a real store; synthetic transport tests verify the request shape, explicit success, failure and uncertain-result handling.
- Remaining native modes: custom order date ranges, sync by order number, selected order/third-party warehouse orders, product all-store button, native tracking start/stop, exports and other listed pages. These are **not** inferred from similarly named endpoints. 111/133 pages with no verified runtime contract remain; six partial page rows extended (three product, two order, one tracking). No full page claimed complete based only on partial features.
