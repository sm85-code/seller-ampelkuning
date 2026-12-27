"""Cookie-authenticated dashboard, strictly read-only upstream."""
from datetime import date
import logging
import time
from typing import Literal
from fastapi import APIRouter, Depends, Request, HTTPException
from sqlalchemy import select, func
from sqlalchemy.orm import Session as DB
from seller.auth import (current, db_dep, me, authorize, fail, audit, super_admin,
                         Input, user_view, revoke)
from seller.store_visibility import decorate, overrides, visible_rows, hidden_ids
from seller.store_directory import filter_response, policy
from seller.models import StoreVisibility, User, EasyBossAccount, StaffScope, MCPOAuthClient, MCPOAuthToken, AccountRequest, now
from seller.easyboss import Denied, BrokerError, SessionExpired
from seller.service import allowed as service_allowed
from seller.mcp_read import run_account
from seller.sync_engine import cached_read, cached_overview, empty_store_stamp, PLATFORMS
from seller.mcp_catalog import Platform, resolve
from seller.operational_orders import ACTIVE_TABS, active_counts, active_page, scoped_rows
from seller.order_period import Period, period_range
from seller.order_totals import snapshot_orders, snapshot_data, live_number_result
from seller.home_overview import read_home, permissions as home_permissions
from seller.sales_report import report_summary
from seller.store_display import display_names, store_key
from seller.shipping_contract import ShippingInputError, ShippingConflict, ShippingResultError
from seller.order_actions import OrderTarget, LabelOrder, ArrangeOrder, execute
from seller.lazada_ready_ship import ReadyShipOrder, execute_ready_ship
from seller.order_label_history import PrintStatus, attach_prints
from seller.product_actions import ProductTarget, PriceStock, TitleChange, AttributeChange, PhotoUpload, ProductDenied, execute_product

router = APIRouter(prefix="/api")
logger = logging.getLogger(__name__)

@router.get("/accounts")
def accounts(user: User = Depends(current), db: DB = Depends(db_dep)):
    return me(user, db)["accounts"]

def scope_for(db, user, aid, menu, store_id=None):
    scope = db.get(StaffScope, (user.id, aid)) if user.role == "staff" else None
    allowed = scope.store_ids if scope else None
    if allowed is not None:
        if not allowed or (store_id is not None and store_id not in allowed):
            fail(403, "Toko di luar izin.")
        if menu in ("reports", "collect_box"):
            fail(403, "Data agregat tidak dapat dipisahkan per toko.")
        authorize(db, user, aid, menu, store_id=store_id or allowed[0])
    else:
        authorize(db, user, aid, menu)
    return [store_id] if store_id is not None else allowed

def read(db, request, user, aid, menu, key, args, store_id=None, *, record_audit=True, prefer_snapshot=False):
    allowed = scope_for(db, user, aid, menu, store_id)
    outcome = "failed"
    try:
        result = cached_read(db,aid,key,args) if prefer_snapshot and allowed is None and user.role != "staff" else None
        if result is not None:
            pass
        elif key == "order_detail":
            result = run_account(db, request.app.state.broker, aid, key, args, dashboard_detail=True)
        else:
            result = run_account(db, request.app.state.broker, aid, key, args)
        db.refresh(user)
        # Flush quarantine/session changes before rechecking grants.
        db.flush()
        db.expire_all()
        allowed = scope_for(db, user, aid, menu, store_id)
        if allowed is not None and key != "status":
            field = "stores" if key in ("stores","order_counts") else "products" if key.startswith("products_") else "orders"
            result[field] = [r for r in result[field] if r.get("shopId") is not None and str(r["shopId"]) in allowed]
            # Never return counts, completeness or next-page hints derived from other stores.
            result = {field: result[field], "total": None, "complete": False,
                      "page": args.get("page", 1), "scope_filtered": True}
        if key != "stores":
            result=filter_response(db,aid,args.get("platform"),result)
        if key in ("orders","order_detail","order_counts") or key.startswith("products_"):
            field = "stores" if key == "order_counts" else "products" if key.startswith("products_") else "orders"
            hidden = {p:hidden_ids(db,aid,p) for p in PLATFORMS}
            def visible(r):
                excluded=hidden.get(r.get("platform") or args.get("platform"),set().union(*hidden.values()))
                return not excluded or (r.get("shopId") is not None and str(r["shopId"]) not in excluded)
            retained=[r for r in result[field] if visible(r)]
            if len(retained)!=len(result[field]):
                result={**result,field:retained,"total":len(retained) if result.get("complete") else None}
        if key in ("orders","order_detail"):
            result=attach_prints(db,aid,result)
        outcome = "ok"
        return result
    except Denied:
        fail(403, "Akun atau parameter tidak diizinkan.")
    except BrokerError as exc:
        if key == "order_detail" and str(exc) == "Pesanan tidak ditemukan atau nomor ambigu":
            fail(404, "Pesanan tidak ditemukan.")
        fail(503, "Sesi atau data EasyBoss tidak tersedia. Tidak ada perubahan data.")
    finally:
        if record_audit:
            audit(db, user.id, "dashboard_" + key, outcome, account=aid)
        db.commit()

