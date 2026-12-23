# Native transfer and manual stock-in/out detail and actions
24 December 2026 WIB. Official EasyBoss UI with locally fulfilled synthetic rows. Requests were blocked before upstream. Confirmed exact POST forms:
- Transfer Delete / OK: /api/warehouse/allocate_storage_order/deleteAllocateStorageOrder, allocateStorageOrderId.
- Transfer Stock-Out / OK: /api/warehouse/allocate_storage_order/allocateOutStorage, allocateStorageOrderId.
- Manual Stock-In Delete / OK: /api/warehouse/goods_out_in/deleteInApplyOrder, goodsSkuWarehouseOutInApplyOrderId.
- Manual Stock-In / Confirm: /api/warehouse/goods_out_in/executeInApplyOrder, goodsSkuWarehouseOutInApplyOrderId,note.
- Manual Stock-Out Delete / OK: /api/warehouse/goods_out_in/deleteOutApplyOrder, goodsSkuWarehouseOutInApplyOrderId.
- Manual Stock-Out / Confirm: /api/warehouse/goods_out_in/executeOutApplyOrder, goodsSkuWarehouseOutInApplyOrderId,note.
UI bundles index-87c2920d.js and InOutManagement-1817f5ad.js render row detail directly from the list response, with nested SKU and cell arrays. No guessed detail endpoint. Transfer restricted to originStatus=wait_out_storage; in/out restricted to applyOrderStatus=pending_processing. Existing record, nonempty SKU/cell projection and positive integer quantities required, with a hash of the projected snapshot bound to a one-time confirmation. No empty application, raw URL, automatic execution, or ERP. Actual account lists empty; synthetic populated validation only. Creation, edit, transfer receiving, import/export and other actions held.
