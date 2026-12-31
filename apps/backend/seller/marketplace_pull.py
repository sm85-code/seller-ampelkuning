"""Durable, account-bound marketplace pull. Only fixed synchronization endpoints.

The worker is authorized by an active account's write switch and sync/module
entitlement. This is not a general native-write or MCP permission. Persist a
reservation before dispatch and never retry an uncertain request in the same run.
"""
from datetime import timedelta, timezone, datetime
from sqlalchemy import select, update
from seller.models import MarketplacePull, EasyBossAccount, Session, SyncDataset, now
from seller.easyboss import AccountContext, BrokerError, Denied, RateLimited, SessionExpired
from seller.mcp_oauth import expired
from seller.mcp_read import request_json, xhr
from seller.native_actions import (PRODUCT_SYNC, PRODUCT_STATUS, ORDER_SYNC, ORDER_STATUS,
                                   ensure_success, store_check, NativeStore)
from seller.auth import audit
from seller.crypto import SecretError
from seller.store_visibility import visible_rows, is_hidden

PRODUCT_INTERVAL = timedelta(hours=3)
PRODUCT_FAILURE_INTERVAL = timedelta(minutes=30)
PRODUCT_NEXT_GRACE = timedelta(minutes=15)
PRODUCT_IDLE_TIMEOUT = timedelta(minutes=5)
PRODUCT_ACTIVE_GRACE = timedelta(minutes=15)
# Conservative dispatch spacing while provider cooldown is unconfirmed.
# Local order snapshots retain their existing schedules.
ORDER_INTERVAL = timedelta(minutes=15)
ORDER_POLL_INTERVAL = timedelta(seconds=5)
ORDER_RETRY_DELAYS = (timedelta(minutes=2), timedelta(minutes=5))
ORDER_FAILURE_INTERVAL = timedelta(minutes=30)
ORDER_IDLE_TIMEOUT = timedelta(minutes=15)
ORDER_ACTIVE_GRACE = timedelta(minutes=30)
FINAL_RECONCILE_GRACE = timedelta(minutes=5)


def utc(stamp):
    return stamp.replace(tzinfo=timezone.utc) if stamp and stamp.tzinfo is None else stamp


def deadline(state):
    return now().timestamp() >= state['deadline']


def product_retry_not_before(db, aid, stamp):
    # Account-wide Retry-After may have postponed sibling slots too.
    order = db.get(MarketplacePull, (aid, 'orders'))
    if order and order.state.get('rate_limit_until'):
        stamp = max(stamp, datetime.fromtimestamp(order.state['rate_limit_until'], timezone.utc))
    limited = db.scalars(select(SyncDataset).where(
        SyncDataset.account_id == aid, SyncDataset.error_code == 'rate_limited'))
    return max([stamp, *(utc(s.due_at) for s in limited)])


def schedule_product_retry(db, pull, stamp):
    """Wake one enabled catalog slot by the failed pull's retry time."""
    from seller.sync_engine import eligible
    account = db.get(EasyBossAccount, pull.account_id)
    if not account or not account.write_enabled:
        return
    target = product_retry_not_before(db, pull.account_id,
        max(stamp, utc(pull.finished_at) + PRODUCT_FAILURE_INTERVAL))
    slots = db.scalars(select(SyncDataset).where(
        SyncDataset.account_id == pull.account_id, SyncDataset.dataset.like(pull.scope + ':%'),
        SyncDataset.status != 'running', SyncDataset.interval_minutes.is_not(None),
        ((SyncDataset.status != 'queued') | (SyncDataset.attempts == 0))
    ).order_by(SyncDataset.due_at, SyncDataset.dataset).with_for_update())
    for slot in slots:
        if eligible(db, pull.account_id, slot.dataset) and slot.error_code != 'rate_limited':
            slot.due_at = min(utc(slot.due_at), target)
            pull.state = {**pull.state, 'product_retry_scheduled': True}
            break


def product_retry_stores(state):
    """Retain uncertain shop identities across failed/restarted attempts."""
    stores = list(state.get('failed', []))
    index = state.get('index', 0)
    if state.get('phase') == 'poll' and 0 <= index < len(state.get('stores', [])):
        stores.append(state['stores'][index])
    return list(dict.fromkeys(stores))


def product_next_reconcile(pull, state, stamp, limit):
    # A completed previous store leaves no new dispatch reserved in next.
    # Keep the original deadline: repeated sweeps cannot extend this grace.
    if not pull.scope.startswith('products:') or state.get('phase') != 'next':
        return False
    index = state.get('index', 0)
    stores = state.get('stores', [])
    return (0 < index < len(stores) and stores[index-1] not in state.get('failed', [])
            and stamp.timestamp() < limit + PRODUCT_NEXT_GRACE.total_seconds())



