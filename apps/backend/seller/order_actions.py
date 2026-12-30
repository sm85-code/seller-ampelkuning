"""Stage 2A: account-bound, single-order, fail-closed shipping operations.

Verified shipping contracts only. The separate Lazada manual confirmation uses a fixed dispatch binding; it is not part of arrange, label, MCP or automation.
No generic caller-controlled URL or payload.
"""
import base64
from hashlib import sha256
from seller.shipping_contract import OPTIONS, SAVE, PROVIDERS, SHOPEE_NOT_READY, ShippingInputError, ShippingConflict, ShippingResultError, ShippingPendingError, ShippingRejectedError, validate_saved, response_summary, result_category, form_fields, shipping_plan, shopee_options, validate_arranged, issue_intent, verify_intent
import json
import logging
import re
import time
from types import SimpleNamespace
from typing import Literal
import httpx
from pydantic import Field
from sqlalchemy import select, delete
from sqlalchemy.exc import IntegrityError, OperationalError
from seller.auth import audit
from seller.crypto import SecretError
from seller.easyboss import AccountContext, BrokerError, Denied, IdentityMismatch, SessionExpired, ORIGIN, session_expired_response, RateLimited, check_rate_limit
from seller.mcp_catalog import Args, ShippingSelection
from seller.mcp_oauth import expired
from seller.mcp_read import safe_value, run_account, invalidate_rejected_read_session
from seller.models import EasyBossAccount, Session, StaffScope, User, OrderWriteIntent
from seller.policy import may_read_account, may_write_account
from seller.service import allowed as service_allowed
from seller.store_operations import require_tiktok_active
from seller.order_lifecycle import raw_shopee_booked
from seller.order_recovery import reconcile, confirm_readback, arranged, attempt_at, BUSY

logger = logging.getLogger(__name__)

ID_PATTERN = r"^[A-Za-z0-9_-]+$"
ORDER_SEARCH = "/api/order/package/searchOrderPackageList"
ARRANGE = "/api/order/package/arrangeOpOrderPackages"
LABEL = "/api/order/waybill/getPackageIdAndWaybillPdfBase64Map"
LABEL_STATES = {
    "shopee": {"SHIPPED", "TO_CONFIRM_RECEIVE", "COMPLETED"},
    "tiktok": {"AWAITING_COLLECTION", "IN_TRANSIT", "PARTIALLY_SHIPPING", "DELIVERED", "COMPLETED"},
    "lazada": {"packed", "ready_to_ship", "shipped", "delivered", "confirmed"},
}
Action = Literal["options", "arrange", "label"]
class OrderNotFound(Denied):
    """The order_id/store_id pair does not match one order; the caller can fix its arguments."""

NOT_FOUND_HINT = ("Pesanan tidak ditemukan. order_id harus nomor pesanan platform (platformOrderSn, "
                  "bukan opOrderPackageId) dan store_id harus shopId dari easyboss_list_orders; untuk arrange pesanan juga harus berstatus menunggu proses.")

class OrderTarget(Args):
    account_id: str = Field(min_length=1, max_length=36, pattern=ID_PATTERN,
                            description="ID akun EasyBoss dari easyboss_list_accounts.")
    order_id: str = Field(min_length=1, max_length=100, pattern=ID_PATTERN,
                          description="Nomor pesanan platform sebagai string: field platformOrderSn dari easyboss_list_orders. Bukan opOrderPackageId.")
    store_id: str = Field(min_length=1, max_length=100, pattern=ID_PATTERN,
                          description="ID toko sebagai string: field shopId dari pesanan yang sama.")

class LabelOrder(OrderTarget):
    package_id: str | None = Field(None,min_length=1,max_length=100,pattern=ID_PATTERN)

class ERPLabelOrder(LabelOrder):
    """Internal ERP label request; explicit permission to retrieve a printed label again."""
    reprint: bool


class ArrangeOrder(OrderTarget, ShippingSelection):
    dry_run: bool = True
    confirm: bool = False
    intent_token: str | None = Field(None, max_length=4096, description="Token dari dry run dengan parameter yang sama; wajib untuk eksekusi nyata.")

