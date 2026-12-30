from types import SimpleNamespace
from datetime import timedelta,timezone
import pytest
from sqlalchemy.orm import Session
from seller import auto_orders as ao,auto_order_api as api,auto_order_worker as worker,order_actions as actions
from seller.easyboss import Denied,BrokerError,RateLimited
from seller.models import AutoOrderRule,EasyBossAccount,OrderWriteIntent,User,now
from test_dashboard import dashboard
from test_mcp import mcp_env
from test_foundation import db

PATH="/api/dashboard/order-automation"
BASE=dict(account_id="A",store_id="A",platform="tiktok")
def candidate(**kw):
    return dict(dict(platform="tiktok",shopId="A",platformOrderStatus="AWAITING_SHIPMENT",platformPackageStatus="TO_FULFILL",appPackageOperateStatus="wait_audit",platformOrderSn="ORDER-A",isSplit=0),**kw)

@pytest.fixture
def rules(dashboard,monkeypatch):
    env,session=dashboard
    state=dict(stores={"complete":True,"stores":[{"shopId":"A","status":"normal","operational_status":"active"}]},native={"complete":True,"rows":[]},orders={"complete":True,"total":1,"orders":[candidate()]})
    def read(d,b,a,k,args):
        value=state[{"stores":"stores","order_auto_pack_rules":"native","_automation_orders":"orders"}[k]]
        return value(args) if callable(value) else value
    monkeypatch.setattr(ao,"run_account",read)
    return env,session,state

def test_api(rules):
    env,s,state=rules
    c=s("admin")
    assert c.get(PATH,params={"account_id":"A"}).json()=={"rules":[]}
    assert s("staff").get(PATH,params={"account_id":"A"}).status_code==403
    assert s("other").get(PATH,params={"account_id":"A"}).status_code==403
    assert c.post(PATH+"/preview",json=dict(BASE,start_hour=10,end_hour=9)).status_code==422
    assert c.post(PATH+"/preview",json=BASE).json()=={"eligible":1,"scan_complete":True,"native_rule_conflict":False,"writes":0}
    assert c.post(PATH,json=dict(BASE,enabled=True)).status_code==403
    state["native"]["rows"]=[{"isEnabled":True,"isApplyAllShop":True}]
    assert c.post(PATH+"/preview",json=BASE).json()["native_rule_conflict"]
    assert c.post(PATH,json=dict(BASE,enabled=True,confirm=True)).status_code==409
    state["native"]["rows"]=[]
    state["stores"]["complete"]=False
    assert c.post(PATH+"/preview",json=BASE).status_code==409
    assert c.post(PATH,json=BASE).status_code==409
    state["stores"]["complete"]=True
    assert c.post(PATH,json=BASE).json()["enabled"] is False
    assert c.post(PATH,json=dict(BASE,enabled=True,confirm=True,courier=" JNE ")).json()["courier"]=="JNE"
    assert len(c.get(PATH,params={"account_id":"A"}).json()["rules"])==1
    assert c.post(PATH,json=dict(BASE,platform="shopee")).status_code==409
    assert c.post(PATH,json=BASE).json()["enabled"] is False
    assert not any("arrangeOpOrderPackages" in p for _,_,p,_ in env.seen)

