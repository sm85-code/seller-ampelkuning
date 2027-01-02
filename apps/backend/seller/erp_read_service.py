"""Scoped read-only ERP service. Mounted only by explicit deployment configuration.

No generic action, account selection, cookie/SaaS auth or upstream URL.
"""
import json
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from seller.easyboss import Denied, BrokerError, RateLimited
from seller.erp_read_contract import Binding, Scope, account, export_snapshot
from seller.models import VerifiedStoreDirectory
from seller.mcp_read import run_account


def load_scope(path):
    # Trusted deployment file, not a client-supplied path. Reject oversized
    # or malformed configuration rather than enabling a broad service.
    try:
        with Path(path).open(encoding="utf-8") as file:
            raw = file.read(65537)
        if len(raw) > 65536:
            raise ValueError("scope too large")
        data = json.loads(raw)
        if set(data) != {"account_id", "token_sha256", "shops"}:
            raise ValueError("scope keys")
        return Scope(data["account_id"], data["token_sha256"], tuple(Binding(**x) for x in data["shops"]))
    except (OSError, ValueError, TypeError, KeyError, BrokerError):
        raise RuntimeError("Invalid ERP read service configuration") from None


def create_app(engine, broker, scope):
    app = FastAPI(title="Seller ERP Internal Read", docs_url=None, redoc_url=None, openapi_url=None)

    def authenticate(value):
        try:
            scope.authenticate(value)
        except Denied:
            raise HTTPException(401, "service_unauthorized") from None

    def fail(exc):
        if isinstance(exc, RateLimited):
            raise HTTPException(429, "upstream_rate_limited", headers={"Retry-After": str(exc.retry_after)}) from None
        if isinstance(exc, Denied):
            raise HTTPException(403, "service_scope_denied") from None
        raise HTTPException(503, "source_unavailable_or_unverified") from None

    @app.get("/v1/snapshot")
    def snapshot(authorization: str | None = Header(default=None)):
        authenticate(authorization)
        with Session(engine) as db:
            try:
                data = export_snapshot(db, scope, lambda platform: run_account(
                    db, broker, scope.account_id, "stores", {"platform": platform}))
                return JSONResponse(data, headers={"Cache-Control": "no-store"})
            except BrokerError as exc:
                fail(exc)
            finally:
                db.rollback()

    @app.get("/v1/tracking-monitor")
    def tracking_monitor(authorization: str | None = Header(default=None)):
        from seller.erp_read_contract import ContractError, identity, scalar, MAX_ROWS, MAX_EXPORT
        from seller.tracking_monitor import snapshot_view
        authenticate(authorization)
        with Session(engine) as db:
            try:
                account(db, scope)
                view = snapshot_view(db, scope.account_id, {s.easyboss_id for s in scope.shops},
                                     "", "", "", "", "", 1, MAX_ROWS)
                if view["total"] > MAX_ROWS or len(view["items"]) != view["total"]:
                    raise ContractError("tracking_monitor_limit")
                items = []
                for row in view["items"]:
                    binding = scope.binding(row["platform"], identity(row["shopId"]))
                    items.append({
                        "platform": binding.platform, "shop_id": binding.easyboss_id,
                        "marketplace_shop_id": binding.marketplace_id,
                        "order_number": identity(row["platformOrderSn"]),
                        "trace_id": identity(row["opOrderPackageLogisticsTraceId"]),
                        "tracking_status": scalar(row, "logisticsStatus"),
                        "tracking_state": scalar(row, "status"),
                        "tracking_number": scalar(row, "logisticsNo"),
                        "courier": scalar(row, "logisticsCompany"),
                        "last_trace_at": scalar(row, "gmtLastTrace"),
                        "package_number": scalar(row, "appPackageNo"),
                        "last_trace_message": scalar(row, "lastTraceMessage"),
                    })
                result = {"contract": "seller-erp-monitor-v1", "account_id": scope.account_id,
                          "items": items, "datasets": [{**{k:d[k] for k in ("dataset","status","synced_at","stale")},
                                                      "error_code":"refresh_failed" if d.get("error_code") else None}
                                                     for d in view["datasets"]],
                          "partial": view["partial"], "stale": view["stale"], "writes_enabled": False}
                from fastapi.encoders import jsonable_encoder
                data = jsonable_encoder(result)
                if len(json.dumps(data).encode()) > MAX_EXPORT:
                    raise ContractError("tracking_monitor_limit")
                return JSONResponse(data, headers={"Cache-Control":"no-store"})
            except BrokerError as exc:
                fail(exc)
            finally:
                db.rollback()

    def scoped_order_read(key, platform, store_id, order_number, authorization):
        authenticate(authorization)
        with Session(engine) as db:
            try:
                binding = scope.binding(platform, store_id)
                account(db, scope)
                directory = db.get(VerifiedStoreDirectory, (scope.account_id, platform), populate_existing=True)
                if not directory or store_id not in directory.store_ids:
                    raise Denied("store_not_verified")
                result = run_account(db, broker, scope.account_id, key, {
                    "platform": binding.platform, "store_id": binding.easyboss_id,
                    "marketplace_shop_id": binding.marketplace_id, "order_number": order_number})
                return JSONResponse(result, headers={"Cache-Control": "no-store"})
            except BrokerError as exc:
                fail(exc)
            finally:
                db.rollback()

    @app.get("/v1/order-detail")
    def detail(platform: str, store_id: str = Query(min_length=1, max_length=128),
               order_number: str = Query(pattern=r"^[A-Za-z0-9_-]{1,100}$"),
               authorization: str | None = Header(default=None)):
        return scoped_order_read("_erp_order_detail", platform, store_id, order_number, authorization)

    @app.get("/v1/order-capabilities")
    def capabilities(platform: str, store_id: str = Query(min_length=1, max_length=128),
                     order_number: str = Query(pattern=r"^[A-Za-z0-9_-]{1,100}$"),
                     authorization: str | None = Header(default=None)):
        return scoped_order_read("_erp_order_capabilities", platform, store_id, order_number, authorization)

    @app.get("/v1/order-tracking")
    def tracking(platform: str, store_id: str = Query(min_length=1, max_length=128),
                 order_number: str = Query(pattern=r"^[A-Za-z0-9_-]{1,100}$"),
                 authorization: str | None = Header(default=None)):
        return scoped_order_read("_erp_order_tracking", platform, store_id, order_number, authorization)

    @app.get("/v1/product-display")
    def product_display(platform: str, store_id: str = Query(min_length=1,max_length=128),
                        item_id: str = Query(pattern=r"^[A-Za-z0-9_-]{1,128}$"),
                        authorization: str | None = Header(default=None)):
        authenticate(authorization)
        with Session(engine) as db:
            try:
                binding=scope.binding(platform,store_id)
                account(db,scope)
                directory=db.get(VerifiedStoreDirectory,(scope.account_id,platform),populate_existing=True)
                if not directory or store_id not in directory.store_ids:
                    raise Denied("store_not_verified")
                data=run_account(db,broker,scope.account_id,"_erp_product_display",{
                    "platform":binding.platform,"store_id":binding.easyboss_id,
                    "marketplace_shop_id":binding.marketplace_id,"item_id":item_id})
                return JSONResponse(data,headers={"Cache-Control":"no-store"})
            except BrokerError as exc:
                fail(exc)
            finally:
                db.rollback()

    @app.get("/v1/product-capabilities")
    def product_capabilities(platform: str, store_id: str = Query(min_length=1, max_length=128),
                             item_id: str = Query(pattern=r"^[A-Za-z0-9_-]{1,128}$"),
                             authorization: str | None = Header(default=None)):
        authenticate(authorization)
        with Session(engine) as db:
            try:
                binding=scope.binding(platform,store_id)
                account(db,scope)
                directory=db.get(VerifiedStoreDirectory,(scope.account_id,platform),populate_existing=True)
                if not directory or store_id not in directory.store_ids:
                    raise Denied("store_not_verified")
                data=run_account(db,broker,scope.account_id,"_erp_product_capabilities",{
                    "platform":binding.platform,"store_id":binding.easyboss_id,
                    "marketplace_shop_id":binding.marketplace_id,"item_id":item_id})
                return JSONResponse(data,headers={"Cache-Control":"no-store"})
            except BrokerError as exc:
                fail(exc)
            finally:
                db.rollback()

    @app.get("/v1/product-edit-plan")
    def product_edit_plan(platform: str, store_id: str = Query(min_length=1,max_length=128),
                          item_id: str = Query(pattern=r"^[A-Za-z0-9_-]{1,128}$"),
                          kind: str = Query(pattern="^(price|stock|title)$"),
                          value: str = Query(min_length=1,max_length=255),
                          model_id: str | None = Query(None,pattern=r"^[A-Za-z0-9_-]{1,100}$"),
                          authorization: str | None = Header(default=None)):
        authenticate(authorization)
        with Session(engine) as db:
            try:
                binding=scope.binding(platform,store_id)
                account(db,scope)
                directory=db.get(VerifiedStoreDirectory,(scope.account_id,platform),populate_existing=True)
                if not directory or store_id not in directory.store_ids:
                    raise Denied("store_not_verified")
                data=run_account(db,broker,scope.account_id,"_erp_product_edit_plan",{
                    "platform":binding.platform,"store_id":binding.easyboss_id,
                    "marketplace_shop_id":binding.marketplace_id,"item_id":item_id,
                    "kind":kind,"value":value,"model_id":model_id})
                return JSONResponse(data,headers={"Cache-Control":"no-store"})
            except BrokerError as exc:
                fail(exc)
            finally:
                db.rollback()

    return app
