# Stage 2B product actions (replacement for PR #4)

Base: 40383d2 (Stage 2A). Existing migrations 0001–0005 remain unchanged; 0006 adds durable product write intents and unique pending/unknown reservation per platform product.

- Product listing projects SKU IDs, names, stock, sale/original price; null sale price falls back to original price when making a snapshot.
- Detail resolves internal itemId + shopId through exact paginated search, then uses platformItemId + shopId for the platform detail endpoint.
- Product batch requests use qs form encoding. oldValue/newValue are JSON strings with complete batch objects; only the selected SKU and necessary aggregate fields are changed.
- Dry run defaults true. Real mutation requires enabled account, products/read and products/write scope where applicable, confirm=true, and a fresh intent bound to actor, account, SKU, session and before/after values. Durable intent is committed before sending; a repeated value is reconciled, not resent.
- A save must meet all success counters; reread SKU values before reporting applied. Ambiguous responses are reconciled without automatic write retry. Unknown/pending reservations block another write for the same product. Multi-warehouse Shopee/TikTok stock allocation without explicit location is held fail-closed.
- Dashboard provides SKU selection, preview and explicit confirmation. No deployment or real marketplace changes performed by this PR. The user's previously verified upstream no-change evidence informs the contract; changed-value production testing is reserved for Chika.
- Verification: synthetic HTTP fixtures and CI workflow are the evidence; CI status must be checked at the final head before merging. Do not interpret this document as live changed-value verification.

First PR #7 CI run: 228 passed, 1 skipped; frontend succeeded. Backend gate failed only on 98.63% coverage; follow-up negative-path tests target the missing lines. Final head CI must independently pass.

Second CI run: 239 passed, 1 skipped; product_actions.py coverage reached 100%, frontend succeeded. Overall backend gate was 99.96% (one missing line for non-object upstream JSON). The next commit supplies a valid synthetic cookie for that transport test and verifies lossless 19-digit product/SKU IDs. Historical repeated values are deliberately reconciled without re-sending, and unknown/pending claims block new writes until resolved. Final CI results are recorded on PR #7.
