# Native warehouse packaging actions
Evidence captured 24 December 2026 WIB from official /warehouse/packaging (index-18abe927.js). Read list locally fulfilled with a synthetic packaging row; real mutation requests aborted before network. Exact form captures:
- Add New Packaging Material / Confirm: POST /api/warehouse/packaging/addPackaging, packagingId="" and name, price, length, width, height, weight, remark.
- Edit / Confirm: POST /api/warehouse/packaging/savePackaging, same fields with existing packagingId.
- Set Inventory / Adjust by Fixed Value / Confirm: POST /api/warehouse/packaging/setPackagingStock, mode=fixed, stockNum, addStockNum=0, subStockNum=0, remark, packagingId.
- Delete / OK: POST /api/warehouse/packaging/deletePackaging, packagingIds[0]. UI warning: "The packaging material referenced by the product will also be deleted synchronously." Requires explicit acknowledgement in the MCP request, in addition to dry run and one-time identical confirmation.
- Name search: GET /api/warehouse/packaging/searchPackagingList, pageSize=20,page=1,packagingCodesRp=ss,name. Used to reject duplicate or incomplete searches before add.
Only bounded integer nonnegative price/dimensions/weight/stock supported. Existing item identity and scalar snapshot rechecked; no raw endpoint. No live write; no populated live list. Synthetic success/failure and one-time intent tests; actual accepted result is not completion verified. Relative inventory adjustment, logs and other warehouse mutations remain held.