def test_filters(rules):
    env,s,state=rules
    rule=SimpleNamespace(**BASE,courier="")
    with Session(env.db) as d:
        assert ao.verify_store(d,env.broker,rule)["shopId"]=="A"
        state["stores"]["stores"][0]["operational_status"]="inactive"
        with pytest.raises(Denied): ao.verify_store(d,env.broker,rule)
        state["native"]["complete"]=False
        assert ao.native_conflict(d,env.broker,rule)
        state["native"].update(complete=True,rows=[{"isEnabled":0},{"isEnabled":1,"isApplyAllShop":0,"shopIds":["B"]}])
        assert not ao.native_conflict(d,env.broker,rule)
        state["native"]["rows"].append({"isEnabled":1,"isApplyAllShop":0,"shopIds":["A"]})
        assert ao.native_conflict(d,env.broker,rule)
        assert ao.candidate(candidate(),rule)
        for changes in ({"platformPackageStatus":"LOGISTICS_REQUEST_CREATED"},{"logisticsNo":"R"},{"returnOrder":True},{"shopId":"B"},{"platformOrderStatus":"PROCESSED"}):
            assert not ao.candidate(candidate(**changes),rule)
        rule.courier="JNE"
        assert ao.candidate(candidate(logisticsName="JNE"),rule)
        assert not ao.candidate(candidate(),rule)
        rule.courier=""
        d.add(OrderWriteIntent(account_id="A",store_id="A",order_id="ORDER-A",package_id="A"));d.commit()
        assert ao.scan(d,env.broker,rule)==([],True)
        state["orders"]={"total":2,"complete":True,"orders":[candidate(shopId="B"),candidate(platformOrderSn="NEW")]}
        assert ao.scan(d,env.broker,rule)==(["NEW"],True)
        state["orders"].update(total=1,orders=[candidate(platformOrderSn="bad ID")])
        with pytest.raises(BrokerError): ao.scan(d,env.broker,rule)
        state["orders"]=lambda a:{"total":51 if a["page"]==1 else 52,"complete":False,"orders":[candidate(shopId="B",platformOrderSn=str(i)) for i in range(50)]}
        with pytest.raises(BrokerError): ao.scan(d,env.broker,rule)
        state["orders"]={"total":1000,"complete":False,"orders":[]}
        with pytest.raises(BrokerError): ao.scan(d,env.broker,rule)

def test_guard_and_worker(rules,monkeypatch):
    env,s,state=rules
    c=s("admin")
    assert c.post(PATH,json=dict(BASE,enabled=True,confirm=True)).status_code==200
    with Session(env.db) as d:
        rule=d.get(AutoOrderRule,("A","A"));gen=rule.generation
        target=actions.ArrangeOrder(account_id="A",store_id="A",order_id="ORDER-A")
        with pytest.raises(Denied):ao.guard(d,target,"admin","wrong",candidate(),{})
        with pytest.raises(Denied):ao.guard(d,target,"admin",gen,candidate(isSplit=1),{})
        ao.guard(d,target,"admin",gen,candidate(),{})
        def due():
            r=d.get(AutoOrderRule,("A","A"));r.next_due_at=now()-timedelta(seconds=1);d.commit()
        monkeypatch.setattr(ao,"within_hours",lambda r:False)
        assert ao.run_one(d,env.broker)
        assert d.get(AutoOrderRule,("A","A")).last_result["state"]=="outside_hours"
        assert not ao.run_one(d,env.broker)
        monkeypatch.setattr(ao,"within_hours",lambda r:True)
        state["native"]["complete"]=False;due()
        assert ao.run_one(d,env.broker)
        assert d.get(AutoOrderRule,("A","A")).last_result["state"]=="native_rule_conflict"
        state["native"]["complete"]=True
        d.get(EasyBossAccount,"A").write_enabled=False;d.commit();due()
        assert ao.run_one(d,env.broker)
        assert d.get(AutoOrderRule,("A","A")).last_result["state"]=="blocked"
        assert d.get(AutoOrderRule,("A","A")).last_result["blocked_reason"]=="account_access"
        d.get(EasyBossAccount,"A").write_enabled=True;d.commit();due()
        state["stores"]["stores"]=[]
        assert ao.run_one(d,env.broker)
        assert d.get(AutoOrderRule,("A","A")).last_result["blocked_reason"]=="store_verification"
        state["stores"]["stores"]=[{"shopId":"A","status":"normal","operational_status":"active"}]
        def unreachable(args):raise BrokerError("synthetic upstream failure")
        state["orders"]=unreachable;due()
        assert ao.run_one(d,env.broker)
        assert d.get(AutoOrderRule,("A","A")).last_result["blocked_reason"]=="upstream_unavailable"
        state["orders"]={"total":1,"complete":True,"orders":[candidate()]}
        d.get(EasyBossAccount,"A").write_enabled=True;d.commit()
        env.mode["auto_ready"]=True;due()
        assert ao.run_one(d,env.broker)
        assert d.get(AutoOrderRule,("A","A")).last_result["processed"]==1
        assert d.get(OrderWriteIntent,("A","A","ORDER-A"))
        assert sum("arrangeOpOrderPackages" in p for _,_,p,_ in env.seen)==1
        assert sum("saveOpOrderPackagesDeliveryOption" in p for _,_,p,_ in env.seen)==1
        due();assert ao.run_one(d,env.broker)
        assert sum("arrangeOpOrderPackages" in p for _,_,p,_ in env.seen)==1
        state["orders"]["orders"]=[candidate(platformOrderSn="NEXT")]
        def failed(d,b,a,action,target,**kw):
            raise Denied("mock")
        monkeypatch.setattr(actions,"execute",failed);due()
        assert ao.run_one(d,env.broker)
        assert d.get(AutoOrderRule,("A","A")).last_result["skipped"]==1
        def uncertain(d,b,a,action,target,**kw):
            d.add(OrderWriteIntent(account_id="A",store_id="A",order_id="NEXT2",package_id="X"));d.commit()
            raise BrokerError("mock uncertain")
        state["orders"]["orders"]=[candidate(platformOrderSn="NEXT2")]
        monkeypatch.setattr(actions,"execute",uncertain);due()
        assert ao.run_one(d,env.broker)
        assert d.get(AutoOrderRule,("A","A")).last_result["uncertain"]==1

