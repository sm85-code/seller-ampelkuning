from datetime import timedelta
import pytest
from sqlalchemy.orm import Session as DB
from sqlalchemy import select
from seller import sync_engine as eng
from seller.models import SyncDataset, User, EasyBossAccount, now
from seller.easyboss import BrokerError
from test_dashboard import dashboard
from test_mcp import mcp_env
from test_foundation import db
from test_auth import env


def test_sync_api_and_worker(dashboard, monkeypatch):
    env, session = dashboard
    a, b, s, st = (session(x) for x in ('admin','other','super','staff'))
    path = '/api/sync/datasets'
    params = {'account_id':'A'}
    body = {**params, 'dataset':'orders:shopee'}
    assert a.get(path,params=params).status_code == 403
    assert s.get(path,params=params).status_code == 200
    assert len(s.get(path,params=params).json()['datasets']) == 20
    assert b.get(path,params=params).status_code == 403
    assert st.get(path,params=params).status_code == 403
    assert a.post(path,json={**body,'dataset':'tracking:shopee'}).status_code == 422
    assert a.post(path,json={**body,'interval_minutes':10}).status_code == 403
    assert a.post(path+'/all',json=params).status_code == 403
    from seller.sync_api import queue, RefreshInput
    from fastapi import HTTPException
    with DB(env.db) as d, pytest.raises(HTTPException) as denied:
        queue(RefreshInput(**body,interval_minutes=10),d.get(User,'admin'),d)
    assert denied.value.status_code==403
    assert a.get('/api/sync/snapshot',params=body).status_code == 403
    assert s.get('/api/sync/snapshot',params=body).status_code == 404
    assert s.post(path,json={**body,'interval_minutes':10}).status_code == 202
    assert s.post(path,json=body).json()['interval_minutes'] == 10
    def read(d,broker,aid,key,args):
        assert aid == 'A' and key == 'orders' and args['tab'] == 'all'
        return {'orders':[{'opOrderPackageId':'P1','shopId':'S1','platformOrderSn':'O1',
                          'recipient':{'name':'not persisted'},'buyerMessage':'private'}],
                'total':1,'complete':True}
    monkeypatch.setattr(eng,'run_account',read)
    with DB(env.db) as d:
        assert eng.refresh_one(d,env.broker) is True
        assert eng.refresh_one(d,env.broker) is False
        slot=d.get(SyncDataset,('A','orders:shopee'))
        assert slot.status=='success' and slot.row_count==1
        assert slot.snapshot==[{'opOrderPackageId':'P1','shopId':'S1','platformOrderSn':'O1','buyerMessage':'private'}]
    snap=s.get('/api/sync/snapshot',params=body).json()
    assert snap['items'][0]['platformOrderSn']=='O1' and snap['synced_at']
    assert b.get('/api/sync/snapshot',params=body).status_code==403
    assert st.get('/api/sync/snapshot',params=body).status_code==403
    assert s.get('/api/sync/snapshot',params={**body,'page':2}).json()['items']==[]
    with DB(env.db) as d:
        slot=d.get(SyncDataset,('A','orders:shopee'));slot.due_at=now()-timedelta(seconds=1);d.commit()
        assert eng.refresh_one(d,env.broker) is True
    assert s.post(path,json=body).json()['status']=='queued'
    def unavailable(*args):
        raise BrokerError('sensitive upstream detail')
    monkeypatch.setattr(eng,'run_account',unavailable)
    for attempt in range(1,4):
        with DB(env.db) as d:
            slot=d.get(SyncDataset,('A','orders:shopee'));slot.due_at=now()-timedelta(seconds=1);d.commit()
            assert eng.refresh_one(d,env.broker) is True
            slot=d.get(SyncDataset,('A','orders:shopee'))
            assert slot.error_code=='upstream_unavailable'
            assert slot.attempts==attempt and slot.row_count==1
            assert slot.status==('queued' if attempt<3 else 'failed')
    assert s.get('/api/sync/snapshot',params=body).json()['items']==snap['items']
    with DB(env.db) as d:
        d.get(User,'admin').module_overrides={'orders':False};d.commit()
    assert a.post(path,json=body).status_code==403
    assert a.get('/api/sync/snapshot',params=body).status_code==403
    assert any(x['dataset']=='orders:shopee' for x in s.get(path,params=params).json()['datasets'])
    assert s.post(path,json=body).status_code==403
    with DB(env.db) as d:
        d.get(User,'admin').service_status='suspended';d.commit()
    assert a.get(path,params=params).status_code==403


