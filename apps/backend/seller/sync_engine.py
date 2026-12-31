"""Durable native marketplace pull and local refresh of EasyBoss projections.

One queue slot per account/dataset; no marketplace mutations. Previous snapshots
are retained until a complete, bounded refresh succeeds. A worker lease fences
late writes after process failure. Default schedules can be changed or disabled by Super Admin.
"""
from datetime import datetime, timedelta, timezone
import json
import time
from pathlib import Path
from sqlalchemy import and_, or_, select, update
from seller.models import EasyBossAccount, User, SyncDataset, MarketplacePull, now, uid
from seller.service import modules_for
from seller.mcp_read import run_sync_account as run_account
from seller.mcp_catalog import native_product_status
from seller.easyboss import BrokerError, Denied, SessionExpired, RateLimited
from seller.web_push import config as push_config, queue_orders

PLATFORMS = ("shopee", "tiktok", "lazada")
DATASETS = {f"{domain}:{platform}{suffix}": (domain, platform, suffix.lstrip(":"))
            for platform in PLATFORMS
            for domain, suffixes in (("stores", ("",)), ("orders", ("",)), ("products", (":onsale", ":offline")))
            for suffix in suffixes}
DATASETS.update({f"orders:{p}:{tab}": ("orders",p,tab) for p in PLATFORMS for tab in ("waitProcess","submitPlatform")})
DATASETS.update({f"tracking:{status}": ("tracking", "", status) for status in ("normal","pause")})
# Native Page accepts 1..1000, with at most 50 records per page.
# Preserve complete snapshots; do not silently truncate old unfinished orders.
MAX_PAGES = 1000
PAGE_SIZE = 50
MAX_BYTES = 128 * 1024 * 1024
AUTOMATIC, INITIAL, MANUAL, WRITE = 0, 1, 2, 3
LEASE = timedelta(minutes=5)
MAX_ATTEMPTS = 3


def dataset_menu(dataset):
    return "orders" if DATASETS[dataset][0] == "tracking" else DATASETS[dataset][0]


class SyncError(Exception):
    """Fixed reason code, never raw upstream response or exception text."""


def eligible(db, account_id, dataset):
    account = db.get(EasyBossAccount, account_id, populate_existing=True)
    if not account or account.state != "active" or not account.read_enabled:
        return False
    owner = db.get(User, account.owner_id, populate_existing=True)
    return {"sync", dataset_menu(dataset)}.issubset(modules_for(db, owner))


def enqueue_many(db, account_id, datasets, *, schedule=None, change_schedule=False):
    """Promote queued automatic work; never interrupt or duplicate an active lease."""
    db.get(EasyBossAccount, account_id, with_for_update=True)
    stamp = now()
    slots = []
    for dataset in datasets:
        slot = db.get(SyncDataset, (account_id, dataset), with_for_update=True, populate_existing=True)
        if slot is None:
            slot = SyncDataset(account_id=account_id, dataset=dataset, status="queued",
                               priority=MANUAL, attempts=0, due_at=stamp, requested_at=stamp,
                               updated_at=stamp, interval_minutes=default_interval(dataset))
            db.add(slot)
        elif slot.status != "running" and (slot.status != "queued" or slot.priority < MANUAL or slot.error_code):
            # Explicit requests can retry a failed/backing-off slot now.
            slot.status, slot.attempts, slot.priority = "queued", 0, max(slot.priority, MANUAL)
            slot.due_at = slot.requested_at = slot.updated_at = stamp
        if change_schedule:
            slot.interval_minutes = schedule
        slots.append(slot)
    db.commit()
    return slots


def enqueue(db, account_id, dataset, *, schedule=None, change_schedule=False):
    return enqueue_many(db, account_id, [dataset], schedule=schedule, change_schedule=change_schedule)[0]


