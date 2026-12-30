"""Per-order automation state, persisted in the existing account-scoped audit log."""
from datetime import timedelta, timezone

from sqlalchemy import select

from seller.auth import audit
from seller.easyboss import BrokerError
from seller.models import AuditLog, OrderWriteIntent, now

MAX_ATTEMPTS = 4
BACKOFF = (5, 15, 60, 60)
TERMINAL = ("verified", "cancelled")
OPERATIONS = ("order_auto_attempt", "order_auto_status", "order_arrange", "order_arrange_reconciled")


def history(db, account_id, store_id):
    result = {}
    rows = db.scalars(select(AuditLog).where(
        AuditLog.account_id == account_id, AuditLog.store_id == store_id,
        AuditLog.order_id.is_not(None), AuditLog.operation.in_(OPERATIONS),
    ).order_by(AuditLog.created_at, AuditLog.id))
    for row in rows:
        item = result.get(row.order_id)
        auto = row.channel == "system"
        if item is None:
            if not auto or row.operation not in ("order_auto_attempt", "order_arrange") or row.outcome != "started":
                continue
            item = result[row.order_id] = dict(order_id=row.order_id, attempts=0,
                state="failed", reason="interrupted", updated_at=row.created_at, marked=False, observed=False)
        # A positively verified or cancelled order cannot be reopened by a later stale error.
        if item["state"] in TERMINAL:
            continue
        if row.operation == "order_auto_attempt" and auto:
            item.update(attempts=item["attempts"]+1, state="failed", reason="interrupted",
                        updated_at=row.created_at, marked=True)
        elif row.operation == "order_auto_status" and auto:
            item.update(state=row.outcome, reason=(row.detail or {}).get("reason", "unconfirmed"),
                        updated_at=row.created_at, observed=True)
        elif row.operation == "order_arrange" and auto and row.outcome == "started" and not item["marked"]:
            item.update(attempts=item["attempts"]+1, state="failed", reason="interrupted", updated_at=row.created_at)
        elif row.operation == "order_arrange" and auto and row.outcome == "unknown":
            pending = (row.detail or {}).get("pending_tracking")
            item.update(state="waiting_tracking" if pending else "failed",
                        reason="tracking_pending" if pending else "unconfirmed", updated_at=row.created_at)
        elif row.operation in ("order_arrange", "order_arrange_reconciled") and row.outcome == "ok":
            item.update(state="verified", reason="confirmed", updated_at=row.created_at)
    for item in result.values():
        if item["state"] == "failed" and item["attempts"] >= MAX_ATTEMPTS:
            item.update(state="review", reason="attempt_limit")
    return result


def due(item):
    if item["state"] in TERMINAL:
        return False
    if item["state"] == "review" and not item["observed"]:
        return True
    delay = 60 if item["state"] == "review" else 30 if item["state"] == "waiting_tracking" else BACKOFF[min(max(item["attempts"]-1, 0), MAX_ATTEMPTS-1)]
    if item["reason"] == "status_unavailable":
        delay = max(delay, 30)
    return now() >= item["updated_at"].replace(tzinfo=timezone.utc) + timedelta(minutes=delay)


def event(db, rule, order, state, reason=None):
    audit(db, rule.actor_id, "order_auto_attempt" if state == "started" else "order_auto_status",
          state, account=rule.account_id, store_id=rule.store_id, order_id=order, target_id=order,
          channel="system", detail={"reason": reason} if reason else None)
    db.commit()


def live_status(db, broker, rule, order, reader):
    data = reader(db, broker, rule.account_id, "order_detail", {"order_number": order})
    rows = data.get("orders", [])
    if len(rows) != 1:
        raise BrokerError("Pesanan tidak dapat diverifikasi")
    row = rows[0]
    intent = db.get(OrderWriteIntent, (rule.account_id, rule.store_id, order))
    if (row.get("platformOrderSn") != order or str(row.get("shopId")) != rule.store_id
            or row.get("platform") != rule.platform or
            (intent is not None and str(row.get("opOrderPackageId")) != intent.package_id)):
        raise BrokerError("Identitas pesanan tidak dapat diverifikasi")
    status = row.get("order_status")
    if status in ("cancelled", "return"):
        return "cancelled", "cancelled" if status == "cancelled" else "returned"
    if (status in ("to_ship", "shipping", "completed")
            or any(isinstance(row.get(k), str) and row[k].strip() for k in ("logisticsNo", "trackingNo"))):
        return "verified", "confirmed"
    if row.get("platformPackageStatus") in ("LOGISTICS_REQUEST_CREATED", "AWAITING_COLLECTION"):
        return "waiting_tracking", "tracking_pending"
    from seller.auto_orders import candidate
    if candidate(row, rule):
        return "ready", "unconfirmed"
    return "review", "not_ready"


def public_orders(db, rule):
    rows = history(db, rule.account_id, rule.store_id)
    return [{k: item[k] for k in ("order_id", "attempts", "state", "reason", "updated_at")}
            for item in sorted(rows.values(), key=lambda x: x["updated_at"], reverse=True)]
