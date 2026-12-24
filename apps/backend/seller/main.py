import os
from contextlib import asynccontextmanager
from fastapi import FastAPI
from seller.auth import configure, install
from seller.dashboard import router as dashboard_router

@asynccontextmanager
async def lifespan(app):
    if os.getenv("DATABASE_URL") or os.getenv("SECRET_ENCRYPTION_KEY"):
        configure(app)
    yield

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
