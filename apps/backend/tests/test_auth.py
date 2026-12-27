import os
from types import SimpleNamespace
import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session as DB
from seller.main import app
from seller.auth import (configure, authorize, require_permission, password_hash, password_matches, COOKIE, bootstrap)
from seller.crypto import SecretBox
from seller.models import AccountRequest, User, EasyBossAccount, AuditLog, DashboardSession, Session
from seller.real_login import RealLoginBroker, LoginProblem, allowed_url
from seller.easyboss import AccountContext, IdentityMismatch, IDENTITY, ORIGIN
from test_foundation import db, cookies

PW = "synthetic-only-123"
class Form:
    def __init__(self): self.calls = []
    def authenticate(self, email, password):
        self.calls.append(email)
        if password != PW:
            raise LoginProblem("login_rejected")
        return cookies(email.replace("@", "-at-"))

@pytest.fixture
def env(db, monkeypatch):
    monkeypatch.setenv("SUPER_ADMIN_EMAIL", "super@example.invalid")
    monkeypatch.setenv("SUPER_ADMIN_PASSWORD", PW)
    monkeypatch.delenv("SUPER_ADMIN_PASSWORD_HASH", raising=False)
    form = Form()
    def handler(req):
        assert req.method == "POST" and str(req.url) == ORIGIN + IDENTITY
        assert req.content == b"" and req.headers["x-requested-with"] == "XMLHttpRequest"
        email = req.headers["cookie"].split("=",1)[1].replace("-at-", "@")
        return httpx.Response(200,json={"result":"success","accountInfo":{"accountId":email,"email":email}})
    box = SecretBox(os.urandom(32))
    broker = RealLoginBroker(box, form_adapter=form, transport=httpx.MockTransport(handler))
    configure(app, db, box, broker)
    yield SimpleNamespace(db=db, box=box, broker=broker, form=form)
    for attr in ("engine","box","broker"):
        delattr(app.state,attr)

def client():
    return TestClient(app, base_url="https://seller.ampelkuning.com")

def sign(c, email="a@example.invalid", pw=PW, label="First"):
    return c.post("/api/auth/signup",json={"full_name":"Test User","whatsapp":"123","account_label":label,
                                          "easyboss_email":email,"easyboss_password":pw,"note":"test"})

def login(c, email, pw=PW):
    return c.post("/api/auth/login",json={"email":email,"password":pw})

def admin():
    c=client()
    assert login(c,"super@example.invalid").status_code==200
    return c

def approved(c, superuser, email="a@example.invalid"):
    r=sign(c,email)
    assert r.status_code==201, r.text
    r=superuser.post("/api/admin/requests/"+r.json()["id"]+"/approve")
    assert r.status_code==200,r.text
    assert login(c,email).status_code==200
    return r.json()["account_id"]

def paid_pro(c, superuser):
    from datetime import timedelta
    from seller.models import now
    uid=c.get("/api/auth/me").json()["id"]
    assert superuser.patch("/api/admin/customers/"+uid,json={"plan_id":"pro","status":"active","ends_at":(now()+timedelta(days=30)).isoformat()}).status_code==200

def test_auth_approval(env):
    c=client()
    assert c.get("/api/auth/me").status_code==401
    r=sign(c)
    assert r.status_code==201 and r.json()["status"]=="pending"
    rid=r.json()["id"]
    assert PW not in r.text
    assert sign(c).status_code==409
    assert login(c,"a@example.invalid").status_code==401
    assert not env.form.calls
    with DB(env.db) as d:
        req=d.get(AccountRequest,rid)
        assert not d.get(User,req.requester_id).active
        assert env.box.open(req.credential_ciphertext,purpose="request",account_id=rid)["password"]==PW
    s=admin()
    assert len(s.get("/api/admin/requests?status=pending").json())==1
    r=s.post(f"/api/admin/requests/{rid}/approve")
    assert r.status_code==200,r.text
    aid=r.json()["account_id"]
    assert s.post(f"/api/admin/requests/{rid}/approve").status_code==409
    with DB(env.db) as d:
        req=d.get(AccountRequest,rid)
        a=d.get(EasyBossAccount,aid)
        assert req.status=="approved" and req.credential_ciphertext is None and d.get(User,req.requester_id).active
        assert a.cookie_ciphertext==d.get(Session,aid).cookie_ciphertext
        assert PW not in a.credential_ciphertext
    assert login(c,"a@example.invalid","wrong").status_code==422
    r=login(c,"a@example.invalid")
    assert r.status_code==200 and all(x in r.headers["set-cookie"].lower() for x in ("secure","httponly","samesite=strict"))
    assert c.get("/api/auth/me").json()["accounts"][0]["id"]==aid
    assert len(env.form.calls)==2  # approval and wrong password only; valid login reuses verified cookie
    assert c.post("/api/auth/logout").status_code==200
    assert c.get("/api/auth/me").status_code==401
    assert s.get("/api/admin/users").status_code==200
    assert s.get("/api/admin/accounts").status_code==200
    assert any(a["outcome"]=="approved" for a in s.get("/api/admin/audit-logs").json())

