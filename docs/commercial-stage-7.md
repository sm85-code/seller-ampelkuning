# Tahap 7 — QA dan kesiapan operasional komunitas
Base produksi PR #31: 284d0fb9e9e3834bdaefe428fb5f4225546d7487.

## Release matrix
- Tahap 1: PR #24 fondasi SaaS, akun EasyBoss dengan persetujuan SA, trial default 14 hari, paket, hak akses dan isolasi.
- Tahap 2: PR #26/#27 antrean/scheduler snapshot akun dan toko, pemulihan sesi, pelacakan. Refresh lokal bukan sinkronisasi upstream yang mengubah data.
- Tahap 3: PR #28 pengiriman default drop-off kecuali Lazada; tanpa auto-cancel; label PDF dan Lacak Pengiriman pada fase shipping/partially_shipping/awaiting_receipt.
- Tahap 4: PR #29 katalog, produk, harga/stok/atribut, detail, freshness dan invalidasi.
- Tahap 5: PR #30 invoice dan verifikasi manual SA, tanpa gateway; status pembayaran tidak mengubah masa aktif kecuali diterapkan secara eksplisit.
- Tahap 6: PR #31 parity desktop/mobile, 15 halaman live, 5 viewport order, 70 frontend tests; desain order mobile dipertahankan.
- Tahap 7: audit isolasi, coverage kontrak MCP, backup/restore, smoke, performance sampling, operasional dan runbook; release gate CI 100% backend SQLite/PostgreSQL, frontend build/tests, backup dan live verification.

## Security and capability gates
Account admin sees own-account audits or account-less audits of own staff, never another tenant's order/product history just because a staff member has a cross-account grant. Staff audit store access follows current grants. Tests simulate cross-account and revoked-store cases. MCP is SA-only, legacy read scope excludes all write/queue tools. Added typed local refresh of stores and tracking (same scheduler, no upstream mutation) and inventory tool. No ERP integration, no automatic cancellation, no unverified raw API calls.
- [Page inventory](easyboss-capability-inventory.md): 133 dispositions and historical proposed operations, with per-page implemented/held classification. UI observation is not wire contract or grant to replay. 351 XHR observed does not mean 351 verified bindings.
- 14/14 curated read bindings were exercised live against EasyBoss on an isolated restored database, 24 December 2026 WIB. Results: tracking, stores, orders, order_counts, order_detail, products for three platforms, reports, Collect Box sources/quota/month, Lazada Choice count, third-party warehouse unauthorized count; all returned valid projected responses (419–894 ms single samples). Zero order/product write intents. These are sampled reads, not load-test or SLA measurements.
- Native EasyBoss operations are **not** complete MCP parity. See the updated per-page inventory and MCP directory for implemented bounded operations. Unrestricted warehouse/purchase/marketing operations, other marketplace authorization, unsupported sync modes, advanced editing and other held functions need separate verified contracts. Keep them unavailable. No automatic cancellation even if a native feature exists.
- Confirmed mutation paths are covered with synthetic HTTP transport and CI. No actual marketplace product/order changes are used for verification.

## Backup and continuity
Production stays on GIO, seller.ampelkuning.com, easyboss-mcp.ampelkuning.com. Existing cron /etc/cron.d/sm85-db-production-extra runs 02:30 WIB daily for Seller and Twibbon; /etc/cron.d/sm85-db-restore-check runs Sundays 04:30 WIB. Log 23 Dec: backup succeeded, prior Sunday 20 Dec restore succeeded. Do not create duplicate schedules. Latest release rehearsal restored a custom-format PostgreSQL backup into isolated postgres:18, migration 0011, 17 complete snapshot slots, zero initial billing and write intents. Restore checked with pg_restore --exit-on-error. Local backups do not establish offsite disaster recovery. Keep encrypted config/key backups and Docker/Compose configuration separately; never commit .env or credentials. Offsite backup/failover to Hostinger is outside this rollout.

## Community operations
1. SA approves EasyBoss signup after identity check. Set read/write rights and store/menu permissions for staff. Do not grant MCP to a customer. Trial is once per customer; existing legacy customers are retained.
2. Set tariff/payment instructions in Billing, issue invoice for agreed period and verify paid/unpaid manually. No fictitious tariff or bank account is seeded. Apply paid invoice to service explicitly if intended; reversals do not silently revoke a service. Use Pelanggan & Layanan for grace, suspend or manual adjustment.
3. Check Sync menu for stale/failed datasets; manually queue read-only local refresh if eligible. Do not repeat uncertain write operations; use audit/readback to reconcile. For shipment choose drop-off if offered, Lazada follows native contract, pickup explicit if no drop-off.
4. Check six container health states, public /api/health and MCP /health, database revision, snapshot freshness, and audit logs. Failed release: restore previous image tags and runtime; avoid destructive downgrade after real billing data. Back up before any merge/deploy. Restore into isolated database before restoring production; require owner authorization for replacing production data.
5. PWA shell does not cache API/OAuth/MCP. Keep browser session secure; use logout, restrict access, rotate credentials per operational procedure. Actual customer acceptance, peak concurrency capacity, long-term recovery and full native EasyBoss parity are separate limits; do not market unverified capabilities.

## Langkah 3 follow-up — bounded native capabilities

PR #99–#106 extend manual/retail orders, scan inspection and warehouse returns, SKU matching, TikTok/Lazada draft editors, marketing campaign lifecycle, aftersales bookkeeping and shelf inventory/transfer. Retail creation explicitly disables native automation and ticket printing. These tools retain Super Admin authorization, typed input, verified ownership/state, dry run and one-time confirmation. The three paid Hot Sale features remain excluded. No automatic cancellation or ERP connection.

Shelf inventory empty-state: native POST with an explicit null goodsSkuList and total is normalized only when both slot counters are zero and an independent warehouse-scoped inventory POST confirms an empty list and zero total. GET is not a verified pagination alternative; its default rows must not be used. Nonempty and ambiguous responses retain strict identity and pagination guards.

Empty upstream inventories, drafts and returns are not populated with fictitious transactions. CI uses isolated fixtures; successful reads and mocked write contracts are not evidence of a completed real transaction. The per-page inventory continues to identify operations without verified contracts; do not claim full native parity.
