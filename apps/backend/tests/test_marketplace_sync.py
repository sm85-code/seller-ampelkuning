from types import SimpleNamespace
from datetime import timedelta, datetime, timezone
from sqlalchemy.orm import Session as DB
import pytest
from seller import marketplace_pull as mp, product_stock_read as stocks, sync_engine as eng
from seller.models import SyncDataset, EasyBossAccount, MarketplacePull, now
from seller.easyboss import BrokerError, RateLimited, SessionExpired
from test_dashboard import dashboard
from test_mcp import mcp_env
from test_foundation import db
from test_auth import env


def row():
    return {'shopId':'S','itemId':'P','platformItemId':'I','skuCount':2,'status':'onsale',
            'stock':17022,'skus':[{'platformSkuId':'M1','itemSkuId':'1','stock':8000},
                                {'platformSkuId':'M2','itemSkuId':'2','stock':9022}]}


def entry(values,field='skus'):
    return {'shopId':'S','platformItemId':'I','oldValue':{field:values}}


def test_stock_reconciles_zero_and_preserves_input(monkeypatch):
    source=row()
    values=[{'skuId':'I','isItem':1,'stock':0},{'skuId':'M1','stock':0},{'skuId':'M2','stock':0}]
    def request(b,c,method,path,args):
        assert args=={'batchType':'stock','itemList':[{'shopId':'S','platformItemId':'I'}]}
        return {'result':'success','itemList':[entry(values)]}
    monkeypatch.setattr(stocks,'request_json',request)
    verified=stocks.verify_stocks(None,[],'shopee',[source])[0]
    assert verified['stock']==verified['minSkuStock']==verified['maxSkuStock']==0
    assert [s['stock'] for s in verified['skus']]==[0,0]
    assert verified['stock_source']=='EasyBoss stock batch'
    assert source['stock']==17022
    for platform,field in [('tiktok','skuList'),('lazada','skus')]:
        monkeypatch.setattr(stocks,'request_json',lambda *a:{'result':'success','itemList':[entry(values[1:],field)]})
        assert stocks.verify_stocks(None,[],platform,[source])[0]['stock']==0


@pytest.mark.parametrize('result',[{'result':'fail'}, {'result':'success','itemList':[{'shopId':'OTHER','platformItemId':'I'}]},
    {'result':'success','itemList':[entry([{'skuId':'M1','stock':0}])]},
    {'result':'success','itemList':[entry([{'skuId':'M1','stock':0},{'skuId':'M1','stock':0}])]},
    {'result':'success','itemList':[entry([{'skuId':'M1','stock':-1},{'skuId':'M2','stock':0}])]},
    {'result':'success','itemList':[{'shopId':'S','platformItemId':'I'}]}])
def test_stock_failure_is_unknown_not_zero(monkeypatch,result):
    monkeypatch.setattr(stocks,'request_json',lambda *a:result)
    r=stocks.verify_stocks(None,[],'shopee',[row()])[0]
    assert r['stock'] is None and r['stock_source']=='unverified'
    assert all(s['stock'] is None for s in r['skus'])


def test_stock_rejects_duplicate_and_incomplete_sku(monkeypatch):
    assert all(r['stock'] is None for r in stocks.verify_stocks(None,[],'shopee',[row(),row()]))
    bad={**row(),'skuCount':3}
    v=[{'skuId':'M1','stock':0},{'skuId':'M2','stock':0}]
    with pytest.raises(BrokerError):
        stocks.reconcile(bad,{'skus':v},'shopee')
    single={**row(),'skuCount':1,'skus':[row()['skus'][0]]}
    assert stocks.reconcile(single,{'skus':[{'skuId':'I','isItem':1,'stock':0}]},'shopee')['stock']==0


def test_native_pull_reserves_and_polls(dashboard,monkeypatch):
    env,_=dashboard
    calls=[]
    state={'busy':False,'end':'2026-08-11 00:00:00'}
    monkeypatch.setattr(mp,'xhr',lambda *a:{'complete':True,'total':1,'stores':[{'shopId':'S'}]})
    monkeypatch.setattr(mp,'store_check',lambda *a:None)
    def request(b,c,m,path,args):
        calls.append(path)
        if path==mp.PRODUCT_SYNC:
            state['busy']=True
            return {'result':'success'}
        assert path==mp.PRODUCT_STATUS
        return {'result':'success','shopFullItemRsycingInfoMap':{'S':{'shopId':'S','isExistsRsyncQueue':state['busy'],'gmtRsyncItemEnd':state['end']}}}
    monkeypatch.setattr(mp,'request_json',request)
    ds='products:shopee:onsale'
    with DB(env.db) as d:
        eng.enqueue(d,'A',ds)
        aid,key,token=eng.claim(d)
        slot=d.get(SyncDataset,(aid,key))
        requested=slot.requested_at
        def run(): return mp.step(d,env.broker,aid,key,token,eng.MANUAL,requested)
        assert run()[0]=='pending'
        assert run()[0]=='pending'
        assert d.get(MarketplacePull,(aid,'products:shopee')).state['phase']=='poll'
        assert run()[0]=='pending'
        state['busy']=False
        assert run()[0]=='pending'  # old completion cannot prove this request
        state['end']='2026-12-26 18:47:26'
        outcome=run()
        assert outcome[0]=='success' and outcome[1] and not outcome[2]
        assert run()[0]=='success'
        assert calls.count(mp.PRODUCT_SYNC)==1


def test_native_order_status_validation(monkeypatch):
    good={'result':'success','percentage':100,'failCount':'0','gmtOpEnd':'2026-12-26 00:00:00'}
    before={'S':'2026-12-25 00:00:00'}
    proof={'dispatch_accepted':True,'dispatched_at':datetime(2026,12,25,15,59,tzinfo=timezone.utc).timestamp()}
    assert mp.order_finished(before,50,{'S':good},**proof)==(False,[])
    assert mp.order_finished(before,100,{'S':{**good,'gmtOpEnd':before['S']}},**proof)==(False,[])
    assert mp.order_finished(before,100,{'S':good},**proof)==(True,[])
    assert mp.order_finished(before,100,{'S':{**good,'failCount':1}},**proof)==(True,['S'])
    assert mp.stamp_changed(None,'invalid') is False
    monkeypatch.setattr(mp,'request_json',lambda *a:{'result':'success','rsyncOpOrderPercentage':100,'shopIdAndRsyncOpOrderResultMap':{'S':good}})
    assert mp.order_state(None,[])==(100,{'S':good})
    monkeypatch.setattr(mp,'request_json',lambda *a:{'result':'success','rsyncOpOrderPercentage':101})
    with pytest.raises(BrokerError):
        mp.order_state(None,[])


def test_worker_waits_then_publishes_verified_catalog(dashboard,monkeypatch):
    env,_=dashboard
    ds='products:shopee:onsale'
    outcomes=iter([('pending',None,[],None),('success',now(),[],None)])
    monkeypatch.setattr(mp,'step',lambda *a:next(outcomes))
    calls=[]
    def read(d,b,aid,key,args):
        calls.append(key)
        if key=='stores':
            return {'stores':[{'shopId':'S'}],'complete':True,'total':1}
        assert args['verify_stock'] and args['shop_ids']==['S']
        return {'products':[{**row(),'stock':0,'stock_source':'EasyBoss stock batch'}],'total':1,'complete':True}
    monkeypatch.setattr(eng,'run_account',read)
    with DB(env.db) as d:
        eng.enqueue(d,'A',ds)
        assert eng.refresh_one(d,env.broker,True)
        assert not calls
        slot=d.get(SyncDataset,('A',ds))
        assert slot.status=='queued' and slot.synced_at is None
        slot.due_at=now()-timedelta(seconds=1);d.commit()
        assert eng.refresh_one(d,env.broker,True)
        slot=d.get(SyncDataset,('A',ds))
        assert slot.status=='success' and slot.marketplace_synced_at and slot.snapshot[0]['stock']==0


def test_shopee_no_variant_has_model_zero():
    source={**row(),'skuCount':'0','skus':[],'stock':9979}
    assert stocks.reconcile(source,{'skus':[{'skuId':0,'stock':0}]},'shopee')['stock']==0
    with pytest.raises(BrokerError):
        stocks.reconcile(source,{'skus':[{'skuId':'other','stock':0}]},'shopee')


def test_exact_verified_item_patch_and_priority(dashboard):
    env,_=dashboard
    with DB(env.db) as d:
        ds='products:shopee:onsale'
        eng.enqueue(d,'A',ds)
        slot=d.get(SyncDataset,('A',ds))
        other={**row(),'shopId':'OTHER'}
        slot.snapshot=[other,row()]
        slot.synced_at=now()
        d.commit()
        stamp=slot.synced_at
        eng.invalidate_product_snapshot(d,'A','shopee',verified=('S','P','I','stock',{'M1':0,'M2':0}));d.commit()
        assert slot.snapshot[1]['stock']==0 and slot.snapshot[0]['stock']==17022
        assert slot.synced_at==stamp and slot.priority==eng.WRITE and slot.status=='queued'
        eng.invalidate_product_snapshot(d,'A','shopee',verified=('S','P','I','title',{'title':'Updated'}));d.commit()
        assert slot.snapshot[1]['itemTitle']=='Updated'
        eng.invalidate_product_snapshot(d,'A','shopee',verified=('S','P','I','price',{'M1':100,'M2':200}));d.commit()
        assert slot.snapshot[1]['skus'][0]['originalPrice']==100


def test_bad_product_progress(monkeypatch):
    for result in ({'result':'success','shopFullItemRsycingInfoMap':{}},
                   {'result':'success','shopFullItemRsycingInfoMap':{'S':{'shopId':'S','isExistsRsyncQueue':'true'}}}):
        monkeypatch.setattr(mp,'request_json',lambda *a:result)
        with pytest.raises(BrokerError):
            mp.product_state(None,[],'S')


def test_pull_denied_and_bad_directory(dashboard,monkeypatch):
    env,_=dashboard
    ds='products:shopee:onsale'
    with DB(env.db) as d:
        eng.enqueue(d,'A',ds)
        aid,key,token=eng.claim(d)
        requested=d.get(SyncDataset,(aid,key)).requested_at
        def run(req=requested): return mp.step(d,env.broker,aid,key,token,eng.MANUAL,req)
        account=d.get(EasyBossAccount,aid)
        account.write_enabled=False;d.commit()
        assert run()[3]=='marketplace_access_disabled'
        account.write_enabled=True;d.commit()
        for data in ({'complete':False,'total':1,'stores':[]},
                     {'complete':True,'total':1,'stores':[{}]},
                     {'complete':True,'total':2,'stores':[{'shopId':'S'},{'shopId':'S'}]}):
            monkeypatch.setattr(mp,'xhr',lambda *a:data)
            assert run(now()+timedelta(seconds=1))[0]=='failed'
        monkeypatch.setattr(mp,'xhr',lambda *a:{'complete':True,'total':0,'stores':[]})
        assert run(now()+timedelta(seconds=1))[0]=='success'


def test_other_platform_active_and_expired(dashboard,monkeypatch):
    env,_=dashboard
    with DB(env.db) as d:
        eng.enqueue(d,'A','products:shopee:onsale')
        eng.enqueue(d,'A','products:tiktok:onsale')
        aid,key,token=eng.claim(d)
        assert key=='products:shopee:onsale'
        sibling=MarketplacePull(account_id=aid,scope='products:tiktok',status='running',
                               started_at=now(),state={'phase':'init','failed':[]})
        d.add(sibling);d.commit()
        requested=d.get(SyncDataset,(aid,key)).requested_at
        def run(): return mp.step(d,env.broker,aid,key,token,eng.MANUAL,requested)
        assert run()[0]=='pending'
        sibling.started_at=now()-timedelta(hours=3);d.commit()
        monkeypatch.setattr(mp,'xhr',lambda *a:{'complete':True,'total':0,'stores':[]})
        assert run()[0]=='success'
        assert sibling.status=='failed'