def test_failure_reject(env):
    c=client(); s=admin()
    rid=sign(c,pw="wrong").json()["id"]
    r=s.post(f"/api/admin/requests/{rid}/approve")
    assert r.status_code==422 and "ditolak" in r.json()["detail"]
    with DB(env.db) as d:
        req=d.get(AccountRequest,rid)
        assert req.status=="pending" and req.credential_ciphertext and not d.get(User,req.requester_id).active
        assert not list(d.scalars(select(EasyBossAccount)))
    assert s.post(f"/api/admin/requests/{rid}/reject",json={"reason":"invalid"}).json()["status"]=="rejected"
    with DB(env.db) as d:
        assert d.get(AccountRequest,rid).credential_ciphertext is None
        assert {a.outcome for a in d.scalars(select(AuditLog).where(AuditLog.request_id==rid))}=={"pending","failed","rejected"}
    assert s.post(f"/api/admin/requests/{rid}/reject",json={}).status_code==409
    assert s.post("/api/admin/requests/missing/approve").status_code==404
    assert login(c,"a@example.invalid").status_code==401

def test_accounts_and_staff(env):
    a,b,s=client(),client(),admin()
    aid=approved(a,s); bid=approved(b,s,"b@example.invalid")
    paid_pro(a,s); paid_pro(b,s)
    payload={"account_label":"Second","easyboss_email":"a2@example.invalid","easyboss_password":PW}
    r=a.post("/api/accounts/requests",json=payload)
    assert r.status_code==201,r.text
    assert a.post("/api/accounts/requests",json=payload).status_code==409
    a2=s.post("/api/admin/requests/"+r.json()["id"]+"/approve").json()["account_id"]
    assert {x["id"] for x in a.get("/api/auth/me").json()["accounts"]}=={aid,a2}
    assert login(a,"a2@example.invalid").status_code==200
    for path in ("requests","users","accounts","audit-logs"):
        assert a.get("/api/admin/"+path).status_code==403
    assert a.patch(f"/api/admin/accounts/{aid}",json={"active":False}).status_code==403
    assert a.post("/api/admin/requests/missing/approve").status_code==403
    assert a.post("/api/admin/requests/missing/reject",json={}).status_code==403
    p={"full_name":"Staff","email":"staff@example.invalid","password":PW,"easyboss_account_ids":[bid],
       "store_ids":["store-1"],"permissions":{"orders":["read","write"],"home":["read"]}}
    assert a.post("/api/staff",json=p).status_code==403
    p["easyboss_account_ids"]=[aid,a2]
    r=a.post("/api/staff",json=p)
    assert r.status_code==201,r.text
    sid=r.json()["id"]
    assert a.post("/api/staff",json=p).status_code==409
    assert b.get("/api/staff").json()==[]
    assert b.get("/api/staff/"+sid).status_code==404
    assert b.patch("/api/staff/"+sid,json={"active":False}).status_code==404
    assert b.delete("/api/staff/"+sid).status_code==404
    assert b.post("/api/staff/"+sid+"/reset-password",json={"password":PW}).status_code==404
    assert a.get("/api/staff/"+sid).status_code==200
    assert len(a.get("/api/staff").json())==1
    assert len(s.get("/api/staff").json())==1
    st=client()
    assert login(st,p["email"],"wrong").status_code==401
    assert login(st,p["email"]).status_code==200
    assert st.get("/api/staff").status_code==403 and st.get("/api/admin/accounts").status_code==403
    assert st.post("/api/accounts/requests",json=payload).status_code==403
    assert st.get("/api/auth/me").json()["accounts"][0]["store_ids"]==["store-1"]
    customer = a.get("/api/auth/me").json()["id"]
    service = "/api/admin/customers/" + customer
    assert s.patch(service,json={"overrides":{"orders":False,"stores":False}}).status_code==200
    assert a.post("/api/accounts/requests",json=payload).status_code==403
    assert a.post("/api/staff",json={**p,"email":"limited@example.invalid"}).status_code==403
    assert s.patch(service,json={"overrides":{"orders":False,"home":False,"activity":False}}).status_code==200
    assert st.get("/api/auth/me").json()["accounts"]==[]
    assert st.get("/api/activity/changes").status_code==403
    assert s.patch(service,json={"overrides":{}}).status_code==200
    with DB(env.db) as d:
        u=d.get(User,sid)
        assert authorize(d,u,aid,"orders","read","store-1").id==aid
        for args in [(bid,"orders","read","store-1"),(aid,"products","read","store-1"),
                     (aid,"orders","read","store-2"),(aid,"orders","read",None),(aid,"orders","write","store-1")]:
            with pytest.raises(HTTPException): authorize(d,u,*args)
    assert s.patch(f"/api/admin/accounts/{aid}",json={"write_enabled":True}).status_code==200
    with DB(env.db) as d:
        assert authorize(d,d.get(User,sid),aid,"orders","write","store-1").id==aid
        assert require_permission("orders") is not None
    assert s.patch(f"/api/admin/accounts/{aid}",json={"active":False}).status_code==200
    assert aid not in {x["id"] for x in st.get("/api/auth/me").json()["accounts"]}
    assert s.patch(f"/api/admin/accounts/{aid}",json={"active":True,"read_enabled":False}).status_code==200
    assert s.patch("/api/admin/accounts/missing",json={"active":True}).status_code==404
    grants={"easyboss_account_ids":[bid],"permissions":{"reports":["read"]}}
    assert a.patch(f"/api/staff/{sid}",json={"grants":grants}).status_code==403
    grants["easyboss_account_ids"]=[a2]
    assert a.patch(f"/api/staff/{sid}",json={"grants":grants,"full_name":"Updated"}).status_code==200
    assert a.post(f"/api/staff/{sid}/reset-password",json={"password":PW+"2"}).status_code==200
    assert st.get("/api/auth/me").status_code==401
    assert login(st,p["email"],PW+"2").status_code==200
    assert a.patch(f"/api/staff/{sid}",json={"active":False}).status_code==200
    assert st.get("/api/auth/me").status_code==401
    assert a.delete(f"/api/staff/{sid}").status_code==200
    assert login(st,p["email"],PW+"2").status_code==401