def test_worker_entrypoint(rules,monkeypatch,tmp_path):
    env,_,_=rules
    def configure(app):
        app.state.engine=env.db;app.state.broker=env.broker
    monkeypatch.setattr(worker,"configure",configure)
    monkeypatch.setattr(worker,"Path",lambda _:tmp_path/"heartbeat")
    worker.worker(once=True)
    assert (tmp_path/"heartbeat").exists()
    for worked in (True,False):
        monkeypatch.setattr(worker,"run_one",lambda *args:worked)
        def stop(seconds):
            assert seconds==(0 if worked else 1)
            raise RuntimeError("stop")
        monkeypatch.setattr(worker.time,"sleep",stop)
        with pytest.raises(RuntimeError,match="stop"):worker.worker()


@pytest.mark.parametrize("platform,order_status,package_status",[
    ("shopee","READY_TO_SHIP","LOGISTICS_READY"),
    ("tiktok","AWAITING_SHIPMENT","TO_FULFILL"),
    ("lazada","pending","pending"),  # Existing Lazada contract; no live pending sample.
])
def test_native_ready_package_and_write_guard(rules,platform,order_status,package_status):
    from seller.mcp_read import output
    from seller.mcp_catalog import resolve
    env,_,_=rules
    rule=SimpleNamespace(account_id="A",store_id="A",platform=platform,courier="")
    raw={"shopId":"A","opOrderPackageId":"PKG","isSplit":0,
         "platformPackageStatus":package_status,"appPackageOperateStatus":"wait_audit",
         "logisticsNo":"","isShipped":"0","isPendingStatus":False,"isOnHoldOrder":False,
         "orderInfo":{"shopId":"A","platform":platform,"platformOrderSn":"ORDER-A",
                      "platformOrderStatus":order_status,"trackingNo":""}}
    _,args=resolve("orders",{"platform":platform,"tab":"waitProcess","page":1,"page_size":50})
    projected=output("orders",{"packageList":[raw],"total":1},args,[])["orders"][0]
    assert ao.candidate(projected,rule)
    assert ao.candidate({**raw["orderInfo"],**raw},rule)
    for field,value in (
        ("platformOrderStatus","PROCESSED"),("platformOrderStatus","ON_HOLD"),
        ("platformPackageStatus","LOGISTICS_REQUEST_CREATED"),("platformPackageStatus","PROCESSING"),
        ("platformPackageStatus","ready_to_ship"),("platformPackageStatus","unknown"),
        ("appPackageOperateStatus","wait_ship"),("trackingNo","TRACK"),("logisticsNo","TRACK"),
        ("isOnHoldOrder",True),("isPendingStatus",True),("isShipped",True),("isShipped","1"),("isShipped","unknown"),("labelAvailable",True),
        ("cancelOrder",True),("returnOrder",True),("gmtRefund","2026-12-26"),
        ("isSplit",1),("isIsolation",1),("appRefundStatus",1),("opOrderReturns",[{}]),
        ("shopId","B"),
    ):
        assert not ao.candidate({**projected,field:value},rule),(platform,field,value)
    with Session(env.db) as d:
        d.add(AutoOrderRule(account_id="A",store_id="A",platform=platform,enabled=True,
            actor_id="admin",generation="GEN",start_hour=0,end_hour=24,courier=""))
        d.get(EasyBossAccount,"A").write_enabled=True
        d.commit()
        target=actions.ArrangeOrder(account_id="A",store_id="A",order_id="ORDER-A")
        ao.guard(d,target,"admin","GEN",raw,raw["orderInfo"])
        # No blank value may hide evidence in the other object.
        with pytest.raises(Denied):
            ao.guard(d,target,"admin","GEN",{**raw,"trackingNo":""},{**raw["orderInfo"],"trackingNo":"TRACK"})
        with pytest.raises(Denied):
            ao.guard(d,target,"admin","GEN",{**raw,"platformPackageStatus":"LOGISTICS_REQUEST_CREATED"},raw["orderInfo"])
        with pytest.raises(Denied):
            ao.guard(d,target,"admin","GEN",{**raw,"isPendingStatus":True},raw["orderInfo"])
        assert not d.get(OrderWriteIntent,("A","A","ORDER-A"))