def test_leases_and_access(dashboard, monkeypatch):
    env,_=dashboard
    ds='stores:shopee'
    with DB(env.db) as d:
        eng.enqueue(d,'A',ds)
        aid,key,token=eng.claim(d)
        assert eng.claim(d) is None
        with pytest.raises(eng.SyncError,match='lease_lost'):
            eng.renew(d,aid,key,'wrong-token')
        slot=d.get(SyncDataset,(aid,key));slot.lease_until=now()-timedelta(seconds=1);d.commit()
        _,_,replacement=eng.claim(d)
        assert token!=replacement
        eng.renew(d,aid,key,replacement)
        slot=d.get(SyncDataset,(aid,key));slot.lease_until=now()-timedelta(seconds=1);slot.attempts=3;d.commit()
        assert eng.claim(d) is None
        assert d.get(SyncDataset,(aid,key)).error_code=='lease_exhausted'
        eng.enqueue(d,aid,ds)
        d.get(User,'admin').module_overrides={'sync':False};d.commit()
        assert eng.claim(d) is None
        assert d.get(SyncDataset,(aid,key)).error_code=='access_disabled'
        d.get(User,'admin').module_overrides={};d.commit()
        eng.enqueue(d,aid,ds)
        _,_,token=eng.claim(d)
        d.get(User,'admin').module_overrides={'stores':False};d.commit()
        with pytest.raises(eng.SyncError,match='access_disabled'):
            eng.renew(d,aid,ds,token)
        assert eng.eligible(d,'missing',ds) is False


def test_snapshot_pagination_and_fail_closed(monkeypatch):
    def read(key,args):
        assert key=='products_shopee' and args['status']=='offline'
        page=args['page']
        return {'products':[{'itemId':str(page),'shopId':'S','status':'forsale'}], 'total':2,
                'complete':page==2,'next_page':None if page==2 else 2}
    assert len(eng.fetch_snapshot('products:shopee:offline',read))==2
    with pytest.raises(eng.SyncError,match='product_status_mismatch'):
        eng.fetch_snapshot('products:shopee:offline',lambda k,a:{**read(k,a),'products':[{'itemId':'P','status':'onsale'}]})
    def stores(key,args):
        assert key=='stores' and args=={'platform':'lazada'}
        return {'stores':[{'shopId':'S'}],'total':1,'complete':True}
    assert eng.fetch_snapshot('stores:lazada',stores)==[{'shopId':'S'}]
    cases=[
        ({'stores':[],'total':None},'incomplete_source'),
        ({'stores':[{}],'total':1,'complete':True},'missing_identity'),
        ({'stores':[None],'total':1,'complete':True},'incomplete_source'),
        ({'stores':[{'shopId':'S'}]*2,'total':2,'complete':True},'source_changed'),
        ({'stores':[],'total':1,'complete':True},'source_changed'),
        ({'stores':[{'shopId':'S'}],'total':2,'complete':False},'incomplete_source'),
    ]
    for value,reason in cases:
        with pytest.raises(eng.SyncError,match=reason):
            eng.fetch_snapshot('stores:shopee',lambda *args: value)
    with pytest.raises(eng.SyncError,match='source_changed'):
        eng.fetch_snapshot('products:shopee:offline',lambda key,args:{**read(key,args),'total':args['page']})
    monkeypatch.setattr(eng,'MAX_PAGES',1)
    with pytest.raises(eng.SyncError,match='snapshot_limit'):
        eng.fetch_snapshot('products:shopee:offline',read)
    monkeypatch.setattr(eng,'MAX_BYTES',1)
    with pytest.raises(eng.SyncError,match='snapshot_limit'):
        eng.fetch_snapshot('stores:lazada',stores)