@router.get("/dashboard/summary")
def summary(request: Request, account_id: str, platform: Platform = "shopee",
            user: User = Depends(current), db: DB = Depends(db_dep)):
    allowed = scope_for(db, user, account_id, "home")
    account = read(db, request, user, account_id, "home", "status", {})
    owner_id = db.get(EasyBossAccount,account_id).owner_id
    stores = read(db, request, user, account_id, "home", "stores", {"platform": platform}) if service_allowed(db,user,owner_id,"stores") else {"total":None,"stores":[]}
    if stores["total"] is not None:
        stores["total"]=len(visible_rows(db,account_id,platform,stores["stores"]))
    orders = read(db, request, user, account_id, "home", "orders",
                  {"platform": platform, "page": 1, "page_size": 5}) if service_allowed(db,user,owner_id,"orders") else {"total":None,"orders":[]}
    return {"account": account, "store_count": stores["total"], "order_count": orders["total"],
            "recent_orders": orders["orders"], "scope_filtered": allowed is not None}

@router.get("/dashboard/overview")
def overview(request: Request, account_id: str, user: User = Depends(current), db: DB = Depends(db_dep), prefer_snapshot: bool = False, snapshot_only: bool = False, refresh_snapshot: bool = False):
    initial_scope = scope_for(db, user, account_id, "home")
    if snapshot_only:
        outcome="failed"
        try:
            permitted=home_permissions(db,user,db.get(EasyBossAccount,account_id))
            result=read_home(db,user,account_id,initial_scope,permitted,refresh_snapshot)
            db.refresh(user)
            db.flush()
            db.expire_all()
            if scope_for(db,user,account_id,"home")!=initial_scope or home_permissions(db,user,db.get(EasyBossAccount,account_id))!=permitted:
                fail(403,"Izin akun atau toko berubah. Muat ulang Beranda.")
            outcome="ok"
            return result
        finally:
            audit(db,user.id,"dashboard_overview",outcome,account=account_id)
            db.commit()
    partial = True
    cached = False
    try:
        # One account-bound identity check and bounded parallel upstream reads.
        # Keep existing session recovery, store scope and final authorization checks.
        try:
            snapshot = cached_overview(db,account_id) if prefer_snapshot and initial_scope is None and user.role != "staff" else None
            if snapshot is None:
                snapshot = run_account(db, request.app.state.broker, account_id, "_dashboard_overview", {})
            else:
                # A cached metric is not a live health check.
                active = run_account(db,request.app.state.broker,account_id,"_dashboard_shopee_active",{})
                snapshot[("shopee","orders")] = {**snapshot[("shopee","orders")],"total":active_counts(active)["to_process"]}
                cached = True
        except Denied:
            fail(403, "Akun atau parameter tidak diizinkan.")
        except BrokerError:
            snapshot = None
        db.refresh(user)
        db.flush()
        db.expire_all()
        allowed = scope_for(db, user, account_id, "home")
        a = db.get(EasyBossAccount, account_id)
        account = {"id": a.id, "label": a.alias,
                   "session_status": "verified" if snapshot is not None else "unavailable",
                   "connection": "terhubung" if snapshot is not None else "bermasalah",
                   "connection_label": "Terhubung" if snapshot is not None else "Bermasalah"}
        grant = db.get(StaffScope, (user.id, account_id)) if user.role == "staff" else None
        def can_write(menu):
            return service_allowed(db,user,a.owner_id,menu) and a.write_enabled and a.read_enabled and (grant is None or
                {"read", "write"}.issubset(grant.menus.get(menu, [])))
        write_mode = {"account_write_enabled": a.write_enabled,
                      "user_can_write_orders": can_write("orders"), "user_can_write_products": can_write("products")}
        error = "Tidak dapat memuat data EasyBoss. Coba lagi."
        platforms = []
        totals = {"store_count": 0, "active_store_count": 0, "orders_to_process": 0}
        partial = snapshot is None
        for platform in ("shopee", "tiktok", "lazada"):
            item = {"platform": platform, "store_count": None, "active_store_count": None, "orders_to_process": None, "error": None}
            stores = (snapshot or {}).get((platform, "stores")) if service_allowed(db,user,a.owner_id,"stores") else None
            orders = (snapshot or {}).get((platform, "orders")) if service_allowed(db,user,a.owner_id,"orders") else None
            if stores is None or orders is None:
                item["error"] = error
                partial = True
            # Restricted staff must never receive account-wide counts or hints.
            if allowed is None:
                if stores is not None:
                    stores={**stores,"stores":visible_rows(db,account_id,platform,stores["stores"])}
                    item["store_count"] = len(stores["stores"]) if stores.get("complete") else stores["total"]
                    if stores.get("complete"):
                        if platform == "tiktok":
                            if all(r.get("operational_status") in ("active", "inactive") for r in stores["stores"]):
                                item["active_store_count"] = sum(r["operational_status"] == "active" for r in stores["stores"])
                        elif all(r.get("status") is not None for r in stores["stores"]):
                            item["active_store_count"] = sum(str(r["status"]).lower() in ("normal", "active", "enabled", "true", "1") for r in stores["stores"])
                if orders is not None:
                    item["orders_to_process"] = orders["total"]
            for key in totals:
                totals[key] = None if item[key] is None or totals[key] is None else totals[key] + item[key]
            platforms.append(item)
        return {"account": account, "platforms": platforms, "totals": totals, "write_mode": write_mode,
                "scope_filtered": allowed is not None, "generated_at": now(),
                **({"source":"snapshot","synced_at":min(x["synced_at"] for x in snapshot.values())} if cached else {})}
    finally:
        audit(db, user.id, "dashboard_overview", "failed" if partial else "ok", account=account_id)
        db.commit()

