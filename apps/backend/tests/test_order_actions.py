import asyncio
import base64
import threading
from types import SimpleNamespace
import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session as DB
from seller.easyboss import Denied, BrokerError, SessionExpired
from seller.models import AuditLog, EasyBossAccount, StaffScope, User, Session, OrderWriteIntent
from seller.policy import may_write_account
from seller.order_actions import (ARRANGE, LABEL, OrderTarget, binding, exact_order, blocked,
                                  label_allowed, pdf_label, xhr, check_access, OrderNotFound, NOT_FOUND_HINT)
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
    token=post(a,"arrange").json()["intent_token"]
    assert post(a,"arrange",dry_run=False,confirm=True,intent_token=token).json()["arranged"] is True
    assert sum(x[2]==ARRANGE for x in env.seen)==1
    # Another process/client may retry, but the durable reservation rejects it.
    assert post(a,"arrange",dry_run=False,confirm=True,intent_token=token).status_code==409
    assert sum(x[2]==ARRANGE for x in env.seen)==1
    token_b=post(admin,"arrange",account_id="B",store_id="B",order_id="ORDER-B").json()["intent_token"]
    env.mode["write_fail"]=True
    assert post(admin,"arrange",account_id="B",store_id="B",order_id="ORDER-B",dry_run=False,confirm=True,intent_token=token_b).status_code==503
    assert post(admin,"arrange",account_id="B",store_id="B",order_id="ORDER-B",dry_run=False,confirm=True,intent_token=token_b).status_code==409
    env.mode["error"]="identity"
    assert post(a,"arrange").status_code==403
    with DB(env.db) as d:
        assert d.get(EasyBossAccount,"A").state=="quarantined"
        logs=d.scalars(select(AuditLog).where(AuditLog.order_id.in_(["ORDER-A","ORDER-B"]))).all()
        assert {"ok","denied","started","unknown"}<={x.outcome for x in logs}
        assert all(x.actor_id and x.operation.startswith("order_") for x in logs)
        assert d.get(OrderWriteIntent,("A","A","ORDER-A")) is not None
        assert d.get(OrderWriteIntent,("B","B","ORDER-B")) is not None
    assert any(x["order_id"]=="ORDER-A" for x in admin.get("/api/admin/audit-logs").json())

def test_booked_shopee_wait_audit_never_arranges(mcp_env):
    e=mcp_env
    e.mode["shopee_booked"]=True
    _,auth=login(e.client)
    access=auth["access_token"]
    data=call(e.client,access,"easyboss_get_order_detail",{"account_id":"A","order_number":"ORDER-A"})["structuredContent"]["orders"][0]
    assert data["order_status"]=="to_ship" and data["order_phase"]=="awaiting_collection" and data["labelAvailable"]
    options=call(e.client,access,"easyboss_order_get_shipping_options",TARGET)["structuredContent"]
    assert options["label_available"] and options["supported_methods"]==[]
    assert call(e.client,access,"easyboss_order_arrange_shipment",TARGET)["isError"]
    assert call(e.client,access,"easyboss_order_arrange_shipment",{**TARGET,"dry_run":False,"confirm":True})["isError"]
    assert not any(x[2]==ARRANGE for x in e.seen)

def test_mcp_write_and_health(mcp_env):
    e=mcp_env
    e.mode["stage2a"]=True
    _,tokens=login(e.client)
    tok=tokens["access_token"]
    name="easyboss_order_arrange_shipment"
    assert call(e.client,tok,"easyboss_order_get_shipping_options",TARGET)["structuredContent"]["label_available"]
    assert call(e.client,tok,"easyboss_order_get_shipping_label",TARGET)["structuredContent"]["available"]
    dry=call(e.client,tok,name,TARGET)["structuredContent"]
    assert dry["dry_run"]
    intent=dry["intent_token"]
    assert call(e.client,tok,name,{**TARGET,"dry_run":False})["isError"]
    e.mode["write_gate"]=threading.Event()
    e.mode["write_entered"]=threading.Event()
    from seller.mcp_main import app
    from seller.mcp_oauth import ISSUER
    def lock_probe():
        with DB(e.db) as d:
            a=d.get(EasyBossAccount,"A",with_for_update=True)
            a.write_enabled=False
            d.flush()
            a.write_enabled=True
            d.commit()
    async def same_loop():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url=ISSUER) as c:
            headers={"Authorization":"Bearer "+tok}
            pending=asyncio.create_task(c.post("/mcp",headers=headers,json={
                "jsonrpc":"2.0","id":1,"method":"tools/call","params":{
                    "name":name,"arguments":{**TARGET,"dry_run":False,"confirm":True,"intent_token":intent}}}))
            try:
                assert await asyncio.to_thread(e.mode["write_entered"].wait,5)
                assert (await asyncio.wait_for(c.get("/health"),3)).status_code==200
                listing=await asyncio.wait_for(c.post("/mcp",headers=headers,json={"jsonrpc":"2.0","id":2,"method":"tools/list"}),3)
                assert listing.status_code==200
                await asyncio.wait_for(asyncio.to_thread(lock_probe),3)
            finally:
                e.mode["write_gate"].set()
            assert (await asyncio.wait_for(pending,10)).json()["result"]["structuredContent"]["arranged"]
    asyncio.run(same_loop())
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
    from seller.order_actions import LabelOrder, exact_label_order, OrderNotFound
    from seller.order_label_history import native_stamp
    target=LabelOrder(**TARGET,package_id="P")
    with pytest.raises(Denied): exact_label_order({"total":2,"packageList":[]},target)
    with pytest.raises(OrderNotFound): exact_label_order({"total":0,"packageList":[]},target)
    package={"shopId":"A","opOrderPackageId":"P","orderInfo":{"platformOrderSn":"ORDER-A"}}
    assert exact_label_order({"total":2,"packageList":[package,{**package,"opOrderPackageId":"Q"}]},target)[2]=="P"
    assert native_stamp("2026-12-25 14:00:00").isoformat()=="2026-12-25T06:00:00+00:00"
    assert native_stamp("2026-12-25T14:00:00").isoformat()=="2026-12-25T14:00:00+00:00"
    assert native_stamp("invalid") is None
    row={"isSplit":0}
    assert blocked({"isSplit":1},{})
    assert blocked(row,{"appRefundStatus":"1"})
    assert not label_allowed(row,{"platform":"shopee"})
    assert not label_allowed(row,{"platform":"lazada","platformOrderStatus":"packed"} | {"gmtRefund":"x"})
    assert label_allowed(row,{"platform":"lazada","platformOrderStatus":"packed"})
    for result in ({}, {"errors":["x"]}, {"opPackageIdAndWaybillPdfDataBase64Map":{"A":"bad"}}, {"opPackageIdAndWaybillPdfDataBase64Map":{"A":"YWJj"}}):
        with pytest.raises(BrokerError): pdf_label(result,"A")

