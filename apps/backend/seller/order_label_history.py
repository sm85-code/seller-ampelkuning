"""Overlay local successful PDF retrievals on scoped order projections."""
from datetime import datetime, timedelta, timezone
from typing import Literal

PrintStatus = Literal["all", "unprinted", "printed"]
from sqlalchemy import select, func, tuple_
from seller.models import OrderLabelPrint, now


def native_stamp(value):
    # EasyBoss uses UTC+8 for space-separated wall-clock timestamps.
    if not isinstance(value,str) or not value:
        return None
    try:
        stamp=datetime.fromisoformat(value)
        if stamp.tzinfo is None:
            stamp=stamp.replace(tzinfo=timezone(timedelta(hours=8)) if " " in value else timezone.utc)
        return stamp.astimezone(timezone.utc)
    except (ValueError,OverflowError):
        return None


def record_print(db,target,package_id):
    stamp=now()
    db.add(OrderLabelPrint(account_id=target.account_id,store_id=target.store_id,
        order_id=target.order_id,package_id=package_id,printed_at=stamp))
    return stamp.isoformat()


def identity(row):
    return tuple(str(row.get(k) or "") for k in ("shopId","platformOrderSn","opOrderPackageId"))


def attach_prints(db,account_id,result):
    rows=result["orders"]
    keys={identity(row) for row in rows}
    keys={k for k in keys if all(k)}
    local={}
    if keys:
        m=OrderLabelPrint
        local={(store,order,package):stamp.replace(tzinfo=timezone.utc)
               for store,order,package,stamp in db.execute(
                   select(m.store_id,m.order_id,m.package_id,func.max(m.printed_at))
                   .where(m.account_id==account_id,tuple_(m.store_id,m.order_id,m.package_id).in_(keys))
                   .group_by(m.store_id,m.order_id,m.package_id))}
    enriched=[]
    for row in rows:
        seller=local.get(identity(row))
        native=native_stamp(row.get("gmtPrintWaybill"))
        latest=max((v for v in (seller,native) if v is not None),default=None)
        enriched.append({**row,"seller_printed_at":seller.isoformat() if seller else None,
                         "label_printed_at":latest.isoformat() if latest else None})
    return {**result,"orders":enriched}


def filter_prints(db, account_id, rows, status: PrintStatus):
    """Filter the complete scoped list using the same timestamps as the card."""
    if status == "all":
        return rows
    enriched = attach_prints(db, account_id, {"orders": rows})["orders"]
    if status == "printed":
        return [row for row in enriched if row["label_printed_at"] is not None]
    closed = ("cancelled", "return", "unpaid", "cancel_requested")
    return [row for row in enriched if row["label_printed_at"] is None
            and row.get("order_status") not in closed and row.get("order_phase") not in closed
            and (row.get("labelAvailable") is True or row.get("order_status") == "completed"
                 or row.get("logisticsNo") or row.get("trackingNo"))]