def check_access(db, actor_id, target, write):
    user = db.get(User, actor_id, populate_existing=True)
    a = db.get(EasyBossAccount, target.account_id, populate_existing=True)
    if not user or not a or not a.upstream_id:
        raise Denied("Akun tidak tersedia")
    from seller.store_directory import policy
    if policy(db,a.id).missing(target.store_id):
        raise Denied("Toko sudah tidak terdaftar di EasyBoss")
    if not service_allowed(db, user, a.owner_id, "orders"):
        raise Denied("Modul atau masa layanan tidak aktif.")
    grants = []
    if user.role == "staff":
        scope = db.get(StaffScope, (user.id, a.id), populate_existing=True)
        if not scope or (scope.store_ids is not None and target.store_id not in scope.store_ids):
            raise Denied("Toko di luar izin")
        grants = [SimpleNamespace(user_id=user.id, account_id=a.id, permission=p)
                  for p in scope.menus.get("orders", [])]
    if not may_read_account(user, a, grants) or (write and not may_write_account(user, a, grants)):
        raise Denied("Izin pesanan ditolak")
    s = db.get(Session, a.id, populate_existing=True)
    if not s or (s.expires_at and expired(s)):
        raise SessionExpired("Sesi tidak tersedia")
    context = AccountContext(a.id, a.login_email, a.upstream_id)
    ciphertext = s.cookie_ciphertext
    db.rollback()  # no transaction or row lock during upstream waits
    return context, ciphertext

def binding(key, order_id, package_id=None, tab="all", params=None):
    if key == "search" and tab in ("all", "waitProcess") and re.fullmatch(ID_PATTERN, order_id):
        return ORDER_SEARCH, {"pageSize": "5", "page": "1", "appPackageTab": tab, "platformOrderSns": order_id}
    if package_id and re.fullmatch(ID_PATTERN, package_id):
        if key == "arrange":
            return ARRANGE, {"opOrderPackageIds[0]": package_id, "opOrderPackageIdAndExtInfoMap": "", **(params or {})}
        if key == "ready_ship":
            return "/api/order/package/shipPackages", {"opOrderPackageIds[0]": package_id, "isVirtualShipment": "0"}
        if key == "options":
            return OPTIONS, {"opOrderPackageIds[0]": package_id}
        if key == "save":
            return SAVE, params
        if key == "providers":
            return PROVIDERS, params
        if key == "label":
            return LABEL, {"opOrderPackageIds[0]": package_id, "type": "requestPrintWaybill"}
    raise Denied("Binding pesanan tidak diizinkan")

def xhr(broker, cookies, key, order_id, package_id=None, tab="all", params=None):
    path, data = binding(key, order_id, package_id, tab, params)
    data = form_fields(data)
    stop = time.monotonic() + (40 if key == "label" else 25)
    try:
        with httpx.Client(cookies=broker._jar(cookies), transport=broker._transport,
                          trust_env=False, follow_redirects=False, timeout=20 if key == "label" else 10) as client:
            with client.stream("POST", ORIGIN + path, data=data, headers={
                "Accept": "application/json", "X-Requested-With": "XMLHttpRequest",
                "User-Agent": "Mozilla/5.0"}) as res:
                check_rate_limit(status=res.status_code,retry_after=res.headers.get("Retry-After"))
                if res.status_code in (401, 403):
                    raise SessionExpired("Sesi ditolak")
                if res.status_code != 200 or "application/json" not in res.headers.get("content-type", "").lower():
                    logger.warning("EasyBoss order read/action response key=%s HTTP=%s", key, res.status_code)
                    raise BrokerError("Respons EasyBoss tidak valid")
                raw = bytearray()
                for chunk in res.iter_bytes():
                    raw.extend(chunk)
                    if len(raw) > (8_000_000 if key == "label" else 2_000_000) or time.monotonic() >= stop:
                        raise BrokerError("Batas respons EasyBoss terlampaui")
                result = json.loads(raw)
    except BrokerError:
        raise
    except Exception as exc:
        logger.warning("EasyBoss order transport failure key=%s type=%s", key, type(exc).__name__)
        raise BrokerError("Permintaan EasyBoss gagal") from None
    if not isinstance(result, dict):
        raise BrokerError("EasyBoss menolak permintaan")
    check_rate_limit(data=result)
    if session_expired_response(result):
        raise SessionExpired("Sesi EasyBoss kedaluwarsa")
    if key == "options" and result.get("errors"):
        raise ShippingInputError(SHOPEE_NOT_READY)
    if key in ("save","arrange"):
        logger.warning("EasyBoss write response stage=%s category=%s schema=%s",key,result_category(result),response_summary(result))
    if key == "save":
        validate_saved(result)
    elif key!="arrange" and result.get("result") is not True and result.get("result") != "success":
        raise BrokerError("EasyBoss menolak permintaan")
    return result

