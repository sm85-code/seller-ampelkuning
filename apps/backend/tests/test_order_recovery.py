from datetime import timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs
import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session as DB
from seller import order_recovery as rec
from seller.models import OrderWriteIntent,AuditLog,now
from seller.order_actions import ArrangeOrder,ARRANGE
from seller.shipping_contract import (SAVE,OPTIONS,PROVIDERS,ShippingResultError,ShippingConflict,
    validate_arranged,validate_saved,response_summary,ShippingPendingError,DELAY_TRACKING_CODE)
from test_dashboard import dashboard
from test_mcp import mcp_env,login,call
from test_foundation import db

TARGET={"account_id":"A","store_id":"A","order_id":"ORDER-A"}
PATH="/api/dashboard/order-actions/arrange"
KEY=("A","A","ORDER-A")

@pytest.mark.parametrize("response,processed,expected",[
    ({"result":"fail"},False,"rejected"),
    ({"result":"success"},False,"unknown"),
    ({"result":"success"},True,"verified"),
    ({"result":"failure"},True,"verified"),
])
def test_auto_bare_acknowledgment_requires_exact_readback(upstream,response,processed,expected):
    from seller.models import AutoOrderRule,User
    from seller.order_actions import execute
    from seller.shipping_contract import ShippingRejectedError
    env,_,mode,seen=upstream
    mode["result"]=response
    mode["after"]=native(processed=True) if processed else None
    with DB(env.db) as d:
        d.add(AutoOrderRule(account_id="A",store_id="A",platform="tiktok",enabled=True,
            actor_id="admin",generation="GEN",start_hour=0,end_hour=24,courier=""))
        d.commit()
        user=d.get(User,"admin")
        target=ArrangeOrder(**TARGET)
        dry=execute(d,env.broker,user,"arrange",target,channel="system",auto_generation="GEN")
        confirmed=target.model_copy(update={"dry_run":False,"confirm":True,"intent_token":dry["intent_token"]})
        if expected=="verified":
            assert execute(d,env.broker,user,"arrange",confirmed,channel="system",auto_generation="GEN")["arranged"]
        else:
            with pytest.raises(ShippingRejectedError if expected=="rejected" else ShippingResultError):
                execute(d,env.broker,user,"arrange",confirmed,channel="system",auto_generation="GEN")
        assert d.get(OrderWriteIntent,KEY)
        assert ("search","all") in seen
        assert sum(k=="arrange" for k,_ in seen)==1


def test_native_result_contract():
    from seller.shipping_contract import result_category,ShippingRejectedError
    assert [result_category(x) for x in ({},{"result":True},{"result":"success"},{"result":False},{"result":"fail"},{"result":"unexpected"})]==["missing","positive","positive","negative","negative","unrecognized"]
    with pytest.raises(ShippingRejectedError): validate_arranged({"result":"fail"},"A")
    for value in (
        {"successCount":1,"errorMap":{}},
        {"successCount":"1","failCount":"0","errorMap":None},
        {"successOpOrderPackageIds":["A"],"errorMap":{}},
        {"successOpOrderPackageIds":["A"],"successCount":1,"failedCount":0},
    ):
        validate_arranged(value,"A")
    for value in (
        {},{"result":"fail","successCount":1},{"successCount":0},{"successCount":True},{"successCount":1,"successOpOrderPackageIds":[]},
        {"successCount":1,"successOpOrderPackageIds":["B"]},{"successCount":1,"failCount":1},
        {"successCount":1,"errorMap":{"A":{}}},{"successCount":1,"errors":[{}]},
        {"successCount":1,"error":"bad"},{"successCount":1,"skipOpOrderPackageIdIds":["A"]},
        {"successCount":1,"partItemRelationSupplierGoodsPackageList":[{}]},
        {"successCount":1,"distributePriceChangePackageInfos":[{}]},
    ):
        with pytest.raises(ShippingResultError):validate_arranged(value,"A")
    with pytest.raises(ShippingPendingError):validate_arranged({"errorMap":{"A":{"glReasonCode":DELAY_TRACKING_CODE}}},"A")
    for value in ({"result":"success"},{"result":True,"errorMap":None},{"errorMap":[]},{"errorMap":{}}):
        validate_saved(value)
    for value in ({},{"result":"fail"},{"errorMap":{"A":{}}},{"result":True,"errors":[{}]},
                  {"result":True,"error":"bad"}):
        with pytest.raises(ShippingResultError):validate_saved(value)
    assert response_summary({"result":"success","successCount":1,"errorMap":{"A":{"message":"private"}},"secret":"hidden"})=={
        "result":"str","successCount":1,"errorMap":1}

