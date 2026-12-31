"""Stage 4 provider boundaries, verified against synthetic stores only."""
import json
import base64
from dataclasses import asdict
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock, MagicMock
import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session as DB
from seller import erp_provider_fence as fence, erp_action_service as api, auto_orders, main, product_actions as product
from seller.easyboss import Denied, BrokerError, RateLimited
from seller.models import User, EasyBossAccount, VerifiedStoreDirectory, ProductWriteIntent
from test_erp_read_service import setup, HEADER
from test_product_actions import product_mock, preview, post, TARGET
from test_product_editor import IMG, A
from test_dashboard import dashboard
from test_mcp import mcp_env
from test_foundation import db

@pytest.fixture
def bridge(monkeypatch):
    db,scope,_,objects=setup()
    account=objects[EasyBossAccount,"A"]
    account.owner_id="U"
    account.write_enabled=True
    objects[User,"U"]=SimpleNamespace(id="U",role="account_admin",active=True)
    monkeypatch.setattr(api,"Session",lambda engine:db)
    db.__enter__.return_value=db
    monkeypatch.setattr(api,"managed",lambda *a:True)
    app=FastAPI()
    api.install(app,None,MagicMock(),scope)
    with TestClient(app) as c:
        yield c,db,objects

BODY={"store_id":"S","marketplace_shop_id":"10"}
ORDER={**BODY,"order_number":"O"}
EDIT={**BODY,"item_id":"I","kind":"price","model_id":"0","value":"120"}

def test_bridge_auth_and_readiness(bridge,monkeypatch):
    c,db,objects=bridge
    url="/v1/source-readiness"
    def read():
        return c.post(url,json=BODY,headers=HEADER)
    account=objects[EasyBossAccount,"A"]
    actor=objects[User,"U"]
    account.write_enabled=False
    assert read().status_code==409
    account.write_enabled=True
    actor.active=False
    assert read().status_code==409
    actor.active=True
    monkeypatch.setattr(api,"managed",lambda *a:None)
    assert read().status_code==409
    monkeypatch.setattr(api,"managed",lambda *a:True)
    planner=Mock(return_value={"complete":True,"rows":[{"isEnabled":True,"isApplyAllShop":False,"shopIds":["S"]}]})
    monkeypatch.setattr(api,"run_account",planner)
    db.scalars.side_effect=[[object()],[object()]]
    monkeypatch.setattr("seller.order_recovery.intent_state",lambda *a:"retry")
    r=read()
    assert r.status_code==200 and r.json()["unresolved"]==2 and r.json()["external_automation"]
    db.scalars.side_effect=None
    db.scalars.return_value=[]
    planner.return_value={"complete":True,"rows":[{"isEnabled":False,"isApplyAllShop":True}]}
    assert read().json()["external_automation"] is False
    planner.side_effect=RateLimited(23)
    r=read()
    assert r.status_code==429 and r.headers["retry-after"]=="23"

def test_bridge_order_and_label_fail_closed(bridge,monkeypatch):
    c,_,_=bridge
    planner=Mock(return_value={"order_number":"WRONG","marketplace_shop_id":"10","package_id":"P"})
    monkeypatch.setattr(api,"run_account",planner)
    dispatch=Mock()
    monkeypatch.setattr(api,"execute",dispatch)
    url="/v1/execute-arrange"
    assert c.post(url,json={**ORDER,"method":"dropOff"},headers=HEADER).status_code==409
    dispatch.assert_not_called()
    planner.return_value={"order_number":"O","marketplace_shop_id":"10","package_id":"P"}
    dispatch.side_effect=[{"intent_token":"T"},{"arranged":False,"package_id":"P"}]
    assert c.post(url,json={**ORDER,"method":"dropOff"},headers=HEADER).status_code==503
    dispatch.reset_mock(side_effect=True)
    label="/v1/execute-label"
    assert c.post(label,json=ORDER,headers=HEADER).status_code==409
    dispatch.assert_not_called()
    planner.return_value["label_available"]=True
    dispatch.return_value={"pdf_base64":"synthetic"}
    r=c.post(label,json=ORDER,headers=HEADER)
    assert r.status_code==200 and r.json()["package_id"]=="P" and r.json()["pdf_base64"]=="synthetic"

@pytest.mark.parametrize("kind,value,model", [("title","New title",None),("price","120","0"),("stock","0","0")])
def test_bridge_product_verified_intent(bridge,monkeypatch,kind,value,model):
    c,_,_=bridge
    base=product.ProductTarget(account_id="A",store_id="S",product_id="LOCAL",platform="shopee")
    monkeypatch.setattr(api,"product_target",lambda *a:base)
    execute=Mock(side_effect=[{"product":{"platformItemId":"I"},"intent_token":"T"},{"outcomes":[{"kind":kind,"status":"applied"}]}])
    monkeypatch.setattr(api,"execute_product",execute)
    r=c.post("/v1/execute-product",json={**EDIT,"kind":kind,"value":value,"model_id":model},headers=HEADER)
    assert r.status_code==200 and r.json()["verified"] and r.json()["kind"]==kind
    assert execute.call_count==2
    assert execute.call_args_list[0].args[3].dry_run
    assert execute.call_args.args[3].confirm and execute.call_args.args[3].intent_token=="T"