@router.get("/dashboard/stores")
def stores(request: Request, account_id: str, platform: Platform = "shopee",
           for_menu: Literal["stores","orders","products"] = "stores",
           user: User = Depends(current), db: DB = Depends(db_dep), prefer_snapshot: bool = False, snapshot_only: bool = False, include_hidden: bool = False):
    if snapshot_only and for_menu=="orders":
        allowed=scope_for(db,user,account_id,for_menu)
        rows,stamp,stale,pending=snapshot_data(db,account_id,"stores:"+platform)
        scoped=[r for r in (rows or []) if allowed is None or str(r.get("shopId")) in allowed]
        result={"stores":scoped,"total":len(scoped) if rows is not None else None,"complete":rows is not None,"source":"snapshot","synced_at":stamp,"stale":stale,"refresh_pending":pending}
        db.refresh(user)
        db.flush()
        db.expire_all()
        if scope_for(db,user,account_id,for_menu)!=allowed:
            fail(403,"Izin toko berubah. Muat ulang pesanan.")
        db.commit()
    else:
        result=read(db, request, user, account_id, for_menu, "stores", {"platform": platform}, prefer_snapshot=prefer_snapshot)
    names=display_names(db,account_id,scope_for(db,user,account_id,for_menu),result["stores"])
    rows=decorate(result["stores"],overrides(db,account_id,platform))
    if not include_hidden:
        rows=[r for r in rows if not r["hidden"]]
    return {**result,"total":len(rows) if result.get("total") is not None else None,
            "stores":[{**r,"shopDisplay":names.get(store_key(r))} for r in rows],
            "can_manage_visibility":user.role in ("super_admin","account_admin") and for_menu=="stores"}


class StoreVisibilityInput(Input):
    account_id: str
    platform: Platform
    store_id: str
    hidden: bool


