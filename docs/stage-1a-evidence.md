# Stage 1A test evidence

Gio disposable Python 3.12 containers; no production containers restarted or edited, no DNS or deployment changes.
- SQLite suite: 45 passed; 100% statement coverage of seller package.
- Combined SQLite and disposable PostgreSQL 18 suite: 51 passed, 1 dependency deprecation warning, 100% statement coverage (345/345), pytest coverage gate 100 passed.
- Alembic upgrade/downgrade on both databases, schema and constraints, cross-account cookie/credential isolation, role policy, session persistence and quarantine, read guard, error redaction, mock cookie-first and form fallback, health endpoint.
- Compose config validation passed. No production services started. Ephemeral PostgreSQL test container and network removed.
- No live upstream test: login form contract is absent from source evidence, default form adapter disabled. No business XHR bindings exposed; only internal identity binding. OAuth transport, approval API, PWA implementation and production controls are deferred.
