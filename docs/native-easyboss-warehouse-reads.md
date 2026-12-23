# Native warehouse reads (24 December 2026 WIB)

Exact requests observed from actual EasyBoss Warehouse UI and read-only replay:
- /warehouse/setting: GET /api/warehouse/setting/getWarehouseList, no query. One internal warehouse; thirdWarehouseList and supplierWarehouseList empty. Only internal warehouse fields projected; contacts, address and account IDs excluded.
- /warehouse/shelf_management/shelf_cellList: GET /api/warehouse/setting/getWarehouseShelf, no query. Empty warehouseShelfList. Official UI bundle index-e68f2811.js identifies warehouseShelfId/shelfName. This is shelf reference only, not cell listing.
- /warehouse/third_warehouse/auth_list: GET /api/warehouse/third_warehouse/getThirdWarehouseProviderList, no query. 329 provider rows; response contains sensitive credential fields, deliberately excluded by an allowlist. Provider catalogue is not authorized-account listing.
- /warehouse/goods/index: POST /api/warehouse/goods/searchGoodsSkuList, page=1,pageSize=20,platformOuterSkuIdRp=ss,goodsMode=single,sortField=gmtCreate,sortType=desc. Empty goodsSkuList, total=0. Official UI bundle index-85857402.js identifies goodsSkuId and displayed SKU, name, status, stock and related columns. Populated synthetic rows tested; no live populated row claimed.
- Same UI: POST /api/warehouse/goods/getGoodsModeAndGoodsCountMap, identical filter fields without page/pageSize; success with integer counts for single/multi/bundle/all.
All requests account-bound and Super Admin only, no mutation, no export or credential exposure. Three formerly held page rows become partial; fully held pages 107/133. Warehouse stock changes, mapping, authorizations, multi/bundle listing and slot details remain held.