@router.post("/dashboard/stores/visibility")
def change_store_visibility(payload: StoreVisibilityInput, request: Request, user: User = Depends(current), db: DB = Depends(db_dep)):
    if user.role not in ("super_admin", "account_admin"):
        fail(403,"Hanya Admin dapat mengatur tampilan toko.")
    authorize(db,user,payload.account_id,"stores")
    result=read(db,request,user,payload.account_id,"stores","stores",{"platform":payload.platform},prefer_snapshot=True)
    if not result.get("complete") or not any(str(r.get("shopId"))==payload.store_id for r in result["stores"]):
        fail(404,"Toko tidak ditemukan atau belum terverifikasi.")
    db.get(EasyBossAccount,payload.account_id,with_for_update=True)
    authorize(db,user,payload.account_id,"stores")
    if policy(db,payload.account_id).missing(payload.store_id,payload.platform):
        fail(404,"Toko sudah tidak terdaftar di EasyBoss.")
    key=(payload.account_id,payload.platform,payload.store_id)
    row=db.get(StoreVisibility,key)
    if row is None:
        row=StoreVisibility(account_id=key[0],platform=key[1],store_id=key[2],hidden=payload.hidden)
        db.add(row)
    else:
        row.hidden=payload.hidden
    audit(db,user.id,"store_visibility",account=key[0],store_id=key[2],detail={"platform":key[1],"hidden":payload.hidden})
    db.commit()
    return {"hidden":payload.hidden}

def shopee_active(request,db,user,aid,store_id):
    """Scope the complete reconciled set before computing any count or page."""
    scope_for(db,user,aid,"orders",store_id)
    outcome="failed"
    try:
        rows=run_account(db,request.app.state.broker,aid,"_dashboard_shopee_active",{})
        db.refresh(user)
        db.flush()
        db.expire_all()
        allowed=scope_for(db,user,aid,"orders",store_id)
        outcome="ok"
        hidden=hidden_ids(db,aid,"shopee")
        return scoped_rows([r for r in policy(db,aid).filter(rows,"shopee") if str(r.get("shopId")) not in hidden],allowed)
    except Denied:
        fail(403,"Akun atau parameter tidak diizinkan.")
    except BrokerError:
        fail(503,"Antrean pesanan belum dapat diverifikasi. Muat ulang untuk mencoba lagi.")
    finally:
        audit(db,user.id,"dashboard_shopee_active",outcome,account=aid)
        db.commit()

def selected_period(period, date_from, date_to):
    try:
        return period_range(period, date_from, date_to)
    except Denied as exc:
        fail(422, str(exc))


def period_orders(request, db, user, aid, store_id, query, bounds, *, include_total_value=False, order_number="", refresh_snapshot=False, print_status: PrintStatus="all", badge_all_time=False):
    allowed = scope_for(db, user, aid, "orders", store_id)
    outcome = "failed"
    try:
        args={"query":query,"range":bounds,"shop_ids":allowed}
        if include_total_value:
            result = snapshot_orders(db,aid,query,bounds,allowed,order_number,refresh_snapshot,print_status,badge_all_time)
            if order_number and not result["total"] and not all(
                empty_store_stamp(db,aid,p) is not None for p in ((query["platform"],) if query["platform"] else PLATFORMS)
            ):
                # Exact lookup only, never a complete upstream list. Commit queued
                # refresh requests before contacting the account-bound broker.
                db.commit()
                live = run_account(db,request.app.state.broker,aid,"_dashboard_order_number",
                                   {"query":query,"order_number":order_number,"shop_ids":allowed})
                cached_submit_count=result["status_counts"]["submit_platform"]
                result = live_number_result(db,aid,query,allowed,order_number,live,print_status)
                if query["tab"]!="submitPlatform":
                    result["status_counts"]["submit_platform"]=cached_submit_count
        else:
            result = run_account(db, request.app.state.broker, aid, "_dashboard_period_orders",args)
        db.refresh(user)
        db.flush()
        db.expire_all()
        if scope_for(db, user, aid, "orders", store_id) != allowed:
            fail(403, "Izin toko berubah. Muat ulang pesanan.")
        result=attach_prints(db,aid,filter_response(db,aid,query["platform"],result))
        outcome = "ok"
        return result
    except Denied:
        fail(403, "Akun atau parameter tidak diizinkan.")
    except BrokerError:
        fail(503, "Data pesanan terfilter belum dapat diverifikasi. Muat ulang untuk mencoba lagi.")
    finally:
        audit(db, user.id, "dashboard_order_period", outcome, account=aid)
        db.commit()


