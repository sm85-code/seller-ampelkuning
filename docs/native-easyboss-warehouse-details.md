# Warehouse transaction details and actions
24 December 2026 WIB. Official UI with locally fulfilled synthetic rows; all unverified network requests aborted. No business write dispatched.
- Packaging Log: GET /api/warehouse/packaging/searchPackagingStockLog, pageSize=20,page=1,packagingId.
- Batch Change Log: POST /api/warehouse/goods_sku_warehouse_batch_log/searchGoodsSkuWarehouseBatchLogPage, pageSize=20,page=1,gmtField=gmtCreate,bizNoListRp=ss,goodsSkuWarehouseBatchStorageId.
- Stocktake Edit opens detail: POST /api/warehouse/warehouse_take_stock/getTaskDetail, warehouseTakeStockTaskId.
- Batch Adjust Inventory / Confirm: POST /api/warehouse/goods_sku_warehouse_batch_storage/updateGoodsSkuWarehouseBatchStorage, goodsSkuWarehouseBatchStorageId,newStockNum,note.
- Stocktake Start / OK: POST /api/warehouse/warehouse_take_stock/startTakeTask, warehouseTakeStockTaskId. UI warning: counted goods inventory will be locked, stock-out/adjustment/manual stock-in/out restricted. Explicit acknowledgement required.
- Stocktake Delete / OK: POST /api/warehouse/warehouse_take_stock/batchDeleteTask, warehouseTakeStockTaskIds[0].
Official UI bundles index-18abe927.js,index-15e14d95.js,index-59d9edcd.js support response projections. No populated live item in account. All actions single target, fresh verified list membership, exact snapshot, one-time confirmation. Batch adjustment limited to non-defective and unlocked batches. Stocktake limited to waiting status. Live verification absent-target denial only. Remaining transfers, inbound/outbound, return detail and mutations held pending exact contracts. No ERP.