@pytest.mark.parametrize('mode',['guard','timeout','uncertain','revoked','session','pollerror'])
def test_failed_product_store_is_reported(dashboard,monkeypatch,mode):
    from seller.models import Session
    env,_=dashboard
    ds='products:shopee:onsale'
    with DB(env.db) as d:
        eng.enqueue(d,'A',ds)
        aid,key,token=eng.claim(d)
        req=d.get(SyncDataset,(aid,key)).requested_at
        def run(): return mp.step(d,env.broker,aid,key,token,eng.MANUAL,req)
        if mode=='session':
            d.delete(d.get(Session,aid));d.commit()
            assert run()[0]=='failed'
            return
        monkeypatch.setattr(mp,'xhr',lambda *a:{'complete':True,'total':1,'stores':[{'shopId':'S'}]})
        assert run()[0]=='pending'
        if mode=='guard':
            def guard(*a): raise BrokerError('inactive store')
            monkeypatch.setattr(mp,'store_check',guard)
        else:
            monkeypatch.setattr(mp,'store_check',lambda *a:None)
        state={'status_calls':0}
        def request(b,c,m,path,args):
            if path==mp.PRODUCT_SYNC:
                if mode=='uncertain':
                    raise BrokerError('timeout')
                return {'result':'success'}
            state['status_calls']+=1
            if mode=='revoked':
                d.get(EasyBossAccount,aid).write_enabled=False;d.commit()
            if mode=='pollerror' and state['status_calls']>1:
                raise BrokerError('temporary read failure')
            return {'result':'success','shopFullItemRsycingInfoMap':{'S':{'shopId':'S','isExistsRsyncQueue':False,'gmtRsyncItemEnd':'2026-01-01 00:00:00'}}}
        monkeypatch.setattr(mp,'request_json',request)
        result=run()
        if mode in ('guard','revoked'):
            assert result[0]=='failed' and result[2]==['S']
            return
        assert result[0]=='pending'
        if mode=='pollerror':
            assert run()[0]=='pending'
        monkeypatch.setattr(mp,'deadline',lambda state:True)
        result=run()
        assert result[0]=='failed' and result[2]==['S']


@pytest.mark.parametrize('mode',['ok','fail','timeout','revoked','uncertain'])
def test_order_native_worker_state_machine(dashboard,monkeypatch,mode):
    env,_=dashboard
    ds='orders:shopee'
    monkeypatch.setattr(mp,'now',lambda:datetime(2026,12,25,16,0,tzinfo=timezone.utc))
    with DB(env.db) as d:
        eng.enqueue(d,'A',ds)
        aid,key,token=eng.claim(d)
        req=d.get(SyncDataset,(aid,key)).requested_at
        def run(): return mp.step(d,env.broker,aid,key,token,eng.MANUAL,req)
        state={'progress':100,'end':'2026-12-25 00:00:00','failed':0,'writes':0}
        def request(b,c,m,path,args):
            if path==mp.ORDER_SYNC:
                assert args=={'rsyncDays':'1'}
                state['writes']+=1
                if mode=='uncertain':
                    raise BrokerError('uncertain')
                return {'result':'success'}
            if mode=='revoked':
                d.get(EasyBossAccount,aid).write_enabled=False;d.commit()
            return {'result':'success','rsyncOpOrderPercentage':state['progress'],
                    'shopIdAndRsyncOpOrderResultMap':{'S':{'result':'success','percentage':100,'failCount':state['failed'],'gmtOpEnd':state['end']}}}
        monkeypatch.setattr(mp,'request_json',request)
        outcome=run()
        if mode=='revoked':
            assert outcome[3]=='marketplace_access_disabled' and not state['writes']
            return
        assert outcome[0]=='pending' and state['writes']==1
        assert run()[0]=='pending'
        if mode in ('timeout','uncertain'):
            if mode=='uncertain':
                state['end']='2026-12-26 00:00:00'
                assert run()[0]=='pending'  # fresh marker without acceptance is insufficient
            monkeypatch.setattr(mp,'deadline',lambda state:True)
            assert run()[3]=='marketplace_unverified'
        else:
            state['end']='2026-12-26 00:00:00'
            if mode=='fail':
                state['failed']=1
            outcome=run()
            assert outcome[0]==('failed' if mode=='fail' else 'success')
            assert state['writes']==1


@pytest.mark.parametrize('mode',['directory','identity','limit','bytes','stock','native_failed','orders_pending','detail_stock'])
def test_worker_marketplace_failure_and_fast_orders(dashboard,monkeypatch,mode):
    env,_=dashboard
    ds='orders:shopee' if mode=='orders_pending' else 'products:shopee:onsale'
    if mode=='native_failed':
        native=('failed',None,['S'],'marketplace_store_failed')
    elif mode=='orders_pending':
        native=('pending',None,[],None)
    else:
        native=('success',now(),[],None)
    monkeypatch.setattr(mp,'step',lambda *a:native)
    def read(d,b,aid,key,args):
        if key=='stores':
            return {'stores':[{'shopId':'S'}],'complete':mode!='directory','total':1}
        if key=='orders':
            return {'orders':[{'opOrderPackageId':'P','shopId':'S'}],'total':1,'complete':True}
        return {'products':[{**row(),'shopId':'OTHER' if mode=='identity' else 'S',
                            'stock_source':'unverified' if mode=='stock' else 'EasyBoss product detail' if mode=='detail_stock' else 'EasyBoss stock batch'}],'total':1,'complete':True}
    monkeypatch.setattr(eng,'run_account',read)
    if mode=='limit':
        # Force the aggregate (multi-store) bound, after a valid individual read.
        monkeypatch.setattr(eng,'fetch_snapshot',lambda *a:[row(),row()])
        monkeypatch.setattr(eng,'MAX_PAGES',1)
        monkeypatch.setattr(eng,'PAGE_SIZE',1)
    if mode=='bytes':
        monkeypatch.setattr(eng,'fetch_snapshot',lambda *a:[row()])
        monkeypatch.setattr(eng,'MAX_BYTES',1)
    with DB(env.db) as d:
        eng.enqueue(d,'A',ds)
        if mode=='orders_pending':
            d.get(SyncDataset,('A',ds)).priority=eng.AUTOMATIC;d.commit()
        assert eng.refresh_one(d,env.broker,True)
        slot=d.get(SyncDataset,('A',ds))
        if mode=='native_failed':
            assert slot.status=='failed' and slot.marketplace_failed_stores==['S']
        elif mode in ('stock','detail_stock'):
            assert slot.status=='success' and slot.error_code is None and slot.marketplace_failed_stores==[]
            assert slot.marketplace_error==('marketplace_stock_unverified' if mode=='stock' else None)
        elif mode=='orders_pending':
            assert slot.status=='success' and slot.marketplace_error=='marketplace_pending'
        else:
            assert slot.error_code=={'directory':'incomplete_source','identity':'missing_identity','limit':'snapshot_limit','bytes':'snapshot_limit'}[mode]


def test_verified_patch_handles_mismatch_single_price_and_other_attribute(dashboard):
    env,_=dashboard
    with DB(env.db) as d:
        ds='products:shopee:offline'
        eng.enqueue(d,'A',ds)
        slot=d.get(SyncDataset,('A',ds))
        slot.snapshot=[{**row(),'skus':[row()['skus'][0]]}]
        d.commit()
        for kind,after in [('stock',{'M2':2}),('price',{'M2':2}),('description',{'attribute':'x'})]:
            eng.invalidate_product_snapshot(d,'A','shopee',verified=('S','P','I',kind,after));d.commit()
            assert slot.snapshot[0]['stock']==17022
        eng.invalidate_product_snapshot(d,'A','shopee',verified=('S','P','I','price',{'M1':123}));d.commit()
        assert slot.snapshot[0]['originalPrice']==123


def test_account_revoked_before_native_lock(dashboard,monkeypatch):
    from contextlib import contextmanager
    env,_=dashboard
    with DB(env.db) as d:
        eng.enqueue(d,'A','products:shopee:onsale')
        aid,key,token=eng.claim(d)
        requested=d.get(SyncDataset,(aid,key)).requested_at
        @contextmanager
        def revoked(account_id):
            d.get(EasyBossAccount,aid).write_enabled=False
            d.commit()
            yield
        monkeypatch.setattr(env.broker,'_locked',revoked)
        assert mp.step(d,env.broker,aid,key,token,eng.MANUAL,requested)[0]=='failed'


@pytest.mark.parametrize('case', ['valid','bad_result','bad_detail','wrong_shop','wrong_item','bad_map',
    'empty_map','missing_sku','duplicate_sku','bad_sku','duplicate_listing','bad_listing','negative_stock',
    'rate_limited','session_expired','no_old_value','other_platform','batch_rejected','malformed_batch'])
def test_lazada_null_batch_detail_fallback(monkeypatch,case):
    source=row()
    models={'red':{'platformSkuId':'M1','stock':0},'blue':{'platformSkuId':'M2','stock':13}}
    detail={'shopId':'S','platformItemId':'I','skuMap':models}
    result={'result':'success','itemDetail':detail}
    batch={'shopId':'S','platformItemId':'I','oldValue':None}
    if case=='bad_result':result['result']='fail'
    if case=='bad_detail':result['itemDetail']=None
    if case=='wrong_shop':detail['shopId']='OTHER'
    if case=='wrong_item':detail['platformItemId']='OTHER'
    if case=='bad_map':detail['skuMap']=[]
    if case=='empty_map':detail['skuMap']={}
    if case=='missing_sku':models.pop('blue')
    if case=='duplicate_sku':models['blue']['platformSkuId']='M1'
    if case=='bad_sku':models['blue']['platformSkuId']=None
    if case=='duplicate_listing':source['skus'][1]['platformSkuId']='M1'
    if case=='bad_listing':source['skus'][1]['platformSkuId']=None
    if case=='negative_stock':models['blue']['stock']=-1
    if case=='no_old_value':batch.pop('oldValue')
    if case=='malformed_batch':batch['oldValue']={}
    calls=[]
    monkeypatch.setattr(stocks,'pause',lambda p:None)
    def request(b,c,m,path,args):
        calls.append(args)
        if 'batchType' in args:
            return {'result':'fail' if case=='batch_rejected' else 'success','itemList':[batch]}
        assert args=={'shopId':'S','platformItemId':'I'}
        if case=='rate_limited':raise RateLimited()
        if case=='session_expired':raise SessionExpired('expired')
        return result
    monkeypatch.setattr(stocks,'request_json',request)
    if case in ('rate_limited','session_expired'):
        with pytest.raises((RateLimited,SessionExpired)):
            stocks.verify_stocks(None,[],'lazada',[source])
        return
    verified=stocks.verify_stocks(None,[],'tiktok' if case=='other_platform' else 'lazada',[source])[0]
    if case in ('valid','no_old_value'):
        assert verified['stock_source']=='EasyBoss product detail'
        assert [s['stock'] for s in verified['skus']]==[0,13]
        assert (verified['stock'],verified['minSkuStock'],verified['maxSkuStock'])==(13,0,13)
        assert source['stock']==17022
    else:
        assert verified['stock_source']=='unverified' and verified['stock'] is None
    assert len(calls)==(1 if case in ('other_platform','batch_rejected','malformed_batch') else 2)


