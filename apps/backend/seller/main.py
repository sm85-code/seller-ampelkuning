import os
from contextlib import asynccontextmanager
from fastapi import FastAPI
from seller.auth import configure, install
from seller.dashboard import router as dashboard_router
from seller.erp_read_service import create_app as erp_read_app, load_scope

@asynccontextmanager
async def lifespan(app):
    if os.getenv("DATABASE_URL") or os.getenv("SECRET_ENCRYPTION_KEY"):
        configure(app)
    scope_file = os.getenv("SELLER_ERP_READ_SCOPE_FILE")
    mount = None
    if scope_file:
        if not hasattr(app.state, "engine") or not hasattr(app.state, "broker"):
            raise RuntimeError("ERP read service requires configured Seller")
        read_scope = load_scope(scope_file)
        internal_app = erp_read_app(app.state.engine, app.state.broker, read_scope)
        action_file = os.getenv("SELLER_ERP_ACTION_SCOPE_FILE")
        if action_file:
            from seller.erp_action_service import install as install_actions
            action_scope = load_scope(action_file)
            if action_scope.account_id != read_scope.account_id or action_scope.token_sha256 == read_scope.token_sha256 or not set(action_scope.shops) <= set(read_scope.shops):
                raise RuntimeError("Invalid ERP action scope")
            install_actions(internal_app, app.state.engine, app.state.broker, action_scope)
        app.mount("/api/internal/erp", internal_app)
        mount = app.router.routes[-1]
    try:
        yield
    finally:
        if mount is not None:
            app.router.routes.remove(mount)

app = FastAPI(title="Seller Ampel Kuning", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
install(app)
app.include_router(dashboard_router)
from seller.activity import router as activity_router
app.include_router(activity_router)
from seller.saas import router as saas_router
app.include_router(saas_router)
from seller.sync_api import router as sync_router
app.include_router(sync_router)
from seller.tracking_monitor import router as tracking_monitor_router
app.include_router(tracking_monitor_router)
from seller.product_catalog import router as product_catalog_router
app.include_router(product_catalog_router)
from seller.billing import router as billing_router
app.include_router(billing_router)
from seller.auto_order_api import router as auto_order_router
app.include_router(auto_order_router)

from seller.push_api import router as push_router
app.include_router(push_router)

@app.get("/health")
def health():
    return {"status": "ok"}