def exact_order(result, target):
    items = result.get("packageList")
    if type(result.get("total")) is int and result["total"] == 0 and items == []:
        raise OrderNotFound(NOT_FOUND_HINT)
    if type(result.get("total")) is not int or result["total"] != 1 or not isinstance(items, list) or len(items) != 1:
        raise Denied("Pesanan tidak ditemukan atau ambigu")
    row = items[0]
    if not isinstance(row, dict) or not isinstance(row.get("orderInfo"), dict):
        raise BrokerError("Skema pesanan berubah")
    info = row["orderInfo"]
    package_id = str(row.get("opOrderPackageId", ""))
    if (info.get("platformOrderSn") != target.order_id or str(row.get("shopId")) != target.store_id
        or (info.get("shopId") is not None and str(info["shopId"]) != target.store_id)
        or not re.fullmatch(ID_PATTERN, package_id) or len(package_id) > 100 or row.get("opOrderPackageId") is None):
        raise OrderNotFound(NOT_FOUND_HINT)
    return row, info, package_id

def exact_label_order(result,target):
    package_id=getattr(target,"package_id",None)
    if package_id is None:
        return exact_order(result,target)
    items=result.get("packageList")
    total=result.get("total")
    if not isinstance(items,list) or type(total) is not int or total!=len(items) or total>5:
        raise Denied("Daftar paket tidak lengkap")
    matches=[r for r in items if isinstance(r,dict) and str(r.get("opOrderPackageId"))==package_id]
    if len(matches)!=1:
        raise OrderNotFound(NOT_FOUND_HINT)
    return exact_order({"total":1,"packageList":matches},target)


def blocked(row, info):
    return (row.get("isSplit") != 0 or any(row.get(k) for k in ("isOnHoldOrder", "isPendingStatus", "cancelOrder", "returnOrder"))
            or str(row.get("isIsolation")) == "1" or info.get("gmtRefund") or info.get("opOrderReturns")
            or str(info.get("appRefundStatus") or "0") != "0")

def preview(row, info, package_id, target, cookies):
    secrets = [c["value"] for c in cookies]
    return {"order_id": target.order_id, "store_id": target.store_id, "package_id": package_id,
            "platform": safe_value(info.get("platform"), secrets),
            "courier": safe_value(row.get("logisticsName") or row.get("shippingMethodName") or row.get("logisticsProductName") or row.get("logisticsCompany"), secrets),
            "collection_method": safe_value(row.get("deliveryOption") or row.get("packageCollectionMethod"), secrets),
            "supported_methods": ["platform_default"] if info.get("platform") in LABEL_STATES and not blocked(row, info) and not raw_shopee_booked(row, info) else [],
            "pickup_dropoff_selection_available": False,
            "label_available": label_allowed(row, info)}