def test_lazada_omitted_stock_requires_matching_batch_item(monkeypatch):
    source=row()
    missing={**row(),'platformItemId':'OTHER'}
    calls=[]
    monkeypatch.setattr(stocks,'pause',lambda p:None)
    def request(b,c,m,path,args):
        calls.append(args)
        if 'batchType' in args:
            return {'result':'success','itemList':[{'shopId':'S','platformItemId':'I'}]}
        assert args=={'shopId':'S','platformItemId':'I'}
        return {'result':'success','itemDetail':{'shopId':'S','platformItemId':'I','skuMap':{
            'red':{'platformSkuId':'M1','stock':0},'blue':{'platformSkuId':'M2','stock':13}}}}
    monkeypatch.setattr(stocks,'request_json',request)
    verified=stocks.verify_stocks(None,[],'lazada',[source,missing])
    assert verified[0]['stock_source']=='EasyBoss product detail'
    assert verified[0]['stock']==13
    assert verified[1]['stock_source']=='unverified' and verified[1]['stock'] is None
    assert len(calls)==2


def test_fixed_order_fields_match_successful_contextual_preset_shape():
    assert mp.fixed_order_fields()=={'rsyncDays':'1'}


@pytest.mark.parametrize('response,outcome,detail',[
    ({'result':'success'},'accepted',{}),
    ({'result':'fail','message':'Sync too frequent','code':123},'rejected',{'reason_category':'frequency','provider_code':'123'}),
    ({'result':'fail','message':'quota exhausted','code':'unsafe-value'},'rejected',{'reason_category':'quota'}),
    ({'result':'fail','message':'authorization expired'},'rejected',{'reason_category':'authorization'}),
    ({'result':'fail','message':'already running'},'rejected',{'reason_category':'busy'}),
    ({'result':'fail','message':'invalid parameter'},'rejected',{'reason_category':'invalid_parameters'}),
    ({'result':'fail','message':'unrecognized confidential text'},'rejected',{'reason_category':'unclassified'}),
    (RateLimited(240),'rate_limited',{'retry_after':240}),
    (SessionExpired('expired'),'session_expired',{}),
    (BrokerError('private upstream details'),'unknown',{}),
])
def test_native_dispatch_diagnostics(monkeypatch,response,outcome,detail):
    from unittest.mock import Mock
    db=Mock()
    audit=Mock()
    monkeypatch.setattr(mp,'audit',audit)
    def request(*args):
        if isinstance(response,Exception):
            raise response
        return response
    monkeypatch.setattr(mp,'request_json',request)
    mp.dispatch_sync(db,None,[],'A','marketplace_product_sync',mp.PRODUCT_SYNC,{'shopIds':['S']},store_id='S')
    audit.assert_called_once_with(db,None,'marketplace_product_sync_response',outcome,account='A',channel='system',store_id='S',detail=detail)
    db.commit.assert_called_once()

def test_order_sync_extended_once_while_upstream_active(dashboard,monkeypatch):
    env,_=dashboard
    ds='orders:shopee'
    state={'progress':100,'end':'2026-12-25 00:00:00','writes':0}
    def request(b,c,m,path,args):
        if path==mp.ORDER_SYNC:
            state['writes']+=1
            return {'result':'success'}
        return {'result':'success','rsyncOpOrderPercentage':state['progress'],
                'shopIdAndRsyncOpOrderResultMap':{'S':{'result':'success','percentage':100,'failCount':0,'gmtOpEnd':state['end']}}}
    monkeypatch.setattr(mp,'request_json',request)
    with DB(env.db) as d:
        eng.enqueue(d,'A',ds)
        aid,key,token=eng.claim(d)
        req=d.get(SyncDataset,(aid,key)).requested_at
        def run(): return mp.step(d,env.broker,aid,key,token,eng.MANUAL,req)
        assert run()[0]=='pending'
        pull=d.get(MarketplacePull,(aid,'orders'))
        initial_deadline=pull.state['deadline']
        state['progress']=44
        monkeypatch.setattr(mp,'deadline',lambda state:True)
        assert run()[0]=='pending'
        pull=d.get(MarketplacePull,(aid,'orders'))
        assert pull.state['active_grace'] is True
        assert pull.state['deadline']==initial_deadline+mp.ORDER_ACTIVE_GRACE.total_seconds()
        assert state['writes']==1
        assert run()[3]=='marketplace_unverified'
        assert state['writes']==1
        # A different automatic slot must reuse the failed result rather
        # than trigger another account-wide dispatch after only 5 minutes.
        pull=d.get(MarketplacePull,(aid,'orders'))
        pull.finished_at=now()-timedelta(minutes=6)
        d.commit()
        assert mp.step(d,env.broker,aid,key,token,eng.AUTOMATIC,req)[0]=='failed'
        assert state['writes']==1
        pull.finished_at=now()-timedelta(minutes=31)
        d.commit()
        state['progress']=100
        assert mp.step(d,env.broker,aid,key,token,eng.AUTOMATIC,req)[0]=='pending'
        assert state['writes']==2

def test_product_sync_active_queue_grace_is_bounded_and_reset_per_store(dashboard,monkeypatch):
    env,_=dashboard
    ds='products:shopee:onsale'
    state={'busy':False,'end':'2026-12-25 00:00:00','writes':0}
    monkeypatch.setattr(mp,'xhr',lambda *a:{'complete':True,'total':2,'stores':[{'shopId':'S'},{'shopId':'T'}]})
    monkeypatch.setattr(mp,'store_check',lambda *a:None)
    def request(b,c,m,path,args):
        if path==mp.PRODUCT_SYNC:
            state['writes']+=1
            state['busy']=True
            return {'result':'success'}
        sid=args['shopIds'][0]
        return {'result':'success','shopFullItemRsycingInfoMap':{sid:{'shopId':sid,'isExistsRsyncQueue':state['busy'],'gmtRsyncItemEnd':state['end']}}}
    monkeypatch.setattr(mp,'request_json',request)
    with DB(env.db) as d:
        eng.enqueue(d,'A',ds)
        aid,key,token=eng.claim(d)
        req=d.get(SyncDataset,(aid,key)).requested_at
        def run(): return mp.step(d,env.broker,aid,key,token,eng.MANUAL,req)
        assert run()[0]=='pending'
        assert run()[0]=='pending'
        pull=d.get(MarketplacePull,(aid,'products:shopee'))
        original=pull.state['deadline']
        monkeypatch.setattr(mp,'deadline',lambda state:True)
        assert run()[0]=='pending'
        pull=d.get(MarketplacePull,(aid,'products:shopee'))
        assert pull.state['active_grace'] is True
        assert pull.state['deadline']==original+mp.PRODUCT_ACTIVE_GRACE.total_seconds()
        assert state['writes']==1
        # One store completes late, next store has its own bounded grace.
        state.update(busy=False,end='2026-12-26 00:00:00')
        assert run()[0]=='pending'
        assert run()[0]=='pending'
        pull=d.get(MarketplacePull,(aid,'products:shopee'))
        assert pull.state['active_grace'] is False
        assert run()[0]=='pending'
        assert run()[0]=='failed'
        assert state['writes']==2
        assert d.get(MarketplacePull,(aid,'products:shopee')).state['failed']==['T']


@pytest.mark.parametrize('initial_progress,observed_progress',[(44,44),(100,0),(100,44),(100,100),(0,100)])
def test_order_sync_same_range_requires_accepted_post_dispatch_transition(dashboard,monkeypatch,initial_progress,observed_progress):
    env,_=dashboard
    ds='orders:shopee'
    state={'progress':initial_progress,'writes':0}
    end='2026-12-26 00:00:00'
    def request(b,c,m,path,args):
        if path==mp.ORDER_SYNC:
            state['writes']+=1
            return {'result':'success'}
        return {'result':'success','rsyncOpOrderPercentage':state['progress'],
                'shopIdAndRsyncOpOrderResultMap':{'S':{'result':'success','percentage':100,'failCount':0,'gmtOpEnd':end}}}
    monkeypatch.setattr(mp,'request_json',request)
    with DB(env.db) as d:
        eng.enqueue(d,'A',ds)
        aid,key,lease=eng.claim(d)
        req=d.get(SyncDataset,(aid,key)).requested_at
        def run(): return mp.step(d,env.broker,aid,key,lease,eng.MANUAL,req)
        assert run()[0]=='pending'
        state['progress']=observed_progress
        assert run()[0]=='pending'
        state['progress']=100
        proven=initial_progress==100 and observed_progress<100
        if not proven:
            monkeypatch.setattr(mp,'deadline',lambda state:True)
        assert run()[0]==('success' if proven else 'failed')
        assert state['writes']==int(initial_progress in (0,100))


def test_native_network_calls_do_not_hold_database_transaction(dashboard,monkeypatch):
    env,_=dashboard
    with DB(env.db) as d:
        original=env.broker._identity
        def checked(*args):
            assert not d.in_transaction()
            return original(*args)
        monkeypatch.setattr(env.broker,"_identity",checked)
        def request(b,c,m,path,args):
            assert not d.in_transaction()
            if path==mp.ORDER_SYNC:
                return {"result":"success"}
            return {"result":"success","rsyncOpOrderPercentage":100,
                    "shopIdAndRsyncOpOrderResultMap":{"S":{"result":"success","percentage":100,"failCount":0,"gmtOpEnd":"2026-12-30 00:00:00"}}}
        monkeypatch.setattr(mp,"request_json",request)
        eng.enqueue(d,"A","orders:shopee")
        aid,key,lease=eng.claim(d)
        requested=d.get(SyncDataset,(aid,key)).requested_at
        assert mp.step(d,env.broker,aid,key,lease,eng.MANUAL,requested)[0]=="pending"


def test_native_product_skip_hidden_after_reservation(dashboard,monkeypatch):
    env,_=dashboard
    monkeypatch.setattr(mp,"xhr",lambda *a:{"complete":True,"total":1,"stores":[{"shopId":"S"}]})
    with DB(env.db) as d:
        eng.enqueue(d,"A","products:shopee:onsale")
        aid,key,lease=eng.claim(d)
        requested=d.get(SyncDataset,(aid,key)).requested_at
        assert mp.step(d,env.broker,aid,key,lease,eng.MANUAL,requested)[0]=="pending"
        monkeypatch.setattr(mp,"is_hidden",lambda *a:True)
        assert mp.step(d,env.broker,aid,key,lease,eng.MANUAL,requested)[0]=="success"


def test_fast_order_range_end_and_final_poll(dashboard, monkeypatch):
    env,_=dashboard
    # Production shape: 30-day range, not an operation-start timestamp.
    t=datetime(2026,12,31,11,23,27,tzinfo=timezone.utc)
    monkeypatch.setattr(mp,'now',lambda:t)
    state={'end':'2026-12-31 19:11:13','writes':0}
    def request(b,c,m,path,args):
        if path==mp.ORDER_SYNC:
            state['writes']+=1
            return {'result':'success'}
        return {'result':'success','rsyncOpOrderPercentage':100,
                'shopIdAndRsyncOpOrderResultMap':{'S':{'result':'success','percentage':100,
                    'failCount':0,'gmtOpEnd':state['end'],'gmtOpStart':'2026-12-01 19:11:13'}}}
    monkeypatch.setattr(mp,'request_json',request)
    with DB(env.db) as d:
        eng.enqueue(d,'A','orders:shopee')
        aid,key,lease=eng.claim(d)
        req=d.get(SyncDataset,(aid,key)).requested_at
        def run(): return mp.step(d,env.broker,aid,key,lease,eng.MANUAL,req)
        assert run()[0]=='pending'
        assert run()[0]=='pending'  # actual production stale marker
        pull=d.get(MarketplacePull,(aid,'orders'))
        assert pull.state['dispatch_accepted'] is True
        state['end']='2026-12-31 19:23:28'
        pull.state={**pull.state,'deadline':t.timestamp()-1}
        for platform in ('tiktok','lazada'):
            slot=eng.enqueue(d,aid,'orders:'+platform)
            slot.status='success';slot.marketplace_error='marketplace_pending'
        d.commit()
        mp.expire_pulls(d)
        assert pull.status=='running'
        assert run()[0]=='success' and state['writes']==1
        for platform in ('tiktok','lazada'):
            assert d.get(SyncDataset,(aid,'orders:'+platform)).status=='queued'