def test_worker_fences_and_rechecks(dashboard,monkeypatch):
    env,_=dashboard
    ds='orders:shopee'
    monkeypatch.setattr(eng.time,'sleep',lambda _:None)
    def paged(d,broker,aid,key,args):
        p=args['page']
        return {'orders':[{'opOrderPackageId':str(p),'shopId':'S'}],'total':2,
                'complete':p==2,'next_page':2 if p==1 else None}
    monkeypatch.setattr(eng,'run_account',paged)
    with DB(env.db) as d:
        eng.enqueue(d,'A',ds)
        assert eng.refresh_one(d,env.broker)
        assert d.get(SyncDataset,('A',ds)).row_count==2
        eng.enqueue(d,'A',ds)
        def revoked(*args):
            with DB(env.db) as other:
                other.get(User,'admin').module_overrides={'orders':False}
                other.commit()
            return {'orders':[{'opOrderPackageId':'P','shopId':'S'}],'total':1,'complete':True}
        monkeypatch.setattr(eng,'run_account',revoked)
        assert eng.refresh_one(d,env.broker)
        assert d.get(SyncDataset,('A',ds)).error_code=='access_disabled'
        assert d.get(SyncDataset,('A',ds)).row_count==2
        d.get(User,'admin').module_overrides={};d.commit()
        eng.enqueue(d,'A',ds)
        def taken_over(*args):
            with DB(env.db) as other:
                slot=other.get(SyncDataset,('A',ds))
                slot.lease_token='other-worker'
                other.commit()
            raise BrokerError('upstream unavailable')
        monkeypatch.setattr(eng,'run_account',taken_over)
        assert eng.refresh_one(d,env.broker)
        assert d.get(SyncDataset,('A',ds)).lease_token=='other-worker'
        assert d.get(SyncDataset,('A',ds)).row_count==2


def test_worker_entrypoint(monkeypatch):
    import runpy
    import sys
    import time
    import seller.auth as auth
    import seller.sync_worker as worker
    import seller.contextual_sync as contextual
    from types import SimpleNamespace
    class Session:
        def __init__(self,engine): pass
        def __enter__(self): return self
        def __exit__(self,*args): pass
    monkeypatch.setattr(auth,'configure',lambda app:setattr(app,'state',SimpleNamespace(engine=None,broker=SimpleNamespace(),box=None)))
    monkeypatch.setattr(contextual,'process_one',lambda *args:False)
    import seller.marketplace_pull as pulls
    monkeypatch.setattr(pulls,'expire_pulls',lambda *args:None)
    monkeypatch.setattr(eng,'refresh_one',lambda *args:True)
    monkeypatch.setattr(eng,'seed_schedules',lambda *args:None)
    import sqlalchemy.orm
    monkeypatch.setattr(sqlalchemy.orm,'Session',Session)
    monkeypatch.setattr(sys,'argv',['sync_worker','--once'])
    runpy.run_module('seller.sync_worker',run_name='__main__')
    monkeypatch.setattr(worker,'configure',auth.configure)
    monkeypatch.setattr(worker,'Session',Session)
    monkeypatch.setattr(worker,'process_one',lambda *args:False)
    monkeypatch.setattr(worker,'expire_pulls',lambda *args:None)
    monkeypatch.setattr(worker,'refresh_one',lambda *args:False)
    monkeypatch.setattr(worker,'seed_schedules',lambda *args:None)
    monkeypatch.setattr(sys,'argv',['sync_worker'])
    def stop(seconds):
        assert seconds==5
        raise KeyboardInterrupt()
    monkeypatch.setattr(time,'sleep',stop)
    with pytest.raises(KeyboardInterrupt):
        worker.main()


