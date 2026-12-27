from datetime import timedelta
from sqlalchemy.orm import Session as DB
from sqlalchemy import select
from seller.models import User, EasyBossAccount, AuditLog, now
from test_foundation import db
from test_auth import env, client, admin, approved, sign, login, PW


def test_service_trial_and_access(env):
    s, c, other = admin(), client(), client()
    assert s.get('/api/admin/service-config').json()['trial_days'] == 7
    aid = approved(c,s)
    oid = approved(other,s,'other@example.invalid')
    own = c.get('/api/service/me').json()
    assert own['status']=='trial' and own['plan_id']=='bisnis'
    assert 'warehouse' not in own['modules'] and 'orders' in own['modules']
    assert c.get('/api/admin/customers').status_code == 403
    assert c.patch('/api/admin/service-config',json={'trial_days':3}).status_code == 403
    uid = c.get('/api/auth/me').json()['id']
    assert c.patch('/api/admin/customers/'+uid,json={'overrides':{'warehouse':True}}).status_code == 403
    assert s.patch('/api/admin/customers/'+uid,json={'overrides':{'warehouse':True,'orders':False}}).status_code == 200
    assert 'warehouse' not in c.get('/api/service/me').json()['modules']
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
    assert s.patch('/api/admin/customers/'+uid,json={'plan_id':'pro','status':'active','ends_at':(now()+timedelta(days=30)).isoformat()}).status_code==200
    assert c.get('/api/service/me').json()['modules']==['home','orders']
    assert s.get('/api/admin/service-plans').status_code==200
    assert s.get('/api/admin/customers').status_code==200
    assert s.get('/api/service/me').status_code==403
    assert s.patch('/api/admin/customers/missing',json={'status':'suspended'}).status_code==404
    assert s.patch('/api/admin/customers/'+uid,json={'overrides':{'mcp':True}}).status_code==422
    assert s.patch('/api/admin/customers/'+uid,json={'status':'active'}).status_code==422
    with DB(env.db) as d:
        assert d.get(User,uid).trial_started_at==start
        assert d.scalar(select(AuditLog).where(AuditLog.operation=='customer_service_update')) is not None


def test_service_validation(env):
    from seller.service import start_trial

    s, a, pending = admin(), client(), client()
    approved(a,s)
    uid = a.get('/api/auth/me').json()['id']
    assert sign(pending,'pending@example.invalid').status_code == 201
    pending_id = next(x['id'] for x in s.get('/api/admin/customers').json() if x['email']=='pending@example.invalid')
    url = '/api/admin/customers/'+uid
    end = (now()+timedelta(days=20)).isoformat()
    assert s.patch('/api/admin/customers/'+pending_id,json={'status':'suspended'}).status_code == 409
    assert s.patch(url,json={'status':'active','ends_at':'2099-01-01T00:00:00'}).status_code == 422
    assert s.patch(url,json={'status':'cancelled','ends_at':end}).status_code == 422
    assert s.patch(url,json={'ends_at':end}).status_code == 422
    assert s.patch(url,json={'status':'trial','ends_at':end}).status_code == 422
    assert s.patch(url,json={'status':'trial','ends_at':(now()+timedelta(days=5)).isoformat()}).json()['service']['trial_ends_at'] is not None
    before = a.get('/api/service/me').json()
    with DB(env.db) as d:
        start_trial(d,d.get(User,uid))
        d.commit()
    assert a.get('/api/service/me').json() == before
    plan = {'name':'Restricted','modules':['home']}
    assert s.put('/api/admin/service-plans/INVALID',json=plan).status_code == 422
    assert s.put('/api/admin/service-plans/custom',json=plan).status_code == 200
    assert s.put('/api/admin/service-plans/custom',json={**plan,'name':'Updated','active':False}).json()['active'] is False
    assert s.patch(url,json={'plan_id':'custom'}).status_code == 422