def test_expired_poll_wakes_slot_then_hard_expires(dashboard):
    env,_=dashboard
    with DB(env.db) as d:
        slot=eng.enqueue(d,'A','products:shopee:onsale')
        slot.status='success';slot.due_at=now()+timedelta(hours=1)
        pull=MarketplacePull(account_id='A',scope='products:shopee',status='running',started_at=now(),
                             state={'phase':'poll','baseline':'2026-12-25 00:00:00','deadline':now().timestamp()-1})
        d.add(pull);d.commit()
        mp.expire_pulls(d)
        assert pull.status=='running' and slot.status=='queued' and mp.utc(slot.due_at)<=now()
        pull.state={**pull.state,'deadline':now().timestamp()-mp.FINAL_RECONCILE_GRACE.total_seconds()-1}
        d.commit();mp.expire_pulls(d)
        assert pull.status=='failed' and pull.state['error']=='marketplace_deadline_exceeded'


@pytest.mark.parametrize("advanced,accepted,progress,observed,defect,expected",[
    (17,True,100,False,None,(True,[])),
    (1,True,100,False,None,(True,[])),
    (0,True,100,False,None,(False,[])),
    (0,True,100,True,None,(True,[])),
    (1,False,100,False,None,(False,[])),
    (17,False,100,True,None,(False,[])),
    (17,True,99,False,None,(False,[])),
    (1,True,100,False,('result','fail'),(True,['3148254'])),
    (1,True,100,False,('percentage',99),(True,['3148254'])),
    (1,True,100,False,('failCount',1),(True,['3148254'])),
])
def test_order_completion_uses_account_evidence_and_all_store_results(advanced,accepted,progress,observed,defect,expected):
    # Chakra 20:06 WIB, exactly one of 17 markers advanced.
    old='2026-12-31 20:58:39'
    new='2026-12-31 21:06:05'
    dispatch=datetime(2026,12,31,13,6,5,tzinfo=timezone.utc).timestamp()
    ids=['3148222','3148254']+[str(i) for i in range(15)]
    baseline={sid:{'gmtOpStart':'2026-12-30 20:58:39','gmtOpEnd':old} for sid in ids}
    shops={sid:{'gmtOpStart':'2026-12-30 21:06:05' if i<advanced else '2026-12-30 20:58:39',
                'gmtOpEnd':new if i<advanced else old,'result':'success','percentage':100,'failCount':0}
           for i,sid in enumerate(ids)}
    if defect:
        shops['3148254'][defect[0]]=defect[1]
    assert mp.order_finished(baseline,progress,shops,dispatched_at=dispatch,
                             dispatch_accepted=accepted,active_observed=observed)==expected


@pytest.mark.parametrize('end,baseline_end',[
    ('2026-12-31 21:06:04','2026-12-31 20:58:39'),  # advances but predates dispatch
    ('2026-12-31 21:06:05','2026-12-31 21:06:05'),  # equal even at dispatch
    ('2026-12-31 21:06:06','2026-12-31 21:06:06'),  # equal even after dispatch
    ('invalid','2026-12-31 20:58:39'),
])
def test_order_requires_fresh_advance_not_just_matching_timestamp(end,baseline_end):
    dispatch=datetime(2026,12,31,13,6,5,tzinfo=timezone.utc).timestamp()
    row={'gmtOpEnd':end,'result':'success','percentage':100,'failCount':0}
    assert mp.order_finished({'S':baseline_end},100,{'S':row},dispatched_at=dispatch,dispatch_accepted=True)==(False,[])


def test_order_rejects_missing_dispatch_and_missing_stores():
    end='2026-12-31 21:06:05'
    row={'gmtOpEnd':end,'result':'success','percentage':100,'failCount':0}
    baseline={'S':'2026-12-31 20:58:39','T':'2026-12-31 20:58:39'}
    dispatch=datetime(2026,12,31,13,6,5,tzinfo=timezone.utc).timestamp()
    assert mp.order_finished(baseline,100,{'S':row,'T':row},dispatch_accepted=True)==(False,[])
    assert mp.order_finished(baseline,100,{'S':row,'T':row},dispatched_at=dispatch,active_observed=True)==(False,[])
    assert mp.order_finished(baseline,100,{'S':row},dispatched_at=dispatch,dispatch_accepted=True)==(False,[])
    assert mp.order_finished(baseline,100,{},dispatched_at=dispatch,dispatch_accepted=True)==(False,[])


def test_range_start_is_never_operation_evidence():
    end='2026-12-31 19:11:13'
    row={'gmtOpStart':'2026-12-31 19:23:28','gmtOpEnd':end,'result':'success','percentage':100,'failCount':0}
    baseline={'S':{'gmtOpStart':'2026-12-01 19:11:13','gmtOpEnd':end}}
    dispatch=datetime(2026,12,31,11,23,27,tzinfo=timezone.utc).timestamp()
    assert mp.order_finished(baseline,100,{'S':row},dispatched_at=dispatch,dispatch_accepted=True)==(False,[])


def test_pending_order_snapshot_reuses_confirmed_pull_after_interval(dashboard,monkeypatch):
    env,_=dashboard
    with DB(env.db) as d:
        t=now()
        slot=eng.enqueue(d,'A','orders:lazada')
        slot.priority=eng.AUTOMATIC
        slot.requested_at=t-timedelta(minutes=20)
        slot.marketplace_error='marketplace_pending'
        pull=MarketplacePull(account_id='A',scope='orders',status='success',
                             started_at=t-timedelta(minutes=20),finished_at=t-timedelta(minutes=16),state={'failed':[]})
        d.add(pull);d.commit()
        aid,key,lease=eng.claim(d)
        monkeypatch.setattr(mp,'order_state',lambda *a:pytest.fail('must reuse confirmed pull'))
        assert mp.step(d,env.broker,aid,key,lease,eng.AUTOMATIC,slot.requested_at)[0]=='success'


def test_partial_stock_snapshot_keeps_verified_rows(dashboard,monkeypatch):
    env,_=dashboard
    monkeypatch.setattr(mp,'step',lambda *a:('success',now(),[],None))
    def read(d,b,aid,key,args):
        if key=='stores':
            return {'stores':[{'shopId':'S'}],'total':1,'complete':True}
        return {'products':[dict(row(),stock=0,stock_source='EasyBoss stock batch'),
                            stocks.unavailable(dict(row(),itemId='P2',platformItemId='I2'))],
                'total':2,'complete':True}
    monkeypatch.setattr(eng,'run_account',read)
    with DB(env.db) as d:
        slot=eng.enqueue(d,'A','products:shopee:onsale')
        assert eng.refresh_one(d,env.broker,True)
        d.refresh(slot)
        assert slot.status=='success' and slot.error_code is None and slot.marketplace_synced_at
        assert slot.marketplace_error=='marketplace_stock_unverified' and slot.marketplace_failed_stores==[]
        assert slot.row_count==2 and slot.snapshot[0]['stock']==0 and slot.snapshot[1]['stock'] is None
        assert all(s['stock'] is None for s in slot.snapshot[1]['skus'])


def test_automatic_orders_publish_all_nine_datasets_from_one_accepted_dispatch(dashboard,monkeypatch):
    env,_=dashboard
    t=now()
    clock=[t]
    provider_time=t.astimezone(timezone(timedelta(hours=8)))
    end=provider_time.strftime('%Y-%m-%d %H:%M:%S')
    old=(provider_time-timedelta(minutes=8)).strftime('%Y-%m-%d %H:%M:%S')
    start=(provider_time-timedelta(days=1)).strftime('%Y-%m-%d %H:%M:%S')
    monkeypatch.setattr(mp,'now',lambda:clock[0])
    monkeypatch.setattr(eng,'now',lambda:clock[0])
    writes=[]
    reads=[]
    def request(b,c,m,path,args):
        if path==mp.ORDER_SYNC:
            writes.append(args)
            return {'result':'success'}
        assert path==mp.ORDER_STATUS
        return {'result':'success','rsyncOpOrderPercentage':100,
                'shopIdAndRsyncOpOrderResultMap':{
                    'S':{'result':'success','percentage':100,'failCount':0,'gmtOpStart':start,'gmtOpEnd':end if writes else old},
                    'T':{'result':'success','percentage':100,'failCount':0,'gmtOpStart':start,'gmtOpEnd':old}}}
    def read(d,b,aid,key,args):
        assert key=='orders'
        reads.append((args['platform'],args['tab']))
        return {'orders':[],'total':0,'complete':True}
    monkeypatch.setattr(mp,'request_json',request)
    monkeypatch.setattr(eng,'run_account',read)
    with DB(env.db) as d:
        keys=[key for key in eng.DATASETS if key.startswith('orders:')]
        slots=eng.enqueue_many(d,'A',keys)
        for slot in slots:
            slot.priority=eng.AUTOMATIC
            slot.marketplace_synced_at=t-timedelta(minutes=30)
            if slot.dataset in ('orders:shopee','orders:tiktok','orders:lazada'):
                slot.status='failed'
                slot.error_code=slot.marketplace_error='marketplace_unverified'
                slot.due_at=t+timedelta(minutes=30)
            elif slot.dataset not in ('orders:shopee:submitPlatform','orders:shopee:waitProcess'):
                slot.status='success'
                slot.marketplace_error='marketplace_pending'
                slot.due_at=t+timedelta(minutes=30)
        # Another account and non-order dataset must not be touched.
        other=eng.enqueue(d,'B','orders:shopee')
        other.status='failed';other.due_at=t+timedelta(minutes=30)
        product=eng.enqueue(d,'A','products:shopee:onsale')
        product.status='failed';product.due_at=t+timedelta(minutes=30)
        d.commit()
        assert eng.refresh_one(d,env.broker,True)  # one native dispatch
        clock[0]=t+mp.ORDER_POLL_INTERVAL
        assert eng.refresh_one(d,env.broker,True)  # partial marker advance confirms pull
        pull=d.get(MarketplacePull,('A','orders'))
        assert pull.status=='success' and pull.state['dispatch_accepted']
        confirmed=pull.finished_at
        assert any(d.get(SyncDataset,('A',k)).status=='queued' for k in ('orders:shopee','orders:tiktok','orders:lazada'))
        # Delayed sibling reads must reuse this pull even past native interval.
        clock[0]=mp.utc(confirmed)+mp.ORDER_INTERVAL+timedelta(seconds=1)
        for _ in range(len(keys)-1):
            for slot in slots:
                if slot.marketplace_synced_at==confirmed and slot.status=='success':
                    slot.due_at=clock[0]+timedelta(hours=1)
            d.commit()
            assert eng.refresh_one(d,env.broker,True)
        assert writes==[{'rsyncDays':'1'}]
        assert set(reads)=={(p,tab) for p in eng.PLATFORMS for tab in ('all','submitPlatform','waitProcess')}
        for key in keys:
            slot=d.get(SyncDataset,('A',key))
            assert slot.status=='success' and slot.error_code is None
            assert slot.marketplace_error is None and slot.marketplace_synced_at==confirmed
        assert other.status==product.status=='failed'