def test_validation_and_bootstrap(env,monkeypatch):
    c=client()
    assert sign(c,"bad-email").status_code==422
    assert c.post("/api/auth/signup",json={"easyboss_password":PW}).json()=={"detail":"Data permintaan tidak valid."}
    assert c.post("/api/auth/login",json={"email":"super@example.invalid","password":PW},headers={"origin":"https://evil.invalid"}).status_code==403
    assert login(c,"super@example.invalid").headers["cache-control"]=="no-store"
    assert not password_matches(PW,"invalid")
    assert password_matches(PW,password_hash(PW))
    bootstrap(env.db)
    monkeypatch.setenv("SUPER_ADMIN_PASSWORD_HASH","invalid")
    with pytest.raises(RuntimeError): bootstrap(env.db)
    monkeypatch.delenv("SUPER_ADMIN_PASSWORD")
    with pytest.raises(RuntimeError): bootstrap(env.db)
    monkeypatch.setenv("SUPER_ADMIN_PASSWORD_HASH","wrong$"+"00"*16+"$"+"00"*64)
    with pytest.raises(RuntimeError): bootstrap(env.db)
    monkeypatch.setenv("SUPER_ADMIN_PASSWORD_HASH",password_hash(PW))
    monkeypatch.setenv("SUPER_ADMIN_EMAIL","second@example.invalid")
    bootstrap(env.db)
    assert login(c,"second@example.invalid").status_code==200