@router.get("/dashboard/orders")
def orders(request: Request, account_id: str, platform: str = "", tab: str = "all",
           page: int = 1, page_size: int = 20, store_id: str | None = None,
           user: User = Depends(current), db: DB = Depends(db_dep), prefer_snapshot: bool = False,
           period: Period = "all", date_from: date | None = None, date_to: date | None = None,
           include_total_value: bool = False, order_number: str = "", refresh_snapshot: bool = False,
           print_status: PrintStatus = "all", badge_all_time: bool = False):
    bounds = None if order_number else selected_period(period, date_from, date_to)
    if include_total_value or order_number or print_status != "all" or badge_all_time:
        return period_orders(request,db,user,account_id,store_id,{"platform":platform,"tab":tab,"page":page,"page_size":page_size},bounds,include_total_value=True,order_number=order_number,refresh_snapshot=refresh_snapshot,print_status=print_status,badge_all_time=badge_all_time)
    if bounds is not None:
        return period_orders(request, db, user, account_id, store_id,
                             {"platform": platform, "tab": tab, "page": page, "page_size": page_size}, bounds)
    if platform=="shopee" and tab in ACTIVE_TABS:
        try:
            resolve("orders",{"platform":platform,"tab":tab,"page":page,"page_size":page_size})
        except Denied:
            fail(403,"Akun atau parameter tidak diizinkan.")
        return attach_prints(db,account_id,active_page(shopee_active(request,db,user,account_id,store_id),tab,page,page_size))
    return read(db, request, user, account_id, "orders", "orders",
                {"platform": platform, "tab": tab, "page": page, "page_size": page_size}, store_id, prefer_snapshot=prefer_snapshot)

@router.get("/dashboard/order-counts")
def order_counts(request: Request, account_id: str, platform: Platform = "shopee", tab: str = "all",
                 store_id: str | None = None, user: User = Depends(current), db: DB = Depends(db_dep),
                 period: Period = "all", date_from: date | None = None, date_to: date | None = None, order_number: str = "", snapshot_only: bool = False, print_status: PrintStatus = "all"):
    bounds = None if order_number else selected_period(period, date_from, date_to)
    if bounds is not None or order_number or snapshot_only or print_status != "all":
        data = period_orders(request, db, user, account_id, store_id,
                             {"platform": platform, "tab": tab, "page": 1, "page_size": 20}, bounds,include_total_value=bool(order_number) or snapshot_only or print_status != "all",order_number=order_number,print_status=print_status)
        return {"count": data["total"], "tab": tab, **({"status_counts": data["status_counts"]} if "status_counts" in data else {})}
    if platform=="shopee" and tab in ACTIVE_TABS:
        counts=active_counts(shopee_active(request,db,user,account_id,store_id))
        return {"count":counts[ACTIVE_TABS[tab]],"tab":tab,"status_counts":counts}
    data = read(db, request, user, account_id, "orders", "order_counts",
                {"platform": platform, "tab": tab}, store_id)
    return {"count": sum(row["orderCount"] for row in data["stores"]), "tab": tab}


@router.get("/dashboard/orders/{order_id}")
def order_detail(request: Request, account_id: str, order_id: str, store_id: str | None = None,
                 user: User = Depends(current), db: DB = Depends(db_dep)):
    result = read(db, request, user, account_id, "orders", "order_detail", {"order_number": order_id}, store_id)
    if not result["orders"]:
        fail(404, "Pesanan tidak ditemukan.")
    return {"order": result["orders"][0], "detail_level": "package_projection"}

@router.get("/dashboard/products")
def products(request: Request, account_id: str, platform: Platform = "shopee", status: str = "onsale",
             keyword: str = "", page: int = 1, page_size: int = 20, store_id: str | None = None,
             user: User = Depends(current), db: DB = Depends(db_dep), prefer_snapshot: bool = False):
    return read(db, request, user, account_id, "products", "products_" + platform,
                {"platform": platform, "status": status, "keyword": keyword, "page": page, "page_size": page_size}, store_id, prefer_snapshot=prefer_snapshot)

