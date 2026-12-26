"""Local, complete order snapshots: filter and aggregate before pagination.
Only the durable sync worker may pull complete upstream order lists.
An exact order-number lookup may use the bounded native search.
"""
from decimal import Decimal
from datetime import timedelta, timezone, datetime
import re
from sqlalchemy import select
from sqlalchemy.orm import undefer
from seller.easyboss import Denied
from seller.models import EasyBossAccount, SyncDataset, now
from seller.order_period import native_bounds
from seller.operational_orders import active_status, newest_order_key
from seller.sync_engine import eligible, default_interval, PLATFORMS, empty_store_stamp
from seller.mcp_catalog import resolve
from seller.order_lifecycle import shopee_booked
from seller.display_data import order_phase
from seller.order_label_history import PrintStatus, filter_prints

def validate(query, order_number):
    resolve("orders", query)
    if not isinstance(order_number,str) or not re.fullmatch(r"[A-Za-z0-9_-]{0,100}",order_number):
        raise Denied("Nomor pesanan tidak valid")


def amount(rows):
    total=Decimal(0)
    missing=0
    for row in rows:
        value=row.get("orderAmount")
        if row.get("currency") not in (None,"","IDR") or type(value) not in (int,float,str) or not re.fullmatch(r"-?[0-9]{1,20}(?:\.[0-9]{1,8})?",str(value)):
            missing+=1
        else:
            total+=Decimal(str(value))
    return {"total_order_amount":None if missing else format(total,"f"),"amount_missing_count":missing}


def request_refresh(db, aid, dataset, slot, force=False):
    """Nonblocking queue request. Respect disabled schedules, retry backoff and leases."""
    if not eligible(db,aid,dataset):
        return False
    if slot is not None:
        if slot.status in ("queued","running"):
            return True
        if not force and (slot.interval_minutes is None or (slot.status=="failed" and slot.due_at.replace(tzinfo=timezone.utc)>now())):
            return False
    # Serialize slot creation with seed_schedules without waiting on the worker.
    if db.scalar(select(EasyBossAccount.id).where(EasyBossAccount.id==aid).with_for_update(skip_locked=True)) is None:
        return True
    current=db.scalar(select(SyncDataset).where(SyncDataset.account_id==aid,SyncDataset.dataset==dataset).with_for_update(skip_locked=True).execution_options(populate_existing=True))
    if current is None:
        if slot is not None:
            return True
        db.add(SyncDataset(account_id=aid,dataset=dataset,status="queued",attempts=0,interval_minutes=default_interval(dataset),due_at=now(),requested_at=now(),updated_at=now()))
    elif current.status not in ("queued","running"):
        if not force and (current.interval_minutes is None or (current.status=="failed" and current.due_at.replace(tzinfo=timezone.utc)>now())):
            return False
        if current.requested_at.replace(tzinfo=timezone.utc)>now()-timedelta(seconds=10):
            return False
        current.status="queued"
        current.attempts=0
        current.due_at=current.requested_at=current.updated_at=now()
    return True


def snapshot_data(db, aid, dataset, force=False):
    slot=db.scalar(select(SyncDataset).where(SyncDataset.account_id==aid,SyncDataset.dataset==dataset).options(undefer(SyncDataset.snapshot)))
    valid=slot is not None and slot.synced_at is not None and isinstance(slot.snapshot,list) and len(slot.snapshot)==slot.row_count
    rows,stamp=(slot.snapshot,slot.synced_at) if valid else (None,None)
    # A freshly verified empty marketplace is not missing order data while its
    # initial order slots are being built. Keep existing complete history intact.
    if not valid and dataset.startswith("orders:"):
        empty_stamp=empty_store_stamp(db,aid,dataset.split(":")[1])
        if empty_stamp is not None:
            return [],empty_stamp,False,False
    stale=not valid or bool(slot.error_code) or stamp.replace(tzinfo=timezone.utc)<=now()-timedelta(minutes=15 if dataset.startswith("orders:") else 30)
    pending=request_refresh(db,aid,dataset,slot,force) if stale or force else slot.status in ("queued","running")
    return rows,stamp,stale,pending