def test_contract(env):
    context=AccountContext("a","a@example.invalid","a@example.invalid")
    cred=env.broker.seal_credentials("a","a@example.invalid",PW)
    identity, enc=env.broker.verify_easyboss_login(context,credential_ciphertext=cred)
    assert identity.source=="form"
    assert env.broker.verify_easyboss_login(context,cookie_ciphertext=enc)[0].source=="cookie"
    assert len(env.form.calls)==1
    assert env.broker.verify_easyboss_login(context,cookie_ciphertext=enc,credential_ciphertext=cred,require_fresh_password=True)[0].source=="form"
    assert len(env.form.calls)==2
    assert allowed_url(ORIGIN+"/account/login.html")
    assert not allowed_url("https://easyboss.com.evil.invalid")
    for data, error in [({"result":"success"},IdentityMismatch),({"result":"failure"},LoginProblem),({"code":429},LoginProblem)]:
        broker=RealLoginBroker(env.box,form_adapter=env.form,transport=httpx.MockTransport(lambda req:httpx.Response(200,json=data)))
        with pytest.raises(error): broker.verify_easyboss_login(context,cookie_ciphertext=enc,credential_ciphertext=cred)
    broker=RealLoginBroker(env.box,form_adapter=env.form,transport=httpx.MockTransport(lambda req:httpx.Response(200,json={"result":"not-login"} if "stale" in req.headers["cookie"] else {"result":"success","accountId":"a@example.invalid","email":"a@example.invalid"})))
    assert broker.verify_easyboss_login(context,cookie_ciphertext=broker.seal_cookies("a",cookies("stale")),credential_ciphertext=cred)[0].source=="form"

@pytest.mark.parametrize("payload",[
    {"result":"fail","code":50001},
    {"result":"fail","code":"50001"},
    {"result":"fail","reason":"账号登录失效，请重新登录"},
])
def test_identity_relogin_expiry_payload(env,payload):
    context=AccountContext("a","a@example.invalid","a@example.invalid")
    b=RealLoginBroker(env.box,form_adapter=env.form,transport=httpx.MockTransport(
        lambda req:httpx.Response(200,json=payload if "stale" in req.headers["cookie"] else
            {"result":"success","accountId":"a@example.invalid"})))
    stale=b.seal_cookies("a",cookies("stale"))
    credential=b.seal_credentials("a","a@example.invalid",PW)
    identity, encrypted=b.verify_easyboss_login(context,cookie_ciphertext=stale,credential_ciphertext=credential)
    assert identity.source=="form" and encrypted!=stale
    assert env.form.calls==["a@example.invalid"]