def test_cache_and_scheduler(dashboard,monkeypatch):
    env,session=dashboard
    a=session("admin"); b=session("other"); st=session("staff")
    with DB(env.db) as d:
        eng.seed_schedules(d)
        assert len(list(d.scalars(select(SyncDataset))))==40
        eng.seed_schedules(d)
        assert len(list(d.scalars(select(SyncDataset))))==40
        for platform in eng.PLATFORMS:
            for key,rows in [(f"stores:{platform}",[{"shopId":"A","status":"normal","operational_status":"active"}]),
                             (f"orders:{platform}:waitProcess",[{"shopId":"A","platformOrderSn":"CACHE","opOrderPackageId":"P"}])]:
                slot=d.get(SyncDataset,("A",key))
                slot.status="success";slot.synced_at=now();slot.row_count=len(rows);slot.snapshot=rows
        slot=d.get(SyncDataset,("A","orders:shopee"))
        slot.status="success";slot.synced_at=now();slot.row_count=2;slot.snapshot=[{"shopId":"A","platformOrderSn":"CACHE1"},{"shopId":"A","platformOrderSn":"CACHE2"}]
        product=d.get(SyncDataset,("A","products:shopee:onsale"))
        product.status="success";product.synced_at=now();product.row_count=1;product.snapshot=[{"itemId":"CACHE","shopId":"A","status":"onsale"}]
        d.commit()
        assert eng.cached_read(d,"A","orders",{"platform":"shopee","tab":"all","page":1,"page_size":1})["next_page"]==2
        assert eng.cached_read(d,"A","orders",{"platform":"shopee","tab":"all","page":2,"page_size":1})["complete"]
        order_slot=d.get(SyncDataset,("A","orders:shopee"))
        old_rows=order_slot.snapshot
        order_slot.snapshot=[{"platform":"shopee","platformOrderStatus":"PROCESSED","platformPackageStatus":"LOGISTICS_REQUEST_CREATED","logisticsNo":"TEST-TRACK","order_status":"to_process"}]
        d.flush()
        assert eng.cached_read(d,"A","orders",{"platform":"shopee","tab":"all","page":1,"page_size":1}) is None
        order_slot.snapshot=old_rows
        d.flush()
        assert eng.cached_read(d,"A","orders",{"platform":"shopee","tab":"closed","page":1,"page_size":1}) is None
        assert eng.cached_read(d,"A","products_shopee",{"platform":"shopee","status":"onsale","keyword":"filter","page":1,"page_size":1}) is None
        assert eng.cached_read(d,"A","products_shopee",{"platform":"shopee","status":"onsale","keyword":"","page":1,"page_size":1})["products"][0]["itemId"]=="CACHE"
        old=product.snapshot
        product.snapshot=[{"itemId":"CACHE","status":"forsale"}]
        d.flush()
        assert eng.cached_read(d,"A","products_shopee",{"platform":"shopee","status":"onsale","keyword":"","page":1,"page_size":1}) is None
        product.snapshot=old;d.flush()
        d.get(SyncDataset,("A","tracking:normal")).interval_minutes=None;d.commit()
        eng.seed_schedules(d);assert d.get(SyncDataset,("A","tracking:normal")).interval_minutes is None
        assert eng.cached_overview(d,"A") is not None
    params={"account_id":"A","platform":"shopee","prefer_snapshot":True}
    before=len(env.seen)
    assert a.get("/api/dashboard/orders",params=params).json()["orders"][0]["platformOrderSn"]=="CACHE1"
    assert len(env.seen)==before
    assert b.get("/api/dashboard/orders",params=params).status_code==403
    assert st.get("/api/dashboard/orders",params=params).json()["orders"][0]["platformOrderSn"]=="ORDER-A"
    assert a.get("/api/dashboard/stores",params=params).json()["source"]=="snapshot"
    assert a.get("/api/dashboard/products",params=params).json()["source"]=="snapshot"
    overview=a.get("/api/dashboard/overview",params=params).json()
    assert overview["source"]=="snapshot" and overview["totals"]["orders_to_process"]==3
    with DB(env.db) as d:
        slot=d.get(SyncDataset,("A","orders:shopee"));slot.synced_at=now()-timedelta(hours=1);d.commit()
        assert eng.fresh_slot(d,"A","orders:shopee") is None
        slot=d.get(SyncDataset,("A","stores:shopee"));slot.error_code="source_changed";d.commit()
        assert eng.cached_overview(d,"A") is None
        d.get(User,"admin").module_overrides={"sync":False};d.commit()
        assert eng.fresh_slot(d,"A","products:shopee:onsale") is None
    assert a.get("/api/dashboard/orders",params=params).json()["orders"][0]["platformOrderSn"]=="ORDER-A"


