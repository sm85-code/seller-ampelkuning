"""Durable, account-bound marketplace pull. Only fixed synchronization endpoints.

The worker is authorized by an active account's write switch and sync/module
entitlement. This is not a general native-write or MCP permission. Persist a
reservation before dispatch and never retry an uncertain request in the same run.
"""
from datetime import timedelta, timezone, datetime
from sqlalchemy import select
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
PRODUCT_IDLE_TIMEOUT = timedelta(minutes=5)
PRODUCT_ACTIVE_GRACE = timedelta(minutes=15)
ORDER_INTERVAL = timedelta(minutes=5)
ORDER_FAILURE_INTERVAL = timedelta(minutes=30)
ORDER_IDLE_TIMEOUT = timedelta(minutes=15)
ORDER_ACTIVE_GRACE = timedelta(minutes=30)
FINAL_RECONCILE_GRACE = timedelta(minutes=5)


def utc(stamp):
    return stamp.replace(tzinfo=timezone.utc) if stamp and stamp.tzinfo is None else stamp


def deadline(state):
    return now().timestamp() >= state['deadline']


def expire_pulls(db):
    """Expire durable reservations independently of dataset due/lease times.
    Never discard an already published snapshot or dispatch a second request.
    This runs only in the single sync worker, before work and between pages."""
    stamp = now()
    rows = db.scalars(select(MarketplacePull).where(
        MarketplacePull.status.in_(("running", "queued"))).with_for_update(skip_locked=True))
    for pull in rows:
        state = dict(pull.state)
        limit = state.get("deadline")
        if limit is None:
            limit = (utc(pull.started_at) + (ORDER_IDLE_TIMEOUT if pull.scope == "orders" else PRODUCT_IDLE_TIMEOUT)).timestamp()
        if stamp.timestamp() < limit:
            continue
        if pull.scope.startswith("ctx:"):
            state["reason"] = "Waktu Antrean Habis" if state.get("phase") == "init" else "Waktu Verifikasi Habis"
            state["progress_at"] = stamp.isoformat()
        else:
            # Give poll reservations a final read by step(), with a hard bound.
            if state.get("phase") == "poll" and "baseline" in state and stamp.timestamp() < limit + FINAL_RECONCILE_GRACE.total_seconds():
                from seller.sync_engine import DATASETS, eligible
                keys = [key for key in DATASETS if key.startswith("orders:" if pull.scope == "orders" else pull.scope + ":")]
                slots = [db.get(SyncDataset, (pull.account_id, key)) for key in keys]
                slot = next((s for s in slots if s and eligible(db, pull.account_id, s.dataset)
                             and (s.status in ("queued", "running") or s.interval_minutes is not None)), None)
                if slot is not None:
                    if slot.status != "running" and slot.error_code != "rate_limited":
                        if slot.status in ("success", "failed"):
                            slot.attempts = 0
                        slot.status = "queued"
                        slot.due_at = stamp
                    continue
            state["error"] = "marketplace_deadline_exceeded"
            if pull.scope == "orders" and state.get("phase") == "poll":
                audit(db,None,"marketplace_order_sync_verification","timeout",account=pull.account_id,
                      channel="system",detail=state.get("last_observed") or {"baseline":state.get("baseline")})
        pull.status, pull.finished_at, pull.state = "failed", stamp, state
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


def order_state(broker, cookies):
    result = request_json(broker, cookies, 'POST', ORDER_STATUS, {})
    ensure_success(result)
    progress, shops = result.get('rsyncOpOrderPercentage'), result.get('shopIdAndRsyncOpOrderResultMap')
    if type(progress) is not int or not 0 <= progress <= 100 or not isinstance(shops,dict) or any(not isinstance(r,dict) for r in shops.values()):
        raise BrokerError('invalid order progress')
    return progress, shops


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