def test_bridge_product_denies_bad_targets_or_unverified_result(bridge,monkeypatch):
    c,_,_=bridge
    base=product.ProductTarget(account_id="A",store_id="S",product_id="LOCAL",platform="shopee")
    monkeypatch.setattr(api,"product_target",lambda *a:base)
    execute=Mock()
    monkeypatch.setattr(api,"execute_product",execute)
    url="/v1/execute-product"
    for changes in ({"kind":"title","model_id":"0"},{"value":"abc"},{"kind":"price","value":"0"},{"kind":"stock","value":"1000000001"},{"model_id":None}):
        assert c.post(url,json={**EDIT,**changes},headers=HEADER).status_code==409
    execute.assert_not_called()
    execute.return_value={"product":{"platformItemId":"WRONG"},"intent_token":"T"}
    assert c.post(url,json=EDIT,headers=HEADER).status_code==409
    execute.reset_mock()
    execute.side_effect=[{"product":{"platformItemId":"I"},"intent_token":"T"},{"outcomes":[{"kind":"price","status":"unknown"}]}]
    assert c.post(url,json=EDIT,headers=HEADER).status_code==503
    assert execute.call_count==2

def test_fence_invalid_config_and_active_source(tmp_path,monkeypatch):
    p=tmp_path/"config.json"
    monkeypatch.setenv(fence.ENV,str(p))
    cfg={"origin":"https://erp.example/api/marketplace-erp/marketplace-unified/internal-fence","credential":"a"*64,"account_id":"A","stores":["S"]}
    for value in ({**cfg,"stores":["S","S"]},{**cfg,"origin":"http://erp.example/api/marketplace-erp/marketplace-unified/internal-fence"}):
        p.write_text(json.dumps(value))
        with pytest.raises(Denied): fence.config()
    p.write_text(json.dumps(cfg))
    call=Mock(return_value={"state":"active","source":"shopee_open_api"})
    monkeypatch.setattr(fence,"call",call)
    assert fence.active_source("A","S")=="shopee_open_api"
    call.return_value={"state":"paused","source":"easyboss"}
    with pytest.raises(Denied): fence.active_source("A","S")
    call.return_value={"state":"active","source":"shopee_open_api"}
    with pytest.raises(Denied):
        auto_orders.verify_store(None,None,SimpleNamespace(platform="shopee",account_id="A",store_id="S"))
    assert fence.active_source("B","S")=="easyboss"
    # A stale Seller rule must never resume merely because the source changes
    # to EasyBoss; ERP must explicitly advertise the handover.
    call.return_value={"state":"active","source":"easyboss"}
    with pytest.raises(Denied,match="Dikelola ERP"):
        auto_orders.verify_store(None,None,SimpleNamespace(platform="shopee",account_id="A",store_id="S"))
    call.return_value={"state":"active","source":"easyboss","automatic_order_owner":"seller"}
    auto_orders.require_local_executor(SimpleNamespace(platform="shopee",account_id="A",store_id="S"))
    call.return_value["automatic_order_owner"]="unknown"
    with pytest.raises(Denied):
        auto_orders.require_local_executor(SimpleNamespace(platform="shopee",account_id="A",store_id="S"))
    auto_orders.require_local_executor(SimpleNamespace(platform="shopee",account_id="B",store_id="S"))
    auto_orders.require_local_executor(SimpleNamespace(platform="tiktok",account_id="A",store_id="S"))

def test_fence_http_contract_and_invalid_lease(monkeypatch):
    cfg={"origin":"https://erp.example/api/marketplace-erp/marketplace-unified/internal-fence","credential":"a"*64,"account_id":"A","stores":["S"]}
    monkeypatch.setattr(fence,"config",lambda:cfg)
    client=MagicMock()
    monkeypatch.setattr(fence.httpx,"Client",lambda **kw:client)
    client.__enter__.return_value=client
    client.post.return_value=httpx.Response(200,json={"source":"easyboss"})
    assert fence.call(cfg,"status",{"store_id":"S"})=={"source":"easyboss"}
    assert client.post.call_args.kwargs["headers"]["Authorization"]=="Bearer "+"a"*64
    for response,exc in [(httpx.Response(409,json={}),Denied),(httpx.Response(503,json={}),BrokerError),(httpx.Response(200,json=[]),BrokerError)]:
        client.post.return_value=response
        with pytest.raises(exc): fence.call(cfg,"status",{})
    client.post.side_effect=httpx.ConnectError("synthetic")
    with pytest.raises(BrokerError): fence.call(cfg,"status",{})
    monkeypatch.setattr(fence,"call",Mock(return_value={"source":"shopee_open_api","lease_id":"f"*36}))
    with pytest.raises(BrokerError):
        with fence.lease("A","S","arrange"): pytest.fail("lease must deny")
    monkeypatch.setattr(fence,"call",Mock(side_effect=[{"source":"easyboss","lease_id":"f"*36},{"outcome":"wrong"}]))
    with pytest.raises(BrokerError):
        with fence.lease("A","S","arrange") as state: state["verified"]=True

