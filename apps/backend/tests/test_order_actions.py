import base64
import threading
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session as DB
from seller.easyboss import Denied, BrokerError, SessionExpired
from seller.models import AuditLog, EasyBossAccount, StaffScope, User, Session
from seller.policy import may_write_account
from seller.order_actions import (ARRANGE, LABEL, OrderTarget, binding, exact_order, blocked,
                                  label_allowed, pdf_label, xhr, check_access)
from test_dashboard import dashboard
from test_mcp import mcp_env, login, call, rpc
from test_foundation import db

TARGET={"account_id":"A","store_id":"A","order_id":"ORDER-A"}

@pytest.mark.parametrize("role,active,state,enabled,owner,grant,expected",[
    ("super_admin",True,"active",True,"x",False,True),
    ("super_admin",False,"active",True,"x",False,False),
    ("super_admin",True,"expired",True,"x",False,False),
    ("super_admin",True,"active",False,"x",False,False),
    ("account_admin",True,"active",True,"u",False,True),
    ("account_admin",True,"active",True,"x",False,False),
    ("staff",True,"active",True,"x",True,True),
    ("staff",True,"active",True,"x",False,False),
    ("unknown",True,"active",True,"x",True,False)])
def test_write_policy(role,active,state,enabled,owner,grant,expected):
    u=SimpleNamespace(id="u",role=role,active=active)
    a=SimpleNamespace(id="A",state=state,write_enabled=enabled,owner_id=owner)
    p=SimpleNamespace(user_id="u",account_id="A",permission="write" if grant else "read")
    assert may_write_account(u,a,[p]) is expected

def test_rest_order_actions(dashboard):
    env, session=dashboard
    env.mode["stage2a"]=True
    a, other, staff, admin=map(session,("admin","other","staff","super"))
    def post(c,action,**changes):
        return c.post("/api/dashboard/order-actions/"+action,json={**TARGET,**changes})
    assert a.patch("/api/admin/accounts/A",json={"write_enabled":False}).status_code==403
    assert admin.patch("/api/admin/accounts/A",json={"write_enabled":False}).status_code==200
    assert post(a,"arrange",dry_run=False,confirm=True).status_code==403
    assert post(a,"options").json()["courier"]=="JNE"
    assert post(a,"label").json()["pdf_base64"]==base64.b64encode(b"%PDF-1.4\n").decode()
    assert admin.patch("/api/admin/accounts/A",json={"write_enabled":True}).status_code==200
    assert post(other,"arrange").status_code==403
    assert post(staff,"arrange").status_code==403
    with DB(env.db) as d:
        d.get(StaffScope,("staff","A")).menus={"orders":["read","write"]}
        d.commit()
    assert post(staff,"arrange",store_id="B").status_code==403
    assert post(a,"arrange",store_id="B").status_code==403
    assert post(a,"arrange",order_id="OTHER").status_code==403
    assert post(a,"arrange",account_id="missing").status_code==403
    assert post(staff,"arrange").json()["dry_run"] is True
    assert post(a,"arrange",dry_run=False).status_code==403
    assert post(a,"arrange",method="pickup").status_code==422
    assert not any(x[2]==ARRANGE for x in env.seen)
    assert post(a,"arrange",dry_run=False,confirm=True).json()["arranged"] is True
    assert sum(x[2]==ARRANGE for x in env.seen)==1
    env.mode["write_fail"]=True
    assert post(a,"arrange",dry_run=False,confirm=True).status_code==503
    env.mode["error"]="identity"
    assert post(a,"arrange").status_code==403
    with DB(env.db) as d:
        assert d.get(EasyBossAccount,"A").state=="quarantined"
        logs=d.scalars(select(AuditLog).where(AuditLog.order_id=="ORDER-A")).all()
        assert {"ok","denied","started","unknown"}<={x.outcome for x in logs}
        assert all(x.actor_id and x.operation.startswith("order_") for x in logs)
    assert any(x["order_id"]=="ORDER-A" for x in admin.get("/api/admin/audit-logs").json())

def test_mcp_write_and_health(mcp_env):
    e=mcp_env
    e.mode["stage2a"]=True
    _,tokens=login(e.client)
    tok=tokens["access_token"]
    name="easyboss_order_arrange_shipment"
    assert call(e.client,tok,"easyboss_order_get_shipping_options",TARGET)["structuredContent"]["label_available"]
    assert call(e.client,tok,"easyboss_order_get_shipping_label",TARGET)["structuredContent"]["available"]
    assert call(e.client,tok,name,TARGET)["structuredContent"]["dry_run"]
    assert call(e.client,tok,name,{**TARGET,"dry_run":False})["isError"]
    e.mode["write_gate"]=threading.Event()
    e.mode["write_entered"]=threading.Event()
    with ThreadPoolExecutor(max_workers=2) as pool:
        pending=pool.submit(call,e.client,tok,name,{**TARGET,"dry_run":False,"confirm":True})
        try:
            assert e.mode["write_entered"].wait(5)
            assert pool.submit(e.client.get,"/health").result(timeout=3).status_code==200
        finally:
            e.mode["write_gate"].set()
        assert pending.result(timeout=10)["structuredContent"]["arranged"]
    with DB(e.db) as d:
        d.get(EasyBossAccount,"A").write_enabled=False
        d.commit()
    assert call(e.client,tok,name,TARGET)["isError"]
    assert call(e.client,tok,"easyboss_readonly_xhr_query",{"account_id":"A","endpoint_id":ARRANGE})["isError"]