@router.get("/dashboard/products/{product_id}")
def product_detail(request: Request, account_id: str, product_id: str, platform: Platform = "shopee",
                   status: str = "onsale", keyword: str = "", page: int = 1, page_size: int = 20,
                   store_id: str | None = None, user: User = Depends(current), db: DB = Depends(db_dep)):
    result = products(request, account_id, platform, status, keyword, page, page_size, store_id, user, db)
    matches = [p for p in result["products"] if product_id in (str(p.get("itemId", "")), str(p.get("platformItemId", "")))]
    if len(matches) != 1:
        fail(404, "Produk tidak ditemukan atau ID ambigu pada halaman ini.")
    return {"product": matches[0], "detail_level": "list_projection"}

@router.get("/dashboard/collect-box")
def collect_box(request: Request, account_id: str, user: User = Depends(current), db: DB = Depends(db_dep)):
    return {key: read(db, request, user, account_id, "collect_box", "collect_box_" + key, {})
            for key in ("sources", "quota", "month")}

@router.get("/dashboard/reports")
def reports(request: Request, account_id: str, date_from: date, date_to: date,
            platform: str = "shopee", basis: str = "start",
            user: User = Depends(current), db: DB = Depends(db_dep)):
    scope_for(db,user,account_id,"reports")
    outcome="failed"
    try:
        args={"platform":platform,"date_from":date_from.isoformat(),"date_to":date_to.isoformat(),"basis":basis}
        native=run_account(db,request.app.state.broker,account_id,"_dashboard_sales_report",args)
        db.refresh(user)
        db.flush()
        db.expire_all()
        scope_for(db,user,account_id,"reports")
        result=report_summary(db,account_id,native,(date_from,date_to),basis)
        outcome="ok"
        return result
    except Denied:
        fail(403,"Akun atau parameter tidak diizinkan.")
    except BrokerError:
        fail(503,"Sesi atau data EasyBoss tidak tersedia. Tidak ada perubahan data.")
    finally:
        audit(db,user.id,"dashboard_reports",outcome,account=account_id)
        db.commit()

class UserPatch(Input):
    active: bool

@router.patch("/admin/users/{id}")
def update_user(id: str, payload: UserPatch, actor: User = Depends(super_admin), db: DB = Depends(db_dep)):
    u = db.get(User, id, with_for_update=True)
    if not u:
        fail(404, "User tidak ditemukan.")
    if u.role == "super_admin":
        fail(403, "Super Admin tidak dapat dinonaktifkan dari panel.")
    if payload.active and u.role == "account_admin" and not db.scalar(
        select(AccountRequest.id).where(AccountRequest.requester_id == id, AccountRequest.status == "approved")):
        fail(409, "Pendaftaran harus disetujui terlebih dahulu.")
    if payload.active and u.role == "staff" and not u.password_hash:
        fail(409, "Reset password staf terlebih dahulu.")
    u.active = payload.active
    if not u.active:
        revoke(db, u)
    audit(db, actor.id, "admin_user_update")
    db.commit()
    return user_view(u)

@router.get("/admin/mcp-status")
def mcp_status(user: User = Depends(super_admin), db: DB = Depends(db_dep)):
    return {"endpoint": "https://easyboss-mcp.ampelkuning.com/mcp",
            "active_clients": db.scalar(select(func.count()).select_from(MCPOAuthClient).where(MCPOAuthClient.active)),
            "active_access_tokens": db.scalar(select(func.count()).select_from(MCPOAuthToken).where(
                MCPOAuthToken.kind == "access", MCPOAuthToken.revoked == False, MCPOAuthToken.expires_at > now())),
            "live_verified": False}

# POST for typed request bodies; options and label do not mutate upstream.
def order_action(request, user, db, action, payload):
    try:
        if action == "ready_ship":
            return execute_ready_ship(db, request.app.state.broker, user, payload)
        return execute(db, request.app.state.broker, user, action, payload)
    except ShippingConflict as exc:
        fail(409,str(exc))
    except ShippingResultError as exc:
        fail(503,str(exc))
    except ShippingInputError as exc:
        fail(403, str(exc))
    except Denied:
        fail(403, "Izin, identitas, status pesanan, atau konfirmasi tidak memenuhi syarat.")
    except BrokerError:
        fail(503, "Hasil EasyBoss tidak terverifikasi. Periksa status pesanan sebelum mengulang.")

@router.post("/dashboard/order-actions/options")
def shipping_options(payload: OrderTarget, request: Request, user: User = Depends(current), db: DB = Depends(db_dep)):
    return order_action(request, user, db, "options", payload)