def test_action_mount_requires_distinct_scoped_credential(tmp_path,monkeypatch):
    _,sc,_,_=setup()
    read=tmp_path/"read.json"; action=tmp_path/"action.json"
    read.write_text(json.dumps(asdict(sc)))
    action.write_text(json.dumps(asdict(sc)))
    monkeypatch.delenv("DATABASE_URL",raising=False)
    monkeypatch.delenv("SECRET_ENCRYPTION_KEY",raising=False)
    monkeypatch.setenv("SELLER_ERP_READ_SCOPE_FILE",str(read))
    monkeypatch.setenv("SELLER_ERP_ACTION_SCOPE_FILE",str(action))
    app=FastAPI(lifespan=main.lifespan); app.state.engine=None; app.state.broker=None
    with pytest.raises(RuntimeError,match="Invalid ERP action scope"):
        with TestClient(app): pass
    action.write_text(json.dumps({**asdict(sc),"token_sha256":"b"*64}))
    with TestClient(app) as c:
        assert c.post("/api/internal/erp/v1/source-readiness",json=BODY).status_code==401

@pytest.mark.parametrize("reject",[False,True])
def test_product_write_fenced_after_local_plan(product_mock,monkeypatch,reject):
    env,session,state=product_mock
    c=session("admin")
    dry=preview(c,platform="shopee",stock=4)
    shared={"verified":False}
    @contextmanager
    def lease(*a):
        if reject: raise Denied("other source")
        yield shared
    monkeypatch.setattr(fence,"lease",lease)
    r=post(c,platform="shopee",stock=4,dry_run=False,confirm=True,intent_token=dry["intent_token"])
    if reject:
        assert r.status_code==403 and not state["saves"]
        with DB(env.db) as d: assert d.query(ProductWriteIntent).count()==0
    else:
        assert r.status_code==200 and r.json()["applied"] and shared["verified"]

def test_photo_uses_fence(product_mock,monkeypatch):
    env,session,state=product_mock
    shared={"verified":False}
    @contextmanager
    def lease(*a): yield shared
    monkeypatch.setattr(fence,"lease",lease)
    monkeypatch.setattr("seller.product_media.upload",lambda *a:A)
    r=post(session("admin"),"photo-upload",mime_type="image/png",image_base64=base64.b64encode(IMG).decode(),confirm=True)
    assert r.status_code==200 and shared["verified"] and not state["saves"]

@pytest.mark.parametrize("verified",[True,False])
def test_arrange_fence_readback(dashboard,monkeypatch,verified):
    env,session=dashboard
    env.mode["stage2a"]=True
    c=session("admin"); body={"account_id":"A","store_id":"A","order_id":"ORDER-A"}
    url="/api/dashboard/order-actions/arrange"
    dry=c.post(url,json=body).json()
    shared={"verified":False}
    @contextmanager
    def lease(*a): yield shared
    monkeypatch.setattr(fence,"lease",lease)
    monkeypatch.setattr("seller.order_actions.confirm_readback",lambda *a:verified)
    r=c.post(url,json={**body,"dry_run":False,"confirm":True,"intent_token":dry["intent_token"]})
    assert r.status_code==(200 if verified else 503)
    assert shared["verified"]==verified

def test_missing_single_model_price():
    from test_erp_product_single_model import ROW,DETAIL
    bad={**DETAIL,"modelList":[{"modelId":"0","priceInfo":None,"stockInfo":{"currentStock":3}}]}
    with pytest.raises(product.ProductDenied): product.verified_snapshot(ROW,"shopee",bad)

def test_native_lifecycle_managed_store(mcp_env,monkeypatch):
    from test_product_lifecycle import test_native_product_lifecycle
    records=[]
    @contextmanager
    def lease(account_id,store_id,operation):
        state={"verified":False}
        try:
            yield state if (account_id,store_id)==("A","S") else None
        finally:
            if (account_id,store_id)==("A","S"):
                records.append((operation,state["verified"]))
    monkeypatch.setattr(fence,"lease",lease)
    test_native_product_lifecycle(mcp_env,monkeypatch)
    assert records and any(verified for _,verified in records)
    assert any(not verified for _,verified in records)