def test_unlimited_scan_and_serial_orders(rules,monkeypatch):
    env,s,state=rules
    assert s("admin").post(PATH,json=dict(BASE,enabled=True,confirm=True)).status_code==200
    pages=[]; calls=[]; pauses=[]; beats=[]
    rows=[candidate(platformOrderSn=f"ORDER-{i}") for i in range(201)]
    def read(args):
        page=args["page"]; pages.append(page)
        return {"total":len(rows),"complete":page*50>=len(rows),"orders":rows[(page-1)*50:page*50]}
    state["orders"]=read
    def execute(d,b,actor,action,target,**kw):
        calls.append((target.order_id,target.dry_run))
        return {"intent_token":"synthetic"}
    monkeypatch.setattr(actions,"execute",execute)
    monkeypatch.setattr(ao.time,"sleep",pauses.append)
    with Session(env.db) as d:
        assert ao.run_one(d,env.broker,heartbeat=lambda:beats.append(1))
        rule=d.get(AutoOrderRule,("A","A"))
        assert rule.last_result=={"processed":201,"skipped":0,"uncertain":0,"state":"ok","eligible":201,"scan_complete":True}
        assert rule.next_due_at.replace(tzinfo=timezone.utc)>now()-timedelta(seconds=1)+timedelta(minutes=2)
    assert pages==[1,2,3,4,5]
    assert calls==[(f"ORDER-{i}",dry) for i in range(201) for dry in (True,False)]
    assert pauses==[0.5]*200 and len(beats)==206

def test_shared_reads_and_scope(rules,monkeypatch):
    env,_,state=rules
    clock=[0]; counts=[]
    monkeypatch.setattr(ao.time,"monotonic",lambda:clock[0])
    def read(d,b,a,k,args):
        counts.append((a,k,args.get("platform")))
        if k=="stores":
            return {"complete":True,"stores":[{"shopId":x,"status":"normal","operational_status":"active"} for x in ("A","B")]}
        if k=="order_auto_pack_rules":
            return {"complete":True,"rows":[{"isEnabled":1,"isApplyAllShop":0,"shopIds":["B"]}]}
        return {"total":2,"complete":True,"orders":[candidate(),candidate(shopId="B",platformOrderSn="OTHER")]}
    monkeypatch.setattr(ao,"run_account",read)
    cache=ao.CycleReads()
    a=SimpleNamespace(**BASE,courier="")
    b=SimpleNamespace(account_id="A",store_id="B",platform="tiktok",courier="")
    c=SimpleNamespace(account_id="B",store_id="A",platform="tiktok",courier="")
    with Session(env.db) as d:
        for rule in (a,b):
            assert ao.verify_store(d,env.broker,rule,cache)
            assert ao.native_conflict(d,env.broker,rule,cache)==(rule is b)
            assert ao.scan(d,env.broker,rule,cache)[0]==(["ORDER-A"] if rule is a else ["OTHER"])
        assert len(counts)==3
        assert ao.scan(d,env.broker,c,cache)[0]==["ORDER-A"]
        clock[0]=181
        assert not ao.native_conflict(d,env.broker,a,cache)
        assert ao.scan(d,env.broker,a,cache)[0]==["ORDER-A"]
        assert ao.verify_store(d,env.broker,a,cache)
        assert len(counts)==6
        clock[0]=901
        assert ao.verify_store(d,env.broker,a,cache)
        assert len(counts)==7

