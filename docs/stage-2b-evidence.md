# Stage 2B — scoped product preview (fail closed)

Base: 98a22037928d8cd7a5b3a525cc3a7edc43e8f879. No deployment or live EasyBoss mutation. Existing migrations 0001–0005 unchanged; no migration needed because no new persistent data or write intent is introduced.

## Evidence and strict allowlist

- Read-only reference sm85-code/ai-business-tools, catalog/easyboss.json (blob 64bf76646f7605aaba2cc57efab096a92f0ef772): the only enabled sensitive EasyBoss writes are order operations. No price, stock, SKU or product mutation request/response contract is defined.
- Previous source adapter /opt/ai-ops/easyboss-mcp/server.py: eb_produk_list uses POST /api/platform/{platform}/item/item/searchItemList with platform-specific bindings and shop IDs; eb_stok_list uses warehouse goods search, not a product/SKU identity binding. eb_produk_edit, eb_produk_buat, eb_produk_salin and eb_stok_ubah delegate to _pending (preview only). No verified mutation payload, success schema, or platform/warehouse mapping.
- Only existing Stage 1C stores and product-list read bindings for Shopee, TikTok, Lazada are used. A complete shop list and exact itemId + shopId on the requested page are mandatory. Missing shopId, ambiguous itemId, cross-account/shop, unsupported platform, incomplete shop list all fail closed. Never substitute platformItemId for itemId.
- Full detail, SKU mapping, price/stock update (product, variant and warehouse), product information editing, product creation and copy remain unavailable for all platforms. No generic mutation URL/payload and no fake successful execution. A price/stock proposal is local only; even dry_run=false + confirm=true is denied. No SKU ID is accepted until a verified SKU identity field exists.
- REST POST /api/dashboard/product-actions/detail and /price-stock; MCP easyboss_product_get_detail and easyboss_product_update_price_stock. The latter advertises readOnlyHint=false and is hidden and rejected for legacy easyboss:read OAuth scope. This reserved tool offers dry-run preview only. Account write toggle and products/read + products/write staff grants, shop scope, identity and session are independently checked. Input IDs are strict strings with field names in schema and safe errors. REST 422 hides input values.
- Started audit commits before read HTTP; final audit ok/denied/failed. No unknown mutation outcome is possible because no mutation is sent. Per-account broker lock is bounded, DB transaction rolled back before upstream requests, read HTTP uses existing bounded mcp_read.xhr, and blocking work stays in synchronous FastAPI endpoints (worker threads) / MCP run_in_threadpool. No automatic mutation retry.
- Frontend preview only, no actionable confirmation button until a verified mutation exists; write-disabled accounts display Baca saja and the Super Admin notice. Service worker cache bumped to seller-shell-2b-v1. No production changes.

## Verification

CI retains unchanged backend SQLite + PostgreSQL TZ=UTC statement coverage gate of 100%, and frontend typecheck, Vitest, build. No live test or deployment in this stage. The remaining mutation and full SKU contracts require source/request-response evidence or a separately authorized isolated verification before enabling.