def test_active_module_catalog_preserves_legacy_data(env):
    from seller.models import ServicePlan
    from seller.service import ACTIVE_MODULES, LEGACY_MODULES
    s,c=admin(),client()
    approved(c,s)
    uid=c.get('/api/auth/me').json()['id']
    legacy=list(LEGACY_MODULES)
    visible=['home','orders','products','automation']
    with DB(env.db) as d:
        for id in ('starter','bisnis','pro','vip'):
            d.get(ServicePlan,id).modules=visible+legacy
        u=d.get(User,uid)
        u.module_overrides={'warehouse':True,'inventory':False,'orders':True}
        d.commit()
    config=s.get('/api/admin/service-config').json()
    assert config['core_modules']+config['optional_modules']==list(ACTIVE_MODULES)
    plans=s.get('/api/admin/service-plans').json()
    for plan in plans:
        assert plan['modules']==visible
        if plan['id']=='vip':
            assert s.put('/api/admin/service-plans/vip',json={'name':plan['name'],'modules':plan['modules']}).status_code==409
            continue
        body={k:plan[k] for k in ('name','modules','active','staff_limit')}
        result=s.put('/api/admin/service-plans/'+plan['id'],json=body)
        assert result.status_code==200 and result.json()==plan
    for plan in c.get('/api/billing/catalog').json()['plans']:
        assert plan['modules']==visible
    own=c.get('/api/service/me').json()
    assert set(own['modules'])==set(visible) and own['overrides']=={'orders':True}
    assert c.get('/api/auth/me').json()['service']==own
    assert c.get('/api/billing/me').json()['service']==own
    assert next(x['service'] for x in s.get('/api/admin/customers').json() if x['id']==uid)==own
    result=s.patch('/api/admin/customers/'+uid,json={'overrides':{'products':False}})
    assert result.status_code==200 and result.json()['service']['overrides']=={'products':False}
    with DB(env.db) as d:
        for id in ('starter','bisnis','pro','vip'):
            assert d.get(ServicePlan,id).modules==visible+legacy
        assert d.get(User,uid).module_overrides=={'warehouse':True,'inventory':False,'products':False}
    # Existing VIP rules remain unchanged: full access and system-managed package.
    vip=s.patch('/api/admin/customers/'+uid,json={'plan_id':'vip'}).json()['service']
    assert vip['status']=='vip' and set(vip['modules'])==set(ACTIVE_MODULES) and vip['overrides']=={}
    assert s.put('/api/admin/service-plans/pro',json={'name':'Pro','modules':['home','bogus']}).status_code==422

def test_signup_trial_plan_selection(env):
    s=admin()
    for plan in ("starter","bisnis","pro"):
        c=client()
        email=plan+"@example.invalid"
        r=c.post("/api/auth/signup",json={"full_name":"Test User","account_label":plan,"easyboss_email":email,"easyboss_password":PW,"plan_id":plan})
        assert r.status_code==201
        assert s.post("/api/admin/requests/"+r.json()["id"]+"/approve").status_code==200
        assert login(c,email).status_code==200
        own=c.get("/api/service/me").json()
        assert own["plan_id"]==plan
        if plan=="pro":
            assert own["status"]=="expired" and own["trial_started_at"] is None and not own["modules"]
            assert c.post("/api/billing/invoices",json={"plan_id":"pro","duration_months":1}).status_code==201
        else:
            assert own["status"]=="trial"
            from datetime import datetime
            assert datetime.fromisoformat(own["trial_ends_at"])-datetime.fromisoformat(own["trial_started_at"])==timedelta(days=7)
    with DB(env.db) as d:
        from seller.service import effective_status
        u=d.scalar(select(User).where(User.email=="pro@example.invalid"))
        u.service_status="trial"
        assert effective_status(u)=="expired"


def test_plan_trial_migration(env):
    from importlib import import_module
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from seller.models import ServiceConfig, ServicePlan
    migration=import_module("migrations.versions.0023_plan_trial_policy")
    stamp=now()
    with DB(env.db) as d:
        for id,status,plan in (("trial-long","trial","bisnis"),("paid-long","active","pro"),("pro-long","trial","pro"),("short","trial","starter")):
            days=3 if id=="short" else 14
            d.add(User(id=id,email=id+"@example.invalid",role="account_admin",active=True,service_status=status,service_plan_id=plan,trial_started_at=stamp,trial_ends_at=stamp+timedelta(days=days),service_ends_at=stamp+timedelta(days=30 if status=="active" else days)))
        d.get(ServiceConfig,1).trial_days=14
        d.get(ServicePlan,"bisnis").modules=["home","reports","staff","collect_box","automation"]
        d.commit()
    with env.db.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
    with DB(env.db) as d:
        assert d.get(ServiceConfig,1).trial_days==7
        assert d.get(ServicePlan,"bisnis").modules==["home","automation"]
        for id,trial_days,service_days in (("trial-long",7,7),("paid-long",7,30),("pro-long",7,7),("short",3,3)):
            u=d.get(User,id)
            assert u.trial_ends_at-u.trial_started_at==timedelta(days=trial_days)
            assert u.service_ends_at-u.trial_started_at==timedelta(days=service_days)
        assert d.get(User,"pro-long").service_status=="expired"