def test_rate_limited_cycle_and_backoff(rules,monkeypatch,tmp_path):
    env,s,state=rules
    assert s("admin").post(PATH,json=dict(BASE,enabled=True,confirm=True)).status_code==200
    state["orders"]={"total":2,"complete":True,"orders":[candidate(),candidate(platformOrderSn="NEXT")]}
    calls=[]
    def execute(d,b,actor,action,target,**kw):
        calls.append(target.order_id)
        raise RateLimited(400)
    monkeypatch.setattr(actions,"execute",execute)
    with Session(env.db) as d:
        with pytest.raises(RateLimited) as err:
            ao.run_one(d,env.broker)
        assert err.value.retry_after==400
        assert d.get(AutoOrderRule,("A","A")).last_result["state"]=="rate_limited"
    assert calls==["ORDER-A"]
    def configure(app):
        app.state.engine=env.db;app.state.broker=env.broker
    monkeypatch.setattr(worker,"configure",configure)
    monkeypatch.setattr(worker,"Path",lambda _:tmp_path/"heartbeat")
    delays=[]
    def work(*args):
        if len(delays)<7:
            raise RateLimited(40)
        raise RuntimeError("stop")
    monkeypatch.setattr(worker,"run_one",work)
    worker.worker(once=True)
    monkeypatch.setattr(worker.time,"sleep",delays.append)
    with pytest.raises(RuntimeError,match="stop"):
        worker.worker()
    assert delays==[30]*18

def test_private_pagination_and_rate_detection():
    from seller.mcp_catalog import resolve,payload
    from seller.mcp_read import page_info
    from seller.easyboss import check_rate_limit
    args={"page":1001,"page_size":50,"tab":"waitProcess","platform":"tiktok"}
    with pytest.raises(Denied): resolve("orders",args)
    _,a=resolve("_automation_orders",args)
    assert payload("_automation_orders",a)["page"]==1001
    assert page_info(50100,a)["next_page"]==1002
    with pytest.raises(Denied): resolve("_automation_orders",{**args,"tab":"all"})
    for kwargs in ({"status":429,"retry_after":"123"},{"status":429},{"data":{"code":429}},{"data":{"msg":"Too many requests"}},{"data":{"reason":"请求太频繁"}}):
        with pytest.raises(RateLimited): check_rate_limit(**kwargs)
    check_rate_limit(status=200,data={"result":"success"})


def test_invalid_total_and_new_native_conflict(rules,monkeypatch):
    env,s,state=rules
    rule=SimpleNamespace(**BASE,courier="")
    state["orders"]={"total":None,"complete":False,"orders":[]}
    with Session(env.db) as d:
        with pytest.raises(BrokerError): ao.scan(d,env.broker,rule)
    assert s("admin").post(PATH,json=dict(BASE,enabled=True,confirm=True)).status_code==200
    state["orders"]={"total":1,"complete":True,"orders":[candidate()]}
    clock=[0]
    monkeypatch.setattr(ao.time,"monotonic",lambda:clock[0])
    def heartbeat():
        # Advance past TTL after scan, before the write.
        clock[0]+=181
        if clock[0]>181:
            state["native"]["rows"]=[{"isEnabled":True,"isApplyAllShop":True}]
    monkeypatch.setattr(actions,"execute",lambda *a,**k:pytest.fail("native rule conflict"))
    with Session(env.db) as d:
        assert ao.run_one(d,env.broker,heartbeat=heartbeat)
        assert d.get(AutoOrderRule,("A","A")).last_result["state"]=="native_rule_conflict"