def invalidate_product_snapshot(db, account_id, platform, *, verified=None):
    """Fence an in-flight snapshot after an attempted product mutation.
    Retain the last complete rows, but never present them as fresh.
    Caller owns the transaction with the reconciled write intent.
    """
    db.get(EasyBossAccount, account_id, with_for_update=True)
    for variant in ("onsale","offline"):
        key=f"products:{platform}:{variant}"
        slot=db.get(SyncDataset,(account_id,key),with_for_update=True,populate_existing=True)
        if slot is None:
            continue
        stamp=now()
        slot.error_code="product_changed"
        slot.marketplace_error="marketplace_unverified"
        slot.updated_at=stamp
        slot.lease_token=slot.lease_until=None
        slot.status="queued" if eligible(db,account_id,key) else "failed"
        slot.attempts=0
        slot.priority=WRITE
        slot.due_at=slot.requested_at=stamp
        # Update just the verified fields of the exact existing item. Never
        # bump the whole snapshot timestamp or insert a row into the wrong tab.
        if verified and slot.snapshot:
            store,item,pid,kind,after=verified
            records=list(slot.snapshot)
            for i,row in enumerate(records):
                if (str(row.get('shopId')),str(row.get('itemId')),str(row.get('platformItemId')))!=(store,item,pid):
                    continue
                row=dict(row)
                if kind=='title':
                    row.update(itemTitle=after['title'],title=after['title'])
                elif kind=='stock':
                    skus=row.get('skus') or []
                    ids=[str(s.get('platformSkuId')) for s in skus]
                    if len(ids)!=len(after) or set(ids)!=set(after):
                        continue
                    row['skus']=[{**s,'stock':after[str(s['platformSkuId'])]} for s in skus]
                    quantities=list(after.values())
                    row.update(stock=sum(quantities),minSkuStock=min(quantities),maxSkuStock=max(quantities),
                               stock_source='EasyBoss stock batch')
                elif kind=='price':
                    skus=row.get('skus') or []
                    ids=[str(s.get('platformSkuId')) for s in skus]
                    if len(ids)!=len(after) or set(ids)!=set(after):
                        continue
                    # Regular prices are confirmed; do not overwrite an
                    # independently managed campaign/discount sale price.
                    row['skus']=[{**s,'originalPrice':after[str(s['platformSkuId'])]} for s in skus]
                    row['maxSkuOriginalPrice']=max(after.values())
                    if len(skus)==1:
                        row['originalPrice']=next(iter(after.values()))
                else:
                    continue
                records[i]=row
                slot.snapshot=records
                break


def default_interval(dataset):
    domain, _, variant = DATASETS[dataset]
    if domain == "stores":
        return 30
    if domain == "orders":
        return 5 if variant in ("waitProcess","submitPlatform") else 30
    if domain == "tracking":
        return 30 if variant=="normal" else 180
    return 180


def seed_account(db, aid):
    """Create missing initial slots in the caller's transaction, no upstream I/O."""
    db.get(EasyBossAccount, aid, with_for_update=True)
    existing=set(db.scalars(select(SyncDataset.dataset).where(SyncDataset.account_id==aid)))
    stamp=now()
    # Stores and pending orders before heavy full-history snapshots.
    keys=sorted(DATASETS,key=lambda k:(0 if k.startswith("stores:") or k.endswith((":waitProcess",":submitPlatform")) else 1,k))
    for index,key in enumerate(keys):
        if key not in existing and eligible(db,aid,key):
            db.add(SyncDataset(account_id=aid,dataset=key,status="queued",attempts=0,
                    priority=INITIAL,due_at=stamp+timedelta(milliseconds=index),requested_at=stamp,
                    updated_at=stamp,interval_minutes=default_interval(key)))


def seed_schedules(db):
    """Initialize only missing slots; a deliberately disabled interval stays disabled."""
    accounts=list(db.scalars(select(EasyBossAccount.id).where(EasyBossAccount.state=="active",EasyBossAccount.read_enabled.is_(True))))
    for aid in accounts:
        seed_account(db, aid)
        db.commit()


def claim(db):
    stamp = now()
    due = or_(and_(SyncDataset.status == "queued", SyncDataset.due_at <= stamp),
              and_(SyncDataset.status == "running", SyncDataset.lease_until <= stamp),
              and_(SyncDataset.status.in_(("success","failed")), SyncDataset.interval_minutes.is_not(None),
                   SyncDataset.due_at <= stamp))
    # Pick due order snapshots before other domains, including publication
    # queued by a confirmed native pull. Keep existing priority and FIFO
    # within each group; never interrupt an already leased snapshot.
    slot = db.scalar(select(SyncDataset).where(due).order_by(
        SyncDataset.dataset.like("orders:%").desc(), SyncDataset.priority.desc(),
        SyncDataset.due_at, SyncDataset.account_id, SyncDataset.dataset
    ).limit(1).with_for_update(skip_locked=True))
    if slot is None:
        db.commit()
        return None
    if slot.status in ("success","failed"):
        slot.attempts = 0
        slot.requested_at = stamp
    if slot.attempts >= MAX_ATTEMPTS or not eligible(db, slot.account_id, slot.dataset):
        slot.status = "failed"
        slot.priority = AUTOMATIC
        slot.error_code = "lease_exhausted" if slot.attempts >= MAX_ATTEMPTS else "access_disabled"
        slot.lease_token = slot.lease_until = None
        slot.updated_at = stamp
        slot.due_at = stamp + timedelta(minutes=slot.interval_minutes or 0)
        db.commit()
        return None
    slot.status = "running"
    slot.attempts += 1
    slot.lease_token = uid()
    slot.lease_until = stamp + LEASE
    slot.updated_at = stamp
    result = (slot.account_id, slot.dataset, slot.lease_token)
    db.commit()
    return result