def expire_pulls(db):
    """Expire durable reservations independently of dataset due/lease times.
    Never discard an already published snapshot or dispatch a second request.
    This runs only in the single sync worker, before work and between pages."""
    stamp = now()
    rows = db.scalars(select(MarketplacePull).where(
        MarketplacePull.status.in_(("running", "queued")) |
        ((MarketplacePull.status == "failed") & MarketplacePull.scope.like("products:%"))
    ).with_for_update(skip_locked=True))
    for pull in rows:
        state = dict(pull.state)
        if pull.status == "failed":
            # Legacy failures did not have a short retry scheduled. Adopt
            # them lazily without a migration or resetting their timestamps.
            if not state.get('product_retry_scheduled'):
                schedule_product_retry(db, pull, stamp)
            continue
        limit = state.get("deadline")
        if limit is None:
            limit = (utc(pull.started_at) + (ORDER_IDLE_TIMEOUT if pull.scope == "orders" else PRODUCT_IDLE_TIMEOUT)).timestamp()
        if stamp.timestamp() < limit:
            continue
        if pull.scope == 'orders' and state.get('phase') == 'poll' and stamp.timestamp() < limit + FINAL_RECONCILE_GRACE.total_seconds() and 'next_poll_at' in state:
            continue
        if pull.scope.startswith("ctx:"):
            state["reason"] = "Waktu Antrean Habis" if state.get("phase") == "init" else "Waktu Verifikasi Habis"
            state["progress_at"] = stamp.isoformat()
        else:
            # Give poll reservations a final read by step(), with a hard bound.
            if ((state.get("phase") == "poll" and "baseline" in state
                    and stamp.timestamp() < limit + FINAL_RECONCILE_GRACE.total_seconds())
                    or product_next_reconcile(pull, state, stamp, limit)):
                from seller.sync_engine import DATASETS, eligible
                keys = [key for key in DATASETS if key.startswith("orders:" if pull.scope == "orders" else pull.scope + ":")]
                slots = [db.get(SyncDataset, (pull.account_id, key)) for key in keys]
                slot = next((s for s in slots if s and eligible(db, pull.account_id, s.dataset)
                             and (s.status in ("queued", "running") or s.interval_minutes is not None)), None)
                if slot is not None:
                    if (slot.status != "running" and slot.error_code != "rate_limited"
                            and (state.get('phase') != 'next'
                                 or product_retry_not_before(db,pull.account_id,stamp) <= stamp)):
                        if slot.status in ("success", "failed"):
                            slot.attempts = 0
                        slot.status = "queued"
                        slot.due_at = stamp
                    continue
            state["error"] = "marketplace_deadline_exceeded"
            if pull.scope == "orders" and state.get("next_poll_at",0) > stamp.timestamp():
                state["retry_at"] = max(state["next_poll_at"], (stamp+ORDER_FAILURE_INTERVAL).timestamp())
            if pull.scope == "orders" and state.get("phase") == "poll":
                audit(db,None,"marketplace_order_sync_verification","timeout",account=pull.account_id,
                      channel="system",detail=state.get("last_observed") or {"baseline":state.get("baseline")})
        pull.status, pull.finished_at, pull.state = "failed", stamp, state
        if pull.scope.startswith('products:'):
            schedule_product_retry(db, pull, stamp)
    db.commit()


def stamp_changed(old, new):
    try:
        value = datetime.strptime(new, '%Y-%m-%d %H:%M:%S')
        return not old or value > datetime.strptime(old, '%Y-%m-%d %H:%M:%S')
    except (ValueError, TypeError):
        return False


def product_state(broker, cookies, sid):
    result = request_json(broker, cookies, 'POST', PRODUCT_STATUS, {'shopIds':[sid]})
    ensure_success(result)
    mapping = result.get('shopFullItemRsycingInfoMap')
    if not isinstance(mapping, dict) or set(mapping) != {sid}:
        raise BrokerError('invalid product progress')
    row = mapping[sid]
    if not isinstance(row,dict) or str(row.get('shopId')) != sid or type(row.get('isExistsRsyncQueue')) is not bool:
        raise BrokerError('invalid product progress')
    return row['isExistsRsyncQueue'], row.get('gmtRsyncItemEnd')


def order_state(broker, cookies, diagnostics=None):
    result = request_json(broker, cookies, 'POST', ORDER_STATUS, {})
    ensure_success(result)
    progress, shops = result.get('rsyncOpOrderPercentage'), result.get('shopIdAndRsyncOpOrderResultMap')
    if type(progress) is not int or not 0 <= progress <= 100 or not isinstance(shops,dict) or any(not isinstance(r,dict) for r in shops.values()):
        raise BrokerError('invalid order progress')
    if diagnostics is not None:
        # Record schema names only, never values, shop names or raw bodies.
        diagnostics['response_fields'] = safe_fields(result)
        diagnostics['shop_fields'] = safe_fields(k for row in shops.values() for k in row)
    return progress, shops


