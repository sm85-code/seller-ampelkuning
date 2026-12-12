# Stage 1E evidence — 12 December 2026

Status: PARTIAL / NOT DEPLOYED. Do not treat this document as a production release sign-off.

## Read-only preflight
- Stage 1D baseline main: 2a8406787a2919c1f04cd98ae2c3f3dabdcdc0a8; CI success.
- Gio had 20 running containers (19 with healthy status; app-diniyah running without reported health status), 60 GB free disk, approximately 4.7 GB available RAM.
- Existing ingress is Dockerized Caddy (ai-ops-caddy-1), ports 80/443; host Caddy, Nginx and cloudflared services inactive. ERP dashboard DNS points to Cloudflare Pages; gateway and gio-mcp DNS point directly to Gio; existing routes left intact.
- Neither target hostname had a DNS record. Ports 8781 and 8782 were unoccupied.
- Existing container IDs and running/health states matched before and after the audit/build attempt; no production containers or databases were restarted, reconfigured or modified. No DNS changes.

## Repository and host work
- a83e15644592c6134c7066f30954c9b5ce8f699b: dedicated production Compose, frontend multi-stage Dockerfile, Nginx SPA and same-origin API proxy, frontend build-context exclusions. CI success.
- 0aee09fb5167225841ab7d157def8d9ae3a6a524: pin Python base to Debian Bookworm after Gio build failed on Playwright system dependencies (ttf-unifont and ttf-ubuntu-font-family unavailable). CI success. Retry completed successfully (exit code 0); backend image 2.17 GB, frontend image 103 MB.
- Repository cloned to /opt/seller-ampelkuning, checked out at 0aee09f. Build job job-20261212-062032-c18d7b.
- Production Compose syntax validated with synthetic placeholder values, without starting services. Dedicated DB volume, private and separate egress/ingress networks; restart policy unless-stopped and four service healthchecks configured. API/MCP application access logs disabled.
- Secure provisioning/startup command was blocked by the tool's safety checks. No production environment file was created, no database initialized and no bootstrap account created. No real secret values emitted or committed. A supported secure provisioning path is required before starting the stack.

## Follow-up verification
- Build job job-20261212-062032-c18d7b completed with exit code 0. Offline smoke test using isolated disposable containers (`--network none`) successfully imported both backend ASGI entrypoints and confirmed nonempty frontend HTML, manifest, service worker, favicon, logo and PWA icons.
- CI for b3f62c82542a7f59e81ee1cb04096009ba2f6bd7 and both preceding Stage 1E code commits reported success.
- A directly authorized retry of local secret generation with restrictive file permissions was again blocked by the tool safety checks; `.env` remains absent. The supported managed-app environment tool uses a different deployment directory and does not satisfy the isolated stack requirement. No alternative credential handling or bypass was attempted.
- Latest inspection: 20 existing containers running, zero Seller stack containers; both target HTTPS requests returned curl status 000. No DNS or shared proxy changes.

## HTTPS and E2E
- seller.ampelkuning.com and easyboss-mcp.ampelkuning.com: unresolved / curl HTTP 000. No TLS or routing established.
- Dashboard, static assets, health endpoints, OAuth discovery, DCR, PKCE, initialize, tools/list, non-admin rejection, revocation and upstream EasyBoss read-only verification are NOT live-verified.
- Next gates: secure local provisioning; isolated migration/startup; verify four healthy containers; dedicated ingress/DNS without restarting existing services; live tests and cleanup of test OAuth state; owner connects actual EasyBoss account and validates read-only data; connect ChatGPT connector only after release gates pass.
- Any shared Caddy routing change requires respecting the no-touch constraint; prefer an independent ingress if no shared configuration reload is permitted.
