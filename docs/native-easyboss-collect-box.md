# Collect Box native listing (24 December 2026 WIB)

- Actual EasyBoss UI: /common_collect_box/index, tabs All, Not Uploaded, Uploaded, Failed.
- Observed request: POST /api/move/common_collect_box/searchDetailList; form pageNo=1, pageSize=20, filter[tabPaneName]=all/noClaimed/claimed/collectFail, filter[sortType]=desc. All four exact requests read-only replay verified; page 2 noClaimed also verified.
- Actual response for every tested tab: result=success, detailList=[], total=0. The only active account had no items. No real collection, upload, claim, product or store change was made.
- Official UI bundle index-6d26dd99.js uses commonCollectBoxDetailId as the row key, and renders title/sourceItemId/source/price/minSkuPrice/maxSkuPrice/salePrice/minSkuSalePrice/maxSkuSalePrice/currency/stock/status/gmtCreate. These fields are allowlisted; populated rows are tested with synthetic fixtures, not claimed as populated live response evidence. Operator, notes, URLs, raw responses and credentials are excluded. Unknown/duplicate IDs and inconsistent pagination are rejected.
- Tool easyboss_list_collect_box_items is account-bound and Super Admin only. Existing easyboss_list_collect_box remains source listing. No new mutations. Detail, scrape, claim, upload and delete contracts remain held. The page was already partially supported; fully held page count remains 111.
