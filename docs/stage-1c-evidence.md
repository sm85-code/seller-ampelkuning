# Stage 1C — implementation and verification evidence

Base: a77bc9652fe2c6f7ddc616e650ae2de1630d90a5 (stage 1B).
Status: offline test gate PASS; full Collect Box item/detail contracts and live ChatGPT/EasyBoss verification remain release gates.

## Inputs and scope
Reviewed the architecture, roadmap, prior stage evidence, backend structure and relevant implementation/test code; source-only OAuth and MCP transport patterns in /opt/abt-gateway/app, and read request construction in /opt/ai-ops/easyboss-mcp/server.py. No production credentials, cookies, tokens, environment files or credential stores were accessed. No live EasyBoss calls.
- XHR inventory SHA-256: 12990c545c2eb92c9465a87bf840aa189df267dbdbe05027606e3ef935091237 (351 observed routes; 203 GET, 148 POST).
- Build plan SHA-256: 215f58eb1fa16db2ec46817cc30841e23e135d6bb5cb3666f083116d44a26cd1.
- Public repository contains curated bindings only, not raw capture data.

## OAuth and MCP
Separate ASGI entrypoint seller.mcp_main:app, intended exclusively for https://easyboss-mcp.ampelkuning.com (no production ingress configured). Launch at staging with access logging disabled.
- GET /.well-known/oauth-protected-resource and /.well-known/oauth-protected-resource/mcp
- GET /.well-known/oauth-authorization-server
- POST /oauth/register; GET and POST /oauth/authorize; POST /oauth/token; POST /oauth/revoke
- POST /mcp; authenticated GET and DELETE /mcp return 405 for stateless transport (no SSE/session).
- Public DCR client, exact registered ChatGPT redirect URI, resource binding, S256 PKCE, Indonesian consent, local active Super Admin credential verification, one-time authorization code, hashed opaque tokens, refresh rotation and family revocation. Non-Super Admin consent/valid-token access is denied; invalid/expired tokens return 401 with resource metadata challenge.
- Stateless JSON-RPC initialize, initialized notification, ping, tools/list and tools/call; negotiated legacy protocol versions 2025-11-25, 2025-06-18, 2025-03-26. Real client interoperability is not established by these tests.

## Tool directory
- easyboss_list_accounts
- easyboss_account_status
- easyboss_catalog_search
- easyboss_catalog_get
- easyboss_list_stores
- easyboss_list_orders
- easyboss_get_order_detail
- easyboss_list_products
- easyboss_get_product_detail
- easyboss_list_collect_box
- easyboss_get_reports
- easyboss_readonly_xhr_query

12 binding IDs cover 11 unique observed XHR routes; 340 observed routes are not executable. The search/get directory describes the curated subset, not all 351 routes. No unknown POST body is inferred from an endpoint name. Order detail is a safe exact-order-number list projection; product detail is exact ID in a selected result page, not a dedicated full-detail endpoint. Collect Box exposes source listing, quota and monthly usage via reviewed GET bindings, not individual collected-item listing. Full detail and item listing need wire-contract evidence. Multi-account tasks require separate explicit account calls; no shared sessions or implicit aggregation.

Account identity is verified before each upstream data call, with account-bound encrypted cookies, isolated HTTP client, fixed origin, exact method/path and typed parameters. Redirects, non-EasyBoss hosts, arbitrary body/headers, mutation and unknown routes are denied. Output is projected; account health and effective read/write flags do not disclose credentials. Audit records only operation/outcome/actor/account, not request arguments or raw upstream responses. The existing stage 1A guard remains intact.

## Actual verification
Isolated Gio disposable test containers/network, PostgreSQL 18.7 and SQLite. No production container, database, DNS, deployment or frontend changes.
Command: pytest -q --cov=seller --cov-fail-under=100 --cov-report=term-missing
Result: 117 passed, 1 dependency deprecation warning, 144.66 seconds; statement coverage 100.00% (1485/1485).
- Existing stage 1A/1B regression tests included.
- Migration 0003_mcp upgrade/downgrade exercised using both database engines.
- OAuth discovery, DCR, consent, PKCE, replay, refresh, revoke, invalid/expired token, RBAC and role demotion.
- MCP initialize/list/call for all 12 tools, mocked upstream and account isolation including swapped ciphertext.
- Exact allowlist, rejection of mutation/unknown/external URLs and redirects; synthetic sensitive-value and audit checks.
- git diff --check passed; disposable test containers and network removed.

GitHub Actions status must be verified on the resulting commit/PR; local results are not CI results.

## Remaining release gates
Live EasyBoss identity and read-contract verification, full Collect Box item listing and complete detail contracts, real ChatGPT OAuth/MCP integration, production ingress/TLS, distributed abuse controls and network egress hardening. No write endpoint, frontend 1D work or production deployment is included.
