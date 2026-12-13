import base64
import os
from types import SimpleNamespace
from pathlib import Path
import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect
from sqlalchemy.orm import Session as DBSession
from sqlalchemy.exc import IntegrityError
from alembic.config import Config
from alembic import command
from seller.main import app
from seller.models import Base, User, EasyBossAccount, AccountRequest, StaffPermission, Session, AuditLog, MCPOAuthClient, MCPOAuthToken, now
from seller.db import make_engine
from seller.crypto import SecretBox, SecretError
from seller.policy import may_read_account, may_manage_mcp, may_review_request
from seller.easyboss import *

@pytest.fixture
def box():
    return SecretBox(os.urandom(32))

def test_health():
    client = TestClient(app)
    assert client.get("/health").json() == {"status":"ok"}
    assert client.get("/mcp").status_code == 404
    assert client.post("/health").status_code == 405
    assert client.get("/docs").status_code == 404

def test_env_key(monkeypatch):
    monkeypatch.setenv("SECRET_ENCRYPTION_KEY", base64.urlsafe_b64encode(os.urandom(32)).decode())
    assert isinstance(SecretBox.from_env(), SecretBox)
    monkeypatch.setenv("SECRET_ENCRYPTION_KEY", "invalid")
    with pytest.raises(SecretError): SecretBox.from_env()
    monkeypatch.delenv("SECRET_ENCRYPTION_KEY")
    with pytest.raises(SecretError): SecretBox.from_env()
    with pytest.raises(SecretError): SecretBox(b"x")

@pytest.mark.parametrize("purpose", ["cookie","credential","request"])
def test_crypto(box, purpose):
    value = {"synthetic":"example"}
    a = box.seal(value,purpose=purpose,account_id="a")
    b = box.seal(value,purpose=purpose,account_id="a")
    assert a != b and "example" not in a
    assert box.open(a,purpose=purpose,account_id="a") == value
    for ctx in ("b",""):
        with pytest.raises(SecretError): box.open(a,purpose=purpose,account_id=ctx)
    with pytest.raises(SecretError): box.open(a,purpose="bad",account_id="a")
    with pytest.raises(SecretError): box.open("v0."+a[3:],purpose=purpose,account_id="a")
    with pytest.raises(SecretError): box.open(a[:15],purpose=purpose,account_id="a")
    with pytest.raises(SecretError): SecretBox(os.urandom(32)).open(a,purpose=purpose,account_id="a")
    with pytest.raises(SecretError): box.seal(object(),purpose=purpose,account_id="a")

@pytest.fixture(params=["sqlite"] + (["postgres"] if os.getenv("STAGE1A_TEST_DATABASE_URL") else []))
def db(tmp_path, monkeypatch, request):
    # Optional explicitly provisioned ephemeral postgres; never DATABASE_URL from caller.
    url = os.environ["STAGE1A_TEST_DATABASE_URL"] if request.param == "postgres" else f"sqlite:///{tmp_path / 'test.db'}"
    monkeypatch.setenv("DATABASE_URL",url)
    cfg = Config(str(Path(__file__).parents[1]/"alembic.ini"))
    command.upgrade(cfg,"head")
    engine = make_engine()
    try:
        yield engine
    finally:
        engine.dispose()
        command.downgrade(cfg,"base")

def test_migration_schema(db):
    assert set(inspect(db).get_table_names()) == set(Base.metadata.tables) | {"alembic_version"}
    for table in Base.metadata.tables.values():
        assert set(c["name"] for c in inspect(db).get_columns(table.name)) == set(table.columns.keys())

