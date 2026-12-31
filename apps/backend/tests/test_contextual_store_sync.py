from sqlalchemy.orm import Session as DB
from seller.models import SyncDataset, User, now
from test_dashboard import dashboard
from test_mcp import mcp_env
from test_foundation import db
from test_auth import env

def test_store_sync_is_scoped_and_aggregated(dashboard):
    env, session = dashboard
    a, b, s, st = (session(x) for x in ('admin','other','super','staff'))
    path = '/api/sync/stores'
    params = {'account_id':'A','platform':'shopee'}
    initial=a.get(path,params=params).json()
    assert not initial['synced'] and initial['progress_status'] is None and initial['progress_done']==0
    for client in (b, st):
        assert client.get(path,params=params).status_code == 403
        assert client.post(path,json=params).status_code == 403
    assert a.post(path,json={**params,'platform':'invalid'}).status_code == 422
    result = a.post(path,json=params)
    assert result.status_code == 202 and result.json()['pending'] is True
    with DB(env.db) as d:
        assert d.get(SyncDataset,('A','stores:tiktok')) is None
        assert d.get(SyncDataset,('A','orders:shopee')) is None
        slot=d.get(SyncDataset,('A','stores:shopee'))
        slot.status='success';slot.synced_at=now();d.commit()
    result = s.get(path,params=params).json()
    assert result['synced'] and result['synced_at'] and not result['pending']
    assert not a.get(path,params={'account_id':'A'}).json()['synced']
    with DB(env.db) as d:
        slot=d.get(SyncDataset,('A','stores:shopee'))
        slot.status='failed';slot.error_code='upstream_unavailable';d.commit()
    result = a.get(path,params=params).json()
    assert result['synced'] and result['reason']=='Pembaruan Daftar Toko Gagal' and result['progress_status']=='failed'
    assert a.post(path,json={'account_id':'A'}).status_code == 202
    with DB(env.db) as d:
        assert d.get(SyncDataset,('A','stores:tiktok'))
        assert d.get(SyncDataset,('A','stores:lazada'))
        d.get(User,'admin').module_overrides={'stores':False};d.commit()
    assert a.get(path,params=params).status_code == 403
    assert a.post(path,json=params).status_code == 403
