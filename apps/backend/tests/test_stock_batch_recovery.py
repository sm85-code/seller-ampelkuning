from datetime import timedelta
import pytest
from sqlalchemy.orm import Session as DB
from seller import product_stock_read as stocks, sync_engine as eng
from seller.easyboss import BrokerError, RateLimited, SessionExpired
from seller.models import SyncDataset
from test_marketplace_sync import row, entry
from test_dashboard import dashboard
from test_mcp import mcp_env
from test_foundation import db
from test_auth import env


@pytest.mark.parametrize('outcomes,expected_calls,expected_source,error', [
    (['transport','ok'],2,'EasyBoss stock batch',None),
    (['transport','transport'],2,'unverified',None),
    (['rate'],1,None,RateLimited),
    (['expired'],1,None,SessionExpired),
    (['transport','rate'],2,None,RateLimited),
    (['transport','expired'],2,None,SessionExpired),
    (['reject'],1,'unverified',None),
])
def test_stock_batch_retry_and_propagation(monkeypatch,outcomes,expected_calls,expected_source,error):
    attempts=[]
    waits=[]
    monkeypatch.setattr(stocks,'sleep',lambda seconds:waits.append(seconds))
    values=[{'skuId':'M1','stock':2},{'skuId':'M2','stock':3}]
    def request(b,c,method,path,args):
        assert args=={'batchType':'stock','itemList':[{'shopId':'S','platformItemId':'I'}]}
        result=outcomes[len(attempts)]
        attempts.append(result)
        if result=='transport':
            raise BrokerError('temporary transport')
        if result=='rate':
            raise RateLimited(600)
        if result=='expired':
            raise SessionExpired('expired')
        if result=='reject':
            return {'result':'fail'}
        return {'result':'success','itemList':[entry(values,'skuList')]}
    monkeypatch.setattr(stocks,'request_json',request)
    if error:
        with pytest.raises(error):
            stocks.verify_stocks(None,[],'tiktok',[row()])
    else:
        verified=stocks.verify_stocks(None,[],'tiktok',[row()])[0]
        assert verified['stock_source']==expected_source
        assert verified['stock']==(5 if expected_source!='unverified' else None)
    assert len(attempts)==expected_calls
    assert waits==([1] if expected_calls==2 else [])


def test_sync_rate_limit_defers_only_same_account_and_preserves_snapshot(dashboard,monkeypatch):
    env,_=dashboard
    ds='orders:shopee'
    calls=[]
    def read(d,b,aid,key,args):
        calls.append((aid,key))
        raise RateLimited(600)
    monkeypatch.setattr(eng,'run_account',read)
    with DB(env.db) as d:
        eng.enqueue(d,'A',ds)
        eng.enqueue(d,'A','stores:shopee')
        eng.enqueue(d,'B','stores:shopee')
        slot=d.get(SyncDataset,('A',ds))
        slot.snapshot=[{'shopId':'S','opOrderPackageId':'P'}]
        slot.row_count=1
        d.commit()
        unrelated=d.get(SyncDataset,('B','stores:shopee')).due_at
        assert eng.refresh_one(d,env.broker)
        d.expire_all()
        slot=d.get(SyncDataset,('A',ds))
        sibling=d.get(SyncDataset,('A','stores:shopee'))
        assert slot.status=='queued' and slot.error_code=='rate_limited'
        assert slot.row_count==1 and slot.snapshot==[{'shopId':'S','opOrderPackageId':'P'}]
        assert slot.due_at>=slot.updated_at+timedelta(seconds=600)
        assert sibling.due_at>=slot.updated_at+timedelta(seconds=600)
        assert d.get(SyncDataset,('B','stores:shopee')).due_at==unrelated
        assert calls==[('A','orders')]