@router.post("/dashboard/order-actions/arrange")
def arrange_shipment(payload: ArrangeOrder, request: Request, user: User = Depends(current), db: DB = Depends(db_dep)):
    return order_action(request, user, db, "arrange", payload)

@router.post("/dashboard/order-actions/ready-ship")
def lazada_ready_ship(payload: ReadyShipOrder, request: Request, user: User = Depends(current), db: DB = Depends(db_dep)):
    return order_action(request, user, db, "ready_ship", payload)

@router.post("/dashboard/order-actions/label")
def shipping_label(payload: LabelOrder, request: Request, user: User = Depends(current), db: DB = Depends(db_dep)):
    # This endpoint only retrieves the already-issued PDF. Revalidate account,
    # store, package and lifecycle on every attempt. Never replay arrange.
    for attempt in range(2):
        try:
            return execute(db, request.app.state.broker, user, "label", payload)
        except Denied:
            logger.warning("Label rejected order=%s attempt=%s", payload.order_id, attempt+1)
            fail(403, "Resi belum tersedia atau akses pesanan tidak diizinkan.")
        except SessionExpired:
            logger.warning("Label session recovery exhausted order=%s", payload.order_id)
            fail(503, "Sesi EasyBoss belum pulih. Coba ambil resi lagi.")
        except BrokerError as exc:
            # Exceptions from this layer are fixed messages, never raw upstream bodies.
            logger.warning("Label retrieval failed order=%s attempt=%s reason=%s", payload.order_id, attempt+1, str(exc))
            if attempt == 1:
                fail(503, "PDF resi belum berhasil diambil. Coba lagi tanpa mengatur pengiriman.")
            time.sleep(0.35)


def product_action(request,user,db,payload,write):
    try:
        return execute_product(db,request.app.state.broker,user,payload,write=write)
    except ProductDenied as exc:
        fail(403,str(exc))
    except Denied:
        fail(403,"Izin produk ditolak.")
    except BrokerError:
        fail(503,"Hasil EasyBoss tidak terverifikasi. Periksa nilai SKU sebelum mengulang.")

@router.post("/dashboard/product-actions/detail")
def full_product_detail(payload: ProductTarget, request: Request, user: User = Depends(current), db: DB = Depends(db_dep)):
    return product_action(request,user,db,payload,False)

@router.post("/dashboard/product-actions/price-stock")
def update_product(payload: PriceStock, request: Request, user: User = Depends(current), db: DB = Depends(db_dep)):
    return product_action(request,user,db,payload,True)

@router.post("/dashboard/product-actions/title")
def update_product_title(payload: TitleChange, request: Request, user: User = Depends(current), db: DB = Depends(db_dep)):
    return product_action(request,user,db,payload,True)

@router.post("/dashboard/product-actions/attribute")
def update_product_attribute(payload: AttributeChange, request: Request, user: User = Depends(current), db: DB = Depends(db_dep)):
    return product_action(request,user,db,payload,True)

@router.post("/dashboard/product-actions/photo-upload")
def upload_product_photo(payload: PhotoUpload, request: Request, user: User = Depends(current), db: DB = Depends(db_dep)):
    return product_action(request,user,db,payload,True)


@router.get("/dashboard/tracking/{order_number}")
def tracking_detail(request: Request, account_id: str, order_number: str, store_id: str,
                    user: User = Depends(current), db: DB = Depends(db_dep)):
    from seller.mcp_catalog import TrackingDetail
    from pydantic import ValidationError
    scope_for(db,user,account_id,"orders",store_id)
    try:
        args=TrackingDetail(order_number=order_number,store_id=store_id).model_dump()
    except ValidationError:
        fail(422,"Identitas pesanan tidak valid.")
    try:
        result=run_account(db,request.app.state.broker,account_id,"tracking_detail",args)
        db.flush()
        db.expire_all()
        scope_for(db,user,account_id,"orders",store_id)
        audit(db,user.id,"dashboard_tracking_detail","ok",account=account_id,store_id=store_id,target_id=order_number)
        db.commit()
        return result
    except Denied:
        fail(403,"Akses pelacakan ditolak.")
    except BrokerError:
        db.commit()
        fail(503,"Riwayat pelacakan belum dapat diverifikasi.")