@pytest.mark.parametrize("error,exception", [("redirect",BrokerError),("expired",SessionExpired),
    ("huge",BrokerError),("bad-json",BrokerError),("failed",BrokerError),
    ("expiry-business",SessionExpired),("expiry-reason",SessionExpired)])
def test_xhr_failure(mcp_env,error,exception):
    from test_foundation import cookies
    mcp_env.mode["error"]=error
    with pytest.raises(exception):
        xhr(mcp_env.broker,cookies("synthetic-A"),"search","ORDER-A")

def test_label_recovery_only_retries_read(dashboard,monkeypatch):
    from seller import dashboard as route
    env,session=dashboard
    original=route.execute
    calls=[]
    def flaky(*args,**kwargs):
        calls.append(args[3])
        if len(calls)==1:
            raise BrokerError("Resi tidak tersedia")
        return original(*args,**kwargs)
    env.mode["shopee_booked"]=True
    c=session("admin")
    monkeypatch.setattr(route,"execute",flaky)
    assert c.post("/api/dashboard/order-actions/label",json=TARGET).status_code==200
    assert calls==["label","label"]
    def unavailable(*args,**kwargs):
        raise BrokerError("Resi tidak tersedia")
    monkeypatch.setattr(route,"execute",unavailable)
    assert c.post("/api/dashboard/order-actions/label",json=TARGET).status_code==503
    def expired(*args,**kwargs):
        raise SessionExpired("Sesi tidak tersedia")
    monkeypatch.setattr(route,"execute",expired)
    assert c.post("/api/dashboard/order-actions/label",json=TARGET).status_code==503
    assert not any(x[2]==ARRANGE for x in env.seen)

def test_unsupported_and_expired(dashboard):
    env, session=dashboard
    c=session("admin")
    assert c.post("/api/dashboard/order-actions/arrange",json=TARGET).status_code==403
    assert c.post("/api/dashboard/order-actions/label",json=TARGET).status_code==403
    with DB(env.db) as d:
        d.delete(d.get(Session,"A"))
        d.commit()
    assert c.post("/api/dashboard/order-actions/options",json=TARGET).status_code==200
    assert env.relogins==["a@example.invalid"]

def test_order_persistent_expiry_stops_relogin(dashboard):
    env,session=dashboard
    env.mode.update(error="expiry-persistent",stage2a=True)
    c=session("admin")
    assert c.post("/api/dashboard/order-actions/options",json=TARGET).status_code==503
    assert c.post("/api/dashboard/order-actions/options",json=TARGET).status_code==403
    assert env.relogins==["a@example.invalid"]
    assert not any(x[2]==ARRANGE for x in env.seen)

def test_order_read_and_preview_recover_expiry(dashboard):
    env,session=dashboard
    env.mode.update(error="expiry-business",stage2a=True)
    c=session("admin")
    assert c.post("/api/dashboard/order-actions/options",json=TARGET).status_code==200
    assert c.post("/api/dashboard/order-actions/arrange",json=TARGET).json()["dry_run"]
    assert env.relogins==["a@example.invalid"]
    assert not any(x[2]==ARRANGE for x in env.seen)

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
    token=session("admin").post("/api/dashboard/order-actions/arrange",json=TARGET).json()["intent_token"] if action=="arrange" else None
    monkeypatch.setattr(order_actions,"check_access",changed)
    payload={**TARGET,**({"dry_run":False,"confirm":True,"intent_token":token} if action=="arrange" else {})}
    response=session("admin").post("/api/dashboard/order-actions/"+action,json=payload)
    assert response.status_code==403
    assert not any(x[2] in (ARRANGE,LABEL) for x in env.seen)
    with DB(env.db) as d:
        assert d.get(OrderWriteIntent,("A","A","ORDER-A")) is None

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