def owned_slot(db, account_id, dataset, token):
    slot = db.get(SyncDataset, (account_id, dataset), populate_existing=True, with_for_update=True)
    if not slot or slot.status != "running" or slot.lease_token != token:
        db.rollback()
        raise SyncError("lease_lost")
    return slot


def renew(db, account_id, dataset, token):
    slot = owned_slot(db, account_id, dataset, token)
    if not eligible(db, account_id, dataset):
        db.rollback()
        raise SyncError("access_disabled")
    slot.lease_until = now() + LEASE
    db.commit()


def fetch_snapshot(dataset, read):
    domain, platform, variant = DATASETS[dataset]
    records, seen = [], set()
    expected_total = None
    size = 0
    for page in range(1, MAX_PAGES + 1):
        args = {"platform": platform}
        key = domain
        if domain != "stores":
            args.update(page=page, page_size=PAGE_SIZE)
        if domain == "orders":
            args["tab"] = variant or "all"
        if domain == "tracking":
            args.pop("platform")
            args.update(status=variant,order_number="")
        if domain == "products":
            key = "products_" + platform
            args.update(status=variant, keyword="")
        result = read(key, args)
        batch, total = result.get(domain), result.get("total")
        if not isinstance(batch, list) or type(total) is not int or total < 0:
            raise SyncError("incomplete_source")
        if expected_total is None:
            expected_total = total
            if domain != "stores" and total > MAX_PAGES * PAGE_SIZE:
                raise SyncError("snapshot_limit")
        if total != expected_total:
            raise SyncError("source_changed")
        for row in batch:
            if not isinstance(row, dict):
                raise SyncError("incomplete_source")
            if domain == "stores":
                identity = row.get("shopId")
            elif domain == "orders":
                identity = row.get("opOrderPackageId")
            elif domain == "tracking":
                identity = row.get("opOrderPackageLogisticsTraceId")
            else:
                if row.get("status")!=native_product_status(variant):
                    raise SyncError("product_status_mismatch")
                identity = row.get("itemId") or row.get("platformItemId")
            if identity is None or str(identity) == "":
                raise SyncError("missing_identity")
            key_id = (str(row.get("shopId", "")), str(identity))
            if key_id in seen:
                raise SyncError("source_changed")
            seen.add(key_id)
            # Keep existing list attributes (including buyer notes already shown
            # in Seller); never request recipient details or raw upstream data.
            row = {k: v for k, v in row.items() if k != "recipient"}
            size += len(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode())
            if size > MAX_BYTES:
                raise SyncError("snapshot_limit")
            records.append(row)
        if result.get("complete") is True:
            if len(records) != expected_total:
                raise SyncError("source_changed")
            return records
        if domain == "stores" or not batch or result.get("next_page") != page + 1:
            raise SyncError("incomplete_source")
    raise SyncError("snapshot_limit")