def test_binding_and_response_validation():
    with pytest.raises(Denied): binding("other","ORDER-A","A")
    with pytest.raises(Denied): binding("arrange","ORDER-A","https://evil.invalid")
    with pytest.raises(Denied): binding("search","ORDER-A",tab="other")
    assert binding("label","ORDER-A","A")[0]==LABEL
    t=OrderTarget(**TARGET)
    with pytest.raises(Denied): exact_order({"total":2,"packageList":[]},t)
    with pytest.raises(BrokerError): exact_order({"total":1,"packageList":[{}]},t)
    with pytest.raises(Denied): exact_order({"total":1,"packageList":[{"shopId":"A","orderInfo":{"platformOrderSn":"ORDER-A"}}]},t)
    row={"isSplit":0}
    assert blocked({"isSplit":1},{})
    assert blocked(row,{"appRefundStatus":"1"})
    assert not label_allowed(row,{"platform":"shopee"})
    assert not label_allowed(row,{"platform":"lazada","platformOrderStatus":"packed"} | {"gmtRefund":"x"})
    assert label_allowed(row,{"platform":"lazada","platformOrderStatus":"packed"})
    for result in ({}, {"errors":["x"]}, {"opPackageIdAndWaybillPdfDataBase64Map":{"A":"bad"}}, {"opPackageIdAndWaybillPdfDataBase64Map":{"A":"YWJj"}}):
        with pytest.raises(BrokerError): pdf_label(result,"A")

@pytest.mark.parametrize("error,exception", [("redirect",BrokerError),("expired",SessionExpired),
    ("huge",BrokerError),("bad-json",BrokerError),("failed",BrokerError)])
def test_xhr_failure(mcp_env,error,exception):
    from test_foundation import cookies
    mcp_env.mode["error"]=error
    with pytest.raises(exception):
        xhr(mcp_env.broker,cookies("synthetic-A"),"search","ORDER-A")

def test_unsupported_and_expired(dashboard):
    env, session=dashboard
    c=session("admin")
    assert c.post("/api/dashboard/order-actions/arrange",json=TARGET).status_code==403
    assert c.post("/api/dashboard/order-actions/label",json=TARGET).status_code==403
    with DB(env.db) as d:
        d.delete(d.get(Session,"A"))
        d.commit()
    assert c.post("/api/dashboard/order-actions/options",json=TARGET).status_code==503

@pytest.mark.parametrize("action,at", [("arrange",3),("label",3),("options",3)])
def test_session_changed(dashboard,monkeypatch,action,at):
    from seller import order_actions
    env, session=dashboard
    env.mode["stage2a"]=True
    original=order_actions.check_access
    count=0
    def changed(*args,**kwargs):
        nonlocal count
        result=original(*args,**kwargs)
        count+=1
        return (result[0],"changed") if count==at else result
    monkeypatch.setattr(order_actions,"check_access",changed)
    payload={**TARGET,**({"dry_run":False,"confirm":True} if action=="arrange" else {})}
    response=session("admin").post("/api/dashboard/order-actions/"+action,json=payload)
    assert response.status_code==403
    assert not any(x[2] in (ARRANGE,LABEL) for x in env.seen)

def test_options_not_pending(dashboard,monkeypatch):
    from seller import order_actions
    env, session=dashboard
    env.mode["stage2a"]=True
    original=order_actions.xhr
    def no_pending(*args,**kwargs):
        if kwargs.get("tab")=="waitProcess":
            return {"total":0,"packageList":[]}
        return original(*args,**kwargs)
    monkeypatch.setattr(order_actions,"xhr",no_pending)
    response=session("admin").post("/api/dashboard/order-actions/options",json=TARGET)
    assert response.json()["supported_methods"]==[]
    def changed_package(*args,**kwargs):
        result=original(*args,**kwargs)
        if kwargs.get("tab")=="waitProcess":
            result["packageList"][0]["opOrderPackageId"]="changed"
        return result
    monkeypatch.setattr(order_actions,"xhr",changed_package)
    assert session("admin").post("/api/dashboard/order-actions/options",json=TARGET).json()["supported_methods"]==[]

def test_legacy_oauth_remains_read_only(mcp_env):
    import re
    from urllib.parse import urlsplit,parse_qs
    from test_mcp import register,authorize,exchange,refresh
    from seller.mcp_oauth import ISSUER,LEGACY_SCOPE,SCOPE
    c=mcp_env.client
    cid=register(c)
    page=authorize(c,cid,scope=LEGACY_SCOPE)
    assert "tidak ada akses tulis" in page.text
    flow=re.search('name="flow" value="([^"]+)"',page.text)[1]
    csrf=re.search('name="csrf" value="([^"]+)"',page.text)[1]
    r=c.post("/oauth/authorize",data={"flow":flow,"csrf":csrf,"email":"super@example.invalid","password":"synthetic-only-password"},headers={"Origin":ISSUER},follow_redirects=False)
    token_response=exchange(c,cid,parse_qs(urlsplit(r.headers["location"]).query)["code"][0])
    assert token_response.status_code==200
    value=token_response.json()
    assert value["scope"]==LEGACY_SCOPE
    tok=value["access_token"]
    tools=rpc(c,tok,"tools/list").json()["result"]["tools"]
    assert "easyboss_order_arrange_shipment" not in {t["name"] for t in tools}
    assert call(c,tok,"easyboss_list_accounts",{})["structuredContent"]["accounts"]
    assert call(c,tok,"easyboss_order_arrange_shipment",TARGET)["isError"]
    assert refresh(c,cid,value["refresh_token"],scope=SCOPE).status_code==400
    renewed=refresh(c,cid,value["refresh_token"]).json()
    assert renewed["scope"]==LEGACY_SCOPE