def test_edge_cases(env, monkeypatch):
    from seller.models import StaffScope
    from seller.auth import db_dep
    c,s,b=client(),admin(),client()
    aid=approved(c,s); bid=approved(b,s,"b@example.invalid")
    paid_pro(c,s); paid_pro(b,s)
    assert s.get("/api/auth/me").status_code==200
    assert not password_matches(PW,"wrong$"+"0"*32+"$"+"0"*128)
    for k in ("SUPER_ADMIN_EMAIL","SUPER_ADMIN_PASSWORD","SUPER_ADMIN_PASSWORD_HASH"):
        monkeypatch.delenv(k,raising=False)
    bootstrap(env.db)
    monkeypatch.setenv("SUPER_ADMIN_EMAIL","a@example.invalid")
    monkeypatch.setenv("SUPER_ADMIN_PASSWORD",PW)
    with pytest.raises(RuntimeError): bootstrap(env.db)
    assert c.post("/api/accounts/requests",json={"account_label":"Other","easyboss_email":"b@example.invalid","easyboss_password":PW}).status_code==409
    # Owner-scoped duplicate alias causes DB uniqueness conflict; existing account remains intact.
    r=c.post("/api/accounts/requests",json={"account_label":"First","easyboss_email":"dup@example.invalid","easyboss_password":PW})
    assert s.post("/api/admin/requests/"+r.json()["id"]+"/approve").status_code==409
    # Reject without body is supported.
    assert s.post("/api/admin/requests/"+r.json()["id"]+"/reject").status_code==200
    r=c.post("/api/accounts/requests",json={"account_label":"Other","easyboss_email":"other@example.invalid","easyboss_password":PW})
    rid=r.json()["id"]
    with DB(env.db) as d:
        req=d.get(AccountRequest,rid)
        req.credential_ciphertext=env.box.seal({"email":"bad@example.invalid","password":PW},purpose="request",account_id=rid)
        d.commit()
    assert s.post("/api/admin/requests/"+rid+"/approve").status_code==422
    with DB(env.db) as d:
        u=d.scalar(select(User).where(User.email=="a@example.invalid"))
        u.active=False
        d.commit()
    assert c.get("/api/auth/me").status_code==401
    assert s.post("/api/admin/requests/"+rid+"/approve").status_code==409
    with DB(env.db) as d:
        u=d.scalar(select(User).where(User.email=="a@example.invalid"))
        u.active=True
        a=d.get(EasyBossAccount,aid)
        a.state="quarantined"
        d.commit()
    assert login(c,"a@example.invalid").status_code==401
    assert s.patch(f"/api/admin/accounts/{aid}",json={"active":True}).status_code==409
    with DB(env.db) as d:
        a=d.get(EasyBossAccount,aid)
        a.state="active"
        d.commit()
    assert login(c,"a@example.invalid").status_code==200
    p={"full_name":"Staff","email":"st@example.invalid","password":PW,"easyboss_account_ids":[aid],"permissions":{"home":["read"]}}
    st=c.post("/api/staff",json=p).json()
    sid=st["id"]
    with DB(env.db) as d:
        u=d.get(User,sid)
        admin_user=d.get(User,d.get(EasyBossAccount,aid).owner_id)
        assert authorize(d,admin_user,aid,"home").id==aid
        assert require_permission("home")(aid,None,d,admin_user).id==aid
        with pytest.raises(HTTPException): authorize(d,u,"missing","home")
        d.add(StaffScope(user_id=sid,account_id=bid,menus={"home":["read"]}))
        d.commit()
    assert c.get("/api/staff/"+sid).status_code==403
    assert c.get("/api/staff").json()==[]
    assert s.get("/api/staff/"+sid).status_code==200
    assert s.delete("/api/staff/"+sid).status_code==200
    assert s.patch("/api/staff/"+sid,json={"active":True}).status_code==409
    assert s.post("/api/staff/"+sid+"/reset-password",json={"password":PW}).status_code==200
    # Deleted staff has no grants until explicitly regranted.
    assert s.patch("/api/staff/"+sid,json={"active":True}).status_code==200
    # Identity mismatch and duplicate upstream ID fail closed.
    old=app.state.broker
    r=b.post("/api/accounts/requests",json={"account_label":"Collision","easyboss_email":"collision@example.invalid","easyboss_password":PW})
    rid=r.json()["id"]
    bad=RealLoginBroker(env.box,form_adapter=env.form,transport=httpx.MockTransport(lambda req:httpx.Response(200,json={"result":"success","email":"collision@example.invalid"})))
    app.state.broker=bad
    assert s.post("/api/admin/requests/"+rid+"/approve").status_code==422
    app.state.broker=RealLoginBroker(env.box,form_adapter=env.form,transport=httpx.MockTransport(lambda req:httpx.Response(200,json={"result":"success","accountId":"b@example.invalid","email":"collision@example.invalid"})))
    assert s.post("/api/admin/requests/"+rid+"/approve").status_code==409
    app.state.broker=old

def test_unconfigured_lifespan(monkeypatch):
    for k in ("DATABASE_URL","SECRET_ENCRYPTION_KEY"):
        monkeypatch.delenv(k,raising=False)
    with client() as c:
        assert c.get("/health").status_code==200
        assert c.get("/api/auth/me").status_code==503

def test_configured_lifespan(env,monkeypatch):
    import base64
    monkeypatch.setenv("SECRET_ENCRYPTION_KEY",base64.b64encode(os.urandom(32)).decode())
    with client() as c:
        assert c.get("/health").status_code==200
        assert login(c,"super@example.invalid").status_code==200
    app.state.engine.dispose()

