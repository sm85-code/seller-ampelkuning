# Stage 1B implementation and test evidence

Baseline: 6447ebf7e2d11092142b2eb22a98d8b5326d9444 (stage 1A).
Source-only review: docs/architecture.md, docs/roadmap.md, docs/stage-1a-evidence.md,
all tracked backend files, and Gio /opt/ai-business-tools/src/abt/easyboss_login.py
(browser_login, EasyBossSession.reauthorize, test and read). No real environment,
credential store, password, cookie or token was read, used or committed.

## Implementation
- POST /api/auth/signup, /api/auth/login, /api/auth/logout; GET /api/auth/me.
- POST /api/accounts/requests.
- GET /api/admin/requests (status filter), /api/admin/users, /api/admin/accounts,
  /api/admin/audit-logs; POST /api/admin/requests/{id}/approve and /reject;
  PATCH /api/admin/accounts/{id}.
- GET and POST /api/staff; GET, PATCH and DELETE /api/staff/{id};
  POST /api/staff/{id}/reset-password.
- AES-256-GCM request, credential and session encryption with separate AAD contexts.
  No raw secrets in API response, audit or validation errors. Pending credentials
  nulled after approval or rejection. Secure opaque dashboard sessions, scrypt local
  credentials, explicit owner/account/store/menu/action authorization.
- Migration 0002_auth updates request status, profiles, staff scopes, account flags,
  cookie mirror, dashboard sessions and audit reference. Reversible upgrade/downgrade.
- RealLoginBroker follows source login URL, selectors, challenge detection, identity
  POST, result=success, and cookie-first/fresh-password separation. HTTP and JSON 429
  stop verification for one hour per login email in the process.

## Actual verification
Disposable Python 3.12 and PostgreSQL 18 containers on Gio, SQLite file databases,
unique test-only network, no production volume/port or service change.
Command: pytest -q --cov=seller --cov-fail-under=100 --cov-report=term-missing
with STAGE1A_TEST_DATABASE_URL pointing only to disposable PostgreSQL.
Result: **90 passed, 1 dependency deprecation warning; 100.00% statement coverage
(915/915)**. Test container and temporary PostgreSQL container/network removed.
Includes stage 1A regression suite, migration upgrade/downgrade on SQLite and PostgreSQL,
pending signup, successful/rejected upstream approval, rejection and audit cleanup,
multiple accounts, super-admin restrictions, staff isolation, granular scope and
session revocation, bootstrap and EasyBoss login, browser selector and challenge
mock tests, exact identity POST, identity mismatch, rate limit and error handling.
CI retains the 100% coverage gate and now runs both SQLite and PostgreSQL on push/PR.
GitHub Actions conclusion is to be verified from the resulting commit, not assumed here.

## Release limitations / explicit decisions
- No live login performed. The source proves the form and result=success, but not
  the real identity payload's accountId/email field layout. Unknown identity payload
  fails closed; a sanctioned live test or sanitized fixture is needed before release.
- A Super Admin can request their own EasyBoss account via the same approval queue,
  retaining their role. Bootstrap is a local scrypt login until an owned EasyBoss
  account is approved; any approved owned login email requires fresh upstream password.
- Store scope list applies independently to each explicitly granted account; null
  means all stores, empty means none. Store membership verification and business
  route enforcement will accompany reviewed bindings; no business endpoints yet.
- Staff deletion is soft deletion with password removal, grant cleanup and session
  revocation. Account toggle is local, not an upstream mutation.
- No MCP/OAuth implementation, frontend changes, production deploy, DNS changes,
  production container restart or real EasyBoss request. Compose remains isolated
  without outbound Internet; browser runtime image build/live egress and distributed
  rate limiting are staging release gates.