def seed(d,minutes=10,outcome="unknown",package="A",origin=True):
    stamp=now()-timedelta(minutes=minutes)
    d.add(OrderWriteIntent(account_id="A",store_id="A",order_id="ORDER-A",package_id=package,created_at=stamp))
    common=dict(actor_id="admin",account_id="A",store_id="A",target_id="ORDER-A",
                order_id="ORDER-A",operation="order_arrange",channel="dashboard")
    if origin:
        d.add(AuditLog(**common,outcome="started",created_at=stamp))
    if outcome:
        d.add(AuditLog(**common,outcome=outcome,created_at=stamp+timedelta(seconds=1)))
    d.commit()

def native(platform="tiktok",processed=False,**changes):
    states={
        "shopee":("READY_TO_SHIP","LOGISTICS_READY","PROCESSED","LOGISTICS_REQUEST_CREATED"),
        "tiktok":("AWAITING_SHIPMENT","TO_FULFILL","AWAITING_COLLECTION","PROCESSING"),
        "lazada":("pending","pending","pending","ready_to_ship")}
    a,b,c,d=states[platform]
    return {"opOrderPackageId":"A","shopId":"A","isSplit":0,"isIsolation":"0","isShipped":"0",
            "isPendingStatus":False,"isOnHoldOrder":False,"appPackageOperateStatus":"wait_ship" if processed else "wait_audit",
            "platformPackageStatus":d if processed else b,"deliveryOption":"dropOff",
            "logisticsNo":"TRACK" if processed else None,"items":{"I":{}},
            "orderInfo":{"platform":platform,"shopId":"A","platformOrderSn":"ORDER-A","opOrderId":"O",
                         "platformOrderStatus":c if processed else a},**changes}

@pytest.fixture
def upstream(dashboard):
    env,session=dashboard
    mode={"row":native(),"result":{"result":"success","successCount":1,"errorMap":{}},
          "save":{"result":"success","errorMap":None},"after":None,"wait":None,"bad_read":False}
    original=env.broker._transport
    seen=[]
    def handler(req):
        p=req.url.path
        if p.endswith("searchOrderPackageList"):
            tab=parse_qs(req.content.decode()).get("appPackageTab",["all"])[0]
            seen.append(("search",tab))
            if mode["bad_read"]:return httpx.Response(200,json={"result":False})
            row=mode["wait"] if tab=="waitProcess" and mode["wait"] is not None else mode["row"]
            return httpx.Response(200,json={"result":"success","total":1,"packageList":[row]})
        if p==OPTIONS:return httpx.Response(200,json={"result":"success","opOrderPackageIdAndDeliveryOptionInfoMap":{"A":{"dropOff":{"options":{}}}}})
        if p==PROVIDERS:return httpx.Response(200,json={"result":"success","isShippingAllocateTypeTFS":1})
        if p==SAVE:
            seen.append(("save",None))
            return httpx.Response(200,json=mode["save"])
        if p==ARRANGE:
            seen.append(("arrange",None))
            if mode["after"] is not None:mode["row"]=mode["after"]
            return httpx.Response(200,json=mode["result"])
        return original.handle_request(req)
    env.broker._transport=httpx.MockTransport(handler)
    return env,session,mode,seen

@pytest.mark.parametrize("platform",["shopee","tiktok","lazada"])
def test_stale_unknown_releases_only_after_exact_preview(upstream,platform):
    env,session,mode,seen=upstream
    mode["row"]=native(platform)
    with DB(env.db) as d:
        seed(d)
        assert rec.may_preview(d,d.get(OrderWriteIntent,KEY))
    c=session("admin")
    assert c.post(PATH,json={**TARGET,"dry_run":False,"confirm":True}).status_code==409
    assert c.post(PATH,json={**TARGET,"store_id":"B"}).status_code==403
    response=c.post(PATH,json=TARGET)
    assert response.status_code==200,response.text
    assert ("search","all") in seen and ("search","waitProcess") in seen
    assert not any(k in ("save","arrange") for k,_ in seen)
    with DB(env.db) as d:
        assert d.get(OrderWriteIntent,KEY) is None
        assert d.scalar(select(AuditLog).where(AuditLog.operation=="order_arrange_retry_released")).outcome=="ok"
    body={**TARGET,"dry_run":False,"confirm":True,"intent_token":response.json()["intent_token"]}
    assert c.post(PATH,json=body).json()["arranged"]
    assert c.post(PATH,json=body).status_code==409
    assert sum(k=="arrange" for k,_ in seen)==1
    with DB(env.db) as d:
        assert rec.intent_state(d,d.get(OrderWriteIntent,KEY))=="processed"

