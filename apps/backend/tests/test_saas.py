from datetime import timedelta
from sqlalchemy.orm import Session as DB
from sqlalchemy import select
from seller.models import User, EasyBossAccount, AuditLog, now
from test_foundation import db
from test_auth import env, client, admin, approved, sign, login, PW


def test_service_trial_and_access(env):
    s, c, other = admin(), client(), client()
    assert s.get('/api/admin/service-config').json()['trial_days'] == 14
    aid = approved(c,s)
    oid = approved(other,s,'other@example.invalid')
    own = c.get('/api/service/me').json()
    assert own['status']=='trial' and own['plan_id']=='standard'
    assert 'warehouse' not in own['modules'] and 'orders' in own['modules']
    assert c.get('/api/admin/customers').status_code == 403
    assert c.patch('/api/admin/service-config',json={'trial_days':3}).status_code == 403
    uid = c.get('/api/auth/me').json()['id']
    assert c.patch('/api/admin/customers/'+uid,json={'overrides':{'warehouse':True}}).status_code == 403
    assert s.patch('/api/admin/customers/'+uid,json={'overrides':{'warehouse':True,'orders':False}}).status_code == 200
    assert 'warehouse' in c.get('/api/service/me').json()['modules']
    assert c.get('/api/dashboard/orders',params={'account_id':aid}).status_code == 403
    assert c.get('/api/dashboard/orders',params={'account_id':oid}).status_code == 403
    assert c.post('/api/dashboard/order-actions/options',json={'account_id':aid,'store_id':'S','order_id':'O'}).status_code == 403
    assert s.patch('/api/admin/customers/'+uid,json={'status':'suspended'}).status_code == 200
    assert c.get('/api/auth/me').status_code == 200
    assert c.get('/api/auth/me').json()['accounts'][0]['permissions'] == {}
    assert c.get('/api/staff').status_code == 403
    assert c.get('/api/activity').status_code == 403
    assert other.get('/api/service/me').json()['status']=='trial'
    assert s.patch('/api/admin/customers/'+uid,json={'status':'active','ends_at':(now()+timedelta(days=30)).isoformat(),'overrides':{}}).status_code == 200
    assert c.get('/api/service/me').json()['status']=='active'
    assert s.patch('/api/admin/customers/'+uid,json={'status':'trial','ends_at':(now()+timedelta(days=14)).isoformat()}).status_code == 409
    with DB(env.db) as d:
        u=d.get(User,uid);u.service_ends_at=now()-timedelta(seconds=1);d.commit()
    assert c.get('/api/service/me').json()['status']=='expired'
    assert c.get('/api/dashboard/products',params={'account_id':aid}).status_code == 403
    assert c.post('/api/dashboard/product-actions/detail',json={'account_id':aid,'store_id':'S','product_id':'P','platform':'shopee'}).status_code == 403


def test_plans_config_and_legacy(env):
    s=admin()
    assert s.patch('/api/admin/service-config',json={'trial_days':0}).status_code == 422
    assert s.patch('/api/admin/service-config',json={'trial_days':7}).json()['trial_days']==7
    c=client(); aid=approved(c,s)
    uid=c.get('/api/auth/me').json()['id']
    with DB(env.db) as d:
        u=d.get(User,uid);assert (u.trial_ends_at-u.trial_started_at).days==7
        start=u.trial_started_at
        u.service_status='legacy';u.service_plan_id=None;u.service_ends_at=None;d.commit()
    assert c.get('/api/service/me').json()['status']=='legacy'
    assert 'orders' in c.get('/api/service/me').json()['modules']
    assert s.put('/api/admin/service-plans/pro',json={'name':'Pro','modules':['home','orders','erp']}).status_code==200
    assert s.put('/api/admin/service-plans/bad',json={'name':'Bad','modules':['mcp']}).status_code==422
    assert s.put('/api/admin/service-plans/standard',json={'name':'Bad','modules':['home']}).status_code==409
    assert s.patch('/api/admin/customers/'+uid,json={'plan_id':'missing'}).status_code==422
    assert s.patch('/api/admin/customers/'+uid,json={'plan_id':'pro'}).status_code==200
    assert c.get('/api/service/me').json()['modules']==['erp','home','orders']
    assert s.get('/api/admin/service-plans').status_code==200
    assert s.get('/api/admin/customers').status_code==200
    assert s.get('/api/service/me').status_code==403
    assert s.patch('/api/admin/customers/missing',json={'status':'suspended'}).status_code==404
    assert s.patch('/api/admin/customers/'+uid,json={'overrides':{'mcp':True}}).status_code==422
    assert s.patch('/api/admin/customers/'+uid,json={'status':'active'}).status_code==422
    with DB(env.db) as d:
        assert d.get(User,uid).trial_started_at==start
        assert d.scalar(select(AuditLog).where(AuditLog.operation=='customer_service_update')) is not None