def test_models(db, box):
    with DBSession(db) as s:
        s.add_all([User(id="admin",email="admin@example.invalid",role="super_admin",active=True),User(id="owner",email="owner@example.invalid",role="account_admin",active=True),User(id="staff",email="staff@example.invalid",role="staff")])
        s.flush()
        s.add(EasyBossAccount(id="a",owner_id="owner",alias="first",login_email="owner@example.invalid",credential_ciphertext=box.seal({"password":"synthetic"},purpose="credential",account_id="a"),upstream_id="up-a",state="active"))
        s.flush()
        s.add_all([AccountRequest(id="r",requester_id="owner",kind="add_account",login_email="other@example.invalid"),StaffPermission(user_id="staff",account_id="a",permission="read"),Session(account_id="a",cookie_ciphertext=box.seal([],purpose="cookie",account_id="a")),AuditLog(actor_id="admin",account_id="a",operation="verify",outcome="ok"),MCPOAuthClient(id="client",owner_id="admin",redirect_uri="https://example.invalid/callback")])
        s.flush()
        s.add(MCPOAuthToken(client_id="client",owner_id="admin",token_hash="a"*64,audience="mcp",scope="read",expires_at=now()))
        s.commit()
        assert s.get(AccountRequest,"r").status == "pending"
        assert s.get(Session,"a").cookie_ciphertext.startswith("v1.")
        assert s.get(User,"staff").active is False
        s.add(StaffPermission(user_id="staff",account_id="missing",permission="read"))
        with pytest.raises(IntegrityError): s.commit()
        s.rollback()
        s.add(MCPOAuthToken(client_id="client",owner_id="owner",token_hash="b"*64,audience="mcp",scope="read",expires_at=now()))
        with pytest.raises(IntegrityError): s.commit()

@pytest.mark.parametrize("role", ["super_admin","account_admin","staff","unknown"])
@pytest.mark.parametrize("active", [True,False])
def test_policy(role,active):
    user = SimpleNamespace(id="u",role=role,active=active)
    account = SimpleNamespace(id="a",owner_id="u",state="active")
    grant = SimpleNamespace(user_id="u",account_id="a",permission="read")
    assert may_manage_mcp(user) == (active and role=="super_admin")
    assert may_review_request(user) == may_manage_mcp(user)
    assert may_read_account(user,account,[grant]) == (active and role in ("super_admin","account_admin","staff"))
    account.owner_id="other"
    assert may_read_account(user,account,[]) == (active and role=="super_admin")
    account.state="revoked"
    assert not may_read_account(user,account,[grant])

def cookies(value="synthetic-a"):
    return [{"name":"sid","value":value,"domain":"www.easyboss.com","path":"/"}]

def ctx(a="a", email="a@example.invalid", upstream="up-a"):
    return AccountContext(a,email,upstream)

def response(a="a", **kw):
    return httpx.Response(200,json={"result":True,"accountId":"up-"+a,"email":a+"@example.invalid",**kw})

@pytest.mark.parametrize("method,path,query,body",[
    ("POST",IDENTITY,None,None),("GET","/api/sync",None,None),("GET","https://evil.invalid"+IDENTITY,None,None),
    ("GET",IDENTITY+"?a=1",None,None),("GET",IDENTITY+"/",None,None),("GET",IDENTITY,{},None),
    ("GET",IDENTITY,None,{}),("GET","//evil.invalid",None,None),("GET","/api/auth/account/getFullMobile",None,None)])
def test_guard(method,path,query,body):
    with pytest.raises(Denied): ReadGuard.check(method,path,query,body)

def test_cookie_isolation(box):
    seen=[]
    def handler(req):
        seen.append((str(req.url),req.headers["cookie"]))
        return response("a" if "synthetic-a" in req.headers["cookie"] else "b")
    b=SessionBroker(box,transport=httpx.MockTransport(handler))
    a=b.seal_cookies("a",cookies())
    c=b.seal_cookies("b",cookies("synthetic-b"))
    assert b.verify_easyboss_login(ctx(),cookie_ciphertext=a)[0].source=="cookie"
    assert b.read_xhr(ctx("b","b@example.invalid","up-b"),c,"GET",IDENTITY).upstream_id=="up-b"
    with pytest.raises(SecretError): b.read_xhr(ctx("b","b@example.invalid","up-b"),a,"GET",IDENTITY)
    with pytest.raises(Denied): b.read_xhr(ctx(),a,"GET","/api/sync")
    with pytest.raises(Denied): b.read_xhr(ctx(upstream=None),a,"GET",IDENTITY)
    assert seen==[(ORIGIN+IDENTITY,"sid=synthetic-a"),(ORIGIN+IDENTITY,"sid=synthetic-b")]