def refresh_one(db, broker, marketplace=False):
    polled = False
    if marketplace:
        from seller.marketplace_pull import poll_due_orders
        polled = poll_due_orders(db,broker)
    job = claim(db)
    if job is None:
        return polled
    account_id, dataset, token = job

    def read(key, args):
        Path("/tmp/seller-sync-heartbeat").touch()
        if args.get("query", args).get("page", 1) > 1:
            time.sleep(0.5)
        renew(db, account_id, dataset, token)
        if marketplace:
            from seller.marketplace_pull import expire_pulls, poll_due_orders
            expire_pulls(db)
            poll_due_orders(db,broker)
            pull=db.get(MarketplacePull,(account_id,'orders'))
            until=pull.state.get('rate_limit_until',0) if pull else 0
            db.commit()
            if until>now().timestamp():
                raise RateLimited(max(1,int(until-now().timestamp())+1))
        try:
            result = run_account(db, broker, account_id, key, args)
        except (Denied, SessionExpired, RateLimited):
            raise
        except BrokerError:
            # Some native endpoints reject a marketplace with no shops.
            # Confirm live absence on the first page only, under the same account
            # identity. Never turn a partial read or a real outage into success.
            if key != "orders" or args.get("page") != 1:
                raise
            db.rollback()
            shops = run_account(db, broker, account_id, "stores", {"platform":args["platform"]})
            if not (shops.get("complete") is True and shops.get("total")==0 and shops.get("stores")==[]):
                raise
            result = {"orders":[],"total":0,"complete":True}
        db.commit()
        return result

    try:
        native_status, native_stamp, failed_stores, native_error = None, None, [], None
        stock_warning = None
        pending_pull_started = None
        domain, platform, variant = DATASETS[dataset]
        if marketplace and domain in ("products","orders"):
            from seller.marketplace_pull import step
            slot=owned_slot(db,account_id,dataset,token)
            priority,requested=slot.priority,slot.requested_at
            db.commit()
            native_status,native_stamp,failed_stores,native_error=step(db,broker,account_id,dataset,token,priority,requested)
            if domain=='orders' and native_status=='pending':
                pull=db.get(MarketplacePull,(account_id,'orders'))
                if pull and pull.status=='running':
                    pending_pull_started=pull.started_at
                db.commit()
            if native_error=='rate_limited':
                pull = db.get(MarketplacePull,(account_id,'orders'))
                retry_at = max(pull.state.get('rate_limit_until',0),pull.state.get('retry_at',0),now().timestamp()) if pull else now().timestamp()
                raise RateLimited(max(0,int(retry_at-now().timestamp())+1))
            if native_status=='pending' and (domain=='products' or priority>=MANUAL):
                slot=owned_slot(db,account_id,dataset,token)
                slot.status,slot.attempts='queued',0
                slot.marketplace_error=None
                slot.due_at=now()+timedelta(seconds=5)
                slot.lease_token=slot.lease_until=None
                db.commit()
                return True
        if marketplace and domain=='products':
            # Per-shop bounded reads avoid a failing large aggregate request.
            shops=read('stores',{'platform':platform})
            if not shops.get('complete') or shops.get('total')!=len(shops.get('stores',[])):
                raise SyncError('incomplete_source')
            records=[]
            from seller.store_visibility import visible_rows
            for shop in visible_rows(db,account_id,platform,shops['stores']):
                sid=str(shop['shopId'])
                def shop_read(key,args):
                    result=read('_dashboard_product_catalog',{'query':args,'shop_ids':[sid],
                        'keyword':'','mode':'all','native_status':'','verify_stock':True})
                    if any(str(r.get('shopId'))!=sid for r in result.get('products',[])):
                        raise SyncError('missing_identity')
                    return result
                records.extend(fetch_snapshot(dataset,shop_read))
                if len(records)>MAX_PAGES*PAGE_SIZE:
                    raise SyncError('snapshot_limit')
            if len(json.dumps(records,ensure_ascii=False,separators=(",",":")).encode())>MAX_BYTES:
                raise SyncError("snapshot_limit")
            from seller.product_stock_read import VERIFIED_STOCK_SOURCES
            stock_failures={str(r['shopId']) for r in records if r.get('stock_source') not in VERIFIED_STOCK_SOURCES}
            if stock_failures:
                stock_warning = 'marketplace_stock_unverified'
        else:
            records = fetch_snapshot(dataset, read)
        push_enabled = dataset.startswith("orders:") and not dataset.endswith(":submitPlatform") and push_config() is not None
        # Serialize snapshot publication with directory reconciliation.
        db.get(EasyBossAccount, account_id, with_for_update=True)
        slot = owned_slot(db, account_id, dataset, token)
        if not eligible(db, account_id, dataset):
            db.rollback()
            raise SyncError("access_disabled")
        from seller.store_directory import reconcile, policy
        if domain == "stores":
            reconcile(db, account_id, platform, records)
        else:
            records = policy(db, account_id).filter(records, platform or None)
        if push_enabled:
            from seller.store_visibility import filter_records
            queue_orders(db,slot,filter_records(db,account_id,platform,records),notify=dataset.endswith(":waitProcess"))
        stamp = now()
        # A pull confirmed during this read may have newer data than the
        # already collected pages. Queue another complete read, not a false
        # confirmed timestamp on the in-flight snapshot.
        republish_at = None
        if pending_pull_started is not None:
            pull=db.get(MarketplacePull,(account_id,'orders'),populate_existing=True)
            if pull and pull.started_at==pending_pull_started:
                if pull.status=='success':
                    republish_at=pull.finished_at
                elif pull.status=='failed' and not pull.state.get('retryable'):
                    native_status,native_error,failed_stores='failed',pull.state.get('error'),pull.state.get('failed',[])
                elif pull.status=='failed':
                    native_status='deferred'
        slot.snapshot, slot.row_count = records, len(records)
        slot.status, slot.error_code, slot.priority = "success", None, AUTOMATIC
        if marketplace and domain in ('products','orders') and native_status!='local_only':
            slot.marketplace_error=native_error or ("marketplace_pending" if native_status in ("pending","deferred") else stock_warning)
            current=policy(db,account_id)
            slot.marketplace_failed_stores=[sid for sid in failed_stores
                                            if not current.missing(sid,platform if domain=="products" else None)]
            if native_stamp is not None:
                slot.marketplace_synced_at=native_stamp
            if native_status=='failed' or native_error:
                # A complete local read is independently useful even when
                # EasyBoss accepted an automatic request without evidence
                # of a new operation. Preserve native error and old stamp;
                # only the local read is successful in this case.
                pull = db.get(MarketplacePull,(account_id,'orders')) if domain=='orders' else None
                from seller.marketplace_pull import order_without_operation_evidence
                if not (order_without_operation_evidence(pull) and native_error=='marketplace_unverified'):
                    slot.status='failed'
                    slot.error_code=native_error or 'marketplace_unverified'
        if native_status=='local_only' and slot.marketplace_error in (None, 'marketplace_stock_unverified'):
            # Preserve any real native error; stock is only a row-level warning.
            slot.marketplace_error = stock_warning
            slot.marketplace_failed_stores = []
        slot.synced_at = slot.updated_at = stamp
        slot.due_at = stamp + timedelta(minutes=slot.interval_minutes or 0)
        if republish_at is not None:
            slot.status,slot.attempts='queued',0
            slot.due_at=stamp
            slot.requested_at=republish_at
        if marketplace and domain=='orders' and native_status=='deferred' and slot.interval_minutes is not None:
            pull=db.get(MarketplacePull,(account_id,'orders'))
            if pull and pull.state.get('retry_at'):
                slot.due_at=min(slot.due_at,datetime.fromtimestamp(pull.state['retry_at'],timezone.utc))
        slot.lease_token = slot.lease_until = None
        if marketplace and domain == 'products' and native_status == 'failed':
            # Publication sets due_at from the local interval (often 3h).
            # Reapply the native failure retry after the lease is released.
            from seller.marketplace_pull import schedule_product_retry
            pull = db.get(MarketplacePull,(account_id,'products:'+platform))
            if pull and pull.status == 'failed':
                schedule_product_retry(db,pull,stamp)
        db.commit()
    except (SyncError, BrokerError, Denied) as exc:
        db.rollback()
        limited = isinstance(exc, RateLimited)
        if limited:
            # Match enqueue/publication lock order before deferring this account.
            db.get(EasyBossAccount, account_id, with_for_update=True)
        try:
            slot = owned_slot(db, account_id, dataset, token)
        except SyncError:
            db.rollback()
            return True  # Another worker owns the slot; do not overwrite its state.
        reason = "rate_limited" if limited else str(exc) if isinstance(exc, SyncError) else "upstream_unavailable"
        slot.error_code = reason
        slot.updated_at = now()
        slot.status = "queued" if slot.attempts < MAX_ATTEMPTS and reason != "access_disabled" else "failed"
        if slot.status == "failed":
            slot.priority = AUTOMATIC
        slot.due_at = slot.updated_at + timedelta(minutes=(slot.interval_minutes or 0) if slot.status=="failed" else 2 ** slot.attempts)
        if limited:
            # No other scheduled dataset for this account may bypass Retry-After.
            retry_at = slot.updated_at + timedelta(seconds=max(0, min(exc.retry_after, 86400)))
            slot.due_at = max(slot.due_at, retry_at)
            if marketplace:
                from seller.marketplace_pull import defer_order_poll
                defer_order_poll(db,account_id,retry_at)
            db.execute(update(SyncDataset).where(
                SyncDataset.account_id == account_id, SyncDataset.dataset != dataset,
                SyncDataset.status != "running", SyncDataset.due_at < retry_at,
                or_(SyncDataset.status == "queued", SyncDataset.interval_minutes.is_not(None)),
            ).values(due_at=retry_at).execution_options(synchronize_session=False))
        slot.lease_token = slot.lease_until = None
        if marketplace and domain == 'products' and not limited and slot.status == 'failed':
            from seller.marketplace_pull import schedule_product_retry
            pull = db.get(MarketplacePull,(account_id,'products:'+platform))
            if pull and pull.status == 'failed':
                schedule_product_retry(db,pull,slot.updated_at)
        db.commit()
    return True