@pytest.mark.parametrize("status,body,expected",[
    (429,{},LoginProblem),(401,{},None),(500,{},LoginProblem),
    (200,[],LoginProblem),(200,{"result":"success","accountInfo":[]},IdentityMismatch),
    (200,"x"*(2*1024*1024+1),LoginProblem),(200,"not-json",LoginProblem)])
def test_contract_errors(env,status,body,expected):
    from seller.easyboss import SessionExpired
    context=AccountContext("a","a@example.invalid")
    count=[]
    def handler(req):
        count.append(1)
        return httpx.Response(status,text=body) if isinstance(body,str) else httpx.Response(status,json=body)
    b=RealLoginBroker(env.box,form_adapter=env.form,transport=httpx.MockTransport(handler))
    enc=b.seal_cookies("a",cookies())
    with pytest.raises(expected or SessionExpired):
        b.verify_easyboss_login(context,cookie_ciphertext=enc)
    if status==429:
        with pytest.raises(LoginProblem): b.verify_easyboss_login(context,cookie_ciphertext=enc)
        assert len(count)==1

@pytest.mark.parametrize("mode",["success","otp","captcha","verification","rate","rejected","timeout","bad-origin","initial-bad-origin","changed","network"])
def test_browser_contract(monkeypatch,mode):
    from seller.real_login import BrowserForm
    import playwright.sync_api
    class Locator:
        def __init__(self,selector): self.selector=selector; self.first=self
        def click(self, **kw):
            assert self.selector==".login-btn:visible"
            assert kw=={"timeout":3000,"no_wait_after":True}
        def is_visible(self):
            return (mode=="otp" and self.selector=="#login-address-verify-dialog"
                    or mode=="verification" and self.selector=="#login-validate-dialog"
                    or mode=="captcha" and "aliyunCaptcha" in self.selector
                    or mode=="rate" and "tooManyRequest" in self.selector
                    or mode=="rejected" and "incorrect password" in self.selector)
    class Page:
        url=ORIGIN+"/account/login.html"
        def goto(self,url,**kw):
            assert url==ORIGIN+"/account/login.html"
            assert kw["timeout"]==8000
            if mode=="network": raise RuntimeError("synthetic network failure")
            if mode=="initial-bad-origin": self.url="https://evil.invalid/home"
        def fill(self,selector,value,**kw):
            assert kw["timeout"]==3000
            assert selector in ("#mobile-form-input, #login-name-input","#password-form-input")
            if mode=="changed": raise RuntimeError("synthetic selector failure")
        def locator(self,selector): return Locator(selector)
        def wait_for_timeout(self,ms):
            assert ms==250
            if mode=="success": self.url=ORIGIN+"/home"
            if mode=="bad-origin": self.url="https://evil.invalid/home"
    class Context:
        def route(self,pattern,callback):
            for url in (ORIGIN,"https://evil.invalid"):
                callback(SimpleNamespace(request=SimpleNamespace(url=url),continue_=lambda:None,abort=lambda:None))
        def new_page(self): return Page()
        def cookies(self,url):
            return cookies()+[{"name":"other","value":"x","domain":"evil.invalid","path":"/"}]
    closed=[]
    class Browser:
        def new_context(self,**kwargs):
            assert kwargs["locale"]=="id-ID"
            return Context()
        def close(self): closed.append(True)
    class PWContext:
        def __enter__(self): return SimpleNamespace(chromium=SimpleNamespace(launch=lambda **kwargs:Browser()))
        def __exit__(self,*args): pass
    monkeypatch.setattr(playwright.sync_api,"sync_playwright",lambda:PWContext())
    if mode=="success": assert BrowserForm().authenticate("a@example.invalid",PW)==cookies()
    else:
        with pytest.raises(LoginProblem) as e: BrowserForm().authenticate("a@example.invalid",PW)
        assert e.value.code=={"otp":"otp_required","captcha":"captcha_required","verification":"verification_code_required",
            "rate":"rate_limited","rejected":"login_rejected","timeout":"source_unavailable",
            "bad-origin":"form_changed","initial-bad-origin":"form_changed","changed":"form_changed","network":"source_unavailable"}[mode]
    assert closed