def safe_fields(keys):
    return sorted({k for k in keys if isinstance(k,str) and 0 < len(k) <= 64
                   and k.isascii() and k[0].isalpha()
                   and all(c.isalnum() or c == '_' for c in k)})[:64]


def poll_record(state, stamp):
    stats = dict(state.get('polling', {}))
    stats.setdefault('first_at', stamp.isoformat())
    stats['last_at'] = stamp.isoformat()
    stats['count'] = stats.get('count', 0) + 1
    state['polling'] = stats
    state['next_poll_at'] = (stamp + ORDER_POLL_INTERVAL).timestamp()
    return stats


def defer_order_poll(db, aid, retry_at):
    """Honor account-wide Retry-After even when a snapshot read received it."""
    pull = db.get(MarketplacePull, (aid,'orders'), populate_existing=True)
    if pull is not None and pull.status in ('running','failed'):
        state = dict(pull.state)
        key = 'next_poll_at' if pull.status == 'running' else 'retry_at'
        default = (utc(pull.finished_at)+ORDER_FAILURE_INTERVAL).timestamp() if pull.status=='failed' else 0
        state[key] = max(state.get(key,default), retry_at.timestamp())
        state['rate_limit_until'] = max(state.get('rate_limit_until',0),retry_at.timestamp())
        pull.state = state


def defer_account(db, aid, retry_at):
    db.execute(update(SyncDataset).where(
        SyncDataset.account_id == aid, SyncDataset.status != 'running',
        SyncDataset.due_at < retry_at,
        ((SyncDataset.status == 'queued') | SyncDataset.interval_minutes.is_not(None))
    ).values(due_at=retry_at).execution_options(synchronize_session=False))
    defer_order_poll(db, aid, retry_at)


def schedule_order_retry(db, aid, stamp, retry_at):
    from seller.sync_engine import eligible
    # One scheduled order slot is sufficient to drive the next account dispatch.
    slots = db.scalars(select(SyncDataset).where(
        SyncDataset.account_id == aid, SyncDataset.dataset.like('orders:%'),
        SyncDataset.status != 'running', SyncDataset.interval_minutes.is_not(None)
    ).order_by(SyncDataset.interval_minutes, SyncDataset.due_at).with_for_update())
    for slot in slots:
        if eligible(db,aid,slot.dataset) and slot.error_code != 'rate_limited':
            slot.due_at = min(utc(slot.due_at), max(stamp,retry_at))
            break


def poll_due_orders(db, broker):
    """Single sync worker checkpoint; no dataset lease or snapshot read.
    Poll each due account at most once per checkpoint, never dispatch here.
    """
    from seller.sync_engine import eligible, AUTOMATIC
    stamp = now()
    pulls = list(db.scalars(select(MarketplacePull).where(
        MarketplacePull.scope == 'orders', MarketplacePull.status == 'running'
    ).order_by(MarketplacePull.started_at)))
    candidates = []
    for pull in pulls:
        if pull.state.get('phase') != 'poll' or pull.state.get('next_poll_at',0) > stamp.timestamp():
            continue
        account = db.get(EasyBossAccount,pull.account_id)
        if not account or not account.write_enabled:
            continue
        slots = db.scalars(select(SyncDataset).where(
            SyncDataset.account_id == pull.account_id, SyncDataset.dataset.like('orders:%')
        ).order_by(SyncDataset.interval_minutes))
        slot = next((s for s in slots if eligible(db,pull.account_id,s.dataset)), None)
        if slot is not None:
            candidates.append((pull.account_id,slot.dataset,utc(pull.started_at)))
    db.commit()
    for aid, dataset, requested in candidates:
        step(db,broker,aid,dataset,None,AUTOMATIC,requested,poll_only=True)
    return bool(candidates)


def order_baseline(shops):
    return {sid: {key: row.get(key) if stamp_changed(None, row.get(key)) else None
                  for key in ('gmtOpStart', 'gmtOpEnd')} for sid, row in shops.items()}


def order_end(before):
    return before.get('gmtOpEnd') if isinstance(before, dict) else before


def order_advanced(before, row):
    # Both gmtOpStart and gmtOpEnd describe the requested date range;
    # gmtOpStart is NOT an operation start timestamp.
    return stamp_changed(order_end(before), row.get('gmtOpEnd'))