def status_view(slot):
    return {"dataset": slot.dataset, "status": slot.status, "attempts": slot.attempts, "priority": slot.priority,
            "requested_at": slot.requested_at, "updated_at": slot.updated_at,
            "synced_at": slot.synced_at, "row_count": slot.row_count,
            "marketplace_synced_at":slot.marketplace_synced_at,"marketplace_error":slot.marketplace_error,
            "marketplace_failed_stores":slot.marketplace_failed_stores or [],
            "error_code": slot.error_code, "interval_minutes": slot.interval_minutes,
            "next_due_at": slot.due_at if slot.status == "queued" or (
                slot.status in ("success","failed") and slot.interval_minutes is not None) else None}


def fresh_slot(db, account_id, dataset):
    if not eligible(db, account_id, dataset):
        return None
    slot = db.get(SyncDataset, (account_id, dataset))
    if not slot or slot.synced_at is None or slot.error_code:
        return None
    # Freshness is independent from the configured scheduler interval.
    minutes = 30 if dataset_menu(dataset) in ("stores","products") else 15
    if slot.synced_at.replace(tzinfo=timezone.utc) + timedelta(minutes=minutes) <= now():
        return None
    return slot


def empty_store_stamp(db, account_id, platform):
    """Fresh complete empty directory, not a missing or failed snapshot."""
    slot=fresh_slot(db,account_id,"stores:"+platform)
    if slot is not None and slot.row_count==0 and slot.snapshot==[]:
        return slot.synced_at
    return None


