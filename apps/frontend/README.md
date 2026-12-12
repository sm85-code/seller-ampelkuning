# Seller Ampel Kuning — PWA
Node 22: npm ci; npm run typecheck; npm test; npm run build.
Production build in dist. Serve static files with SPA fallback and proxy /api/* to seller.main:app on the same HTTPS origin. Do not proxy MCP here.
Local Vite proxy uses 127.0.0.1:8000; configure backend SELLER_BASE_URL to the development origin and use HTTPS for Secure cookies. Do not use real accounts in tests.
No offline account data or credentials are stored. Notification permission only; push subscription/delivery is not implemented. No deployment in 1D.
