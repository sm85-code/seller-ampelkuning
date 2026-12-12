# Seller Ampel Kuning

Stage 1A only. FastAPI foundation for a future seller PWA and a separate Super Admin EasyBoss MCP. No production deployment or DNS changes.

## Local development

From apps/backend, create an isolated Python 3.12 virtual environment, install `pip install -r requirements-dev.txt`, run `pytest -q`.
For a disposable database, set DATABASE_URL locally, then `alembic upgrade head`. Generate a 32-byte base64url key using a local secure generator; set SECRET_ENCRYPTION_KEY outside git. Run `uvicorn seller.main:app` from apps/backend. Only GET /health is exposed at this stage.

No live credentials, audit payloads or cookies are included. Do not use production database URLs in tests. Compose is isolated, has no published ports and is not invoked by CI. Form login contract and public tool bindings remain disabled pending evidence; see docs.