@pytest.mark.parametrize("error,claimed,expected",[
    ("rate_limited",True,"rate_limited"),
    ("source_unavailable",True,"ok"),
    ("source_unavailable",False,"ok"),
])
def test_login_failure_inside_order(rules,monkeypatch,error,claimed,expected):
    from seller.real_login import LoginProblem
    env,s,state=rules
    assert s("admin").post(PATH,json=dict(BASE,enabled=True,confirm=True)).status_code==200
    def execute(d,b,actor,action,target,**kw):
        if claimed:
            d.add(OrderWriteIntent(account_id="A",store_id="A",order_id="ORDER-A",package_id="P"));d.commit()
        raise LoginProblem(error)
    monkeypatch.setattr(actions,"execute",execute)
    with Session(env.db) as d:
        if error=="rate_limited":
            with pytest.raises(RateLimited) as exc:
                ao.run_one(d,env.broker)
            assert exc.value.retry_after==3600
        else:
            assert ao.run_one(d,env.broker)
        result=d.get(AutoOrderRule,("A","A")).last_result
        assert result["state"]==expected
        assert result["uncertain"]==int(claimed)
        assert result["skipped"]==int(not claimed)


def test_login_failure_before_scan(rules,monkeypatch):
    from seller.real_login import LoginProblem
    env,s,state=rules
    assert s("admin").post(PATH,json=dict(BASE,enabled=True,confirm=True)).status_code==200
    def fail(*args,**kwargs):
        raise LoginProblem("source_unavailable")
    monkeypatch.setattr(ao,"verify_store",fail)
    with Session(env.db) as d:
        assert ao.run_one(d,env.broker)
        assert d.get(AutoOrderRule,("A","A")).last_result["state"]=="blocked"


def test_rate_limit_transport_and_readback(mcp_env,monkeypatch):
    import httpx
    from seller.mcp_read import request_json
    from seller.order_recovery import confirm_readback
    from test_foundation import cookies
    broker=mcp_env.broker
    jar=cookies("synthetic-A")
    target=actions.ArrangeOrder(account_id="A",store_id="A",order_id="ORDER-A")
    for response in (httpx.Response(429,headers={"Retry-After":"300"}),httpx.Response(200,json={"result":"fail","msg":"tooManyRequest"})):
        monkeypatch.setattr(broker,"_transport",httpx.MockTransport(lambda req:response))
        with pytest.raises(RateLimited): request_json(broker,jar,"POST","/api/test",{})
        with pytest.raises(RateLimited): actions.xhr(broker,jar,"search","ORDER-A")
        with pytest.raises(RateLimited): confirm_readback(broker,jar,target,"P","tiktok")


def test_arrange_rate_limit_retains_intent(rules,monkeypatch):
    from seller.order_actions import ARRANGE
    import httpx
    env,s,state=rules
    assert s("admin").post(PATH,json=dict(BASE,enabled=True,confirm=True)).status_code==200
    env.mode["auto_ready"]=True
    original=env.broker._transport
    def transport(req):
        if req.url.path==ARRANGE:
            return httpx.Response(429,headers={"Retry-After":"600"})
        return original.handle_request(req)
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(transport))
    with Session(env.db) as d:
        with pytest.raises(RateLimited):
            ao.run_one(d,env.broker)
        assert d.get(OrderWriteIntent,("A","A","ORDER-A"))
        assert d.get(AutoOrderRule,("A","A")).last_result["uncertain"]==1


def test_refresh_rate_limit_preserves_account(mcp_env,monkeypatch):
    from seller.mcp_read import run_account
    from seller.real_login import LoginProblem
    from seller.models import Session as LoginSession
    env=mcp_env
    def fail(*args,**kwargs):
        raise LoginProblem("rate_limited")
    monkeypatch.setattr(env.broker,"_verify_easyboss_login_locked",fail)
    env.mode["error"]="expiry-identity"
    with Session(env.db) as d:
        with pytest.raises(RateLimited):
            run_account(d,env.broker,"A","stores",{"platform":"shopee"})
        assert d.get(EasyBossAccount,"A").state=="active"
        assert d.get(LoginSession,"A")


