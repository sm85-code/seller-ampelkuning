# Native Shopee draft copy

UI source `chunk-03686a67.4ec3429f.js` observed 2026-12-24: copy dialog calls `POST /api/platform/shopee/move/collect_box/copyCollectBoxDetail` with `targetShopIds` and `collectBoxDetailIds`. Response includes `collectBoxCopyTaskId`, `failCount`, `successCount`, `totalCount`. Task acceptance is not completion.

`easyboss_native_copy_shopee_draft` checks two distinct domestic active stores and one source draft in the exact unpublished list for the source store; no publish call. Super Admin write scope, explicit acknowledgement and identical single-use confirmation. Other store types and platforms remain unavailable. No real mutation was used for verification; the observed account draft list was empty. Synthetic response contract and confirmation tests are required by the existing CI policy.