@pytest.mark.parametrize("scenario,expected",[
    ("recent","busy"),("legacy","unverified"),("crash","retry"),("old_success","processed"),
    ("changed_package","retry"),("pending","retry"),("second_read","retry"),("already_processed","retry"),
])
def test_recovery_protects_claims(upstream,scenario,expected):
    env,session,mode,seen=upstream
    with DB(env.db) as d:
        seed(d,minutes=1 if scenario=="recent" else 20,
             outcome=None if scenario in ("legacy","crash") else "ok" if scenario=="old_success" else "unknown",
             origin=scenario!="legacy")
        assert rec.intent_state(d,d.get(OrderWriteIntent,KEY))==expected
    if scenario=="changed_package":mode["row"]=native(opOrderPackageId="B")
    elif scenario=="pending":mode["row"]=native(isPendingStatus=True)
    elif scenario=="second_read":mode["wait"]=native(isOnHoldOrder=True)
    elif scenario=="already_processed":mode["row"]=native(processed=True)
    c=session("admin")
    r=c.post(PATH,json=TARGET)
    assert r.status_code==(200 if scenario=="crash" else 409),r.text
    with DB(env.db) as d:
        intent=d.get(OrderWriteIntent,KEY)
        if scenario=="crash":assert intent is None
        else:
            assert intent is not None
            if scenario=="already_processed":
                assert rec.intent_state(d,intent)=="processed"
                assert "sudah terverifikasi" in r.json()["detail"]
    assert not any(k in ("save","arrange") for k,_ in seen)

def test_save_failure_is_retryable_without_arrange(upstream):
    env,session,mode,seen=upstream
    mode["row"]=native(deliveryOption="pickUp")
    mode["save"]={"result":"success","errorMap":{"A":{"errorMsg":"private"}}}
    c=session("admin")
    dry=c.post(PATH,json=TARGET).json()
    r=c.post(PATH,json={**TARGET,"dry_run":False,"confirm":True,"intent_token":dry["intent_token"]})
    assert r.status_code==503 and "penyimpanan metode" in r.json()["detail"]
    with DB(env.db) as d:assert d.get(OrderWriteIntent,KEY) is None
    assert not any(k=="arrange" for k,_ in seen)
    mode["save"]={"result":"success","errorMap":None}
    dry=c.post(PATH,json=TARGET).json()
    assert c.post(PATH,json={**TARGET,"dry_run":False,"confirm":True,"intent_token":dry["intent_token"]}).json()["arranged"]

def test_unverified_response_recovers_only_from_actual_status(upstream):
    env,session,mode,seen=upstream
    mode["result"]={"result":"success","successCount":0,"errorMap":{}}
    mode["after"]=native(processed=True)
    c=session("admin")
    dry=c.post(PATH,json=TARGET).json()
    assert c.post(PATH,json={**TARGET,"dry_run":False,"confirm":True,"intent_token":dry["intent_token"]}).json()["arranged"]
    with DB(env.db) as d:assert rec.intent_state(d,d.get(OrderWriteIntent,KEY))=="processed"
    assert sum(k=="arrange" for k,_ in seen)==1

def test_recovery_race_and_readback_errors(upstream,monkeypatch):
    env,session,mode,seen=upstream
    with DB(env.db) as d:seed(d)
    original=rec.intent_state
    calls=0
    def changed(d,intent):
        nonlocal calls
        calls+=1
        return original(d,intent) if calls==1 else "processed"
    monkeypatch.setattr(rec,"intent_state",changed)
    c=session("admin")
    assert c.post(PATH,json=TARGET).status_code==409
    with DB(env.db) as d:assert d.get(OrderWriteIntent,KEY) is not None
    from seller.order_actions import xhr
    mode["bad_read"]=True
    from test_foundation import cookies
    assert not rec.confirm_readback(env.broker,cookies("synthetic-A"),ArrangeOrder(**TARGET),"A","tiktok")

def test_mcp_result_message(mcp_env):
    e=mcp_env;e.mode["stage2a"]=True;e.mode["write_fail"]=True
    _,tokens=login(e.client)
    name="easyboss_order_arrange_shipment"
    dry=call(e.client,tokens["access_token"],name,TARGET)["structuredContent"]
    result=call(e.client,tokens["access_token"],name,{**TARGET,"dry_run":False,"confirm":True,"intent_token":dry["intent_token"]})
    assert result["isError"] and "Tunggu pemeriksaan" in result["content"][0]["text"]