def label_allowed(row, info):
    from seller.mcp_read import normalized_status
    state=normalized_status({**info,**{k:row.get(k) for k in ("platformPackageStatus","cancelOrder","returnOrder","appPackageOperateStatus")}},"all")
    if state in ("cancelled","return","unpaid"):
        return False
    returns=info.get("opOrderReturns")
    closed_returns=(state=="completed" and isinstance(returns,list) and bool(returns)
        and all(isinstance(r,dict) and (r.get("status"),r.get("platformReturnStatus")) in
                (("fail","CANCELLED"),("closed","RETURN_OR_REFUND_REQUEST_CANCEL")) for r in returns))
    # Keep active refund/return, isolation and pending guards. Split packages
    # are eligible only with issued tracking and exact package identity.
    guard_row={**row,"isSplit":0} if row.get("isSplit")==1 and row.get("logisticsNo") and row.get("opOrderPackageId") else row
    guard_info={**info,"opOrderReturns":[]} if closed_returns else info
    if blocked(guard_row,guard_info):
        return False
    platform = info.get("platform")
    if platform == "shopee" and info.get("platformOrderStatus") == "PROCESSED":
        return ((raw_shopee_booked(row, info) or
                (row.get("appPackageOperateStatus") == "wait_ship" and bool(row.get("logisticsNo")))))
    if platform == "lazada" and info.get("platformOrderStatus") == "pending":
        return row.get("platformPackageStatus") in LABEL_STATES["lazada"]
    return (platform in LABEL_STATES
            and info.get("platformOrderStatus") in LABEL_STATES[platform]
            and (platform != "lazada" or not row.get("platformPackageStatus") or row["platformPackageStatus"] in LABEL_STATES[platform]))

def pdf_label(result, package_id):
    labels = result.get("opPackageIdAndWaybillPdfDataBase64Map")
    if result.get("errors") or not isinstance(labels, dict) or set(labels) != {package_id}:
        raise BrokerError("Resi tidak tersedia")
    value = labels[package_id]
    try:
        if not isinstance(value, str) or len(value) > 6_000_000 or not base64.b64decode(value, validate=True).startswith(b"%PDF-"):
            raise ValueError()
    except (ValueError, TypeError):
        raise BrokerError("PDF resi tidak valid") from None
    return {"available": True, "pdf_base64": value}

def execute(db, broker, user, action: Action, target, *, channel="dashboard", auto_generation=None):
    if action == "arrange" and not target.dry_run:
        # Confirmed mutations and uncertain sends must never be replayed.
        return _execute_once(db, broker, user, action, target, channel=channel, auto_generation=auto_generation)
    recovery = {}
    try:
        return _execute_once(db, broker, user, action, target, channel=channel, recovery=recovery, auto_generation=auto_generation)
    except SessionExpired:
        run_account(db, broker, target.account_id, "status", {},
                    rejected_cookie=recovery.get("ciphertext"))
        recovery = {}
        try:
            return _execute_once(db, broker, user, action, target, channel=channel, recovery=recovery, auto_generation=auto_generation)
        except SessionExpired:
            invalidate_rejected_read_session(db, target.account_id, recovery.get("ciphertext"))
            raise


def claim_filter(key, stamp, pid):
    return (OrderWriteIntent.account_id==key[0],OrderWriteIntent.store_id==key[1],
            OrderWriteIntent.order_id==key[2],OrderWriteIntent.created_at==stamp,
            OrderWriteIntent.package_id==pid)


def require_owned_claim(db, key, stamp, pid):
    current=db.scalar(select(OrderWriteIntent.package_id).where(*claim_filter(key,stamp,pid)))
    db.rollback()
    if current!=pid:
        raise ShippingConflict(BUSY)


