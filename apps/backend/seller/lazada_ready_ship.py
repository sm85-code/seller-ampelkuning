"""Lazada's explicit, human-only packed -> ready_to_ship confirmation.

The legacy EasyBoss adapter and its historical successful Lazada wait_ship
dispatch establish the fixed shipPackages form. No generic XHR, MCP or worker
entry point exposes this action. Every send requires fresh exact-package proof,
a bound confirmation token and a durable per-package reservation.
"""
import json
import time
from hashlib import sha256

from pydantic import Field
from sqlalchemy.exc import IntegrityError, OperationalError

from seller.auth import audit
from seller.crypto import SecretError
from seller.easyboss import BrokerError, Denied, IdentityMismatch
from seller.models import EasyBossAccount, NativeDispatch, Session, SyncDataset, now
from seller.order_actions import ID_PATTERN, OrderTarget, blocked, check_access, exact_order, xhr
from seller.shipping_contract import (
    ShippingConflict, ShippingInputError, ShippingResultError, issue_intent, verify_intent,
)
from seller.store_visibility import is_hidden
from seller.sync_engine import WRITE, eligible

ACTION = "lazada_ready_ship"
UNKNOWN = "Konfirmasi Siap Kirim belum terverifikasi. Periksa status pesanan di EasyBoss; jangan kirim ulang."
DUPLICATE = "Konfirmasi Siap Kirim sudah pernah dikirim atau masih diperiksa. Periksa status di EasyBoss; jangan kirim ulang."


class ReadyShipOrder(OrderTarget):
    package_id: str = Field(min_length=1, max_length=100, pattern=ID_PATTERN)
    dry_run: bool = True
    confirm: bool = False
    intent_token: str | None = Field(None, max_length=4096)


def access(db, actor, target):
    context = check_access(db, actor, target, True)
    if is_hidden(db, target.account_id, "lazada", target.store_id):
        raise Denied("Toko tidak tersedia")
    db.rollback()
    return context


def read_package(broker, cookies, target):
    row, info, pid = exact_order(xhr(broker, cookies, "search", target.order_id, tab="all"), target)
    if pid != target.package_id or info.get("platform") != "lazada":
        raise Denied("Identitas paket Lazada berubah")
    return row, info


def packed_plan(row, info, cipher):
    if (info.get("platformOrderStatus") not in ("pending", "packed")
            or row.get("platformPackageStatus") != "packed"
            or row.get("appPackageOperateStatus") != "wait_ship"
            or row.get("isShipped") not in (None, False, 0, "0", "")
            or not row.get("logisticsNo") or blocked(row, info)):
        raise ShippingInputError("Siap Kirim hanya tersedia untuk paket Lazada berstatus Dikemas yang belum dikirim.")
    return [ACTION, sha256(cipher.encode()).hexdigest(), info.get("platformOrderStatus"),
            row.get("platformPackageStatus"), row.get("appPackageOperateStatus"),
            row.get("logisticsNo"), row.get("isShipped")]


def reservation_key(target):
    return sha256(json.dumps([ACTION, target.account_id, target.store_id, target.order_id,
                              target.package_id], separators=(",", ":")).encode()).hexdigest()


def verify_response(result, pid):
    if (result.get("successCount") not in (1, "1")
            or result.get("failedCount") not in (0, "0")
            or result.get("error") or result.get("errors") or result.get("errorMap")
            or ("successOpOrderPackageIds" in result
                and result["successOpOrderPackageIds"] not in ([pid], [int(pid)] if pid.isdigit() else [pid]))):
        raise ShippingResultError(UNKNOWN)


def readback(broker, cookies, target):
    for attempt in range(3):
        row, info = read_package(broker, cookies, target)
        if (row.get("platformPackageStatus") == "ready_to_ship"
                and info.get("platformOrderStatus") in ("pending", "packed", "ready_to_ship")
                and not blocked(row, info)):
            return {k: v for k, v in {
                "platformOrderStatus": info.get("platformOrderStatus"),
                "platformPackageStatus": row.get("platformPackageStatus"),
                "appPackageOperateStatus": row.get("appPackageOperateStatus"),
                "isShipped": row.get("isShipped"),
                "order_status": "to_ship", "order_phase": "ready_to_ship",
            }.items() if v is not None}
        if attempt < 2:
            time.sleep(0.5)
    raise ShippingResultError(UNKNOWN)