def test_tracking_snapshot_shape():
    def read(key,args):
        assert key=="tracking" and args["status"]=="pause" and "platform" not in args
        return {"tracking":[{"opOrderPackageLogisticsTraceId":"T","shopId":"S"}],"total":1,"complete":True}
    assert eng.fetch_snapshot("tracking:pause",read)==[{"opOrderPackageLogisticsTraceId":"T","shopId":"S"}]


def test_large_order_and_tracking_snapshots():
    # Larger than the old 100-page limit and 16 MiB budget.
    for dataset, domain, count, identity in (
        ('orders:shopee','orders',8012,'opOrderPackageId'),
        ('tracking:normal','tracking',5953,'opOrderPackageLogisticsTraceId'),
    ):
        calls=[]
        def read(key,args):
            assert key==domain
            page=args['page'];calls.append(page)
            start=(page-1)*eng.PAGE_SIZE
            end=min(start+eng.PAGE_SIZE,count)
            # Use a projected list attribute rather than private recipient data.
            return {domain:[{identity:str(i),'shopId':str(i%17),'buyerMessage':'x'*2400,'recipient':{'secret':'discard'}}
                            for i in range(start,end)],'total':count,'complete':end==count,
                    'next_page':None if end==count else page+1}
        result=eng.fetch_snapshot(dataset,read)
        assert len(result)==count and calls==list(range(1,(count+49)//50+1))
        assert result[-1][identity]==str(count-1)
        assert 'recipient' not in result[0]
    with pytest.raises(eng.SyncError,match='snapshot_limit'):
        eng.fetch_snapshot('orders:shopee',lambda *_:{'orders':[],'total':50001,'complete':False})


def test_manual_priority_batch_and_initial_queue(dashboard, monkeypatch):
    env,session=dashboard
    a,b,st=(session(k) for k in ('super','other','staff'))
    path='/api/sync/datasets'
    params={'account_id':'A'}
    assert all(x['priority']==0 for x in a.get(path,params=params).json()['datasets'])
    assert b.post(path+'/all',json=params).status_code==403
    assert st.post(path+'/all',json=params).status_code==403
    with DB(env.db) as d:
        d.add_all([SyncDataset(account_id='B',dataset='orders:shopee',status='queued',attempts=1,
                    due_at=now()-timedelta(hours=1),interval_minutes=5),
                   SyncDataset(account_id='A',dataset='orders:shopee',status='queued',attempts=2,
                    due_at=now()+timedelta(minutes=4),error_code='snapshot_limit',interval_minutes=None)])
        d.commit()
        eng.seed_account(d,'A');d.commit()
        assert d.get(SyncDataset,('A','tracking:normal')).priority==eng.INITIAL
        aid,key,token=eng.claim(d)
        assert aid=='A' and key!='orders:shopee'  # initial before older automatic, backoff not due
    response=a.post(path,json={**params,'dataset':'orders:shopee'})
    assert response.status_code==202
    assert response.json()['priority']==eng.MANUAL and response.json()['attempts']==0
    assert response.json()['interval_minutes'] is None
    assert response.json()['error_code']=='snapshot_limit'
    with DB(env.db) as d:
        assert eng.claim(d)[:2]==('A','orders:shopee')
        running=d.get(SyncDataset,('A','orders:shopee'))
        lease=running.lease_token
        d.get(User,'admin').module_overrides={'products':False}
        d.commit()
    response=a.post(path+'/all',json=params)
    assert response.status_code==202
    slots=response.json()['datasets']
    assert len(slots)==14 and all(not s['dataset'].startswith('products:') for s in slots)
    assert next(s for s in slots if s['dataset']=='orders:shopee')['status']=='running'
    assert all(s['priority']==eng.MANUAL for s in slots if s['status']=='queued')
    with DB(env.db) as d:
        assert d.get(SyncDataset,('A','orders:shopee')).lease_token==lease
        assert d.get(SyncDataset,('A',key)).lease_token==token
        assert d.get(SyncDataset,('B','orders:shopee')).priority==eng.AUTOMATIC
        assert d.get(SyncDataset,('B','orders:shopee')).attempts==1
        # Repeated clicks on an already promoted, healthy queued slot are idempotent.
        slot=d.get(SyncDataset,('A','tracking:normal'))
        stamp=slot.requested_at
        eng.enqueue(d,'A','tracking:normal')
        assert d.get(SyncDataset,('A','tracking:normal')).requested_at==stamp
        # Terminal success resets priority and automatic refresh remains automatic.
        monkeypatch.setattr(eng,'run_account',lambda *args:{'orders':[],'tracking':[],'stores':[],'products':[],'total':0,'complete':True})
        assert eng.refresh_one(d,env.broker)
        assert any(s.status=='success' and s.priority==eng.AUTOMATIC for s in d.scalars(select(SyncDataset).where(SyncDataset.account_id=='A')))
        d.get(User,'admin').module_overrides={'orders':False,'stores':False,'products':False}
        d.commit()
    assert a.post(path+'/all',json=params).status_code==403


def test_approval_seeds_initial_priority(env):
    from test_auth import admin,client,approved
    s,c=admin(),client()
    approved(c,s)
    aid=c.get('/api/accounts').json()[0]['id']
    with DB(env.db) as d:
        slots=list(d.scalars(select(SyncDataset).where(SyncDataset.account_id==aid)))
        assert len(slots)>0 and all(s.priority==eng.INITIAL and s.status=='queued' for s in slots)


@pytest.mark.parametrize("recover",[False,True])
def test_snapshot_worker_network_has_no_db_transaction(dashboard,monkeypatch,recover):
    from seller import mcp_read
    from seller.models import Session
    env,_=dashboard
    with DB(env.db) as d:
        if recover:
            d.delete(d.get(Session,"A"));d.commit()
        original=env.broker._identity
        original_read=mcp_read._read_verified
        original_login=env.broker._verify_easyboss_login_locked
        def check_identity(*args,**kwargs):
            assert not d.in_transaction()
            return original(*args,**kwargs)
        def check_login(*args,**kwargs):
            assert not d.in_transaction()
            return original_login(*args,**kwargs)
        def check_read(*args,**kwargs):
            assert not d.in_transaction()
            return original_read(*args,**kwargs)
        monkeypatch.setattr(env.broker,"_identity",check_identity)
        monkeypatch.setattr(env.broker,"_verify_easyboss_login_locked",check_login)
        monkeypatch.setattr(mcp_read,"_read_verified",check_read)
        result=mcp_read.run_sync_account(d,env.broker,"A","stores",{"platform":"shopee"})
        assert result["stores"] and not d.in_transaction()
        if recover:
            assert env.relogins


def test_worker_request_budget_timeout_restores_signal():
    import signal
    from types import SimpleNamespace
    from seller.easyboss import network_budget, HTTP_TIMEOUT
    previous=signal.getsignal(signal.SIGALRM)
    assert HTTP_TIMEOUT.connect==5 and HTTP_TIMEOUT.read==20
    with pytest.raises(BrokerError,match="deadline"):
        with network_budget(SimpleNamespace(sync_worker=True)):
            signal.raise_signal(signal.SIGALRM)
    assert signal.getsignal(signal.SIGALRM)==previous
    assert signal.getitimer(signal.ITIMER_REAL)[0]==0


def test_worker_database_error_survives_iteration(monkeypatch):
    import sys
    import seller.sync_worker as worker
    from sqlalchemy.exc import DBAPIError
    from types import SimpleNamespace
    calls=[]
    class FakeSession:
        def __init__(self,engine): pass
        def __enter__(self): return self
        def __exit__(self,*args): pass
    monkeypatch.setattr(worker,"configure",lambda app:setattr(app,"state",SimpleNamespace(engine=None,broker=SimpleNamespace(),box=None)))
    monkeypatch.setattr(worker,"Session",FakeSession)
    def sweep(db):
        calls.append("sweep")
        if len(calls)==1:
            raise DBAPIError("test",{},RuntimeError("synthetic connection loss"))
    monkeypatch.setattr(worker,"expire_pulls",sweep)
    monkeypatch.setattr(worker,"seed_schedules",lambda *a:None)
    monkeypatch.setattr(worker,"process_one",lambda *a:False)
    monkeypatch.setattr(worker,"refresh_one",lambda *a:False)
    monkeypatch.setattr(worker,"deliver_one",lambda *a:False)
    monkeypatch.setattr(sys,"argv",["sync_worker"])
    def sleep(delay):
        assert delay==5
        if len(calls)==2: raise KeyboardInterrupt
    monkeypatch.setattr(worker.time,"sleep",sleep)
    with pytest.raises(KeyboardInterrupt):
        worker.main()
    assert calls==["sweep","sweep"]


def test_worker_refresh_guard_respects_other_process(mcp_env):
    from seller.mcp_read import _refresh_guard, _worker_refresh_guard
    if mcp_env.db.dialect.name!="postgresql":
        pytest.skip("PostgreSQL advisory lock")
    with DB(mcp_env.db) as first, DB(mcp_env.db) as second:
        _refresh_guard(first,"A")
        with pytest.raises(BrokerError):
            with _worker_refresh_guard(second,"A"):
                pytest.fail("guard must reject concurrent refresh")
        first.commit()
        with _worker_refresh_guard(second,"A"):
            assert not second.in_transaction()
            with pytest.raises(BrokerError):
                _refresh_guard(first,"A")
            first.rollback()
        _refresh_guard(first,"A")
        first.commit()


def test_claim_prioritizes_due_order_snapshots_across_accounts(dashboard, monkeypatch):
    env,_ = dashboard
    t = now()
    monkeypatch.setattr(eng,"now",lambda:t)
    with DB(env.db) as d:
        # Even older/higher-priority non-order work cannot delay a due order
        # publication. Within orders, explicit requests and FIFO still win.
        products = eng.enqueue(d,"B","products:tiktok:offline")
        stores = eng.enqueue(d,"B","stores:shopee")
        tracking = eng.enqueue(d,"B","tracking:normal")
        for slot in (products,stores,tracking):
            slot.priority = eng.WRITE
            slot.due_at = t-timedelta(hours=1)
        recent = eng.enqueue(d,"A","orders:shopee")
        earlier = eng.enqueue(d,"A","orders:tiktok:submitPlatform")
        manual = eng.enqueue(d,"B","orders:lazada")
        future = eng.enqueue(d,"A","orders:lazada")
        recent.priority = earlier.priority = eng.AUTOMATIC
        manual.priority = eng.MANUAL
        future.priority = eng.WRITE
        recent.due_at = t
        earlier.due_at = t-timedelta(minutes=2)
        manual.due_at = t
        future.due_at = t+timedelta(minutes=1)
        d.commit()
        assert eng.claim(d)[:2] == ("B","orders:lazada")
        assert eng.claim(d)[:2] == ("A","orders:tiktok:submitPlatform")
        assert eng.claim(d)[:2] == ("A","orders:shopee")
        # Due orders are exhausted. Non-orders still run; future orders
        # and actively leased orders must not be reclaimed.
        assert eng.claim(d)[:2] == ("B","products:tiktok:offline")
        assert eng.claim(d)[:2] == ("B","stores:shopee")
        assert eng.claim(d)[:2] == ("B","tracking:normal")
        assert eng.claim(d) is None
        assert future.status == "queued"