def normalized_row(row):
    # Correct legacy Shopee cached projections without inventing permission to print.
    if shopee_booked(row) and row.get("order_status")=="to_process":
        row={**row,"order_status":"to_ship"}
        row["order_phase"]=order_phase(row)
    return row


def filter_rows(rows, platform, allowed, number, bounds):
    seen=set()
    result=[]
    for row in rows:
        if not isinstance(row,dict) or row.get("platform")!=platform or not row.get("shopId") or not row.get("opOrderPackageId") or not row.get("platformOrderSn"):
            return None
        key=(str(row["shopId"]),str(row["opOrderPackageId"]))
        if key in seen:
            return None
        seen.add(key)
        if (allowed is not None and str(row["shopId"]) not in allowed) or (number and row["platformOrderSn"]!=number):
            continue
        result.append(normalized_row(row))
    return date_rows(result,bounds)


def date_rows(rows,bounds):
    if rows is None or not bounds:
        return rows
    lower,upper=native_bounds(*bounds)
    result=[]
    for row in rows:
        try:
            stamp=datetime.strptime(row.get("gmtOrderStart"),"%Y-%m-%d %H:%M:%S")
        except (ValueError,TypeError):
            return None
        if lower<=stamp<upper:
            result.append(row)
    return result


def lifecycle_tab(row):
    """Verified all-list lifecycle mapping, not a guess based on native queue labels.
    The native submitPlatform queue is loaded separately. Lazada delivered stays
    in waitReceiverConfirm until the platform closes the order.
    """
    status=active_status(row)
    if status in ("cancelled","return"):
        return "closed"
    if status=="shipping" or row.get("order_phase")=="delivered":
        return "waitReceiverConfirm"
    if status=="completed":
        return "finished"
    if row["platform"]=="shopee":
        return {"to_process":"waitProcess","to_ship":"waitShip"}.get(status)
    if status in ("to_process","to_ship","hold"):
        return {"wait_audit":"waitProcess","wait_ship":"waitShip"}.get(row.get("appPackageOperateStatus"))
    return None


def merged_rows(db,aid,baseline,stamp,active,print_status):
    if baseline is None:
        return None
    merged={str(row["opOrderPackageId"]):row for row in baseline}
    # Overlay newer queues only. Absence from an active queue is not deletion.
    for part,qstamp,_,_ in sorted(active.values(),key=lambda value:value[1] or stamp):
        if part is not None and qstamp is not None and qstamp>stamp:
            for row in part:
                merged[str(row["opOrderPackageId"])]=row
    return filter_prints(db,aid,list(merged.values()),print_status)


