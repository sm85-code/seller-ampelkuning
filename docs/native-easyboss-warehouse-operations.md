# Native warehouse operations, read-only

Evidence: 24 December 2026 WIB. Authenticated official EasyBoss UI navigation captured the exact list/count request contracts. Each was replayed read-only with verified account identity and returned success. All eight lists were empty live; populated row schema evidence is limited to visible fields in the official UI JavaScript bundles, with synthetic tests. No actual warehouse mutations were sent.

| Page | Binding | UI bundle |
| --- | --- | --- |
| /warehouse/logs | warehouse_receive_records | index-d1b7ab90.js |
| /warehouse/in_out_management/in | warehouse_stock_in | InOutManagement-1817f5ad.js |
| /warehouse/in_out_management/out | warehouse_stock_out | InOutManagement-1817f5ad.js |
| /warehouse/transfer | warehouse_transfers, warehouse_transfer_counts | index-87c2920d.js |
| /warehouse/warehouse_take_stock | warehouse_stocktakes (waiting), warehouse_stocktake_counts | index-59d9edcd.js |
| /warehouse/batch_storage | warehouse_batches | index-15e14d95.js |
| /warehouse/packaging | warehouse_packaging | index-18abe927.js |
| /warehouse/return_goods/index | warehouse_returns, warehouse_return_counts | index-682d5e1d.js |

Exact methods, paths, fields and default UI filters are in warehouse_operations.py. Only pagination is user-selectable. Nested line items, detailed records, other status filters, exports and every mutation remain held. Native inventory counts are not ERP integration. Super Admin and account-bound session only; no raw URLs or credentials.
