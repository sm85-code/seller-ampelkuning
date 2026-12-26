"""Durable, account-bound marketplace pull. Only fixed synchronization endpoints.

The worker is authorized by an active account's write switch and sync/module
entitlement. This is not a general native-write or MCP permission. Persist a
reservation before dispatch and never retry an uncertain request in the same run.
"""
from datetime import timedelta, timezone, datetime
from sqlalchemy import select
from seller.models import MarketplacePull, EasyBossAccount, Session, SyncDataset, now
from seller.easyboss import AccountContext, BrokerError, Denied
from seller.mcp_oauth import expired
from seller.mcp_read import request_json, xhr
from seller.native_actions import (PRODUCT_SYNC, PRODUCT_STATUS, ORDER_SYNC, ORDER_STATUS,
                                   ensure_success, store_check, NativeStore)
from seller.auth import audit
from seller.crypto import SecretError
from seller.store_visibility import visible_rows, is_hidden

PRODUCT_INTERVAL = timedelta(hours=3)
ORDER_INTERVAL = timedelta(minutes=5)


def utc(stamp):
    return stamp.replace(tzinfo=timezone.utc) if stamp and stamp.tzinfo is None else stamp


def deadline(state):
    return now().timestamp() >= state['deadline']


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


def order_finished(before, progress, shops):
    if progress != 100 or not shops or not set(before).issubset(shops):
        return False, []
    if any(not stamp_changed(before.get(sid), row.get('gmtOpEnd')) for sid,row in shops.items()):
        return False, []
    failures = [str(sid) for sid,row in shops.items() if row.get('result') != 'success' or str(row.get('percentage')) != '100' or str(row.get('failCount')) != '0']
    return True, failures


def step(db, broker, aid, dataset, token, priority, requested):
    from seller.sync_engine import eligible, owned_slot, MANUAL
    domain, platform, *_ = dataset.split(':')
    scope = 'orders' if domain == 'orders' else 'products:'+platform
    manual = priority >= MANUAL
    interval = ORDER_INTERVAL if domain == 'orders' else PRODUCT_INTERVAL
    # Claim creation and state selection under the account row lock. The sync
    # worker is single-instance; the slot lease fences a stale worker.
    account = db.get(EasyBossAccount, aid, with_for_update=True, populate_existing=True)
    owned_slot(db, aid, dataset, token)
    if not eligible(db, aid, dataset) or not account.write_enabled:
        db.rollback()
        return 'failed', None, [], 'marketplace_access_disabled'
    pull = db.get(MarketplacePull, (aid,scope), populate_existing=True)
    if pull and pull.status != 'running':
        reusable = utc(pull.started_at) >= utc(requested) if manual else utc(pull.finished_at) + interval > now()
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
        state = {'phase':'init','failed':[]}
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
        owned_slot(db,aid,dataset,token)
        row = db.get(MarketplacePull,(aid,scope),populate_existing=True)
        row.state, row.status = dict(state), status
        row.finished_at = None if status=='running' else now()
        db.commit()
        return ('pending' if status=='running' else status, row.finished_at if status=='success' else None, state.get('failed',[]),state.get('error'))

    def finish():
        if state['failed']:
            state['error']='marketplace_store_failed'
        return save(state,'failed' if state['failed'] else 'success')

    def advance(failed=False):
        if failed:
            state['failed'].append(state['stores'][state['index']])
        state['index'] += 1
        state['phase']='next'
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
                    return save(state) if state['stores'] else finish()
                sid=state['stores'][state['index']]
                if state['phase']=='next':
                    if is_hidden(db,aid,platform,sid):
                        return advance()
                    try:
                        store_check(broker,cookies,NativeStore(account_id=aid,platform=platform,store_id=sid))
                        busy, old=product_state(broker,cookies,sid)
                    except BrokerError:
                        return advance(True)
                    state.update(phase='poll',baseline=old,deadline=(now()+timedelta(minutes=5)).timestamp())
                    save(state)  # reservation survives timeout or worker crash
                    if not busy:
                        if not still_authorized():
                            return advance(True)
                        audit(db,None,'marketplace_product_sync','started',account=aid,channel='system',store_id=sid)
                        db.commit()
                        try:
                            ensure_success(request_json(broker,cookies,'POST',PRODUCT_SYNC,{'shopIds':[sid]}))
                        except BrokerError:
                            pass  # uncertain; poll only, never dispatch twice
                    return 'pending',None,[],None
                busy, end=product_state(broker,cookies,sid)
                if not busy and stamp_changed(state.get('baseline'),end):
                    audit(db,None,'marketplace_product_sync','ok',account=aid,channel='system',store_id=sid)
                    return advance()
                return advance(True) if deadline(state) else save(state)
            # Native order sync is account-wide, not per marketplace. Refresh
            # local operational snapshots while the native request is pending.
            progress, shops=order_state(broker,cookies)
            if state['phase']=='init':
                state.update(phase='poll', baseline={sid:r.get('gmtOpEnd') for sid,r in shops.items()},
                             deadline=(now()+timedelta(minutes=15)).timestamp())
                save(state)
                if progress in (0,100):
                    if not still_authorized():
                        state['error']='marketplace_access_disabled';return save(state,'failed')
                    # Match the previously verified native days=1 contract.
                    fields={'rsyncDays':'1'}
                    audit(db,None,'marketplace_order_sync','started',account=aid,channel='system');db.commit()
                    try:
                        ensure_success(request_json(broker,cookies,'POST',ORDER_SYNC,fields))
                    except BrokerError:
                        pass
                return 'pending',None,[],None
            done, failed=order_finished(state['baseline'],progress,shops)
            if done:
                state['failed']=failed
                return finish()
            if deadline(state):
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