def test_dashboard_cache_expiry_and_corrupt_credential(env):
    from datetime import timedelta
    from seller.models import now
    c,s=client(),admin()
    aid=approved(c,s)
    assert len(env.form.calls)==1
    with DB(env.db) as d:
        row=d.get(Session,aid)
        row.expires_at=now()-timedelta(seconds=1)
        d.commit()
    assert login(c,"a@example.invalid").status_code==200
    assert len(env.form.calls)==2
    with DB(env.db) as d:
        a=d.get(EasyBossAccount,aid)
        row=d.get(Session,aid)
        assert row.expires_at is None
        a.credential_ciphertext="invalid"
        d.commit()
    assert login(client(),"a@example.invalid").status_code==422
    assert len(env.form.calls)==2


def test_dashboard_cached_cookie_rejected_upstream(env, monkeypatch):
    c,s=client(),admin()
    aid=approved(c,s)
    original=env.broker._identity
    from seller.easyboss import SessionExpired
    def identity(context, jar, source):
        if source=="cookie":
            raise SessionExpired("synthetic expiry")
        return original(context,jar,source)
    monkeypatch.setattr(env.broker,"_identity",identity)
    assert login(c,"a@example.invalid").status_code==200
    assert len(env.form.calls)==2
    with DB(env.db) as d:
        assert d.get(Session,aid).cookie_ciphertext==d.get(EasyBossAccount,aid).cookie_ciphertext


@pytest.mark.parametrize("changed",["revoked","credential","session","owner_inactive"])
def test_dashboard_no_transaction_during_verify_and_revalidates(env,monkeypatch,changed):
    from fastapi import Response
    from seller import auth
    c,s=client(),admin()
    aid=approved(c,s)
    original=auth.verify
    with DB(env.db) as d:
        def verify(*args,**kwargs):
            assert not d.in_transaction()
            result=original(*args,**kwargs)
            with DB(env.db) as other:
                a=other.get(EasyBossAccount,aid)
                if changed=="revoked":
                    a.state="revoked"
                elif changed=="credential":
                    a.credential_ciphertext=env.broker.seal_credentials(aid,a.login_email,PW+"changed")
                elif changed=="session":
                    other.get(Session,aid).cookie_ciphertext=env.broker.seal_cookies(aid,cookies("new"))
                else:
                    other.get(User,a.owner_id).active=False
                other.commit()
            return result
        monkeypatch.setattr(auth,"verify",verify)
        request=SimpleNamespace(app=app,cookies={})
        response=Response()
        with pytest.raises(HTTPException) as exc:
            auth.login(auth.Login(email="a@example.invalid",password=PW),request,response,d)
        assert exc.value.status_code==409
        assert "set-cookie" not in response.headers


def test_dashboard_broker_busy_is_bounded(env):
    c,s=client(),admin()
    aid=approved(c,s)
    with env.broker._locked(aid):
        response=login(client(),"a@example.invalid")
    assert response.status_code==422
    assert len(env.form.calls)==1


def test_super_admin_easyboss_login(env):
    s=admin()
    assert s.post("/api/accounts/requests",json={"account_label":"Reserved","easyboss_email":"super@example.invalid","easyboss_password":PW}).status_code==409
    ids=[]
    for email in ("super-eb@example.invalid", "other-eb@example.invalid"):
        r=s.post("/api/accounts/requests",json={"account_label":email,"easyboss_email":email,"easyboss_password":PW})
        assert r.status_code==201
        r=s.post("/api/admin/requests/"+r.json()["id"]+"/approve")
        assert r.status_code==200,r.text
        ids.append(r.json()["account_id"])
    other=client()
    assert login(other,"super-eb@example.invalid","wrong").status_code==422
    result=login(other,"super-eb@example.invalid").json()
    assert result["role"]=="account_admin" and result["email"]=="super-eb@example.invalid"
    me=other.get("/api/auth/me").json()
    assert [a["id"] for a in me["accounts"]]==[ids[0]]
    assert not me["can_review_requests"]
    for endpoint in ("accounts","users","requests","audit-logs"):
        assert other.get("/api/admin/"+endpoint).status_code==403
    assert other.patch("/api/admin/accounts/"+ids[0],json={"write_enabled":True}).status_code==403
    with DB(env.db) as d:
        u=d.scalar(select(User).where(User.email==result["email"]))
        assert d.get(EasyBossAccount,ids[0]).owner_id==u.id
        with pytest.raises(HTTPException) as exc:
            authorize(d,u,ids[1],"home","read")
        assert exc.value.status_code==403
        # A legacy/unmigrated mapping must fail closed, even with correct EasyBoss credentials.
        d.get(EasyBossAccount,ids[0]).owner_id=d.scalar(select(User.id).where(User.role=="super_admin"))
        d.commit()
    assert login(client(),"super-eb@example.invalid").status_code==401
    assert login(client(),"super@example.invalid").json()["role"]=="super_admin"
    assert len(s.get("/api/auth/me").json()["accounts"])==2


