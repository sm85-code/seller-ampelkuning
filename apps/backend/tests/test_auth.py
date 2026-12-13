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
    assert len(env.form.calls)==2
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

@pytest.mark.parametrize("mode",["success","otp","captcha","verification","timeout","bad-origin","changed","network","rejected","rate"])
def test_browser_contract(monkeypatch,mode):
    from seller.real_login import BrowserForm
    import playwright.sync_api
    class Locator:
        def __init__(self,selector): self.selector=selector; self.first=self
        def click(self): assert self.selector==".login-btn:visible"
        def is_visible(self):
            return (mode=="otp" and self.selector=="#login-address-verify-dialog"
                    or mode=="verification" and self.selector=="#login-validate-dialog"
                    or mode=="captcha" and "aliyunCaptcha" in self.selector
                    or mode in ("rejected","rate") and self.selector=="#toast.toast-active")
        def inner_text(self,**kwargs): return "tooManyRequest" if mode=="rate" else "Invalid password"
    class Page:
        url=ORIGIN+"/account/login.html"
        def set_default_timeout(self,ms): assert ms==3000
        def goto(self,url,**kw):
            assert url==ORIGIN+"/account/login.html"
            if mode=="network": raise RuntimeError("synthetic network failure")
        def fill(self,selector,value):
            assert selector in ("#mobile-form-input","#password-form-input")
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
            "timeout":"source_unavailable","rejected":"login_rejected","rate":"rate_limited","bad-origin":"form_changed","changed":"form_changed","network":"source_unavailable"}[mode]
    assert closed

def test_super_admin_easyboss_login(env):
    # Bootstrap remains independent until a separately approved EasyBoss identity is linked.
    s=admin()
    r=s.post("/api/accounts/requests",json={"account_label":"Own EasyBoss","easyboss_email":"super-eb@example.invalid","easyboss_password":PW})
    assert r.status_code==201
    r=s.post("/api/admin/requests/"+r.json()["id"]+"/approve")
    assert r.status_code==200,r.text
    other=client()
    assert login(other,"super-eb@example.invalid","wrong").status_code==422
    assert login(other,"super-eb@example.invalid").json()["role"]=="super_admin"
    assert other.get("/api/admin/accounts").status_code==200
    assert login(client(),"super@example.invalid").json()["role"]=="super_admin"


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


def test_dashboard_login_reuses_only_matching_credential(env, monkeypatch):
    c,s=client(),admin()
    aid=approved(c,s)
    assert len(env.form.calls)==1
    with DB(env.db) as d:
        original=d.get(EasyBossAccount,aid).credential_ciphertext
    assert login(c,"a@example.invalid").status_code==200
    assert len(env.form.calls)==1
    with DB(env.db) as d:
        assert d.get(EasyBossAccount,aid).credential_ciphertext==original
    assert login(c,"a@example.invalid","incorrect").status_code==422
    assert len(env.form.calls)==2

@pytest.mark.parametrize("variant",["missing","expired","corrupt","malformed","upstream_expired"])
def test_dashboard_login_falls_back_to_fresh_form(env,variant):
    from datetime import timedelta
    from seller.models import now
    c,s=client(),admin()
    aid=approved(c,s)
    with DB(env.db) as d:
        a=d.get(EasyBossAccount,aid)
        session=d.get(Session,aid)
        if variant=="missing": d.delete(session)
        elif variant=="expired": session.expires_at=now()-timedelta(seconds=1)
        elif variant=="corrupt": a.credential_ciphertext="invalid"
        elif variant=="malformed": a.credential_ciphertext=env.box.seal([],purpose="credential",account_id=aid)
        else: session.cookie_ciphertext=env.broker.seal_cookies(aid,cookies("stale"))
        d.commit()
    if variant=="upstream_expired":
        handler=env.broker._transport.handler
        env.broker._transport=httpx.MockTransport(lambda req: httpx.Response(200,json={"code":50001})
            if "stale" in req.headers.get("cookie","") else handler(req))
    assert login(c,"a@example.invalid").status_code==200
    assert len(env.form.calls)==2
    with DB(env.db) as d:
        assert d.get(Session,aid) is not None

@pytest.mark.parametrize("change",["none","account","user","session"])
def test_dashboard_login_releases_transaction_and_rechecks_state(env,monkeypatch,change):
    from sqlalchemy import event
    c,s=client(),admin()
    aid=approved(c,s)
    checked=[]
    original=env.form.authenticate
    def check(email,password):
        # The external login must not hold a connection or row lock. A concurrent
        # update must complete and prevent stale results from restoring access.
        assert env.db.pool.checkedout()==0
        with DB(env.db) as d:
            a=d.get(EasyBossAccount,aid)
            if change=="account": a.state="revoked"
            elif change=="user": d.get(User,a.owner_id).active=False
            elif change=="session": d.get(Session,aid).cookie_ciphertext=env.broker.seal_cookies(aid,cookies("newer"))
            d.commit()
        checked.append(True)
        return original(email,password)
    with DB(env.db) as d:
        d.delete(d.get(Session,aid)) if change=="none" else None
        if change!="none":
            # Force the browser branch without altering the session under test.
            a=d.get(EasyBossAccount,aid)
            a.credential_ciphertext=env.broker.seal_credentials(aid,a.login_email,"old-synthetic")
        d.commit()
    monkeypatch.setattr(env.form,"authenticate",check)
    result=login(client(),"a@example.invalid")
    assert result.status_code==(200 if change=="none" else 409)
    assert checked

def test_dashboard_cached_session_identity_mismatch_fails_closed(env):
    c,s=client(),admin()
    aid=approved(c,s)
    env.broker._transport=httpx.MockTransport(lambda req:httpx.Response(200,json={"result":"success","accountId":"different"}))
    assert login(client(),"a@example.invalid").status_code==422
    assert len(env.form.calls)==1


def test_dashboard_login_busy_db_returns_without_waiting(env,monkeypatch):
    from sqlalchemy.exc import OperationalError
    c,s=client(),admin()
    approved(c,s)
    original=DB.scalar
    def locked(d, statement, *args, **kwargs):
        if getattr(statement,"_for_update_arg",None) is not None:
            raise OperationalError("synthetic",{},RuntimeError("locked"))
        return original(d,statement,*args,**kwargs)
    monkeypatch.setattr(DB,"scalar",locked)
    r=login(client(),"a@example.invalid")
    assert r.status_code==503 and "sedang digunakan" in r.json()["detail"]