@pytest.mark.parametrize("status,extra,expected",[
    ("cancelled",{},"cancelled"),("return",{},"cancelled"),
    ("to_ship",{},"verified"),("shipping",{},"verified"),("completed",{},"verified"),
    ("to_process",{"trackingNo":"R"},"verified"),("to_process",{"logisticsNo":"R"},"verified"),
    ("to_process",{"platformPackageStatus":"LOGISTICS_REQUEST_CREATED"},"waiting_tracking"),
    ("to_process",{},"ready"),("hold",{"isOnHoldOrder":True},"review"),
])
def test_live_automation_status(rules,status,extra,expected):
    from seller.auto_order_history import live_status
    env,_,_=rules
    rule=SimpleNamespace(**BASE,courier="")
    item=candidate(order_status=status,**extra)
    with Session(env.db) as d:
        assert live_status(d,env.broker,rule,"ORDER-A",lambda *args:{"orders":[item]})[0]==expected


def test_automation_ledger_history_and_identity(rules,monkeypatch):
    from seller import auto_order_history as ledger
    from seller.models import AuditLog
    env,s,_=rules
    assert s("admin").post(PATH,json=dict(BASE,enabled=True,confirm=True)).status_code==200
    clock=now()
    with Session(env.db) as d:
        rule=d.get(AutoOrderRule,("A","A"))
        for i in range(4):
            d.add(AuditLog(account_id="A",actor_id="admin",store_id="A",order_id="OLD",
                operation="order_arrange",outcome="started",channel="system",created_at=clock-timedelta(hours=3,minutes=2-i%2)))
        d.add(AuditLog(account_id="A",actor_id="admin",store_id="A",order_id="OLD",
            operation="order_arrange",outcome="unknown",channel="system",created_at=clock-timedelta(hours=1)))
        d.add(AuditLog(account_id="A",actor_id="admin",store_id="A",order_id="MANUAL",
            operation="order_arrange",outcome="started",channel="dashboard"))
        d.commit()
        old=ledger.history(d,"A","A")
        assert set(old)=={"OLD"} and old["OLD"]["attempts"]==4 and old["OLD"]["state"]=="review"
        assert ledger.due(old["OLD"])
        ledger.event(d,rule,"OLD","review","attempt_limit")
        assert not ledger.due(ledger.history(d,"A","A")["OLD"])
        ledger.event(d,rule,"NEW","started")
        d.add(AuditLog(account_id="A",actor_id="admin",store_id="A",order_id="NEW",
            operation="order_arrange",outcome="started",channel="system"))
        d.add(AuditLog(account_id="A",actor_id="admin",store_id="A",order_id="NEW",
            operation="order_arrange",outcome="unknown",channel="system",detail={"pending_tracking":True}))
        d.commit()
        new=ledger.history(d,"A","A")["NEW"]
        assert new["attempts"]==1 and new["state"]=="waiting_tracking" and not ledger.due(new)
        ledger.event(d,rule,"NEW","failed","rejected")
        new=ledger.history(d,"A","A")["NEW"]
        assert not ledger.due(new)
        monkeypatch.setattr(ledger,"now",lambda:clock+timedelta(minutes=6))
        assert ledger.due(new)
        ledger.event(d,rule,"NEW","failed","status_unavailable")
        assert not ledger.due(ledger.history(d,"A","A")["NEW"])
        ledger.event(d,rule,"NEW","verified","confirmed")
        assert not ledger.due(ledger.history(d,"A","A")["NEW"])
        ledger.event(d,rule,"NEW","failed","unconfirmed")
        assert ledger.history(d,"A","A")["NEW"]["state"]=="verified"
        for rows in ([],[candidate(shopId="B")],[candidate(platform="shopee")],
                     [candidate(platformOrderSn="OTHER")],[candidate(),candidate()]):
            with pytest.raises(BrokerError):
                ledger.live_status(d,env.broker,rule,"ORDER-A",lambda *args:{"orders":rows})
        d.add(OrderWriteIntent(account_id="A",store_id="A",order_id="ORDER-A",package_id="P"))
        d.commit()
        with pytest.raises(BrokerError):
            ledger.live_status(d,env.broker,rule,"ORDER-A",lambda *args:{"orders":[candidate(opOrderPackageId="OTHER")]})
        assert ledger.live_status(d,env.broker,rule,"ORDER-A",lambda *args:{"orders":[candidate(opOrderPackageId="P")]})[0]=="ready"
        assert {x["order_id"] for x in ledger.public_orders(d,rule)}=={"OLD","NEW"}
    response=s("admin").get(PATH,params={"account_id":"A"}).json()
    assert {x["order_id"] for x in response["rules"][0]["orders"]}=={"OLD","NEW"}