@pytest.mark.parametrize("payload",[{"result":"fail","code":50001},{"result":"fail","reason":"账号登录失效"}])
def test_internal_read_expiry(box,payload):
    b=SessionBroker(box,transport=httpx.MockTransport(lambda req:httpx.Response(200,json=payload)))
    with pytest.raises(SessionExpired):
        b.read_xhr(ctx(),b.seal_cookies("a",cookies()),"GET",IDENTITY)

class MockForm:
    def __init__(self): self.calls=[]
    def authenticate(self,email,password):
        self.calls.append((email,password))
        return cookies("fresh")

def test_fallback_and_fresh_password(box):
    form=MockForm()
    b=SessionBroker(box,form_adapter=form,transport=httpx.MockTransport(lambda req: httpx.Response(401) if "stale" in req.headers["cookie"] else response()))
    cred=b.seal_credentials("a","a@example.invalid","synthetic-password")
    stale=b.seal_cookies("a",cookies("stale"))
    identity, enc=b.verify_easyboss_login(ctx(),cookie_ciphertext=stale,credential_ciphertext=cred)
    assert identity.source=="form" and enc.startswith("v1.") and len(form.calls)==1
    assert b.verify_easyboss_login(ctx(),cookie_ciphertext=enc,credential_ciphertext=cred)[0].source=="cookie"
    assert len(form.calls)==1
    assert b.verify_easyboss_login(ctx(),cookie_ciphertext=enc,credential_ciphertext=cred,require_fresh_password=True)[0].source=="form"
    assert len(form.calls)==2

def test_disabled_and_mismatch(box):
    b=SessionBroker(box,transport=httpx.MockTransport(lambda req: response("b")))
    cred=b.seal_credentials("a","a@example.invalid","synthetic-password")
    with pytest.raises(FormUnavailable): b.verify_easyboss_login(ctx(),credential_ciphertext=cred)
    with pytest.raises(SessionExpired): b.verify_easyboss_login(ctx())
    with pytest.raises(Denied): b.verify_easyboss_login(ctx("a","other@example.invalid"),credential_ciphertext=cred)
    with pytest.raises(Denied): b.seal_credentials("","","")
    with pytest.raises(IdentityMismatch): b.verify_easyboss_login(ctx(),cookie_ciphertext=b.seal_cookies("a",cookies()),credential_ciphertext=cred)

@pytest.mark.parametrize("status,body,headers",[
    (302,"",{"location":"https://evil.invalid"}),(500,"",{}),(200,"<html>",{"content-type":"text/html"}),
    (200,'{"result":false}',{"content-type":"application/json"}),(200,"[]",{"content-type":"application/json"}),
    (200,"bad",{"content-type":"application/json"}),(200,"x"*(MAX_BYTES+1),{"content-type":"application/json"})])
def test_upstream_fail_closed(box,status,body,headers,caplog):
    form=MockForm()
    b=SessionBroker(box,form_adapter=form,transport=httpx.MockTransport(lambda req:httpx.Response(status,text=body,headers=headers)))
    with pytest.raises(BrokerError): b.verify_easyboss_login(ctx(),cookie_ciphertext=b.seal_cookies("a",cookies()),credential_ciphertext=b.seal_credentials("a","a@example.invalid","synthetic-password"))
    assert not form.calls
    assert "synthetic-password" not in caplog.text and "synthetic-a" not in caplog.text

@pytest.mark.parametrize("bad", [[],[{}],[{"name":"sid","value":"x","domain":"evil.invalid","path":"/"}],[{"name":"sid","value":"x\r\n","domain":"www.easyboss.com","path":"/"}],cookies()+cookies()])
def test_invalid_cookie(box,bad):
    with pytest.raises(BrokerError): SessionBroker(box).seal_cookies("a",bad)