def _execute_once(db, broker, user, action: Action, target, *, channel, recovery=None, auto_generation=None):
    actor_id = user.id
    account_id = target.account_id if db.get(EasyBossAccount, target.account_id) else None
    outcome = "denied"
    claim_key = (target.account_id, target.store_id, target.order_id)
    claimed = sent = False
    pending_tracking=False
    operation = "order_" + action
    if action == "arrange" and target.dry_run:
        operation += "_dry_run"
    try:
        if action == "arrange" and not target.dry_run and not target.confirm:
            raise Denied("Konfirmasi wajib")
        check_access(db, actor_id, target, action == "arrange")
        with broker._locked(target.account_id):
            context, ciphertext = check_access(db, actor_id, target, action == "arrange")
            if recovery is not None:
                recovery["ciphertext"] = ciphertext
            cookies = broker._box.open(ciphertext, purpose="cookie", account_id=target.account_id)
            broker._identity(context, cookies, "cookie")
            if action=="arrange":
                reconcile(db,broker,cookies,target,actor_id,channel)
            tab = "waitProcess" if action == "arrange" else "all"
            found=xhr(broker, cookies, "search", target.order_id, tab=tab)
            row, info, pid = (exact_label_order if action=="label" else exact_order)(found,target)
            if action!="label":
                require_tiktok_active(broker,cookies,info.get("platform"),target.store_id)
            details = preview(row, info, pid, target, cookies)
            if action == "options" and details["supported_methods"]:
                try:
                    pending_row, pending_info, pending_pid = exact_order(
                        xhr(broker, cookies, "search", target.order_id, tab="waitProcess"), target)
                    if pending_pid != pid or pending_info.get("platform") != info.get("platform") or blocked(pending_row, pending_info) or raw_shopee_booked(pending_row, pending_info):
                        raise Denied("Paket berubah")
                except Denied:
                    details["supported_methods"] = []
            if action == "options" and details["supported_methods"]:
                platform = info.get("platform")
                if platform == "shopee":
                    options = shopee_options(xhr(broker, cookies, "options", target.order_id, pid), pid)
                    details.update(options.public(cookies))
                elif platform == "tiktok":
                    details.update(supported_methods=["platform_default", "pickUp", "dropOff"], pickup_dropoff_selection_available=True)
                # Native empty Shopee options are not evidence of a new method.
                if platform != "lazada":
                    methods = details["supported_methods"]
                    if "dropOff" in methods:
                        details["default_method"] = "dropOff"
                        details["supported_methods"] = [m for m in methods if m != "platform_default"]
                    elif methods == ["platform_default"] and pending_row.get("deliveryOption") == "dropOff":
                        details["default_method"] = "platform_default"
                    else:
                        details["default_method"] = None
                        details["supported_methods"] = (["pickUp"] if methods == ["platform_default"] and pending_row.get("deliveryOption") == "pickUp"
                                                        else [m for m in methods if m != "platform_default"])
                else:
                    details["default_method"] = "platform_default"
            if action == "arrange":
                if auto_generation is not None:
                    from seller.auto_orders import guard
                    guard(db,target,actor_id,auto_generation,row,info)
                if raw_shopee_booked(row, info):
                    raise ShippingInputError("Pengiriman sudah diatur di Shopee. Periksa status dan cetak resi; jangan proses ulang.")
                if not details["supported_methods"]:
                    raise Denied("Kontrak pengiriman belum tersedia atau pesanan tidak memenuhi syarat")
                def read_contract(key, params=None):
                    return xhr(broker, cookies, key, target.order_id, pid, params=params)
                save, arrange = shipping_plan(row, info, pid, target, read_contract)
                effective_method = "dropOff" if target.method == "platform_default" and info.get("platform") != "lazada" else target.method
                details["method"] = effective_method
                plan = [save, arrange, sha256(ciphertext.encode()).hexdigest(), info.get("platform"),
                        info.get("platformOrderStatus"), row.get("deliveryOption"), row.get("logisticsNo"),
                        row.get("appPackageOperateStatus"), row.get("platformPackageStatus")]
                if not target.dry_run:
                    verify_intent(broker._box, actor_id, target, pid, plan)
                    # Reserve across REST/MCP processes as well as broker threads.
                    # A committed unique key prevents duplicate non-idempotent calls;
                    # the transaction ends before identity recheck and upstream HTTP.
                    from seller.models import now
                    stamp = now()
                    db.add(OrderWriteIntent(account_id=target.account_id, store_id=target.store_id,
                                            order_id=target.order_id, package_id=pid, created_at=stamp))
                    audit(db, actor_id, operation, "started", account=account_id, order_id=target.order_id, channel=channel, created_at=stamp,
                          store_id=target.store_id, target_id=target.order_id,
                          detail={"method": getattr(target, "method", None), "dry_run": getattr(target, "dry_run", None), "attempt_at":attempt_at(stamp)})
                    try:
                        db.commit()
                    except IntegrityError:
                        db.rollback()
                        raise ShippingConflict(BUSY) from None
                    claimed = True
                    if check_access(db, actor_id, target, True) != (context, ciphertext):
                        raise Denied("Sesi berubah")
                    require_tiktok_active(broker,cookies,info.get("platform"),target.store_id)
                    if auto_generation is not None:
                        guard(db,target,actor_id,auto_generation,row,info)
                    from seller.erp_provider_fence import lease
                    with lease(target.account_id, target.store_id, "arrange") as shared:
                        if save is not None:
                            require_owned_claim(db,claim_key,stamp,pid)
                            xhr(broker, cookies, "save", target.order_id, pid, params=save)
                            if check_access(db, actor_id, target, True) != (context, ciphertext):
                                raise Denied("Sesi berubah setelah penyimpanan metode")
                            if auto_generation is not None:
                                guard(db,target,actor_id,auto_generation,row,info)
                        require_owned_claim(db,claim_key,stamp,pid)
                        outcome = "unknown"
                        sent = True
                        try:
                            result = xhr(broker, cookies, "arrange", target.order_id, pid, params=arrange)
                            validate_arranged(result, pid)
                        except RateLimited:
                            raise
                        except BrokerError as exc:
                            if arranged(row,info) or not confirm_readback(broker,cookies,target,pid,info.get("platform")):
                                if isinstance(exc,ShippingPendingError):
                                    pending_tracking=True
                                    raise
                                if auto_generation is not None and isinstance(exc,ShippingRejectedError):
                                    raise
                                raise ShippingResultError("Hasil proses EasyBoss belum terverifikasi. Tunggu pemeriksaan status sebelum mencoba ulang.") from None
                        if shared is not None:
                            if not confirm_readback(broker,cookies,target,pid,info.get("platform")):
                                raise ShippingResultError("Hasil EasyBoss belum terverifikasi; jangan ulangi.")
                            shared["verified"] = True
                        outcome = "ok"
                        details["arranged"] = True
                else:
                    details.update(dry_run=True, arranged=False,
                                   save_delivery_option=save is not None,
                                   intent_token=issue_intent(broker._box, actor_id, target, pid, plan))
            elif action == "label":
                if not details["label_available"]:
                    raise Denied("Resi belum tersedia")
                if check_access(db, actor_id, target, False) != (context, ciphertext):
                    raise Denied("Sesi berubah")
                if isinstance(target, ERPLabelOrder):
                    from seller.erp_label import ensure_printable
                    ensure_printable(db, target, row, pid)
                details.update(pdf_label(xhr(broker, cookies, "label", target.order_id, pid), pid))
                if isinstance(target, ERPLabelOrder):
                    from seller.erp_label import validate_thermal
                    validate_thermal(details["pdf_base64"])
            if check_access(db, actor_id, target, action == "arrange") != (context, ciphertext):
                raise Denied("Sesi berubah")
            if action=="label" and (channel=="dashboard" or isinstance(target, ERPLabelOrder)):
                from seller.order_label_history import record_print
                details["seller_printed_at"]=record_print(db,target,pid)
            outcome = "ok"
            return details
    except (IdentityMismatch, SecretError):
        db.rollback()
        a = db.get(EasyBossAccount, account_id, with_for_update=True)
        a.state = "quarantined"
        a.cookie_ciphertext = None
        session = db.get(Session, account_id)
        if session:
            db.delete(session)
        raise Denied("Identitas akun tidak cocok") from None
    except Denied:
        raise
    except OperationalError:
        db.rollback()
        if outcome not in ("unknown", "ok"):
            outcome = "failed"
        raise BrokerError("Database sedang sibuk") from None
    except BrokerError:
        if outcome != "unknown":
            outcome = "failed"
        raise
    finally:
        # Saving the delivery method is not arranging a shipment. A claim can
        # be released if arrange was never sent; uncertain arrange calls require
        # independent status reconciliation before a fresh preview can retry.
        if claimed and not sent:
            db.execute(delete(OrderWriteIntent).where(*claim_filter(claim_key,stamp,pid)))
        audit(db, actor_id, operation, outcome, account=account_id, order_id=target.order_id, channel=channel,
                          store_id=target.store_id, target_id=target.order_id,
                          detail={"method": getattr(target, "method", None), "dry_run": getattr(target, "dry_run", None),
                                  **({"pending_tracking":True} if pending_tracking else {}),
                                  **({"attempt_at":attempt_at(stamp)} if claimed else {})})
        db.commit()