def test_database_error_is_audited(dashboard,monkeypatch):
    from seller import order_actions
    env, session=dashboard
    def busy(*args,**kwargs):
        raise OperationalError("query",{},RuntimeError("synthetic DB wait"))
    monkeypatch.setattr(order_actions,"check_access",busy)
    assert session("admin").post("/api/dashboard/order-actions/arrange",json=TARGET).status_code==503
    with DB(env.db) as d:
        assert d.scalar(select(AuditLog).where(AuditLog.order_id=="ORDER-A")).outcome=="failed"


def test_chatgpt_argument_shapes_get_actionable_errors(mcp_env):
    """Live ChatGPT passed opOrderPackageId as order_id and got an opaque denial."""
    e=mcp_env
    e.mode["stage2a"]=True
    _,tokens=login(e.client)
    tok=tokens["access_token"]
    for name in ("easyboss_order_get_shipping_options","easyboss_order_get_shipping_label","easyboss_order_arrange_shipment"):
        # package id (not platformOrderSn) used as order_id
        res=call(e.client,tok,name,{**TARGET,"order_id":"588554262"})
        assert res["isError"] and res["content"][0]["text"]==NOT_FOUND_HINT
        # JSON numbers instead of strings are rejected with the field names, never the values
        res=call(e.client,tok,name,{"account_id":"A","order_id":587751973534139631,"store_id":2989046})
        text=res["content"][0]["text"]
        assert res["isError"] and "order_id" in text and "store_id" in text and "587751973534139631" not in text
    assert not any(x[2]==ARRANGE for x in e.seen)
    t=OrderTarget(**TARGET)
    with pytest.raises(OrderNotFound): exact_order({"total":0,"packageList":[]},t)
    tools={x["name"]:x for x in rpc(e.client,tok,"tools/list").json()["result"]["tools"]}
    props=tools["easyboss_order_get_shipping_options"]["inputSchema"]["properties"]
    assert "platformOrderSn" in props["order_id"]["description"] and "shopId" in props["store_id"]["description"]


def test_stage3_staff_order_context(dashboard):
    env, session = dashboard
    env.mode["stage2a"] = True
    staff, admin = session("staff"), session("super")
    path = "/api/dashboard/order-actions/arrange"
    assert staff.post(path, json=TARGET).status_code == 403
    with DB(env.db) as d:
        assert d.get(OrderWriteIntent, ("A","A","ORDER-A")) is None
        d.get(StaffScope, ("staff","A")).menus = {"orders":["read","write"]}
        d.commit()
    assert admin.patch("/api/admin/accounts/A",json={"write_enabled":False}).status_code == 200
    assert staff.post(path,json=TARGET).status_code == 403
    assert admin.patch("/api/admin/accounts/A",json={"write_enabled":True}).status_code == 200
    assert staff.post(path,json={**TARGET,"store_id":"B"}).status_code == 403
    preview = staff.post(path,json=TARGET).json()
    assert preview["dry_run"]
    assert staff.post(path,json={**TARGET,"dry_run":False,"confirm":True}).status_code == 403
    assert not any(x[2] == ARRANGE for x in env.seen)
    token = preview["intent_token"]
    assert staff.post(path,json={**TARGET,"dry_run":False,"confirm":True,"intent_token":token}).json()["arranged"]
    assert sum(x[2] == ARRANGE for x in env.seen) == 1
    history = staff.get("/api/activity/changes").json()
    assert history["total"] == 1 and history["items"][0]["target"] == "ORDER-A"
    with DB(env.db) as d:
        rows = d.scalars(select(AuditLog).where(AuditLog.operation=="order_arrange",AuditLog.outcome=="started")).all()
        assert len(rows)==1 and rows[0].channel=="dashboard" and rows[0].store_id=="A"
        assert token not in str(rows[0].detail) and "intent_token" not in str(rows[0].detail)


def test_stage3_mcp_order_channel(mcp_env):
    env = mcp_env
    env.mode["stage2a"] = True
    _, tokens = login(env.client)
    tok = tokens["access_token"]
    name = "easyboss_order_arrange_shipment"
    preview = call(env.client,tok,name,TARGET)["structuredContent"]
    assert call(env.client,tok,name,{**TARGET,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]})["structuredContent"]["arranged"]
    with DB(env.db) as d:
        rows=d.scalars(select(AuditLog).where(AuditLog.operation.in_([name,"order_arrange","mcp_consent"]))).all()
        assert {r.operation for r in rows}=={name,"order_arrange","mcp_consent"}
        assert all(r.channel=="mcp" and preview["intent_token"] not in str(r.detail) for r in rows)