def valid_product_snapshot(slot,status):
    rows=slot.snapshot
    return isinstance(rows,list) and len(rows)==slot.row_count and all(
        isinstance(row,dict) and row.get("status")==native_product_status(status) for row in rows)

def cached_read(db, account_id, key, args):
    """Use only exact, fully collected query shapes; never approximate tab/search."""
    from seller.mcp_catalog import resolve
    if key == "stores":
        dataset = "stores:" + args["platform"]
        field = "stores"
    elif key == "orders" and args.get("platform") and args.get("tab") in ("all","waitProcess"):
        dataset = "orders:" + args["platform"] + (":waitProcess" if args["tab"]=="waitProcess" else "")
        field = "orders"
    elif key.startswith("products_") and not args.get("keyword"):
        dataset = "products:" + args["platform"] + ":" + args["status"]
        field = "products"
    else:
        return None
    _, parsed = resolve(key,args)
    slot = fresh_slot(db,account_id,dataset)
    if slot is None:
        return None
    if field=="products" and not valid_product_snapshot(slot,parsed.status):
        return None
    if field=="orders":
        from seller.order_lifecycle import shopee_booked
        # Old projections lack the corrected eligibility; get a fresh verified
        # response rather than inventing label permissions from a stored row.
        if any(shopee_booked(r) and r.get("order_status")=="to_process" for r in slot.snapshot):
            return None
    result = {"total":slot.row_count, "source":"snapshot", "synced_at":slot.synced_at}
    if field == "stores":
        return {**result,"stores":slot.snapshot,"complete":True}
    start=(parsed.page-1)*parsed.page_size
    end=start+parsed.page_size
    complete=end>=slot.row_count
    return {**result,field:slot.snapshot[start:end],"page":parsed.page,
            "page_size":parsed.page_size,"complete":complete,
            "next_page":None if complete or parsed.page>=1000 else parsed.page+1}


def cached_overview(db,account_id):
    """Same totals as the live overview; use only complete exact waitProcess snapshots."""
    data={}
    for platform in PLATFORMS:
        stores=cached_read(db,account_id,"stores",{"platform":platform})
        orders=cached_read(db,account_id,"orders",{"platform":platform,"tab":"waitProcess","page":1,"page_size":1})
        if stores is None or orders is None:
            return None
        data[(platform,"stores")]=stores
        data[(platform,"orders")]=orders
    return data