@pytest.mark.parametrize("scenario,expected,attempts",[
    ("ready","failed",2),("cancelled","cancelled",1),("processed","verified",1),
    ("capped","review",4),("pending","review",1),("review","review",1),
    ("unavailable","failed",1),("rate","failed",1),("booked","waiting_tracking",1),("queue_missing","failed",1),
])
def test_automation_reconciliation_before_retry(rules,monkeypatch,scenario,expected,attempts):
    from seller import auto_order_history as ledger
    from seller.shipping_contract import ShippingRejectedError
    env,s,state=rules
    assert s("admin").post(PATH,json=dict(BASE,enabled=True,confirm=True)).status_code==200
    read=ao.run_account
    calls=[]
    def reader(d,b,a,k,args):
        if k!="order_detail": return read(d,b,a,k,args)
        calls.append(("read",args["order_number"]))
        if scenario=="unavailable": raise BrokerError("synthetic failure")
        if scenario=="rate": raise RateLimited(400)
        status={"cancelled":"cancelled","processed":"shipping"}.get(scenario,"to_process")
        extra={"platformPackageStatus":"LOGISTICS_REQUEST_CREATED"} if scenario=="booked" else {}
        return {"orders":[candidate(order_status=status,**extra)]}
    def execute(*args,**kw):
        calls.append(("write",args[4].order_id))
        raise ShippingRejectedError("synthetic refusal")
    monkeypatch.setattr(ao,"run_account",reader)
    monkeypatch.setattr(actions,"execute",execute)
    monkeypatch.setattr(ledger,"now",lambda:now()+timedelta(hours=2))
    if scenario=="queue_missing":
        state["orders"]={"total":0,"complete":True,"orders":[]}
    with Session(env.db) as d:
        rule=d.get(AutoOrderRule,("A","A"))
        for _ in range(4 if scenario=="capped" else 1):
            ledger.event(d,rule,"ORDER-A","started")
        initial="waiting_tracking" if scenario=="pending" else "review" if scenario=="review" else "failed"
        ledger.event(d,rule,"ORDER-A",initial,"unconfirmed")
        if scenario=="rate":
            with pytest.raises(RateLimited): ao.run_one(d,env.broker)
        else:
            assert ao.run_one(d,env.broker)
        row=ledger.history(d,"A","A")["ORDER-A"]
        assert row["state"]==expected and row["attempts"]==attempts
        assert calls==([("read","ORDER-A"),("write","ORDER-A")] if scenario=="ready" else [("read","ORDER-A")])
        if scenario=="ready": assert row["reason"]=="rejected"
        if scenario=="queue_missing": assert row["reason"]=="queue_unavailable"


def test_automation_pending_response(rules,monkeypatch):
    from seller import auto_order_history as ledger
    from seller.shipping_contract import ShippingPendingError
    env,s,_=rules
    assert s("admin").post(PATH,json=dict(BASE,enabled=True,confirm=True)).status_code==200
    def execute(*args,**kw): raise ShippingPendingError("synthetic pending")
    monkeypatch.setattr(actions,"execute",execute)
    with Session(env.db) as d:
        assert ao.run_one(d,env.broker)
        assert ledger.history(d,"A","A")["ORDER-A"]["state"]=="waiting_tracking"
