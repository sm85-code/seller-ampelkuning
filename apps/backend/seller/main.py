import os
from contextlib import asynccontextmanager
from fastapi import FastAPI
from seller.auth import configure, install

@asynccontextmanager
async def lifespan(app):
    if os.getenv("DATABASE_URL") or os.getenv("SECRET_ENCRYPTION_KEY"):
        configure(app)
    yield

app = FastAPI(title="Seller Ampel Kuning", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
install(app)

@app.get("/health")
def health():
    return {"status": "ok"}
