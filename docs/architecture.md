# Approved architecture — stage 1A
Owner's latest instruction supersedes the original Node/private-repo proposal.
- Public monorepo, FastAPI Python, isolated PostgreSQL database and role, no Business Tools dependencies or shared credentials.
- Future ingress: seller.ampelkuning.com (PWA/control plane) and easyboss-mcp.ampelkuning.com (MCP only). Neither is configured now.
- Dashboard login uses EasyBoss email/password. A cookie verifies session ownership, NOT a newly supplied password. Future dashboard authentication must verify fresh credentials through a reviewed login adapter. Never authenticate a password from a cookie alone.
- Signup and subsequent account additions create pending account_requests. Only Super Admin may accept/reject; acceptance requires successful automatic upstream identity/login verification, transactionally binding the approved owner and account. Rejection must not activate a connection. No HTTP approval/login routes in 1A.
- Roles: Super Admin, Admin Akun (owned accounts), Sub-akun Staf (explicit account permissions). Only Super Admin is eligible for MCP OAuth; actual OAuth protocol and enforcement at ingress are later stages. No MCP endpoint in 1A.
- Account/session identity is explicit; per-account lock, encrypted account-bound credentials and cookies, no shared cookie jar, mismatch quarantined. Secrets are never logged or returned by HTTP routes. OAuth token storage is hashes only.
- Audit source: 133 page dispositions, 351 observed XHR (203 GET, 148 POST); six additional blocked requests. Observations do not establish safe replay. Only identity GET is a provisional internal binding for mocked tests; all business XHR remain disabled until reviewed, typed bindings and side-effect tests. No raw audit artifacts in public git.
- Login form fallback uses an injectable reviewed adapter; no endpoint, selector or body is guessed. Adapter defaults disabled, must stop on CAPTCHA/MFA, be constrained to verified EasyBoss origin and verify returned identity. Cookie-first can only validate an existing session. Live login and wire contract are not verified in 1A.
- Egress uses fixed HTTPS origin/path, no redirects, no proxy environment, bounded response, exact allowlist, no arbitrary headers/body/query, no mutation. No live requests in tests.
- No deployment, DNS, production container or database changes. Production ingress, OAuth, rate limiting, DNS/IP-level egress controls, vault rotation and live testing are later release gates.

## Source provenance (SHA-256; originals not committed)
- Specification: 1ccca4bbc6154ec22685b1ff03887867a07f19069efce3615d63fe20b7bbf160
- Build plan: 215f58eb1fa16db2ec46817cc30841e23e135d6bb5cb3666f083116d44a26cd1
- XHR inventory: 12990c545c2eb92c9465a87bf840aa189df267dbdbe05027606e3ef935091237