def step(db, broker, aid, dataset, token, priority, requested):
    from seller.sync_engine import eligible, owned_slot, MANUAL
    domain, platform, *_ = dataset.split(':')
    scope = 'orders' if domain == 'orders' else 'products:'+platform
    manual = priority >= MANUAL
    interval = ORDER_INTERVAL if domain == 'orders' else PRODUCT_INTERVAL
    # Claim creation and state selection under the account row lock. The sync
    # worker is single-instance; the slot lease fences a stale worker.
    account = db.get(EasyBossAccount, aid, with_for_update=True, populate_existing=True)
    slot = owned_slot(db, aid, dataset, token)
    if not eligible(db, aid, dataset) or not account.write_enabled:
        db.rollback()
        return 'failed', None, [], 'marketplace_access_disabled'
    pull = db.get(MarketplacePull, (aid,scope), populate_existing=True)
    from seller.contextual_sync import gate
    override = gate(db, aid, dataset)
    if override is not None:
        db.commit()
        return override
    if pull and pull.status != 'running':
        # Native requests are account-wide; do not rapidly resubmit an
        # unverified/failed order pull on each local snapshot schedule.
        reuse_interval = ORDER_FAILURE_INTERVAL if domain == 'orders' and pull.status == 'failed' else interval
        reusable = utc(pull.started_at) >= utc(requested) if manual else utc(pull.finished_at) + reuse_interval > now()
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
    if not pull or pull.status != 'running':
        state = {'phase':'init','failed':[], 'deadline':(now()+ (ORDER_IDLE_TIMEOUT if domain=='orders' else PRODUCT_IDLE_TIMEOUT)).timestamp()}
        if not pull:
            pull = MarketplacePull(account_id=aid,scope=scope,status='running',started_at=now(),state=state)
            db.add(pull)
        else:
            pull.started_at, pull.finished_at, pull.status, pull.state = now(), None, 'running', state
    else:
        state = dict(pull.state)
        state['failed'] = list(state.get('failed',[]))
    db.commit()

    def save(state, status='running'):
        # Do not hold a row lock across network I/O; reserve before dispatch.
        if domain == 'orders' and status == 'success':
            db.get(EasyBossAccount, aid, with_for_update=True)
        owned_slot(db,aid,dataset,token)
        row = db.get(MarketplacePull,(aid,scope),populate_existing=True)
        row.state, row.status = dict(state), status
        finished = None if status=='running' else now()
        row.finished_at = finished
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
        return ('pending' if status=='running' else status, finished if status=='success' else None, state.get('failed',[]),state.get('error'))

    def finish():
        if state['failed']:
            state['error']='marketplace_store_failed'
        return save(state,'failed' if state['failed'] else 'success')

    def advance(failed=False):
        if failed:
            state['failed'].append(state['stores'][state['index']])
        state['index'] += 1
        state['phase']='next'
        state['deadline']=(now()+PRODUCT_IDLE_TIMEOUT).timestamp()
        return finish() if state['index']>=len(state['stores']) else save(state)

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
            if domain=='products':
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
                    state['index'], state['phase']=0,'next'
                    state['deadline']=(now()+PRODUCT_IDLE_TIMEOUT).timestamp()
                    return save(state) if state['stores'] else finish()
                sid=state['stores'][state['index']]
                if is_hidden(db,aid,platform,sid):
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
                    return advance()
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
                    save(state)  # durable timestamp before the actual dispatch
                    audit(db,None,'marketplace_order_sync','started',account=aid,channel='system');db.commit()
                    outcome, detail = dispatch_sync(db,broker,cookies,aid,'marketplace_order_sync',ORDER_SYNC,fields)
                    state['dispatch_accepted'] = outcome == 'accepted'
                    state['dispatch_outcome'] = outcome
                    if outcome in ('rejected', 'session_expired'):
                        state['error']='marketplace_unverified'
                        return save(state,'failed')
                    return save(state)
                return 'pending',None,[],None
            if state.get('dispatch_accepted') is True and progress < 100:
                state['active_observed']=True
            state['last_observed']=order_diagnostics(state['baseline'],progress,shops)
            state['last_observed'].update(dispatched_at=state.get('dispatched_at'),
                                          dispatch_outcome=state.get('dispatch_outcome'),
                                          active_observed=state.get('active_observed',False))
            done, failed=order_finished(state['baseline'],progress,shops,active_observed=state.get('active_observed',False),
                                       dispatched_at=state.get('dispatched_at'), dispatch_accepted=state.get('dispatch_accepted',False))
            if done:
                state['failed']=failed
                return finish()
            if deadline(state):
                # Real native runs can still be progressing at the normal
                # deadline (observed 44%). Reconcile the same reservation;
                # do not dispatch again. Bound the total wait even if stuck.
                if 0 < progress < 100 and not state.get('active_grace'):
                    state['active_grace']=True
                    state['deadline'] += ORDER_ACTIVE_GRACE.total_seconds()
                    return save(state)
                audit(db,None,'marketplace_order_sync_verification','timeout',account=aid,channel='system',
                      detail=state['last_observed'])
                state['error']='marketplace_unverified';return save(state,'failed')
            return save(state)
    except (BrokerError,SecretError):
        db.rollback()
        if state.get('phase')=='poll' and not deadline(state):
            return save(state)  # reconcile only
        if domain=='products' and state.get('phase') in ('next','poll'):
            return advance(True)
        state['error']='marketplace_unverified'
        return save(state,'failed')