def snapshot_orders(db,aid,query,bounds,allowed,number="",force=False,print_status: PrintStatus="all",badge_all_time=False):
    from seller.store_visibility import filter_records
    validate(query,number)
    platforms=(query["platform"],) if query["platform"] else PLATFORMS
    tab=query["tab"]
    page,size=query["page"],query["page_size"]
    rows=[];stamps=[];missing=[];stale=False;pending=False
    counts={"to_process":0,"to_ship":0,"shipping":0,"submit_platform":0}
    badge_bounds=None if badge_all_time else bounds
    for platform in platforms:
        source,stamp,old,queued=snapshot_data(db,aid,"orders:"+platform,force)
        stale|=old;pending|=queued
        # Read and validate each snapshot once. Both badge and list scopes
        # share the same account/store/number validation and snapshot generation.
        baseline=filter_rows(filter_records(db,aid,platform,source),platform,allowed,number,None) if source is not None else None
        active={}
        for stage in ("waitProcess","submitPlatform"):
            queue,qstamp,qold,qqueued=snapshot_data(db,aid,"orders:"+platform+":"+stage,force)
            part=filter_rows(filter_records(db,aid,platform,queue),platform,allowed,number,None) if queue is not None else None
            active[stage]=(part,qstamp,qold,qqueued)
            if tab=="all":
                stale|=qold;pending|=qqueued
        def scoped(date_bounds):
            parts={stage:(date_rows(part,date_bounds),qstamp,qold,qqueued)
                   for stage,(part,qstamp,qold,qqueued) in active.items()}
            merged=merged_rows(db,aid,date_rows(baseline,date_bounds),stamp,parts,print_status)
            submit=parts["submitPlatform"][0]
            if submit is not None:
                submit=filter_prints(db,aid,submit,print_status)
            return merged,submit
        filtered,submit=scoped(bounds)
        badge_rows,badge_submit=(filtered,submit) if badge_bounds==bounds else scoped(badge_bounds)
        if filtered is None:
            missing.append(platform)
        else:
            stamps.append(stamp)
        for key,stage in (("to_process","waitProcess"),("to_ship","waitShip"),("shipping","waitReceiverConfirm")):
            if badge_rows is None:
                counts[key]=None
            elif counts[key] is not None:
                counts[key]+=sum(lifecycle_tab(row)==stage for row in badge_rows)
        if badge_submit is None:
            counts["submit_platform"]=None
        elif counts["submit_platform"] is not None:
            counts["submit_platform"]+=len(badge_submit)
        if tab=="submitPlatform":
            part=submit
            _,stamp,old,queued=active["submitPlatform"]
            stale|=old;pending|=queued
            if stamp is not None:
                stamps.append(stamp)
        else:
            part=filtered if tab=="all" or filtered is None else [row for row in filtered if lifecycle_tab(row)==tab]
        if part is None:
            if platform not in missing:
                missing.append(platform)
            continue
        rows.extend(part)
    # Global chronology must be established before pagination, even in active
    # queues and the combined marketplace tab. Deadline remains informational.
    rows.sort(key=newest_order_key,reverse=True)
    total=len(rows)
    display=rows[(page-1)*size:page*size]
    complete=page*size>=total
    return {"orders":[] if missing else display,"total":None if missing else total,
            **({"total_order_amount":None,"amount_missing_count":None} if missing else amount(rows)),
            "page":page,"page_size":size,"complete":not missing and complete,
            "next_page":None if missing or complete or page>=1000 else page+1,
            "per_marketplace_page":False,"scoped_total":allowed is not None,
            "source":"snapshot","synced_at":min(stamps) if stamps else None,
            "stale":stale or bool(missing),"refresh_pending":pending,"missing_platforms":missing,
            "status_counts":counts,"status_counts_period":"all" if badge_bounds is None else "filtered",
            **({"date_from":bounds[0].isoformat(),"date_to":bounds[1].isoformat()} if bounds else {})}


def live_number_result(db,aid,query,allowed,number,live,print_status):
    """Compute only authorized exact-match totals and lifecycle counts before paging."""
    from seller.store_visibility import hidden_ids
    from seller.store_directory import policy
    current=policy(db,aid)
    hidden={p:hidden_ids(db,aid,p) for p in PLATFORMS}
    def permitted(rows):
        return filter_prints(db,aid,[normalized_row(row) for row in rows
            if row["platformOrderSn"]==number and (not query["platform"] or row["platform"]==query["platform"])
            and not current.missing(row["shopId"],row["platform"]) and str(row["shopId"]) not in hidden.get(row["platform"],())
            and (allowed is None or str(row["shopId"]) in allowed)],print_status)
    rows=permitted(live["all"])
    counts={key:sum(lifecycle_tab(row)==stage for row in rows) for key,stage in
            (("to_process","waitProcess"),("to_ship","waitShip"),("shipping","waitReceiverConfirm"))}
    tab=query["tab"]
    submit=permitted(live["submitPlatform"]) if tab=="submitPlatform" else None
    counts["submit_platform"]=len(submit) if submit is not None else None
    if tab=="submitPlatform":
        rows=submit
    elif tab!="all":
        rows=[row for row in rows if lifecycle_tab(row)==tab]
    rows.sort(key=newest_order_key,reverse=True)
    page,size=query["page"],query["page_size"]
    total=len(rows)
    complete=page*size>=total
    return {"orders":rows[(page-1)*size:page*size],"total":total,**amount(rows),"page":page,"page_size":size,
            "complete":complete,"next_page":None if complete else page+1,"per_marketplace_page":False,
            "scoped_total":allowed is not None,"source":"order_number_live","status_counts":counts,"status_counts_period":"all",
            "stale":False,"refresh_pending":False,"missing_platforms":[]}
