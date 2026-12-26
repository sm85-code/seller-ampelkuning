"""Recover uncertain single-package arrangements without replaying mutations.

The reservation's started audit and exact package identity survive process restarts.
Only a new preview can release an old uncertain claim. Existing successful claims
are never retried. No upstream writes are performed by reconciliation.
"""
from datetime import timedelta, timezone
from types import SimpleNamespace
from sqlalchemy import select
from seller.models import AuditLog, OrderWriteIntent, now
from seller.easyboss import BrokerError, RateLimited
from seller.shipping_contract import ShippingConflict

RETRY_AFTER = timedelta(minutes=5)  # longer than an upstream request and the old preview token
CRASH_AFTER = timedelta(minutes=15)
DELAY_AFTER = timedelta(minutes=30)
BUSY = "Pengiriman sedang diproses atau menunggu verifikasi EasyBoss. Coba lagi setelah pemeriksaan selesai."
ALREADY = "Pengiriman sudah terverifikasi di EasyBoss. Perbarui daftar pesanan atau cetak resi; jangan proses ulang."
NOT_READY = "Status paket belum terverifikasi siap diproses ulang. Periksa pesanan di EasyBoss terlebih dahulu."


def age(stamp):
    return now() - stamp.replace(tzinfo=timezone.utc)


def attempt_at(stamp):
    return stamp.replace(tzinfo=timezone.utc).isoformat()


def intent_state(db, intent):
    """Inspect only audit rows belonging to the committed reservation."""
    q=select(AuditLog).where(AuditLog.account_id==intent.account_id,
        AuditLog.store_id==intent.store_id,AuditLog.target_id==intent.order_id,
        AuditLog.created_at>=intent.created_at,
        AuditLog.operation.in_(("order_arrange","order_arrange_reconciled")))
    records=list(db.scalars(q.order_by(AuditLog.created_at,AuditLog.id)))
    origin=next((x for x in records if x.operation=="order_arrange" and x.outcome=="started"
                 and x.created_at==intent.created_at),None)
    if origin is None:
        return "unverified"
    marker=attempt_at(intent.created_at)
    def belongs(x):
        detail=x.detail or {}
        # Legacy audit rows predate the explicit attempt marker; only use the
        # original actor/channel. New attempts are matched exactly, including
        # final outcomes from a worker that resumed after a crash recovery.
        if x.operation=="order_arrange_reconciled":
            return detail.get("attempt_at")==marker
        return (x.actor_id==origin.actor_id and x.channel==origin.channel
                and detail.get("attempt_at")==((origin.detail or {}).get("attempt_at")))
    if any(x.outcome=="ok" and belongs(x) for x in records):
        return "processed"
    terminal=next((x for x in records if x.operation=="order_arrange" and x.outcome=="unknown"
                   and belongs(x)),None)
    if terminal is not None:
        return "retry" if age(terminal.created_at)>=(DELAY_AFTER if (terminal.detail or {}).get("pending_tracking") else RETRY_AFTER) else "busy"
    return "retry" if age(intent.created_at)>=CRASH_AFTER else "busy"


def may_preview(db, intent):
    return intent_state(db,intent)=="retry"


def arranged(row,info):
    from seller.mcp_read import normalized_status
    return bool((row.get("logisticsNo") or row.get("trackingNo") or info.get("trackingNo") or info.get("logisticsNo"))
                and normalized_status({**info,**row},"all") in ("to_ship","shipping","completed"))


def unarranged(row,info):
    from seller.auto_orders import candidate, has_blocking_evidence
    from seller.order_actions import blocked
    platform=info.get("platform")
    # Require positive native package state for recovery, not missing evidence.
    ready={"shopee":("LOGISTICS_READY","READY_TO_SHIP"),
           "tiktok":("TO_FULFILL","AWAITING_SHIPMENT"),"lazada":("pending",)}
    rule=SimpleNamespace(platform=platform,store_id=str(row.get("shopId")),courier="")
    return (row.get("platformPackageStatus") in ready.get(platform,())
            and not blocked(row,info)
            and not any(has_blocking_evidence(source) for source in (row,info))
            and candidate({**info,**row},rule))


def reconcile(db, broker, cookies, target, actor_id, channel):
    from seller.order_actions import exact_order, xhr
    from seller.auth import audit
    key=(target.account_id,target.store_id,target.order_id)
    intent=db.get(OrderWriteIntent,key,populate_existing=True)
    if intent is None:
        db.rollback()
        return
    stamp,pid=intent.created_at,intent.package_id
    state=intent_state(db,intent)
    db.rollback()
    if state=="processed":
        raise ShippingConflict(ALREADY)
    # Read current exact identity even if the prior attempt is recent. Positive
    # booking evidence is safe to recognize immediately, but never release early.
    row,info,actual=exact_order(xhr(broker,cookies,"search",target.order_id,tab="all"),target)
    if actual!=pid:
        raise ShippingConflict(NOT_READY)
    if arranged(row,info):
        current=db.get(OrderWriteIntent,key,with_for_update=True,populate_existing=True)
        if current and current.created_at==stamp:
            audit(db,actor_id,"order_arrange_reconciled","ok",account=key[0],
                  order_id=key[2],store_id=key[1],target_id=key[2],channel=channel,
                  detail={"resolution":"already_processed","package_id":pid,"attempt_at":attempt_at(stamp)})
            db.commit()
        raise ShippingConflict(ALREADY)
    if state!="retry":
        raise ShippingConflict(BUSY if state=="busy" else NOT_READY)
    if not target.dry_run:
        raise ShippingConflict("Mulai simulasi baru untuk memeriksa dan melepaskan percobaan sebelumnya.")
    if not unarranged(row,info):
        raise ShippingConflict(NOT_READY)
    other,other_info,other_pid=exact_order(xhr(broker,cookies,"search",target.order_id,tab="waitProcess"),target)
    if other_pid!=pid or other_info.get("platform")!=info.get("platform") or not unarranged(other,other_info):
        raise ShippingConflict(NOT_READY)
    # The two live reads happened without a database lock. Recheck reservation
    # identity and audit under lock before removing it, so a new claim cannot
    # be deleted by a concurrent preview.
    current=db.get(OrderWriteIntent,key,with_for_update=True,populate_existing=True)
    if not current or current.created_at!=stamp or intent_state(db,current)!="retry":
        raise ShippingConflict(BUSY)
    db.delete(current)
    audit(db,actor_id,"order_arrange_retry_released","ok",account=key[0],
          order_id=key[2],store_id=key[1],target_id=key[2],channel=channel,
          detail={"resolution":"verified_unarranged","package_id":pid,"attempt_at":attempt_at(stamp)})
    db.commit()


def confirm_readback(broker,cookies,target,pid,platform):
    """A write response may be missing fields even after actual success."""
    from seller.order_actions import exact_order,xhr
    try:
        row,info,actual=exact_order(xhr(broker,cookies,"search",target.order_id,tab="all"),target)
        return actual==pid and info.get("platform")==platform and arranged(row,info)
    except RateLimited:
        raise
    except BrokerError:
        return False
