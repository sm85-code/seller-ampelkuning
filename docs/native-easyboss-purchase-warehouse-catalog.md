# Native purchase and warehouse catalogue
24 December 2026 WIB. Captured exact default UI reads with unverified requests blocked, then replayed read-only with account identity. Nine list contracts returned empty live results. Counts/configuration/statistics returned structured values. The slot list contained one real row and the warehouse ID was scoped through the verified internal warehouse list. No mutation, entitlement change or ERP integration.

- Purchase suggestions: default normal/outOfStock list, config and running status.
- Purchase orders: all list, main and draft counts; modification list/counts; suppliers (no contact/account data).
- Warehouse inventory: list, totals and safety warning; self stock-sync rules and source counts.
- Goods barcode template list; third-party replenishment orders, suggestions/config/running; authorized provider list with nested warehouse projection, without credentials or contact information.
- Internal warehouse shelf-cell list/counts: one warehouse per typed request, exact ID membership and row identity checks.
- Default UI filters and methods are in warehouse_catalog_extra.py. No arbitrary raw URL or body. Empty live rows use bounded UI-derived projections, with synthetic populated tests.
- UI bundles: index-f911dc1e.js, index-621ba995.js, index-0672e5d8.js, index-86104d11.js, index-67cfe3cd.js, index-5d303b3d.js, index-83a70856.js, index-78ea5c22.js, index-c26d0a57.js, index-73bedce1.js, index-07dbe146.js. The shelf cell schema was verified from a live populated response.
- Ten previously Held pages become partial, not fully complete. Other filters, creation/approval, receipt, imports/exports, detailed nested records and mutations remain Held.
- Source Distribution displayed Enable Distribution, not a paid-package notice; enabling it was not attempted. Authorized third-party warehouse list returned empty; do not create authorization or subscribe during audit.