def test_legacy_super_admin_alias_fails_closed(env):
    with DB(env.db) as d:
        u=d.scalar(select(User).where(User.role=="super_admin"))
        d.add(EasyBossAccount(id="legacy",owner_id=u.id,alias="Legacy",login_email="legacy@example.invalid",upstream_id="legacy",credential_ciphertext=env.broker.seal_credentials("legacy","legacy@example.invalid",PW),state="active"))
        d.commit()
    assert login(client(),"legacy@example.invalid").status_code==401
    assert not env.form.calls


def test_identity_accepts_registered_email_different_from_login_identifier(env):
    """Live getAccountInfo returns top-level accountId and the registered email, which may differ
    from the login identifier; a fresh login plus stable accountId is the identity proof."""
    payload = {"result": "success", "accountId": "12345678", "email": "registered@example.invalid", "accountName": "x"}
    b = RealLoginBroker(env.box, form_adapter=env.form, transport=httpx.MockTransport(lambda req: httpx.Response(200, json=payload)))
    cred = b.seal_credentials("a", "login-name@example.invalid", PW)
    ident, _ = b.verify_easyboss_login(AccountContext("a", "login-name@example.invalid"), credential_ciphertext=cred, require_fresh_password=True)
    assert ident.upstream_id == "12345678" and ident.source == "form"
    with pytest.raises(IdentityMismatch):
        b.verify_easyboss_login(AccountContext("a", "login-name@example.invalid", "999"), credential_ciphertext=cred, require_fresh_password=True)


def test_migrate_super_admin_identity(env):
    from pathlib import Path
    from alembic import command
    from alembic.config import Config
    cfg=Config(str(Path(__file__).parents[1]/"alembic.ini"))
    s=admin()
    command.downgrade(cfg,"0007_audit_context")
    with DB(env.db) as d:
        owner_id=d.scalar(select(User.id).where(User.role=="super_admin"))
        d.add(EasyBossAccount(id="legacy-migrate",owner_id=owner_id,alias="Legacy",login_email="legacy-migrate@example.invalid",upstream_id="legacy-migrate@example.invalid",credential_ciphertext=env.broker.seal_credentials("legacy-migrate","legacy-migrate@example.invalid",PW),state="active",write_enabled=True))
        d.commit()
    command.upgrade(cfg,"head")
    assert s.get("/api/auth/me").status_code==401
    with DB(env.db) as d:
        a=d.get(EasyBossAccount,"legacy-migrate")
        u=d.get(User,a.owner_id)
        assert u.role=="account_admin" and u.email==a.login_email and a.write_enabled
    c=client()
    assert login(c,"legacy-migrate@example.invalid").json()["role"]=="account_admin"
    assert c.get("/api/admin/users").status_code==403
    assert login(s,"super@example.invalid").json()["role"]=="super_admin"


def test_legacy_pending_super_email_is_rejected(env):
    s=admin()
    r=s.post("/api/accounts/requests",json={"account_label":"Old","easyboss_email":"legacy-pending@example.invalid","easyboss_password":PW})
    rid=r.json()["id"]
    with DB(env.db) as d:
        req=d.get(AccountRequest,rid)
        req.login_email="super@example.invalid"
        req.credential_ciphertext=env.box.seal({"email":req.login_email,"password":PW},purpose="request",account_id=rid)
        d.commit()
    assert s.post("/api/admin/requests/"+rid+"/approve").status_code==409
