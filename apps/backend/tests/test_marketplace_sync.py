from datetime import timedelta
from sqlalchemy.orm import Session as DB
import pytest
from seller import marketplace_pull as mp, product_stock_read as stocks, sync_engine as eng
from seller.models import SyncDataset, EasyBossAccount, MarketplacePull, now
from seller.easyboss import BrokerError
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
    assert mp.order_finished(before,50,{'S':good})==(False,[])
    assert mp.order_finished(before,100,{'S':{**good,'gmtOpEnd':before['S']}})==(False,[])
    assert mp.order_finished(before,100,{'S':good})==(True,[])
    assert mp.order_finished(before,100,{'S':{**good,'failCount':1}})==(True,['S'])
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
        slot.snapshot=[row(),other]
        slot.synced_at=now()
        stamp=slot.synced_at
        d.commit()
        eng.invalidate_product_snapshot(d,'A','shopee',verified=('S','P','I','stock',{'M1':0,'M2':0}));d.commit()
        assert slot.snapshot[0]['stock']==0 and slot.snapshot[1]['stock']==17022
        assert slot.synced_at==stamp and slot.priority==eng.WRITE and slot.status=='queued'
        eng.invalidate_product_snapshot(d,'A','shopee',verified=('S','P','I','title',{'title':'Updated'}));d.commit()
        assert slot.snapshot[0]['itemTitle']=='Updated'
        eng.invalidate_product_snapshot(d,'A','shopee',verified=('S','P','I','price',{'M1':100,'M2':200}));d.commit()
        assert slot.snapshot[0]['skus'][0]['originalPrice']==100