def test_error_redaction(box,caplog):
    def fail(req): raise RuntimeError("synthetic-sensitive-error")
    b=SessionBroker(box,transport=httpx.MockTransport(fail))
    with pytest.raises(BrokerError,match="upstream request failed") as e:
        b.verify_easyboss_login(ctx(),cookie_ciphertext=b.seal_cookies("a",cookies()))
    assert "synthetic-sensitive-error" not in str(e.value) and "synthetic-sensitive-error" not in caplog.text

def test_empty_account_and_form_exception(box,caplog):
    class FailedForm:
        def authenticate(self,email,password):
            raise RuntimeError("synthetic-sensitive-form")
    b=SessionBroker(box,form_adapter=FailedForm())
    with pytest.raises(Denied): b.verify_easyboss_login(ctx(a=""))
    with pytest.raises(BrokerError,match="form authentication failed") as e:
        b.verify_easyboss_login(ctx(),credential_ciphertext=b.seal_credentials("a","a@example.invalid","synthetic"))
    assert "synthetic-sensitive-form" not in str(e.value) and "synthetic-sensitive-form" not in caplog.text

def test_store_persists_and_quarantines(db,box):
    from seller.session_store import SessionStore
    state={"account":"a"}
    form=MockForm()
    broker=SessionBroker(box,form_adapter=form,transport=httpx.MockTransport(lambda req:response(state["account"])))
    store=SessionStore(db,broker)
    with DBSession(db) as s:
        s.add_all([User(id="u",email="a@example.invalid",role="account_admin",active=True),User(id="x",email="x@example.invalid",role="staff",active=True)])
        s.flush()
        s.add(EasyBossAccount(id="a",owner_id="u",alias="first",login_email="a@example.invalid",credential_ciphertext=broker.seal_credentials("a","a@example.invalid","synthetic"),upstream_id="up-a",state="active"))
        s.commit()
    with pytest.raises(Denied): store.verify("x","a")
    with pytest.raises(Denied): store.verify("missing","a")
    assert store.verify("u","a").source=="form"
    assert store.verify("u","a").source=="cookie"
    with DBSession(db) as s:
        assert s.get(Session,"a").cookie_ciphertext.startswith("v1.")
        assert len(s.query(AuditLog).all())==2
        s.get(Session,"a").expires_at=now()
        s.commit()
    assert store.verify("u","a").source=="form"
    state["account"]="b"
    with pytest.raises(IdentityMismatch): store.verify("u","a")
    with DBSession(db) as s:
        assert s.get(EasyBossAccount,"a").state=="quarantined"
        assert s.get(Session,"a") is None
        assert {a.outcome for a in s.query(AuditLog).all()}=={"verified","quarantined"}
    with pytest.raises(Denied): store.verify("u","a")

@pytest.mark.parametrize("failure,expected",[(SessionExpired("expired"),"expired"),(BrokerError("failed"),"active"),(SecretError("invalid"),"quarantined")])
def test_store_failure(db,box,failure,expected):
    from seller.session_store import SessionStore
    class FakeBroker:
        def verify_easyboss_login(self,*a,**k): raise failure
    with DBSession(db) as s:
        s.add(User(id="u",email="a@example.invalid",role="account_admin",active=True))
        s.flush()
        s.add(EasyBossAccount(id="a",owner_id="u",alias="first",login_email="a@example.invalid",credential_ciphertext=box.seal({},purpose="credential",account_id="a"),upstream_id="up-a",state="active"))
        s.flush()
        s.add(Session(account_id="a",cookie_ciphertext=box.seal([],purpose="cookie",account_id="a")))
        s.commit()
    with pytest.raises(type(failure)): SessionStore(db,FakeBroker()).verify("u","a")
    with DBSession(db) as s:
        assert s.get(EasyBossAccount,"a").state==expected
        assert (s.get(Session,"a") is not None)==(expected=="active")