def test_delayed_tracking_and_auto_scan(upstream,monkeypatch):
    from seller import auto_orders as ao
    env,session,mode,seen=upstream
    mode["result"]={"result":"success","successCount":0,"errorMap":{"A":{"glReasonCode":DELAY_TRACKING_CODE}}}
    c=session("admin")
    dry=c.post(PATH,json=TARGET).json()
    response=c.post(PATH,json={**TARGET,"dry_run":False,"confirm":True,"intent_token":dry["intent_token"]})
    assert response.status_code==503 and "menunggu nomor resi" in response.json()["detail"]
    with DB(env.db) as d:
        intent=d.get(OrderWriteIntent,KEY)
        assert rec.intent_state(d,intent)=="busy"
        actual_now=now()
        monkeypatch.setattr(rec,"now",lambda:actual_now+timedelta(minutes=6))
        assert rec.intent_state(d,intent)=="busy"
        monkeypatch.setattr(rec,"now",lambda:actual_now+timedelta(minutes=31))
        assert rec.intent_state(d,intent)=="retry"
        from seller.mcp_read import output
        from seller.mcp_catalog import resolve
        _,args=resolve("orders",{"platform":"tiktok","tab":"waitProcess","page":1,"page_size":50})
        projected=output("orders",{"packageList":[mode["row"]],"total":1},args,[])
        monkeypatch.setattr(ao,"run_account",lambda *a:projected)
        rule=SimpleNamespace(account_id="A",store_id="A",platform="tiktok",courier="")
        assert ao.scan(d,env.broker,rule)==(["ORDER-A"],True)
    assert sum(k=="arrange" for k,_ in seen)==1


def test_activity_reconciled_status(upstream):
    env,session,mode,seen=upstream
    with DB(env.db) as d:seed(d)
    mode["row"]=native(processed=True)
    assert session("admin").post(PATH,json=TARGET).status_code==409
    r=session("super").get("/api/activity/changes")
    assert r.status_code==200
    assert next(x for x in r.json()["items"] if x["target"]=="ORDER-A")["status"]=="ok"


def test_replaced_claim_cannot_send_or_delete_new_reservation(upstream,monkeypatch):
    from seller import order_actions as action
    env,session,mode,seen=upstream
    c=session("admin")
    dry=c.post(PATH,json=TARGET).json()
    original=action.require_owned_claim
    def replaced(d,key,stamp,pid):
        # Simulate a previous worker resuming after a new reservation has
        # been established by another process.
        intent=d.get(OrderWriteIntent,key)
        intent.created_at=stamp+timedelta(seconds=1)
        d.commit()
        original(d,key,stamp,pid)
    monkeypatch.setattr(action,"require_owned_claim",replaced)
    result=c.post(PATH,json={**TARGET,"dry_run":False,"confirm":True,"intent_token":dry["intent_token"]})
    assert result.status_code==409
    with DB(env.db) as d:
        assert d.get(OrderWriteIntent,KEY) is not None
    assert not any(k=="arrange" for k,_ in seen)


def test_old_final_audit_cannot_mark_replacement_processed(upstream):
    env,_,_,_=upstream
    with DB(env.db) as d:
        stamp=now()-timedelta(minutes=1)
        d.add(OrderWriteIntent(account_id="A",store_id="A",order_id="ORDER-A",package_id="A",created_at=stamp))
        common=dict(actor_id="admin",account_id="A",store_id="A",target_id="ORDER-A",
                    order_id="ORDER-A",operation="order_arrange",channel="dashboard")
        d.add(AuditLog(**common,outcome="started",created_at=stamp,detail={"attempt_at":rec.attempt_at(stamp)}))
        d.add(AuditLog(**common,outcome="ok",created_at=stamp+timedelta(seconds=1),
                       detail={"attempt_at":rec.attempt_at(stamp-timedelta(minutes=20))}))
        d.commit()
        assert rec.intent_state(d,d.get(OrderWriteIntent,KEY))=="busy"


def test_concurrent_insert_retains_other_reservation(upstream,monkeypatch):
    from seller import order_actions as action
    env,session,mode,seen=upstream
    c=session("admin")
    dry=c.post(PATH,json=TARGET).json()
    original=action.verify_intent
    def competing_claim(*args,**kwargs):
        original(*args,**kwargs)
        # Another process committed after reconciliation found no claim,
        # but before this request attempted its unique reservation.
        with DB(env.db) as other:
            seed(other,minutes=0,outcome=None)
    monkeypatch.setattr(action,"verify_intent",competing_claim)
    result=c.post(PATH,json={**TARGET,"dry_run":False,"confirm":True,"intent_token":dry["intent_token"]})
    assert result.status_code==409
    with DB(env.db) as d:
        assert rec.intent_state(d,d.get(OrderWriteIntent,KEY))=="busy"
        assert len(d.scalars(select(OrderWriteIntent)).all())==1
    assert not any(k in ("save","arrange") for k,_ in seen)