def order_advanced_after_dispatch(before, row, dispatched_at):
    if not order_advanced(before, row):
        return False
    # Provider range timestamps are UTC+8, with second-level precision.
    dispatch = datetime.fromtimestamp(dispatched_at, timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M:%S')
    return row['gmtOpEnd'] >= dispatch


def order_diagnostics(baseline, progress, shops):
    return {'progress': progress, 'shops': len(shops),
            'baseline': {sid: order_end(old) for sid, old in baseline.items()},
            'gmtOpEnd': {sid: order_end(row) for sid, row in order_baseline(shops).items()},
            'completion_advanced': sum(stamp_changed(order_end(baseline.get(sid)), row.get('gmtOpEnd'))
                                       for sid, row in shops.items())}


def order_finished(before, progress, shops, *, active_observed=False, dispatched_at=None, dispatch_accepted=False):
    if dispatch_accepted is not True or dispatched_at is None:
        return False, []
    if progress != 100 or not shops or not set(before).issubset(shops):
        return False, []
    # The native operation is account-wide. EasyBoss can leave unchanged
    # range markers on stores without new orders. One fresh marker or a
    # post-dispatch progress reset is evidence for the account operation.
    if not active_observed and not any(order_advanced_after_dispatch(before.get(sid), row, dispatched_at)
                                       for sid, row in shops.items()):
        return False, []
    # All stores must nevertheless report a successful, complete result.
    failures = [str(sid) for sid,row in shops.items() if row.get('result') != 'success' or str(row.get('percentage')) != '100' or str(row.get('failCount')) != '0']
    return True, failures


def order_without_operation_evidence(pull):
    """Recognize new and legacy unverified order pulls, never native success."""
    if not pull or pull.scope != 'orders' or pull.status != 'failed':
        return False
    state = pull.state
    if state.get('error') != 'marketplace_unverified':
        return False
    if 'no_operation_evidence' in state:
        return state['no_operation_evidence'] is True
    # Older workers recorded these diagnostics but did not persist the flag.
    # Require all evidence explicitly; missing or contradictory data is not
    # sufficient. No migration or modification of the historical pull.
    observed = state.get('last_observed')
    return (state.get('dispatch_accepted') is True
            and state.get('active_observed') is False
            and isinstance(observed, dict)
            and observed.get('progress') == 100
            and observed.get('completion_advanced') == 0
            and state.get('failed') == [])



def fixed_order_fields():
    # Use the fixed-day form used by the successful contextual sync.
    # Do not send competing explicit WIB range bounds with a day preset.
    # Keep the existing one-day automatic lookback.
    return {'rsyncDays':'1'}


def rejection_category(response):
    """Classify only bounded provider error fields; never store the raw message."""
    message=' '.join(str(response.get(k) or '')[:500] for k in
                     ('result','msg','message','errorCode','reason','errors','error')).casefold()
    for category,terms in (
        ('frequency',('cooldown','too frequent','too soon','too often','interval','频繁','间隔','terlalu sering')),
        ('quota',('quota','limit exceeded','kuota','额度','配额')),
        ('authorization',('unauthorized','authorization','expired','otorisasi','授权','过期')),
        ('busy',('already running','in progress','正在同步','sedang berlangsung')),
        ('invalid_parameters',('parameter','invalid argument','参数'))):
        if any(term in message for term in terms):
            return category
    return 'unclassified'


def dispatch_sync(db,broker,cookies,aid,operation,path,fields,*,store_id=None):
    """One reserved dispatch. Record safe diagnostics, then reconcile by polling."""
    detail={}
    try:
        response=request_json(broker,cookies,'POST',path,fields)
        try:
            ensure_success(response)
            outcome='accepted'
            if path == ORDER_SYNC:
                # Safe schema diagnostics only; do not persist raw response
                # values or assume an undocumented field identifies a task.
                detail['response_fields'] = sorted(k for k in response if isinstance(k, str))[:30]
        except BrokerError:
            outcome='rejected'
            detail['reason_category']=rejection_category(response)
            code=str(response.get('errorCode') or response.get('code') or '')
            if code.isascii() and code.isdecimal() and len(code)<=8:
                detail['provider_code']=code
    except RateLimited as exc:
        outcome='rate_limited'
        detail['retry_after']=exc.retry_after
    except SessionExpired:
        outcome='session_expired'
    except BrokerError:
        outcome='unknown'
    audit(db,None,operation+'_response',outcome,account=aid,channel='system',store_id=store_id,detail=detail)
    db.commit()
    return outcome, detail


def step(db, broker, aid, dataset, token, priority, requested, *, poll_only=False, yield_to_manual=False):
    from seller.sync_engine import eligible, owned_slot, MANUAL
    domain, platform, *_ = dataset.split(':')
    scope = 'orders' if domain == 'orders' else 'products:'+platform
    manual = priority >= MANUAL
    interval = ORDER_INTERVAL if domain == 'orders' else PRODUCT_INTERVAL
    # Claim creation and state selection under the account row lock. The sync
    # worker is single-instance; the slot lease fences a stale worker.
    account = db.get(EasyBossAccount, aid, with_for_update=True, populate_existing=True)
    slot = None if poll_only else owned_slot(db, aid, dataset, token)
    if not eligible(db, aid, dataset) or not account.write_enabled:
        db.rollback()
        return 'failed', None, [], 'marketplace_access_disabled'
    pull = db.get(MarketplacePull, (aid,scope), populate_existing=True)
    if pull and domain=='orders' and not poll_only and pull.status=='running' and pull.state.get('rate_limit_until',0)>now().timestamp():
        db.commit()
        return 'pending',None,[],'rate_limited'
    if poll_only and (not pull or pull.status != 'running'
                      or (not yield_to_manual and (pull.state.get('phase') != 'poll'
                          or pull.state.get('next_poll_at',0) > now().timestamp()))
                      or (yield_to_manual and (
                          pull.state.get('rate_limit_until',0) > now().timestamp()
                          or (domain == 'orders' and pull.state.get('dispatched_at') is not None
                              and now().timestamp() < pull.state['dispatched_at'] + ORDER_POLL_INTERVAL.total_seconds())))):
        db.commit()
        return 'pending',None,[],None
    from seller.contextual_sync import gate
    override = gate(db, aid, dataset, reconciling=poll_only)
    if override is not None:
        db.commit()
        return override
    if pull and pull.status != 'running':
        # Native requests are account-wide; do not rapidly resubmit an
        # unverified/failed order pull on each local snapshot schedule.
        reuse_interval = (ORDER_FAILURE_INTERVAL if domain == 'orders' else PRODUCT_FAILURE_INTERVAL) if pull.status == 'failed' else interval
        reusable = utc(pull.started_at) >= utc(requested) if manual else utc(pull.finished_at) + reuse_interval > now()
        retry_at = pull.state.get('retry_at') if domain == 'orders' else None
        if pull.status == 'failed' and retry_at is not None and now().timestamp() < retry_at:
            result = (('pending',None,[],'rate_limited') if pull.state.get('rate_limit_until',0)>now().timestamp()
                      else ('deferred',None,[],None) if pull.state.get('retryable')
                      else ('failed',None,pull.state.get('failed',[]),pull.state.get('error')))
            db.commit()
            return result
        if retry_at is not None and pull.status == 'failed':
            reusable = False
        # A publication queued by this confirmed account pull must reuse
        # it even when the local snapshot read is delayed beyond the normal
        # interval. New scheduled requests after completion still dispatch.
        if (domain == "orders" and pull.status == "success"
                and utc(requested) <= utc(pull.finished_at)
                and (slot.marketplace_synced_at is None or utc(slot.marketplace_synced_at) < utc(pull.finished_at))):
            reusable = True
        if reusable:
            result = (pull.status, pull.finished_at if pull.status=='success' else None, pull.state.get('failed',[]), pull.state.get('error'))
            db.commit()
            return result
    if domain == 'products' and (not pull or pull.status != 'running'):
        other = db.scalar(select(MarketplacePull).where(MarketplacePull.account_id==aid,
                    MarketplacePull.scope.like('products:%'), MarketplacePull.scope!=scope, MarketplacePull.status=='running').limit(1))
        if other:
            # A disabled/cancelled sibling must not block this platform forever.
            sibling=other.scope.split(':')[1]
            if any(eligible(db,aid,f'products:{sibling}:{v}') and
                   db.get(SyncDataset,(aid,f'products:{sibling}:{v}')) is not None
                   for v in ('onsale','offline')) and utc(other.started_at)+timedelta(hours=2)>now():
                db.commit()
                return 'pending', None, [], None
            other.status='failed'
            other.finished_at=now()
            other.state={**other.state,'error':'marketplace_unverified'}
            schedule_product_retry(db, other, utc(other.finished_at))
    if not pull or pull.status != 'running':
        state = {'phase':'init','failed':[], 'deadline':(now()+ (ORDER_IDLE_TIMEOUT if domain=='orders' else PRODUCT_IDLE_TIMEOUT)).timestamp()}
        if domain == 'orders':
            state['automatic'] = not manual
            state['retry_count'] = (pull.state.get('retry_count',0) if pull and pull.status=='failed' and pull.state.get('retryable') else 0)
            if pull:
                state['previous_dispatch_at'] = pull.state.get('dispatched_at') or pull.state.get('previous_dispatch_at')
                state['previous_success_at'] = (utc(pull.finished_at).timestamp() if pull.status=='success'
                                                else pull.state.get('previous_success_at'))
        if domain == 'products' and pull and pull.status == 'failed':
            state['failed'] = product_retry_stores(pull.state)
        if not pull:
            pull = MarketplacePull(account_id=aid,scope=scope,status='running',started_at=now(),state=state)
            db.add(pull)
        else:
            pull.started_at, pull.finished_at, pull.status, pull.state = now(), None, 'running', state
    else:
        state = dict(pull.state)
        state['failed'] = list(state.get('failed',[]))
        if domain == 'orders' and not poll_only and state.get('automatic') and state.get('phase') == 'poll':
            # Ordinary scheduled reads may continue; polling is a separate
            # lightweight checkpoint, independent of dataset due times.
            db.commit()
            return 'pending',None,[],None
    if domain == 'orders':
        state.setdefault('no_operation_evidence', False)
    db.commit()

    def save(state, status='running'):
        # Do not hold a row lock across network I/O; reserve before dispatch.
        if poll_only or (domain == 'orders' and (status == 'success' or state.get('retryable'))):
            db.get(EasyBossAccount, aid, with_for_update=True)
        if not poll_only:
            owned_slot(db,aid,dataset,token)
        row = db.get(MarketplacePull,(aid,scope),populate_existing=True)
        row.state, row.status = dict(state), status
        finished = None if status=='running' else now()
        row.finished_at = finished
        if domain == 'products' and status == 'failed':
            schedule_product_retry(db, row, finished)
        if domain == 'orders' and status == 'failed' and state.get('retryable'):
            schedule_order_retry(db,aid,finished,datetime.fromtimestamp(state['retry_at'],timezone.utc))
        if domain == 'orders' and status == 'success':
            # Re-publish every existing sibling snapshot, including failed
            # all-orders cards, in the SAME transaction as confirmed pull.
            # Keep schedules, priorities, snapshots and errors until readback
            # succeeds; never interrupt a running lease or bypass Retry-After.
            for sibling in db.scalars(select(SyncDataset).where(
                    SyncDataset.account_id == aid, SyncDataset.dataset.like('orders:%'),
                    SyncDataset.status != 'running').with_for_update()):
                if not eligible(db, aid, sibling.dataset):
                    continue
                sibling.status, sibling.attempts = 'queued', 0
                sibling.requested_at = finished
                if sibling.error_code != 'rate_limited' or utc(sibling.due_at) <= finished:
                    sibling.due_at = finished
        db.commit()
        result = 'pending' if status=='running' else 'deferred' if status=='failed' and state.get('retryable') else status
        return (result, finished if status=='success' else None, state.get('failed',[]), None if result=='deferred' else state.get('error'))

    def finish():
        if state['failed']:
            state['error']='marketplace_store_failed'
        return save(state,'failed' if state['failed'] else 'success')

    def yield_unverified():
        # A manual request may take the next turn only after a fresh idle
        # observation. Release the reservation, never certify its result.
        state['manual_priority_yield']=True
        state['error']='marketplace_store_failed' if state['failed'] else 'marketplace_unverified'
        audit(db,None,'marketplace_sync_yield','unverified',account=aid,channel='system',
              detail={'scope':scope,'phase':state['phase']})
        return save(state,'failed')

    def advance(failed=False):
        if failed:
            state['failed'].append(state['stores'][state['index']])
        state['index'] += 1
        state['phase']='next'
        state['deadline']=(now()+PRODUCT_IDLE_TIMEOUT).timestamp()
        return finish() if state['index']>=len(state['stores']) else save(state)

    if domain=='orders' and state.get('phase')=='poll':
        state['next_poll_at']=(now()+ORDER_POLL_INTERVAL).timestamp()
    try:
        with broker._locked(aid):
            account=db.get(EasyBossAccount,aid,populate_existing=True)
            if not eligible(db,aid,dataset) or not account.write_enabled:
                raise Denied('sync access disabled')
            session=db.get(Session,aid,populate_existing=True)
            if not session or (session.expires_at and expired(session)):
                raise BrokerError('session unavailable')
            context=AccountContext(aid,account.login_email,account.upstream_id)
            cipher=session.cookie_ciphertext
            cookies=broker._box.open(cipher,purpose='cookie',account_id=aid)
            db.commit()
            broker._identity(context,cookies,'cookie')
            def still_authorized():
                owned_slot(db,aid,dataset,token)
                current=db.get(EasyBossAccount,aid,populate_existing=True)
                session=db.get(Session,aid,populate_existing=True)
                ok=(eligible(db,aid,dataset) and current.write_enabled and current.upstream_id==context.upstream_id
                    and current.login_email==context.login_email and session is not None and session.cookie_ciphertext==cipher)
                db.commit()
                return ok
            if yield_to_manual and state['phase']=='init' and not (
                    domain=='products' and state.get('failed')):
                return yield_unverified()
            if domain=='products':
                if yield_to_manual:
                    # A previously timed-out store may still be busy even
                    # when the reservation has moved on to the next store.
                    for previous in state.get('failed',[]):
                        busy, _ = product_state(broker,cookies,previous)
                        if busy:
                            return save(state)
                    if state['phase'] in ('init','next'):
                        return yield_unverified()
                if state['phase']=='init':
                    shops=xhr(broker,cookies,'stores',{'platform':platform})
                    if not shops.get('complete') or shops.get('total')!=len(shops.get('stores',[])):
                        raise BrokerError('incomplete shop directory')
                    if any(not s.get('shopId') for s in shops['stores']):
                        raise BrokerError('invalid shop directory')
                    ids=[str(s['shopId']) for s in shops['stores']]
                    if len(set(ids))!=len(ids):
                        raise BrokerError('duplicate shops')
                    state['stores']=[str(s['shopId']) for s in visible_rows(db,aid,platform,shops['stores']) if not is_hidden(db,aid,platform,s['shopId'])]
                    # Before restarting a failed pull, check any shop with
                    # an unresolved reservation. A busy or unavailable status
                    # cannot authorize another request. Do not contact removed
                    # or hidden shops, which are excluded from the new run.
                    for sid in state['failed']:
                        if sid in state['stores']:
                            db.commit()
                            busy, _ = product_state(broker,cookies,sid)
                            if busy:
                                return save(state)
                    state['failed'] = []
                    state['index'], state['phase']=0,'next'
                    state['deadline']=(now()+PRODUCT_IDLE_TIMEOUT).timestamp()
                    return save(state) if state['stores'] else finish()
                sid=state['stores'][state['index']]
                if not yield_to_manual and is_hidden(db,aid,platform,sid):
                    return advance()
                db.commit()
                if state['phase']=='next':
                    try:
                        store_check(broker,cookies,NativeStore(account_id=aid,platform=platform,store_id=sid))
                        busy, old=product_state(broker,cookies,sid)
                    except BrokerError:
                        return advance(True)
                    state.update(phase='poll',baseline=old,active_grace=False,deadline=(now()+PRODUCT_IDLE_TIMEOUT).timestamp())
                    save(state)  # reservation survives timeout or worker crash
                    if not busy:
                        if not still_authorized():
                            return advance(True)
                        audit(db,None,'marketplace_product_sync','started',account=aid,channel='system',store_id=sid)
                        db.commit()
                        dispatch_sync(db,broker,cookies,aid,'marketplace_product_sync',PRODUCT_SYNC,{'shopIds':[sid]},store_id=sid)
                    return 'pending',None,[],None
                busy, end=product_state(broker,cookies,sid)
                if not busy and stamp_changed(state.get('baseline'),end):
                    audit(db,None,'marketplace_product_sync','ok',account=aid,channel='system',store_id=sid)
                    if yield_to_manual and state['index']+1<len(state['stores']):
                        return yield_unverified()
                    return advance()
                if yield_to_manual and not busy:
                    return yield_unverified()
                if yield_to_manual:
                    return save(state)
                if deadline(state):
                    # The provider can still be working after five minutes.
                    # Keep the same reservation and never send a second request.
                    if busy and not state.get('active_grace'):
                        state['active_grace']=True
                        state['deadline'] += PRODUCT_ACTIVE_GRACE.total_seconds()
                        return save(state)
                    audit(db,None,'marketplace_product_sync_verification','timeout',account=aid,channel='system',store_id=sid,
                          detail={'queue_active':busy,'completion_advanced':stamp_changed(state.get('baseline'),end)})
                    return advance(True)
                return save(state)
            # Native order sync is account-wide, not per marketplace. Refresh
            # local operational snapshots while the native request is pending.
            if state['phase']=='poll':
                stats = poll_record(state, now())
                progress, shops=order_state(broker,cookies,stats)
                state['next_poll_at']=(now()+ORDER_POLL_INTERVAL).timestamp()
            else:
                progress, shops=order_state(broker,cookies)
            if state['phase']=='init':
                state.update(phase='poll', baseline=order_baseline(shops),
                             active_observed=False, deadline=(now()+ORDER_IDLE_TIMEOUT).timestamp())
                save(state)
                if progress in (0,100):
                    if not still_authorized():
                        state['error']='marketplace_access_disabled';return save(state,'failed')
                    fields=fixed_order_fields()
                    state['dispatched_at']=now().timestamp()
                    for previous, gap in (('previous_dispatch_at','dispatch_gap_seconds'),('previous_success_at','success_gap_seconds')):
                        if state.get(previous) is not None:
                            state[gap]=max(0,int(state['dispatched_at']-state[previous]))
                    save(state)  # durable timestamp before the actual dispatch
                    audit(db,None,'marketplace_order_sync','started',account=aid,channel='system',
                          detail={k:state[k] for k in ('dispatch_gap_seconds','success_gap_seconds','retry_count') if k in state})
                    db.commit()
                    outcome, detail = dispatch_sync(db,broker,cookies,aid,'marketplace_order_sync',ORDER_SYNC,fields)
                    state['dispatch_accepted'] = outcome == 'accepted'
                    state['dispatch_outcome'] = outcome
                    state['next_poll_at'] = (now()+ORDER_POLL_INTERVAL).timestamp()
                    if outcome == 'rate_limited':
                        retry_at = now()+timedelta(seconds=max(5,min(detail.get('retry_after',180),86400)))
                        state['retry_at'] = retry_at.timestamp()
                        state['next_poll_at'] = retry_at.timestamp()
                        state['error'] = 'rate_limited'
                        save(state,'failed')
                        defer_account(db,aid,retry_at)
                        db.commit()
                        return 'failed',None,[],'rate_limited'
                    if outcome in ('rejected', 'session_expired'):
                        state['error']='marketplace_unverified'
                        return save(state,'failed')
                    return save(state)
                state['next_poll_at']=(now()+ORDER_POLL_INTERVAL).timestamp()
                return save(state)
            if state.get('dispatch_accepted') is True and progress < 100:
                state['active_observed']=True
            state['last_observed']=order_diagnostics(state['baseline'],progress,shops)
            state['last_observed'].update(dispatched_at=state.get('dispatched_at'),
                                          dispatch_outcome=state.get('dispatch_outcome'),
                                          active_observed=state.get('active_observed',False),
                                          polling=state.get('polling',{}),
                                          dispatch_gap_seconds=state.get('dispatch_gap_seconds'),
                                          success_gap_seconds=state.get('success_gap_seconds'))
            done, failed=order_finished(state['baseline'],progress,shops,active_observed=state.get('active_observed',False),
                                       dispatched_at=state.get('dispatched_at'), dispatch_accepted=state.get('dispatch_accepted',False))
            if done:
                state['failed']=failed
                audit(db,None,'marketplace_order_sync_verification','failed' if failed else 'ok',
                      account=aid,channel='system',detail=state['last_observed'])
                return finish()
            if yield_to_manual:
                # A live global idle result, with all previously known shops
                # present and no store still processing, is required. A stale
                # diagnostic or progress=0 is never sufficient for handoff.
                if (progress == 100 and shops and set(state['baseline']).issubset(shops)
                        and all(str(r.get('percentage'))=='100' for r in shops.values())):
                    if state.get('dispatch_accepted') is True and not state.get('active_observed') and all(
                            r.get('result')=='success' and str(r.get('failCount'))=='0' for r in shops.values()):
                        state['no_operation_evidence']=True
                    return yield_unverified()
                return save(state)
            if deadline(state):
                # Real native runs can still be progressing at the normal
                # deadline (observed 44%). Reconcile the same reservation;
                # do not dispatch again. Bound the total wait even if stuck.
                if 0 < progress < 100 and not state.get('active_grace'):
                    state['active_grace']=True
                    state['deadline'] += ORDER_ACTIVE_GRACE.total_seconds()
                    return save(state)
                state['error']='marketplace_unverified'
                # Accepted but no observed new operation is not a verified
                # marketplace failure. Back off at most twice before the
                # existing 30-minute failure cooldown; never claim success.
                clean = progress == 100 and bool(shops) and set(state['baseline']).issubset(shops) and all(
                    r.get('result')=='success' and str(r.get('percentage'))=='100' and str(r.get('failCount'))=='0'
                    for r in shops.values())
                count = state.get('retry_count',0)
                if (state.get('automatic') and state.get('dispatch_accepted') is True and clean
                        and not state.get('active_observed')):
                    # Only a clean, accepted, idle result with no evidence
                    # of a new operation qualifies as a local-data warning.
                    # The native attempt itself remains failed/unverified.
                    state['no_operation_evidence']=True
                    if count < len(ORDER_RETRY_DELAYS):
                        state['retryable']=True
                        state['retry_count']=count+1
                        state['retry_at']=(now()+ORDER_RETRY_DELAYS[count]).timestamp()
                audit(db,None,'marketplace_order_sync_verification','timeout',account=aid,channel='system',
                      detail={**state['last_observed'],'retry_count':state.get('retry_count',0),
                              'retry_at':state.get('retry_at')})
                return save(state,'failed')
            return save(state)
    except RateLimited as exc:
        db.rollback()
        if domain != 'orders':
            raise
        retry_at = now()+timedelta(seconds=max(5,min(exc.retry_after,86400)))
        state['next_poll_at'] = retry_at.timestamp()
        state['rate_limit_until'] = retry_at.timestamp()
        if state.get('phase') == 'poll':
            save(state)
        else:
            state['error']='rate_limited'
            state['retry_at']=retry_at.timestamp()
            save(state,'failed')
        defer_account(db,aid,retry_at)
        db.commit()
        return 'pending',None,[],'rate_limited'
    except (BrokerError,SecretError):
        db.rollback()
        if yield_to_manual:
            return save(state)
        if state.get('phase')=='poll' and not deadline(state):
            return save(state)  # reconcile only
        if domain=='products' and state.get('phase') in ('next','poll'):
            return advance(True)
        state['error']='marketplace_unverified'
        return save(state,'failed')