def invalidate_snapshot(db, target, verified):
    # Fence stale in-flight baseline refreshes. Patch only the confirmed package
    # in an existing snapshot; do not change totals, other accounts or timestamps
    # that represent a complete upstream read.
    db.get(EasyBossAccount, target.account_id, with_for_update=True)
    slot = db.get(SyncDataset, (target.account_id, "orders:lazada"),
                  with_for_update=True, populate_existing=True)
    if slot is None:
        return
    if verified and isinstance(slot.snapshot, list):
        slot.snapshot = [
            {**row, **verified} if (
                str(row.get("shopId")) == target.store_id
                and str(row.get("opOrderPackageId")) == target.package_id
                and row.get("platformOrderSn") == target.order_id
                and row.get("platform") == "lazada"
                and row.get("order_phase") == "packed"
            ) else row for row in slot.snapshot
        ]
    slot.error_code = "order_changed"
    slot.lease_token = slot.lease_until = None
    slot.status = "queued" if eligible(db, target.account_id, "orders:lazada") else "failed"
    slot.attempts, slot.priority = 0, WRITE
    slot.updated_at = slot.due_at = slot.requested_at = now()


def execute_ready_ship(db, broker, user, target):
    actor = user.id
    aid = target.account_id if db.get(EasyBossAccount, target.account_id) else None
    key = reservation_key(target)
    operation = "order_ready_ship_dry_run" if target.dry_run else "order_ready_ship"
    outcome = "denied"
    claimed = sent = False
    verified = None
    try:
        if not target.dry_run and not target.confirm:
            raise Denied("Konfirmasi wajib")
        access(db, actor, target)
        with broker._locked(target.account_id):
            context, cipher = access(db, actor, target)
            cookies = broker._box.open(cipher, purpose="cookie", account_id=target.account_id)
            broker._identity(context, cookies, "cookie")
            row, info = read_package(broker, cookies, target)
            plan = packed_plan(row, info, cipher)
            if db.get(NativeDispatch, key):
                raise ShippingConflict(DUPLICATE)
            db.rollback()
            if target.dry_run:
                outcome = "ok"
                return {"dry_run": True, "order_id": target.order_id, "package_id": target.package_id,
                        "intent_token": issue_intent(broker._box, actor, target, target.package_id, plan)}
            verify_intent(broker._box, actor, target, target.package_id, plan)
            db.add(NativeDispatch(token_hash=key, account_id=target.account_id, actor_id=actor,
                                  action=ACTION, status="reserved"))
            audit(db, actor, operation, "started", account=aid, order_id=target.order_id,
                  store_id=target.store_id, target_id=target.order_id,
                  detail={"package_id": target.package_id, "platform": "lazada"})
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                raise ShippingConflict(DUPLICATE) from None
            claimed = True
            if access(db, actor, target) != (context, cipher):
                raise Denied("Sesi berubah")
            row, info = read_package(broker, cookies, target)
            if packed_plan(row, info, cipher) != plan:
                raise Denied("Status paket berubah")
            outcome = "unknown"
            sent = True
            result = xhr(broker, cookies, "ready_ship", target.order_id, target.package_id)
            verify_response(result, target.package_id)
            verified = readback(broker, cookies, target)
            if access(db, actor, target) != (context, cipher):
                raise Denied("Sesi berubah")
            outcome = "ok"
            return {"dry_run": False, "ready_to_ship": True, "order_phase": "ready_to_ship"}
    except (IdentityMismatch, SecretError):
        db.rollback()
        account = db.get(EasyBossAccount, aid, with_for_update=True)
        account.state = "quarantined"
        account.cookie_ciphertext = None
        session = db.get(Session, aid)
        if session:
            db.delete(session)
        raise Denied("Identitas akun tidak cocok") from None
    except Denied:
        raise
    except OperationalError:
        db.rollback()
        if not sent:
            outcome = "failed"
        raise BrokerError("Database sedang sibuk") from None
    except BrokerError:
        if not sent:
            outcome = "failed"
        raise
    finally:
        if claimed:
            dispatch = db.get(NativeDispatch, key)
            if sent:
                dispatch.status = "accepted" if outcome == "ok" else "unknown"
                invalidate_snapshot(db, target, verified if outcome == "ok" else None)
            else:
                db.delete(dispatch)
        audit(db, actor, operation, outcome, account=aid, order_id=target.order_id,
              store_id=target.store_id, target_id=target.order_id,
              detail={"package_id": target.package_id, "platform": "lazada"})
        db.commit()