@pytest.mark.parametrize('outcome', ['rejected','session_expired','unknown','rate_limited'])
def test_automatic_dispatch_does_not_accept_old_or_unacknowledged_result(dashboard,monkeypatch,outcome):
    env,_=dashboard
    t=now()
    clock=[t]
    end=t.astimezone(timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M:%S')
    monkeypatch.setattr(mp,'now',lambda:clock[0])
    monkeypatch.setattr(mp,'order_state',lambda *a:(100,{'S':{'result':'success','percentage':100,'failCount':0,'gmtOpEnd':end}}))
    monkeypatch.setattr(mp,'dispatch_sync',lambda *a,**k:(outcome,{'retry_after':90}))
    with DB(env.db) as d:
        eng.enqueue(d,'A','orders:shopee:submitPlatform')
        aid,key,lease=eng.claim(d)
        req=d.get(SyncDataset,(aid,key)).requested_at
        result=mp.step(d,env.broker,aid,key,lease,eng.AUTOMATIC,req)
        pull=d.get(MarketplacePull,(aid,'orders'))
        assert pull.state['dispatch_outcome']==outcome and pull.state['dispatch_accepted'] is False
        if outcome in ('rejected','session_expired','rate_limited'):
            assert result[0]=='failed'
            if outcome=='rate_limited':
                assert pull.state['retry_at']>=t.timestamp()+90
                assert not mp.poll_due_orders(d,env.broker)
        else:
            assert result[0]=='pending'
            assert not mp.poll_due_orders(d,env.broker)
            clock[0]+=mp.ORDER_POLL_INTERVAL
            assert mp.poll_due_orders(d,env.broker)
            assert pull.status=='running'
            monkeypatch.setattr(mp,'deadline',lambda state:True)
            clock[0]+=mp.ORDER_POLL_INTERVAL
            assert mp.poll_due_orders(d,env.broker)
            assert pull.status=='failed'


def test_order_dispatch_records_response_schema_without_values(monkeypatch):
    from unittest.mock import Mock
    db=Mock()
    audit=Mock()
    monkeypatch.setattr(mp,'audit',audit)
    monkeypatch.setattr(mp,'request_json',lambda *a:{'result':'success','message':'private response value'})
    outcome,detail=mp.dispatch_sync(db,None,[],'A','marketplace_order_sync',mp.ORDER_SYNC,{'rsyncDays':'1'})
    assert outcome=='accepted' and detail=={'response_fields':['message','result']}
    assert 'private response value' not in str(audit.call_args)


@pytest.mark.parametrize('legacy', [True,False])
def test_pull_without_accepted_dispatch_never_publishes_even_with_fresh_evidence(dashboard,monkeypatch,legacy):
    env,_=dashboard
    t=now()
    end=t.astimezone(timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M:%S')
    old=(t-timedelta(minutes=10)).astimezone(timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M:%S')
    monkeypatch.setattr(mp,'now',lambda:t)
    state={'phase':'poll','baseline':{'S':old},'dispatched_at':t.timestamp(),
           'active_observed':True,'deadline':t.timestamp()+10,'failed':[]}
    if not legacy:
        state['dispatch_accepted']=False
    monkeypatch.setattr(mp,'order_state',lambda *a:(100,{'S':{'result':'success','percentage':100,'failCount':0,'gmtOpEnd':end}}))
    monkeypatch.setattr(mp,'dispatch_sync',lambda *a,**k:pytest.fail('must not repeat reserved dispatch'))
    with DB(env.db) as d:
        eng.enqueue(d,'A','orders:shopee:submitPlatform')
        sibling=eng.enqueue(d,'A','orders:shopee')
        sibling.status='failed';sibling.due_at=t+timedelta(hours=1)
        sibling.error_code=sibling.marketplace_error='marketplace_unverified'
        pull=MarketplacePull(account_id='A',scope='orders',status='running',started_at=t,state=state)
        d.add(pull);d.commit()
        aid,key,lease=eng.claim(d)
        req=d.get(SyncDataset,(aid,key)).requested_at
        assert mp.step(d,env.broker,aid,key,lease,eng.AUTOMATIC,req)[0]=='pending'
        monkeypatch.setattr(mp,'deadline',lambda state:True)
        assert mp.step(d,env.broker,aid,key,lease,eng.AUTOMATIC,req)[0]=='failed'
        assert sibling.status=='failed' and sibling.marketplace_error=='marketplace_unverified'


def test_confirmed_orders_requeue_preserves_lease_permissions_and_retry_after(dashboard,monkeypatch):
    env,_=dashboard
    t=now()
    end=t.astimezone(timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M:%S')
    old=(t-timedelta(minutes=10)).astimezone(timezone(timedelta(hours=8))).strftime('%Y-%m-%d %H:%M:%S')
    monkeypatch.setattr(mp,'now',lambda:t)
    state={'phase':'poll','baseline':{'S':old},'dispatched_at':t.timestamp(),
           'dispatch_accepted':True,'deadline':t.timestamp()+10,'failed':[]}
    monkeypatch.setattr(mp,'order_state',lambda *a:(100,{'S':{'result':'success','percentage':100,'failCount':0,'gmtOpEnd':end}}))
    original=eng.eligible
    monkeypatch.setattr(eng,'eligible',lambda d,a,k:k!='orders:lazada' and original(d,a,k))
    with DB(env.db) as d:
        eng.enqueue(d,'A','orders:shopee:submitPlatform')
        aid,key,lease=eng.claim(d)
        req=d.get(SyncDataset,(aid,key)).requested_at
        retry=eng.enqueue(d,'A','orders:shopee')
        retry.error_code='rate_limited';retry.due_at=t+timedelta(minutes=7)
        due=retry.due_at
        running=eng.enqueue(d,'A','orders:tiktok')
        running.status='running';running.lease_until=t+timedelta(minutes=3)
        running.lease_token='existing-lease'
        excluded=eng.enqueue(d,'A','orders:lazada')
        excluded.status='failed'
        pull=MarketplacePull(account_id='A',scope='orders',status='running',started_at=t,state=state)
        d.add(pull);d.commit()
        assert mp.step(d,env.broker,aid,key,lease,eng.AUTOMATIC,req)[0]=='success'
        assert retry.status=='queued' and mp.utc(retry.due_at)==mp.utc(due)
        assert running.status=='running' and running.lease_token=='existing-lease'
        assert excluded.status=='failed'


def test_automatic_poll_checkpoint_observes_brief_reset_without_snapshot_reads(dashboard,monkeypatch):
    from seller import contextual_sync as ctx
    env,_=dashboard
    clock=[now()]
    old='2026-12-30 12:00:00'
    calls=[]
    response=[100,0,100]
    def request(b,c,m,path,args):
        calls.append(path)
        if path==mp.ORDER_SYNC:
            return {'result':'success'}
        value=response.pop(0)
        return {'result':'success','rsyncOpOrderPercentage':value,
                'shopIdAndRsyncOpOrderResultMap':{} if value==0 else {
                    'S':{'gmtOpEnd':old,'result':'success','percentage':100,'failCount':0,'platformShopName':'private'}}}
    monkeypatch.setattr(mp,'now',lambda:clock[0])
    monkeypatch.setattr(eng,'now',lambda:clock[0])
    monkeypatch.setattr(mp,'request_json',request)
    with DB(env.db) as d:
        slot=eng.enqueue(d,'A','orders:shopee:submitPlatform')
        slot.priority=eng.AUTOMATIC
        slot.marketplace_synced_at=clock[0]-timedelta(minutes=25)
        d.commit()
        aid,key,lease=eng.claim(d)
        assert mp.step(d,env.broker,aid,key,lease,eng.AUTOMATIC,slot.requested_at)[0]=='pending'
        # Simulate a long unrelated dataset read: polling does not require
        # the original slot's lease to be released or another snapshot.
        assert not mp.poll_due_orders(d,env.broker)
        clock[0]+=mp.ORDER_POLL_INTERVAL
        assert mp.poll_due_orders(d,env.broker)
        pull=d.get(MarketplacePull,('A','orders'))
        assert pull.state['active_observed'] is True
        assert pull.state['polling']['count']==1
        assert not mp.poll_due_orders(d,env.broker)
        clock[0]+=mp.ORDER_POLL_INTERVAL
        assert mp.poll_due_orders(d,env.broker)
        assert pull.status=='success' and pull.state['active_observed']
        diag=pull.state['polling']
        assert diag['count']==2 and diag['first_at']!=diag['last_at']
        assert diag['response_fields']==['result','rsyncOpOrderPercentage','shopIdAndRsyncOpOrderResultMap']
        assert diag['shop_fields']==['failCount','gmtOpEnd','percentage','platformShopName','result']
        assert 'private' not in str(diag)
        assert calls.count(mp.ORDER_SYNC)==1 and calls.count(mp.ORDER_STATUS)==3
        assert slot.status=='running' and slot.lease_token==lease
        assert ctx.snapshot_progress([slot],marketplace=True,pull=pull)['pending']


@pytest.mark.parametrize('fail_count',[0,1])
def test_automatic_unverified_retry_has_bounded_dispatch_and_preserves_timestamp(dashboard,monkeypatch,fail_count):
    from seller import contextual_sync as ctx
    env,_=dashboard
    clock=[now()]
    old='2026-12-30 12:00:00'
    writes=[]
    monkeypatch.setattr(mp,'now',lambda:clock[0])
    monkeypatch.setattr(eng,'now',lambda:clock[0])
    def request(b,c,m,path,args):
        if path==mp.ORDER_SYNC:
            writes.append(clock[0])
            return {'result':'success'}
        return {'result':'success','rsyncOpOrderPercentage':100,
                'shopIdAndRsyncOpOrderResultMap':{'S':{'gmtOpEnd':old,'result':'success','percentage':100,'failCount':fail_count}}}
    monkeypatch.setattr(mp,'request_json',request)
    monkeypatch.setattr(eng,'run_account',lambda *a:{'orders':[],'total':0,'complete':True})
    with DB(env.db) as d:
        slot=eng.enqueue(d,'A','orders:shopee:submitPlatform')
        confirmed=clock[0]-timedelta(minutes=30)
        slot.marketplace_synced_at=confirmed
        slot.priority=eng.AUTOMATIC
        d.commit()
        assert eng.refresh_one(d,env.broker,True)
        for attempt in range(3 if not fail_count else 1):
            pull=d.get(MarketplacePull,('A','orders'))
            clock[0]=datetime.fromtimestamp(pull.state['deadline'],timezone.utc)+timedelta(seconds=1)
            assert mp.poll_due_orders(d,env.broker)
            assert pull.status=='failed' and pull.state['error']=='marketplace_unverified'
            assert mp.utc(slot.marketplace_synced_at)==confirmed
            if attempt<2 and not fail_count:
                assert pull.state['retryable'] and pull.state['retry_count']==attempt+1
                retry_at=datetime.fromtimestamp(pull.state['retry_at'],timezone.utc)
                assert retry_at-clock[0]==mp.ORDER_RETRY_DELAYS[attempt]
                assert ctx.snapshot_progress([slot],marketplace=True,pull=pull)['pending']
                assert eng.refresh_one(d,env.broker,True)
                assert len(writes)==attempt+1
                clock[0]=retry_at-timedelta(seconds=1)
                assert not eng.refresh_one(d,env.broker,True)
                clock[0]=retry_at
                assert eng.refresh_one(d,env.broker,True)
                assert len(writes)==attempt+2
            else:
                assert not pull.state.get('retryable')
                assert eng.refresh_one(d,env.broker,True)
                assert slot.status==('failed' if fail_count else 'success')
                assert len(writes)==(3 if not fail_count else 1)
                assert mp.utc(slot.marketplace_synced_at)==confirmed
                assert slot.marketplace_error=='marketplace_unverified'
                assert slot.error_code==('marketplace_unverified' if fail_count else None)
                if fail_count:
                    assert pull.state['no_operation_evidence'] is False
                    assert not mp.order_without_operation_evidence(pull)
                if not fail_count:
                    assert pull.state['no_operation_evidence']
                    assert eng.fresh_slot(d,'A',slot.dataset) is not None
                    from seller.erp_read_contract import slot_metadata
                    metadata=slot_metadata(slot)
                    assert metadata['status']=='success' and not metadata['marketplace_verified']
                    assert metadata['marketplace_synced_at']==slot.marketplace_synced_at.isoformat()
                    view=ctx.snapshot_progress([slot],marketplace=True,pull=pull)
                    assert view['progress_status'] is None and not view['pending']
                    assert view['reason']=='Sinkron Marketplace Belum Terverifikasi'


def test_order_poll_honors_rate_limit_from_status_and_snapshot(dashboard,monkeypatch):
    env,_=dashboard
    clock=[now()]
    calls=[]
    def request(b,c,m,path,args):
        calls.append(path)
        if path==mp.ORDER_SYNC:
            return {'result':'success'}
        if calls.count(mp.ORDER_STATUS)==2:
            raise RateLimited(90)
        return {'result':'success','rsyncOpOrderPercentage':100,
                'shopIdAndRsyncOpOrderResultMap':{'S':{'gmtOpEnd':'2026-12-30 12:00:00','result':'success','percentage':100,'failCount':0}}}
    monkeypatch.setattr(mp,'now',lambda:clock[0])
    monkeypatch.setattr(eng,'now',lambda:clock[0])
    monkeypatch.setattr(mp,'request_json',request)
    with DB(env.db) as d:
        slot=eng.enqueue(d,'A','orders:shopee:submitPlatform')
        slot.priority=eng.AUTOMATIC;d.commit()
        aid,key,lease=eng.claim(d)
        assert mp.step(d,env.broker,aid,key,lease,eng.AUTOMATIC,slot.requested_at)[0]=='pending'
        sibling=eng.enqueue(d,'A','orders:tiktok')
        clock[0]+=mp.ORDER_POLL_INTERVAL
        assert mp.poll_due_orders(d,env.broker)
        pull=d.get(MarketplacePull,('A','orders'))
        until=clock[0]+timedelta(seconds=90)
        assert pull.state['next_poll_at']==until.timestamp()
        assert mp.utc(sibling.due_at)>=until
        assert mp.step(d,env.broker,aid,key,lease,eng.AUTOMATIC,slot.requested_at)[3]=='rate_limited'
        clock[0]+=timedelta(seconds=60)
        assert not mp.poll_due_orders(d,env.broker)
        later=until+timedelta(seconds=30)
        mp.defer_order_poll(d,aid,later);d.commit()
        clock[0]=until
        assert not mp.poll_due_orders(d,env.broker)
        clock[0]=later
        assert mp.poll_due_orders(d,env.broker)
        assert calls.count(mp.ORDER_SYNC)==1
        assert calls.count(mp.ORDER_STATUS)==3


def test_order_poll_confirmed_store_failure_is_not_soft_retry(dashboard,monkeypatch):
    env,_=dashboard
    clock=[now()]
    values=[100,20,100]
    def request(b,c,m,path,args):
        if path==mp.ORDER_SYNC:
            return {'result':'success'}
        value=values.pop(0)
        return {'result':'success','rsyncOpOrderPercentage':value,
                'shopIdAndRsyncOpOrderResultMap':{'S':{'gmtOpEnd':'2026-12-30 12:00:00','result':'success','percentage':100,'failCount':int(not values)}}}
    monkeypatch.setattr(mp,'now',lambda:clock[0])
    monkeypatch.setattr(mp,'request_json',request)
    with DB(env.db) as d:
        slot=eng.enqueue(d,'A','orders:shopee:submitPlatform')
        aid,key,lease=eng.claim(d)
        assert mp.step(d,env.broker,aid,key,lease,eng.AUTOMATIC,slot.requested_at)[0]=='pending'
        for _ in range(2):
            clock[0]+=mp.ORDER_POLL_INTERVAL
            assert mp.poll_due_orders(d,env.broker)
        pull=d.get(MarketplacePull,('A','orders'))
        assert pull.status=='failed' and pull.state['error']=='marketplace_store_failed'
        assert pull.state['failed']==['S'] and not pull.state.get('retryable')


def test_order_poll_diagnostics_field_names_only():
    assert mp.safe_fields(['result','taskId','bad key','1','x'*65,None,'ç','a-b','result'])==['result','taskId']


def test_automatic_cooldown_keeps_local_orders_fresh_without_new_dispatch(dashboard,monkeypatch):
    env,_=dashboard
    clock=[now()]
    confirmed=clock[0]-timedelta(minutes=7)
    writes=[]
    monkeypatch.setattr(mp,'now',lambda:clock[0])
    monkeypatch.setattr(eng,'now',lambda:clock[0])
    def request(b,c,m,path,args):
        if path==mp.ORDER_SYNC:
            writes.append(path)
            return {'result':'success'}
        return {'result':'success','rsyncOpOrderPercentage':100,
                'shopIdAndRsyncOpOrderResultMap':{'S':{'gmtOpEnd':'2026-12-30 12:00:00','result':'success','percentage':100,'failCount':0}}}
    monkeypatch.setattr(mp,'request_json',request)
    monkeypatch.setattr(eng,'run_account',lambda *a:{'orders':[{'opOrderPackageId':'NEW','shopId':'S'}],'total':1,'complete':True})
    with DB(env.db) as d:
        slot=eng.enqueue(d,'A','orders:shopee:submitPlatform')
        slot.priority=eng.AUTOMATIC
        slot.marketplace_synced_at=confirmed
        pull=MarketplacePull(account_id='A',scope='orders',status='success',started_at=confirmed-timedelta(seconds=30),finished_at=confirmed,
                             state={'failed':[],'dispatched_at':(confirmed-timedelta(seconds=30)).timestamp()})
        d.add(pull);d.commit()
        assert eng.refresh_one(d,env.broker,True)
        assert not writes and slot.snapshot[0]['opOrderPackageId']=='NEW'
        assert mp.utc(slot.marketplace_synced_at)==confirmed
        clock[0]=confirmed+mp.ORDER_INTERVAL
        assert eng.refresh_one(d,env.broker,True)
        assert len(writes)==1
        assert pull.state['dispatch_gap_seconds']==int(mp.ORDER_INTERVAL.total_seconds())+30
        assert pull.state['success_gap_seconds']==int(mp.ORDER_INTERVAL.total_seconds())


def test_snapshot_checkpoint_republishes_inflight_read_after_confirmation(dashboard,monkeypatch):
    env,_=dashboard
    clock=[now()]
    old='2026-12-30 12:00:00'
    response=[100,0,100]
    monkeypatch.setattr(mp,'now',lambda:clock[0])
    monkeypatch.setattr(eng,'now',lambda:clock[0])
    def request(b,c,m,path,args):
        if path==mp.ORDER_SYNC:
            return {'result':'success'}
        value=response.pop(0)
        return {'result':'success','rsyncOpOrderPercentage':value,
                'shopIdAndRsyncOpOrderResultMap':{'S':{'gmtOpEnd':old,'result':'success','percentage':100,'failCount':0}}}
    monkeypatch.setattr(mp,'request_json',request)
    reads=[]
    def read(d,b,aid,key,args):
        reads.append(args['page'])
        clock[0]+=mp.ORDER_POLL_INTERVAL
        page=args['page']
        return {'orders':[{'opOrderPackageId':str(page),'shopId':'S'}],'total':3,'complete':page==3,'next_page':page+1}
    monkeypatch.setattr(eng,'run_account',read)
    monkeypatch.setattr(eng,'time',SimpleNamespace(sleep=lambda *a:None))
    with DB(env.db) as d:
        slot=eng.enqueue(d,'A','orders:shopee')
        slot.priority=eng.AUTOMATIC
        previous=clock[0]-timedelta(minutes=25)
        slot.marketplace_synced_at=previous
        d.commit()
        assert eng.refresh_one(d,env.broker,True)
        pull=d.get(MarketplacePull,('A','orders'))
        assert pull.status=='success' and slot.status=='queued'
        assert mp.utc(slot.marketplace_synced_at)==previous
        assert slot.marketplace_error=='marketplace_pending'
        assert reads==[1,2,3]
        assert eng.refresh_one(d,env.broker,True)
        assert slot.status=='success' and slot.marketplace_synced_at==pull.finished_at
        assert reads==[1,2,3,1,2,3]


def test_sync_engine_respects_poll_retry_after_before_snapshot_read(dashboard,monkeypatch):
    env,_=dashboard
    clock=[now()]
    monkeypatch.setattr(mp,'now',lambda:clock[0])
    monkeypatch.setattr(eng,'now',lambda:clock[0])
    monkeypatch.setattr(mp,'order_state',lambda *a:(100,{'S':{'result':'success','percentage':100,'failCount':0,'gmtOpEnd':'2026-12-30 12:00:00'}}))
    monkeypatch.setattr(mp,'dispatch_sync',lambda *a,**k:('rate_limited',{'retry_after':90}))
    monkeypatch.setattr(eng,'run_account',lambda *a:pytest.fail('snapshot must not bypass Retry-After'))
    with DB(env.db) as d:
        slot=eng.enqueue(d,'A','orders:shopee')
        slot.priority=eng.AUTOMATIC
        d.commit()
        assert eng.refresh_one(d,env.broker,True)
        pull=d.get(MarketplacePull,('A','orders'))
        assert slot.error_code=='rate_limited'
        assert pull.state['rate_limit_until']>=clock[0].timestamp()+90
        assert mp.utc(slot.due_at)>=clock[0]+timedelta(seconds=90)
        assert not eng.refresh_one(d,env.broker,True)


def test_scheduled_orders_read_snapshot_without_poll_or_second_dispatch(dashboard,monkeypatch):
    env,_=dashboard
    t=now()
    monkeypatch.setattr(mp,'now',lambda:t)
    monkeypatch.setattr(eng,'now',lambda:t)
    monkeypatch.setattr(mp,'request_json',lambda *a:pytest.fail('scheduled snapshot must not call native endpoints'))
    reads=[]
    def read(d,b,aid,key,args):
        reads.append((aid,key,args['tab']))
        return {'orders':[{'opOrderPackageId':'NEW','shopId':'S'}],'total':1,'complete':True}
    monkeypatch.setattr(eng,'run_account',read)
    with DB(env.db) as d:
        slot=eng.enqueue(d,'A','orders:shopee:submitPlatform')
        slot.priority=eng.AUTOMATIC
        previous=t-timedelta(minutes=10)
        slot.marketplace_synced_at=previous
        pull=MarketplacePull(account_id='A',scope='orders',status='running',started_at=t-timedelta(seconds=10),
                             state={'automatic':True,'phase':'poll','dispatch_accepted':True,'failed':[],
                                    'next_poll_at':(t+timedelta(seconds=5)).timestamp(),'deadline':(t+timedelta(minutes=14)).timestamp()})
        d.add(pull);d.commit()
        assert eng.refresh_one(d,env.broker,True)
        assert reads==[('A','orders','submitPlatform')]
        assert slot.status=='success' and slot.marketplace_error=='marketplace_pending'
        assert slot.snapshot[0]['opOrderPackageId']=='NEW'
        assert mp.utc(slot.marketplace_synced_at)==previous
        assert pull.status=='running' and not pull.state.get('polling')


def test_stale_poll_candidate_does_not_repeat_request(dashboard,monkeypatch):
    env,_=dashboard
    t=now()
    monkeypatch.setattr(mp,'now',lambda:t)
    monkeypatch.setattr(mp,'request_json',lambda *a:pytest.fail('poll candidate no longer due'))
    with DB(env.db) as d:
        slot=eng.enqueue(d,'A','orders:shopee')
        pull=MarketplacePull(account_id='A',scope='orders',status='running',started_at=t,
                             state={'phase':'poll','next_poll_at':(t+timedelta(seconds=5)).timestamp()})
        d.add(pull);d.commit()
        assert mp.step(d,env.broker,'A',slot.dataset,None,eng.AUTOMATIC,t,poll_only=True)==('pending',None,[],None)
        assert pull.status=='running'
        pull.status='success';pull.finished_at=t;d.commit()
        assert mp.step(d,env.broker,'A',slot.dataset,None,eng.AUTOMATIC,t,poll_only=True)==('pending',None,[],None)


def test_snapshot_read_respects_account_rate_limit_and_defers_siblings(dashboard,monkeypatch):
    env,_=dashboard
    t=now()
    until=t+timedelta(seconds=120)
    monkeypatch.setattr(mp,'now',lambda:t)
    monkeypatch.setattr(eng,'now',lambda:t)
    monkeypatch.setattr(mp,'request_json',lambda *a:pytest.fail('no native HTTP during cooldown'))
    monkeypatch.setattr(eng,'run_account',lambda *a:pytest.fail('no snapshot HTTP during cooldown'))
    with DB(env.db) as d:
        # A directory read has no native step, so it must independently honor Retry-After.
        store=eng.enqueue(d,'A','stores:shopee')
        other=eng.enqueue(d,'A','orders:shopee')
        other.priority=eng.AUTOMATIC
        other.due_at=t+timedelta(seconds=30)
        pull=MarketplacePull(account_id='A',scope='orders',status='running',started_at=t,
                             state={'phase':'poll','automatic':True,'next_poll_at':until.timestamp(),
                                    'rate_limit_until':until.timestamp(),'deadline':(t+timedelta(minutes=15)).timestamp()})
        d.add(pull);d.commit()
        assert eng.refresh_one(d,env.broker,True)
        assert store.error_code=='rate_limited' and store.status=='queued'
        assert mp.utc(store.due_at)>=until and mp.utc(other.due_at)>=until
        # Also exercise the non-poll native step directly under a valid lease.
        other.due_at=t;d.commit()
        aid,key,lease=eng.claim(d)
        assert (aid,key)==('A','orders:shopee')
        assert mp.step(d,env.broker,aid,key,lease,eng.AUTOMATIC,other.requested_at)==('pending',None,[],'rate_limited')
        assert pull.status=='running'


@pytest.mark.parametrize('domain',['orders','products'])
def test_rate_limit_during_native_init_before_dispatch(dashboard,monkeypatch,domain):
    env,_=dashboard
    clock=[now()]
    monkeypatch.setattr(mp,'now',lambda:clock[0])
    monkeypatch.setattr(eng,'now',lambda:clock[0])
    calls=[]
    def request(b,c,m,path,args):
        calls.append(path)
        if len(calls)==1:
            raise RateLimited(90)
        if path==mp.ORDER_SYNC:
            return {'result':'success'}
        return {'result':'success','rsyncOpOrderPercentage':100,
                'shopIdAndRsyncOpOrderResultMap':{'S':{'gmtOpEnd':'2026-12-30 12:00:00','result':'success','percentage':100,'failCount':0}}}
    monkeypatch.setattr(mp,'request_json',request)
    monkeypatch.setattr(mp,'xhr',lambda *a:request(None,None,None,'stores',{}))
    monkeypatch.setattr(eng,'run_account',lambda *a:pytest.fail('read during rate limit'))
    with DB(env.db) as d:
        slot=eng.enqueue(d,'A','orders:shopee' if domain=='orders' else 'products:shopee:onsale')
        slot.priority=eng.AUTOMATIC;d.commit()
        aid,key,lease=eng.claim(d)
        if domain=='products':
            with pytest.raises(RateLimited) as err:
                mp.step(d,env.broker,aid,key,lease,eng.AUTOMATIC,slot.requested_at)
            assert err.value.retry_after==90 and calls==['stores']
            return
        assert mp.step(d,env.broker,aid,key,lease,eng.AUTOMATIC,slot.requested_at)==('pending',None,[],'rate_limited')
        pull=d.get(MarketplacePull,('A','orders'))
        retry=clock[0]+timedelta(seconds=90)
        assert pull.status=='failed' and pull.state['error']=='rate_limited'
        assert pull.state['retry_at']==retry.timestamp() and calls==[mp.ORDER_STATUS]
        clock[0]=retry-timedelta(seconds=1)
        assert mp.step(d,env.broker,aid,key,lease,eng.AUTOMATIC,slot.requested_at)==('pending',None,[],'rate_limited')
        assert calls==[mp.ORDER_STATUS]
        clock[0]=retry
        assert mp.step(d,env.broker,aid,key,lease,eng.AUTOMATIC,slot.requested_at)[0]=='pending'
        assert pull.status=='running' and pull.state['dispatch_accepted']
        assert mp.step(d,env.broker,aid,key,lease,eng.AUTOMATIC,slot.requested_at)[0]=='pending'
        assert calls==[mp.ORDER_STATUS,mp.ORDER_STATUS,mp.ORDER_SYNC]


@pytest.mark.parametrize('delay',[10,45])
def test_expired_order_pull_preserves_future_retry_after(dashboard,monkeypatch,delay):
    env,_=dashboard
    t=now()
    monkeypatch.setattr(mp,'now',lambda:t)
    future=t+timedelta(minutes=delay)
    with DB(env.db) as d:
        pull=MarketplacePull(account_id='A',scope='orders',status='running',started_at=t-timedelta(minutes=25),
                             state={'phase':'poll','baseline':{},'deadline':(t-timedelta(minutes=10)).timestamp(),
                                    'next_poll_at':future.timestamp()})
        d.add(pull);d.commit()
        mp.expire_pulls(d)
        assert pull.status=='failed' and pull.state['error']=='marketplace_deadline_exceeded'
        assert pull.state['retry_at']==max(future,t+mp.ORDER_FAILURE_INTERVAL).timestamp()


def test_due_order_poll_skips_account_with_write_disabled(dashboard,monkeypatch):
    env,_=dashboard
    t=now()
    monkeypatch.setattr(mp,'now',lambda:t)
    monkeypatch.setattr(mp,'request_json',lambda *a:pytest.fail('revoked account must not poll'))
    with DB(env.db) as d:
        eng.enqueue(d,'A','orders:shopee')
        account=d.get(EasyBossAccount,'A')
        account.write_enabled=False
        pull=MarketplacePull(account_id='A',scope='orders',status='running',started_at=t,
                             state={'phase':'poll','next_poll_at':t.timestamp()})
        d.add(pull);d.commit()
        assert not mp.poll_due_orders(d,env.broker)
        assert pull.status=='running' and 'polling' not in pull.state


@pytest.mark.parametrize('retryable',[False,True])
def test_snapshot_checkpoint_handles_terminal_or_deferred_pull(dashboard,monkeypatch,retryable):
    env,_=dashboard
    clock=[now()]
    monkeypatch.setattr(mp,'now',lambda:clock[0])
    monkeypatch.setattr(eng,'now',lambda:clock[0])
    monkeypatch.setattr(eng,'time',SimpleNamespace(sleep=lambda *a:None))
    calls=[]
    def request(b,c,m,path,args):
        calls.append(path)
        assert path==mp.ORDER_STATUS
        return {'result':'success','rsyncOpOrderPercentage':100,
                'shopIdAndRsyncOpOrderResultMap':{'S':{'gmtOpEnd':'2026-12-30 12:00:00','result':'success','percentage':100,
                                                      'failCount':0 if retryable else 1}}}
    monkeypatch.setattr(mp,'request_json',request)
    def read(d,b,aid,key,args):
        page=args['page']
        clock[0]+=timedelta(seconds=5)
        return {'orders':[{'opOrderPackageId':str(page),'shopId':'S'}],'total':2,'complete':page==2,'next_page':page+1}
    monkeypatch.setattr(eng,'run_account',read)
    with DB(env.db) as d:
        slot=eng.enqueue(d,'A','orders:shopee:submitPlatform')
        slot.priority=eng.AUTOMATIC
        previous=clock[0]-timedelta(minutes=30)
        slot.marketplace_synced_at=previous
        pull=MarketplacePull(account_id='A',scope='orders',status='running',started_at=clock[0]-timedelta(minutes=14),
                             state={'phase':'poll','automatic':True,'dispatch_accepted':True,'active_observed':not retryable,
                                    'dispatched_at':(clock[0]-timedelta(minutes=14)).timestamp(),'failed':[],
                                    'baseline':{'S':'2026-12-30 12:00:00'},'next_poll_at':(clock[0]+timedelta(seconds=5)).timestamp(),
                                    'deadline':(clock[0]+timedelta(seconds=5)).timestamp()})
        d.add(pull);d.commit()
        assert eng.refresh_one(d,env.broker,True)
        assert calls==[mp.ORDER_STATUS] and pull.status=='failed'
        assert slot.row_count==2 and mp.utc(slot.marketplace_synced_at)==previous
        if retryable:
            assert pull.state['retryable']
            assert slot.status=='success' and slot.error_code is None and slot.marketplace_error=='marketplace_pending'
            assert mp.utc(slot.due_at).timestamp()<=pull.state['retry_at']
        else:
            assert slot.status=='failed' and slot.error_code==slot.marketplace_error=='marketplace_store_failed'
            assert slot.marketplace_failed_stores==['S']


@pytest.mark.parametrize('legacy_clean',[True,False])
def test_legacy_order_pull_local_read_preserves_native_stamp(dashboard,monkeypatch,legacy_clean):
    env,_=dashboard
    t=now()
    monkeypatch.setattr(mp,'now',lambda:t)
    monkeypatch.setattr(eng,'now',lambda:t)
    monkeypatch.setattr(mp,'request_json',lambda *a:pytest.fail('reuse legacy terminal pull, no native request'))
    monkeypatch.setattr(eng,'run_account',lambda *a:{'orders':[{'opOrderPackageId':'NEW','shopId':'S'}],'total':1,'complete':True})
    with DB(env.db) as d:
        slot=eng.enqueue(d,'A','orders:shopee')
        slot.priority=eng.AUTOMATIC
        slot.status='failed'
        slot.marketplace_error=slot.error_code='marketplace_unverified'
        old=t-timedelta(hours=1)
        slot.marketplace_synced_at=old
        slot.synced_at=t-timedelta(minutes=25)
        slot.due_at=t
        pull=MarketplacePull(account_id='A',scope='orders',status='failed',
                             started_at=t-timedelta(minutes=20),finished_at=t-timedelta(minutes=5),
                             state={'error':'marketplace_unverified','dispatch_accepted':True,'active_observed':False,
                                    'last_observed':{'progress':100,'completion_advanced':0 if legacy_clean else 1},'failed':[]})
        d.add(pull);d.commit()
        assert eng.refresh_one(d,env.broker,True)
        assert slot.snapshot[0]['opOrderPackageId']=='NEW' and mp.utc(slot.synced_at)==t
        assert mp.utc(slot.marketplace_synced_at)==old
        assert slot.marketplace_error=='marketplace_unverified'
        assert slot.status==('success' if legacy_clean else 'failed')
        assert slot.error_code==(None if legacy_clean else 'marketplace_unverified')
        assert pull.status=='failed' and 'no_operation_evidence' not in pull.state
        assert mp.order_without_operation_evidence(pull)==legacy_clean


@pytest.mark.parametrize('phase,previous_failed',[('poll',False),('next',True)])
def test_failed_product_retry_after_30_minutes_checks_previous_reservation(dashboard,monkeypatch,phase,previous_failed):
    env,_=dashboard
    clock=[now()]
    monkeypatch.setattr(mp,'now',lambda:clock[0])
    monkeypatch.setattr(eng,'now',lambda:clock[0])
    statuses=[];writes=[];busy=[True]
    monkeypatch.setattr(mp,'xhr',lambda *a:{'complete':True,'total':2,'stores':[{'shopId':'S'},{'shopId':'T'}]})
    monkeypatch.setattr(mp,'store_check',lambda *a:None)
    def request(b,c,m,path,args):
        sid=args['shopIds'][0]
        if path==mp.PRODUCT_SYNC:
            writes.append(sid)
            return {'result':'success'}
        assert path==mp.PRODUCT_STATUS
        statuses.append(sid)
        return {'result':'success','shopFullItemRsycingInfoMap':{sid:{
            'shopId':sid,'isExistsRsyncQueue':busy[0] and sid=='S','gmtRsyncItemEnd':'2026-12-30 10:00:00'}}}
    monkeypatch.setattr(mp,'request_json',request)
    with DB(env.db) as d:
        slot=eng.enqueue(d,'A','products:shopee:onsale')
        slot.status='failed';slot.priority=eng.AUTOMATIC
        slot.error_code='marketplace_deadline_exceeded';slot.due_at=clock[0]+timedelta(hours=3)
        failed_at=clock[0]
        pull=MarketplacePull(account_id='A',scope='products:shopee',status='failed',
            started_at=failed_at-timedelta(minutes=8),finished_at=failed_at,
            state={'phase':phase,'stores':['S','T'],'index':1 if previous_failed else 0,
                   'failed':['S'] if previous_failed else [],'error':'marketplace_deadline_exceeded'})
        d.add(pull);d.commit()
        mp.expire_pulls(d)
        assert pull.state['product_retry_scheduled']
        assert mp.utc(slot.due_at)==failed_at+timedelta(minutes=30)
        clock[0]+=timedelta(minutes=29)
        assert eng.claim(d) is None
        # An ordinary early local read may reuse the failure but not dispatch.
        slot.due_at=clock[0];d.commit()
        aid,key,lease=eng.claim(d)
        def run():
            return mp.step(d,env.broker,aid,key,lease,eng.AUTOMATIC,slot.requested_at)
        assert run()[0]=='failed' and not statuses and not writes
        clock[0]+=timedelta(minutes=1)
        assert run()[0]=='pending'
        assert pull.status=='running' and pull.state['phase']=='init'
        assert statuses==['S'] and not writes and pull.state['failed']==['S']
        assert run()[0]=='pending' and not writes
        busy[0]=False
        assert run()[0]=='pending' and pull.state['phase']=='next'
        assert pull.state['failed']==[]
        assert run()[0]=='pending' and writes==['S']
        assert run()[0]=='pending' and writes==['S']


def test_successful_product_pull_still_reused_for_three_hours(dashboard,monkeypatch):
    env,_=dashboard
    clock=[now()]
    monkeypatch.setattr(mp,'now',lambda:clock[0])
    monkeypatch.setattr(eng,'now',lambda:clock[0])
    monkeypatch.setattr(mp,'xhr',lambda *a:{'complete':True,'total':0,'stores':[]})
    with DB(env.db) as d:
        slot=eng.enqueue(d,'A','products:shopee:onsale')
        slot.priority=eng.AUTOMATIC;d.commit()
        aid,key,lease=eng.claim(d)
        def run():
            return mp.step(d,env.broker,aid,key,lease,eng.AUTOMATIC,slot.requested_at)
        assert run()[0]=='success'
        pull=d.get(MarketplacePull,('A','products:shopee'))
        finished=mp.utc(pull.finished_at)
        clock[0]=finished+timedelta(hours=2,minutes=59)
        assert mp.utc(run()[1])==finished
        clock[0]=finished+timedelta(hours=3)
        assert mp.utc(run()[1])==clock[0]


@pytest.mark.parametrize('case',['resume','hard_limit','previous_failed','rate_limit','disabled'])
def test_product_next_grace_wakes_once_without_extending_deadline(dashboard,monkeypatch,case):
    env,_=dashboard
    t=now();clock=[t]
    monkeypatch.setattr(mp,'now',lambda:clock[0])
    monkeypatch.setattr(eng,'now',lambda:clock[0])
    writes=[]
    monkeypatch.setattr(mp,'store_check',lambda *a:None)
    monkeypatch.setattr(mp,'product_state',lambda *a:(False,'2026-12-30 10:00:00'))
    monkeypatch.setattr(mp,'dispatch_sync',lambda d,b,c,aid,op,path,fields,**kw:(writes.extend(fields['shopIds']) or ('accepted',{})))
    with DB(env.db) as d:
        slot=eng.enqueue(d,'A','products:shopee:offline')
        slot.status='success';slot.priority=eng.AUTOMATIC;slot.due_at=t+timedelta(hours=3)
        deadline=(t-timedelta(minutes=4)).timestamp()
        pull=MarketplacePull(account_id='A',scope='products:shopee',status='running',
            started_at=t-timedelta(minutes=9),state={'phase':'next','stores':['S','T'],'index':1,
                'failed':['S'] if case=='previous_failed' else [],'deadline':deadline})
        d.add(pull)
        if case=='rate_limit':
            limit=eng.enqueue(d,'A','orders:shopee')
            limit.error_code='rate_limited';limit.due_at=t+timedelta(minutes=10)
        if case=='disabled':
            slot.interval_minutes=None
        d.commit()
        mp.expire_pulls(d)
        if case in ('previous_failed','disabled'):
            assert pull.status=='failed' and not writes
            return
        assert pull.status=='running' and pull.state['deadline']==deadline
        if case=='rate_limit':
            assert mp.utc(slot.due_at)>t and slot.status=='success'
            return
        assert slot.status=='queued' and mp.utc(slot.due_at)==t
        clock[0]+=timedelta(minutes=1)
        mp.expire_pulls(d)
        assert pull.state['deadline']==deadline
        if case=='hard_limit':
            clock[0]=datetime.fromtimestamp(deadline,timezone.utc)+mp.PRODUCT_NEXT_GRACE
            mp.expire_pulls(d)
            assert pull.status=='failed' and pull.state['error']=='marketplace_deadline_exceeded'
            assert not writes
            return
        aid,key,lease=eng.claim(d)
        assert mp.step(d,env.broker,aid,key,lease,eng.AUTOMATIC,slot.requested_at)[0]=='pending'
        assert pull.state['phase']=='poll' and pull.state['index']==1 and writes==['T']
        assert pull.state['deadline']==(clock[0]+mp.PRODUCT_IDLE_TIMEOUT).timestamp()


@pytest.mark.parametrize('case',['published','local_failure','rate_limit','disabled','account_disabled','no_eligible','active_lease'])
def test_product_retry_schedule_survives_publication_and_respects_constraints(dashboard,monkeypatch,case):
    env,_=dashboard
    t=now()
    monkeypatch.setattr(mp,'now',lambda:t)
    monkeypatch.setattr(eng,'now',lambda:t)
    def read(*a):
        if case=='local_failure':
            raise BrokerError('local read failed')
        return {'stores':[],'complete':True,'total':0}
    monkeypatch.setattr(eng,'run_account',read)
    with DB(env.db) as d:
        slot=eng.enqueue(d,'A','products:shopee:onsale')
        slot.priority=eng.AUTOMATIC;slot.interval_minutes=180
        slot.status='failed';slot.due_at=t
        failed_at=t-timedelta(minutes=10)
        pull=MarketplacePull(account_id='A',scope='products:shopee',status='failed',
            started_at=t-timedelta(minutes=20),finished_at=failed_at,
            state={'phase':'next','error':'marketplace_deadline_exceeded','failed':[]})
        d.add(pull);d.commit()
        if case in ('published','local_failure'):
            if case=='local_failure':
                # Reach the terminal local-read failure without changing the
                # scheduler's normal retry/backoff for the first two attempts.
                slot.status='queued';slot.attempts=eng.MAX_ATTEMPTS-1;d.commit()
            assert eng.refresh_one(d,env.broker,True)
            assert slot.status=='failed'
            assert mp.utc(slot.due_at)==failed_at+mp.PRODUCT_FAILURE_INTERVAL
            assert pull.state['product_retry_scheduled']
            return
        slot.due_at=t+timedelta(hours=3)
        if case=='rate_limit':
            order=MarketplacePull(account_id='A',scope='orders',status='failed',started_at=t,
                finished_at=t,state={'rate_limit_until':(t+timedelta(minutes=45)).timestamp()})
            d.add(order)
            limited=eng.enqueue(d,'A','products:shopee:offline')
            limited.error_code='rate_limited';limited.due_at=t+timedelta(minutes=50)
        elif case=='disabled':
            slot.interval_minutes=None
        elif case=='account_disabled':
            d.get(EasyBossAccount,'A').write_enabled=False
        elif case=='no_eligible':
            monkeypatch.setattr(eng,'eligible',lambda *a:False)
        else:
            slot.status='running';slot.lease_until=t+timedelta(minutes=5)
        d.commit()
        mp.expire_pulls(d)
        if case=='rate_limit':
            assert mp.utc(slot.due_at)==t+timedelta(minutes=50)
            assert mp.utc(limited.due_at)==t+timedelta(minutes=50)
        else:
            assert mp.utc(slot.due_at)==t+timedelta(hours=3)
            assert not pull.state.get('product_retry_scheduled')


def test_product_retry_preserves_uncertain_store_when_manual_waits(dashboard,monkeypatch):
    from seller import contextual_sync as ctx
    env,_=dashboard
    t=now()
    monkeypatch.setattr(mp,'now',lambda:t)
    busy=[True];calls=[]
    monkeypatch.setattr(mp,'product_state',lambda b,c,sid:(calls.append(sid) or (busy[0],None)))
    with DB(env.db) as d:
        slot=eng.enqueue(d,'A','products:shopee:onsale')
        pull=MarketplacePull(account_id='A',scope='products:shopee',status='running',started_at=t,
            state={'phase':'init','failed':['S'],'deadline':(t+timedelta(minutes=5)).timestamp()})
        d.add(pull);d.commit()
        def run():
            return mp.step(d,env.broker,'A',slot.dataset,None,eng.AUTOMATIC,t,poll_only=True,yield_to_manual=True)
        assert run()[0]=='pending' and pull.status=='running'
        busy[0]=False
        assert run()[0]=='failed' and pull.state['manual_priority_yield']
        assert calls==['S','S']
