# Commercial Stage 2 — EasyBoss synchronization

Owner constraints: GIO deployment only, independent of ERP, read-only refresh of EasyBoss data, no automatic order cancellation, no live order/product mutation in tests. Mobile order design and detail/shipping/price/stock write guards stay unchanged. Drop-off default except Lazada remains Stage 3.

## Verified upstream contracts (2026-12-23, authenticated production EasyBoss account, read only)
- Shopee stores 9, orders 1,210, active products 674, offline products 2,344.
- TikTok stores 14, orders 2,381, active products 2,797, offline products 0.
- Lazada stores 2, orders 30, active products 91, offline products 192.
- For each nonempty paginated collection above 50 rows, consecutive pages 1 and 2 used size 50, returned the same total, and had zero overlapping IDs. Empty/last pages were also observed. Numbers are observations, not permanent limits.
- Native UI `/order/logistics_tracking` -> `Lihat Jalur`. POST `/api/order/logistics_trace/searchLogisticsTrace` with pageSize, page, status normal/pause, sortField gmtReadyToShip, sortType desc, appPackageNosRp/platformOrderSnsRp/logisticsKeywordRp eq. Exact search field platformOrderSns tested against a real order; singular platformOrderSn is NOT an effective filter. Normal total 1297, pages 1–2 each 50 and zero overlaps; pause total 48, page 2 empty. Nested package, order and shop IDs match. Raw shop object contains sensitive fields; never persist it.
- POST `/api/order/logistics_trace/getTraceInfo` with indexed opOrderPackageLogisticsTraceIds selected only from exact authenticated order + shop listing. Response `traceInfoMap`, errors empty, nested `traceInfo.appTrackList` with updateTime (epoch seconds), description, title, platformLogisticsStatus. Actual route events verified in both normal and paused tracking; no `Mencari Ulang` action invoked. No carrier ETA inferred from transit descriptions.
- Direct actual read-only calls prove request/response and pagination contracts, not marketplace mutation contracts.

## Runtime
- Migration 0010: one durable slot per account/dataset, bounded full snapshots with account isolation, duplicate/total consistency checks, page/size caps (100 pages x 50; 16 MiB projected JSON), lease fencing and bounded retry. Failed/partial refresh retains prior complete snapshot; no fabricated empty results.
- Default schedules (minutes): stores 30; all orders 30; waitProcess 5; products 60; tracking normal 30/pause 180. Super Admin can change 5–1440 or disable. Manual refresh is deduplicated. Automatic schedules initialized only for eligible accounts. No native marketplace refresh mutation is called.
- Existing Dashboard and lists may use exact complete fresh snapshots (15 minutes orders, 30 minutes stores/products); unsupported filters, restricted staff, stale/error/missing snapshots and explicit reload fall back to the verified live read. Detail and all write previews remain live. Overview cache uses exact waitProcess totals and a separate live identity check. Buyer notes already shown in list cards are preserved; recipient detail/raw upstream/credentials excluded.
- MCP: easyboss_sync_orders, easyboss_sync_products, easyboss_sync_status, easyboss_list_tracking, easyboss_get_tracking. Queue tools refresh Seller's local database from EasyBoss, not native marketplace-to-EasyBoss actions. Queue tools require Super Admin and read_write OAuth scope. Native EasyBoss upstream synchronization and re-query actions are separate, not silently executed.
- Worker uses the same isolated backend image and private/egress networks, no external ports, health heartbeat, and starts after backend migration.
- Limits: upstream modified-since/cursor contract not verified, so full bounded reconciliation is used instead of pretending to have incremental upstream reads. Large datasets exceeding caps or changing during pagination remain live-read fallback; no incorrect snapshot is promoted. Full native marketplace-to-EasyBoss refresh is not enabled until its write contracts and side effects can be verified.

## Post-deploy edge-case correction
Live verification also observed a waiting package with HTTP 200, result success, exact matching trace/shop/package IDs, no errors, and explicit `traceInfo: null`. Treat that as an unavailable timeline (`timeline_available: false`, empty events), not fabricated tracking or HTTP 503. A missing key or malformed response still fails closed. No tracking refresh mutation was invoked.
