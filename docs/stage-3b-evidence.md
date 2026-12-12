# Stage 3B — dashboard status and UI/UX

Base: main `42cd345`. No migration, OAuth, write-intent or production deployment changes.

## Read-only upstream evidence

The active account's existing EasyBoss connector returned complete store lists on 12 Dec 2026: Shopee 9, TikTok 14, Lazada 2; all 25 had `status=normal`. The order endpoint's `waitProcess` totals were 6/0/0. A second read-only probe used the existing identity-verified broker and emitted only aggregate status tuples (no order/customer IDs, raw cookies, credentials or response bodies). Observed lifecycle/workflow examples:

| Marketplace | EasyBoss tab | platformOrderStatus | platformPackageStatus | appPackageOperateStatus | Dashboard |
| --- | --- | --- | --- | --- | --- |
| Shopee | waitProcess | PROCESSED | LOGISTICS_REQUEST_CREATED | wait_audit | Perlu diproses |
| Shopee | waitReceiverConfirm | SHIPPED | LOGISTICS_PICKUP_DONE | ship_success | Sedang dikirim |
| Shopee | waitReceiverConfirm | TO_CONFIRM_RECEIVE | LOGISTICS_DELIVERY_DONE | ship_success | Sedang dikirim |
| Shopee | finished | COMPLETED | LOGISTICS_DELIVERY_DONE | ship_success | Selesai |
| Shopee | closed | CANCELLED | LOGISTICS_INVALID | ship_fail | Dibatalkan |
| Shopee | closed | TO_RETURN | LOGISTICS_DELIVERY_DONE | ship_success | Retur |
| TikTok | waitShip | AWAITING_COLLECTION | PROCESSING | wait_ship | Siap dikirim |
| TikTok | waitReceiverConfirm | IN_TRANSIT | FULFILLING | ship_success | Sedang dikirim |
| TikTok | finished | DELIVERED / COMPLETED | COMPLETED | ship_success | Selesai |
| TikTok | closed | CANCELLED | CANCELLED | ship_fail / ship_success | Dibatalkan |
| Lazada | finished | confirmed | confirmed | ship_success | Selesai |
| Lazada | closed | canceled | canceled | ship_fail | Dibatalkan |
| Lazada | closed | shipped_back_success | shipped_back_success | ship_success | Retur |

Unpaid and other lifecycle variants have synthetic regression fixtures; no unpaid sample was observed in the read-only probe. An unknown raw lifecycle on the all/closed tab is not guessed from an ambiguous internal workflow status. Raw status fields remain available in details; the shared read projection is additive and uses the existing field sanitization. The backend's shipping eligibility and write guards are unchanged. Restricted-store grants retain the existing no-cross-store-total policy; unavailable/unknown aggregate metrics remain null, not an invented zero.

The overview uses the upstream `waitProcess` total rather than counting the first returned page. Rupiah rendering covers numeric and numeric-string amounts, reports including profit, SKU rows, price input/preview and recorded changes; request payloads remain numeric. Logout uses the existing cookie-auth endpoint. UI changes use existing components, CSS variables, inline line icons, responsive tables/cards and accessible focus/reduced-motion styles.
