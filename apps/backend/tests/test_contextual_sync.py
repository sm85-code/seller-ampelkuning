from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session as DB
from seller import contextual_sync as ctx, marketplace_pull as mp, sync_engine as eng
from seller.easyboss import BrokerError, RateLimited, Denied
from seller.models import EasyBossAccount, MarketplacePull, SyncDataset, User, Session, VerifiedStoreDirectory, StoreVisibility, now
from seller.native_actions import ORDER_NUMBER_SYNC, ORDER_SYNC, PRODUCT_SYNC
from test_dashboard import dashboard
from test_mcp import mcp_env
from test_foundation import db

def target(kind="order_numbers", platform="shopee", store_id="A", numbers=("N1","N2")):
    if kind=="orders":
        return ctx.Target(kind=kind)
    return ctx.Target(kind=kind,platform=platform,store_id=store_id,order_numbers=list(numbers) if kind=="order_numbers" else [])

@pytest.fixture
def prepared(dashboard):
    env,session=dashboard
    with DB(env.db) as d:
        for p in ("shopee","tiktok","lazada"):
            d.add(VerifiedStoreDirectory(account_id="A",platform=p,store_ids=["A","B"],removed_ids=[],verified_at=now()))
        d.commit()
    return env,session

def due(d, job):
    job.state={**job.state,"due":0}
    d.commit()

def enqueue(d,t=None):
    t=t or target()
    ctx.queue(d,d.get(User,"admin"),"A",[t])
    return d.get(MarketplacePull,("A",ctx.job_key({**t.model_dump(),"order_numbers":sorted(t.order_numbers)})))

def publish(d,job,rows=None):
    for key in ctx.keys_for(job.state["target"]):
        slot=d.get(SyncDataset,("A",key))
        slot.status="success";slot.synced_at=now();slot.error_code=None
        slot.snapshot=rows or [];slot.row_count=len(slot.snapshot)
    d.commit()

def test_contextual_permissions_validation_and_idempotency(prepared, monkeypatch):
    env,session=prepared
    a,b,s,st=(session(k) for k in ("admin","other","super","staff"))
    path="/api/sync/operations"
    body={"account_id":"A","targets":[target().model_dump()]}
    assert a.get(path,params={"account_id":"A","domain":"orders"}).json()=={"items":[]}
    for c in (b,st):
        assert c.post(path,json=body).status_code==403
        assert c.get(path,params={"account_id":"A","domain":"orders"}).status_code==403
    for invalid in (
        {"kind":"orders","platform":"shopee"},
        {"kind":"order_numbers","platform":"shopee","store_id":"A","order_numbers":[]},
        {"kind":"order_numbers","platform":"shopee","store_id":"A","order_numbers":["X","X"]},
        {"kind":"order_numbers","platform":"shopee","store_id":"A","order_numbers":[str(i) for i in range(21)]},
        {"kind":"products","platform":"shopee","store_id":"A","order_numbers":["N1"]},
        {"kind":"products","platform":"shopee"},
    ):
        assert a.post(path,json={"account_id":"A","targets":[invalid]}).status_code==422
    for targets in ([target(),target()], [target(),target(numbers=("N3",))], [target("orders"),target("products")]):
        assert a.post(path,json={"account_id":"A","targets":[t.model_dump() for t in targets]}).status_code==422
    assert a.post(path,json={"account_id":"A","targets":[target(store_id="missing").model_dump()]}).status_code==403
    with DB(env.db) as d:
        d.add(StoreVisibility(account_id="A",platform="shopee",store_id="B",hidden=True));d.commit()
    assert a.post(path,json={"account_id":"A","targets":[target(store_id="B").model_dump()]}).status_code==403
    assert a.post(path,json=body).status_code==202
    assert a.post(path,json=body).json()==a.get(path,params={"account_id":"A","domain":"orders"}).json()
    assert a.get(path,params={"account_id":"A","domain":"products"}).json()=={"items":[]}
    assert s.post(path,json={"account_id":"A","targets":[target("products").model_dump()]}).status_code==202
    with DB(env.db) as d:
        j=ctx.jobs(d,"A")[-1]
        assert ctx.gate(d,"A","orders:shopee")[0]=="pending"
        ctx.save(d,j,j.state,"success")
        stamp=j.state["last_success"]
        assert a.get(path,params={"account_id":"A","domain":"orders"}).json()["items"][0]["synced"]
        assert enqueue(d).state["last_success"]==stamp
        with pytest.raises(HTTPException):
            ctx.validate_access(d,d.get(User,"inactive"),"A",target().model_dump())
        with pytest.raises(HTTPException):
            ctx.validate_access(d,None,"A",target().model_dump())
        d.get(EasyBossAccount,"A").write_enabled=False;d.commit()
    assert a.post(path,json=body).status_code==403
    with DB(env.db) as d:
        d.get(EasyBossAccount,"A").write_enabled=True;d.commit()
        monkeypatch.setattr(ctx,"eligible",lambda *a:False)
        with pytest.raises(HTTPException):
            ctx.validate_access(d,d.get(User,"admin"),"A",target().model_dump())

@pytest.mark.parametrize("kind",["orders","order_numbers","products"])
def test_provider_native_contract(kind,monkeypatch):
    t=target(kind).model_dump()
    captured=[]
    def plan(b,c,k,args):
        captured.append((k,args.model_dump()))
        return {"orders":ORDER_SYNC,"order_numbers":ORDER_NUMBER_SYNC,"products":PRODUCT_SYNC}[k],({"rsyncDays":str(args.days)} if k=="orders" else {})
    monkeypatch.setattr(ctx,"plan",plan)
    monkeypatch.setattr(ctx,"store_check",lambda b,c,args: captured.append(("verified_store",args.store_id)))
    path,fields=ctx.provider_plan(None,[],"A",t)
    assert path=={"orders":ORDER_SYNC,"order_numbers":ORDER_NUMBER_SYNC,"products":PRODUCT_SYNC}[kind]
    if kind=="orders":
        assert captured[-1][1]["days"]==30 and fields=={"rsyncDays":"30"}
    elif kind=="order_numbers":
        assert captured[-1][1]["order_numbers"]==["N1","N2"]
    else:
        assert captured[0]==("verified_store","A") and captured[-1][1]["store_id"]=="A"

def test_provider_progress_must_advance(monkeypatch):
    old="2026-12-25 10:00:00";new="2026-12-25 10:01:00"
    p=target("products").model_dump();n=target().model_dump();a=target("orders").model_dump()
    product=[False,old]
    monkeypatch.setattr(ctx,"product_state",lambda *x:tuple(product))
    assert ctx.provider_ready(None,[],p)==(True,old)
    assert ctx.provider_finished(None,[],p,old,{})==(False,False)
    product[:]=[True,new];assert ctx.provider_ready(None,[],p)==(False,new)
    assert ctx.provider_finished(None,[],p,old,{})==(False,False)
    product[0]=False;assert ctx.provider_finished(None,[],p,old,{})==(True,False)
    row={"gmtOpEnd":old,"result":"success","percentage":100,"failCount":0,"successCount":2}
    progress=[100,{"A":row}]
    monkeypatch.setattr(ctx,"order_state",lambda *x:tuple(progress))
    assert ctx.provider_ready(None,[],n)==(True,{"A":{"gmtOpStart":None,"gmtOpEnd":old}})
    assert ctx.provider_finished(None,[],n,{"A":old},{})==(False,False)
    row["gmtOpEnd"]=new;progress[0]=50
    assert ctx.provider_ready(None,[],n)[0] is False
    assert ctx.provider_finished(None,[],n,{"A":old},{})==(False,False)
    progress[0]=100
    assert ctx.provider_finished(None,[],n,{"A":old},{})==(True,False)
    proof={"dispatch_accepted":True,"dispatched_at":datetime(2026,12,25,2,0,tzinfo=timezone.utc).timestamp()}
    assert ctx.provider_finished(None,[],a,{"A":old},proof)==(True,False)
    row["failCount"]=1
    assert ctx.provider_finished(None,[],n,{"A":old},{})==(True,True)
    assert ctx.provider_finished(None,[],a,{"A":old},proof)==(True,True)
    row["failCount"]=0;row["successCount"]=1
    assert ctx.provider_finished(None,[],n,{"A":old},{})==(True,True)

@pytest.mark.parametrize("kind,missing", [("order_numbers",False),("order_numbers",True),("orders",False),("products",False)])
def test_worker_reserves_dispatch_polls_and_publishes(prepared,monkeypatch,kind,missing):
    env,_=prepared
    called=[];ready=[False];finished=[False,False]
    monkeypatch.setattr(ctx,"provider_ready",lambda *a:(ready[0],"old"))
    monkeypatch.setattr(ctx,"provider_plan",lambda *a:("/native",{"synthetic":"fields"}))
    monkeypatch.setattr(ctx,"provider_finished",lambda *a:tuple(finished))
    def dispatch(d,b,c,aid,op,path,fields,**kwargs):
        assert not d.in_transaction()
        job=ctx.jobs(d,aid,True)[0]
        assert job.state["phase"]=="poll" and job.status=="running"
        called.append((aid,op,path,kwargs))
        return "accepted",{}
    monkeypatch.setattr(ctx,"dispatch_sync",dispatch)
    with DB(env.db) as d:
        assert not ctx.process_one(d,env.broker)
        job=enqueue(d,target(kind))
        # Existing automatic worker must finish its own reservation first.
        native=MarketplacePull(account_id="A",scope="orders",status="running",started_at=now(),state={})
        d.add(native);d.commit()
        assert ctx.process_one(d,env.broker) and job.status=="queued" and not called
        assert job.state["reason"]==ctx.WAITING_AUTOMATIC
        d.delete(native);d.commit();due(d,job)
        monkeypatch.setattr(ctx,"prior_native_idle",lambda *a:True)
        assert ctx.process_one(d,env.broker) and job.status=="queued" and not called
        ready[0]=True;due(d,job)
        assert ctx.process_one(d,env.broker) and job.status=="running"
        assert len(called)==1 and called[0][1]=="contextual_"+kind
        ds=ctx.keys_for(job.state["target"])[0]
        assert ctx.gate(d,"A",ds)[0]=="pending"
        unrelated="orders:shopee" if kind=="products" else "products:shopee:onsale"
        assert ctx.gate(d,"A",unrelated) is None
        due(d,job);assert ctx.process_one(d,env.broker) and len(called)==1
        finished[:]=[True,False];due(d,job)
        assert ctx.process_one(d,env.broker) and job.state["phase"]=="local"
        assert ctx.gate(d,"A",ds)[0]==("success" if kind=="orders" else "local_only")
        due(d,job);assert ctx.process_one(d,env.broker) and job.status=="running"
        publish(d,job,[{"shopId":"A","platformOrderSn":"N1"},{"shopId":"B" if missing else "A","platformOrderSn":"N2"}])
        due(d,job);assert ctx.process_one(d,env.broker)
        assert job.status==("failed" if missing else "success")
        assert bool(ctx.view(job)["synced_at"]) is not missing
        assert len(called)==1 and ctx.gate(d,"A",ds) is None

@pytest.mark.parametrize("outcome,reason",[
 ("rejected","Permintaan Ditolak Marketplace"),("session_expired","Sesi Tidak Tersedia"),
 ("rate_limited","Batas Permintaan Marketplace"),("unknown",None),
])
def test_dispatch_outcome(prepared,monkeypatch,outcome,reason):
    env,_=prepared
    monkeypatch.setattr(ctx,"provider_ready",lambda *a:(True,{}))
    monkeypatch.setattr(ctx,"provider_plan",lambda *a:("/native",{}))
    calls=[]
    monkeypatch.setattr(ctx,"dispatch_sync",lambda *a,**k:(calls.append(1) or (outcome,{"retry_after":30})))
    monkeypatch.setattr(ctx,"provider_finished",lambda *a:(True,True))
    with DB(env.db) as d:
        job=enqueue(d)
        assert ctx.process_one(d,env.broker)
        assert ctx.view(job)["reason"]==reason
        if outcome in ("rate_limited","unknown"):
            assert job.state["phase"]=="poll" and job.status=="running"
            due(d,job);assert ctx.process_one(d,env.broker)
            assert job.state["reason"]=="Sinkronisasi Marketplace Gagal"
        assert job.status=="failed" and len(calls)==1

@pytest.mark.parametrize("phase,error,reason",[
 ("init",BrokerError("secret"),"Marketplace Belum Merespons"),
 ("poll",BrokerError("secret"),"Marketplace Belum Merespons"),
 ("init",RateLimited(90),"Batas Permintaan Marketplace"),
 ("poll",RateLimited(90),"Batas Permintaan Marketplace"),
 ("init",Denied("secret"),"Akses Atau Sesi Tidak Tersedia"),
])
def test_read_failures(prepared,monkeypatch,phase,error,reason):
    env,_=prepared
    def raised(*args): raise error
    monkeypatch.setattr(ctx,"provider_ready",raised)
    monkeypatch.setattr(ctx,"provider_finished",raised)
    with DB(env.db) as d:
        job=enqueue(d)
        job.status="running" if phase=="poll" else "queued"
        job.state={**job.state,"phase":phase,"baseline":{}}
        d.commit()
        assert ctx.process_one(d,env.broker)
        assert job.state["reason"]==reason and "secret" not in str(ctx.view(job))
        assert job.status==("failed" if isinstance(error,Denied) else "running" if phase=="poll" else "queued")

@pytest.mark.parametrize("mode",["timeout","inactive","missing_session","changed_session"])
def test_fail_closed_before_dispatch(prepared,monkeypatch,mode):
    env,_=prepared
    monkeypatch.setattr(ctx,"provider_ready",lambda *a:(True,{}))
    monkeypatch.setattr(ctx,"provider_plan",lambda *a:("/native",{}))
    monkeypatch.setattr(ctx,"dispatch_sync",lambda *a,**k:pytest.fail("must not dispatch"))
    with DB(env.db) as d:
        job=enqueue(d)
        if mode=="timeout":
            job.state={**job.state,"deadline":0}
        elif mode=="inactive":
            d.get(User,"admin").active=False
        elif mode=="missing_session":
            d.delete(d.get(Session,"A"))
        else:
            original=ctx.save
            def changed(db,job,state,*a,**kw):
                result=original(db,job,state,*a,**kw)
                if state["phase"]=="poll":
                    db.get(Session,"A").cookie_ciphertext="changed";db.commit()
                return result
            monkeypatch.setattr(ctx,"save",changed)
        d.commit()
        assert ctx.process_one(d,env.broker)
        assert job.status=="failed"


def test_targeted_catalog_worker_preserves_account_stamp(prepared, monkeypatch):
    env,_=prepared
    ds="products:shopee:onsale"
    def read(d,b,aid,key,args):
        if key=="stores":
            return {"stores":[{"shopId":"A"}],"complete":True,"total":1}
        return {"products":[{"shopId":"A","itemId":"P","platformItemId":"I",
                             "status":"onsale","stock_source":"unverified"}],
                "complete":True,"total":1}
    monkeypatch.setattr(eng,"run_account",read)
    with DB(env.db) as d:
        job=enqueue(d,target("products"))
        job.state={**job.state,"phase":"local"}
        job.status="running"
        eng.enqueue(d,"A",ds)
        slot=d.get(SyncDataset,("A",ds))
        old=now()-timedelta(days=1)
        slot.marketplace_synced_at=old
        d.commit()
        assert eng.refresh_one(d,env.broker,True)
        d.refresh(slot)
        assert slot.status=="success"
        assert slot.error_code is None
        assert slot.marketplace_error=="marketplace_stock_unverified"
        assert slot.marketplace_failed_stores==[]
        assert mp.utc(slot.marketplace_synced_at)==mp.utc(old)


def test_verified_snapshot_status_and_previous_manual_failure(prepared):
    env,_=prepared
    with DB(env.db) as d:
        job=enqueue(d)
        ctx.save(d,job,job.state,"failed","Waktu Verifikasi Habis")
        old=now()-timedelta(hours=1)
        new=now()+timedelta(seconds=1)
        eng.enqueue_many(d,"A",["orders:shopee","orders:tiktok","orders:lazada",
                               "products:shopee:onsale","products:shopee:offline"])
        for key in ("orders:shopee","orders:tiktok","orders:lazada","products:shopee:onsale","products:shopee:offline"):
            slot=d.get(SyncDataset,("A",key))
            slot.status="success";slot.synced_at=new;slot.marketplace_synced_at=old
            slot.updated_at=new;slot.snapshot=[];slot.row_count=0
        slot=d.get(SyncDataset,("A","orders:shopee"))
        slot.snapshot=[{"shopId":"A","platformOrderSn":"N1"},{"shopId":"A","platformOrderSn":"N2"}]
        slot.row_count=2
        d.commit()
        items=ctx.status(d,"A","orders")
        assert items[0]["synced"] and items[0]["progress_status"]=="failed"
        assert items[0]["reason"]=="Waktu Verifikasi Habis"
        assert any(x.get("baseline") and x["kind"]=="orders" and x["synced"] for x in items)
        assert any(x.get("baseline") and x["store_id"]=="A" and x["synced"] for x in items)
        slot.marketplace_synced_at=new;d.commit()
        assert ctx.status(d,"A","orders")[0]["progress_status"]=="success"
        slot.snapshot=[];slot.row_count=0;d.commit()
        assert not ctx.status(d,"A","orders")[0]["synced"]
        d.add(StoreVisibility(account_id="A",platform="shopee",store_id="B",hidden=True))
        prod=d.get(SyncDataset,("A","products:shopee:onsale"))
        prod.marketplace_failed_stores=["A"];prod.status="failed";prod.error_code="marketplace_stock_unverified"
        d.commit()
        states=ctx.status(d,"A","products")
        assert len(states)==1 and states[0]["store_id"]=="A"
        assert not states[0]["synced"] and states[0]["progress_status"]=="failed"
        prod.marketplace_failed_stores=[];prod.status="running";prod.error_code=None
        d.commit()
        assert ctx.status(d,"A","products")[0]["progress_status"]=="running"
        prod.status="queued";d.commit()
        assert ctx.status(d,"A","products")[0]["progress_status"]=="queued"
        prod.status="success";prod.marketplace_error="marketplace_pending";d.commit()
        assert ctx.status(d,"A","products")[0]["progress_status"]=="queued"
        prod.marketplace_error=None
        d.delete(d.get(VerifiedStoreDirectory,("A","shopee")));d.commit()
        assert ctx.status(d,"A","products")==[]


def test_manual_progress_is_observed_not_poll_timestamp(prepared,monkeypatch):
    env,_=prepared
    with DB(env.db) as d:
        job=enqueue(d,target("orders"))
        assert ctx.view(job)["progress_status"]=="queued"
        state=dict(job.state)
        state.update(phase="poll",provider_progress=35)
        ctx.save(d,job,state)
        before=ctx.view(job)
        assert (before["progress_done"],before["progress_total"],before["progress_unit"])==(0,1+len(ctx.keys_for(job.state["target"])),"Tahap")
        ctx.save(d,job,dict(job.state))
        assert ctx.view(job)["progress_at"]==before["progress_at"]
        state=dict(job.state);state["provider_progress"]=50
        ctx.save(d,job,state)
        assert ctx.view(job)["progress_done"]==0
    old="2026-12-25 10:00:00"
    row={"gmtOpEnd":old,"result":"success","percentage":100,"failCount":0,"successCount":2}
    response=[40,{"A":row}]
    monkeypatch.setattr(ctx,"order_state",lambda *a:tuple(response))
    state={"dispatch_accepted":True,"dispatched_at":datetime(2026,12,25,2,0,tzinfo=timezone.utc).timestamp()}
    assert ctx.provider_finished(None,[],target("orders").model_dump(),{"A":old},state)==(False,False)
    assert state["provider_progress"]==40 and state["active_observed"]
    response[0]=100
    assert ctx.provider_finished(None,[],target("orders").model_dump(),{"A":old},state)==(True,False)
    row["percentage"]="unknown"
    assert ctx.provider_finished(None,[],target().model_dump(),{"A":old},{})==(False,False)


def test_idle_provider_result_does_not_claim_completion(prepared, monkeypatch):
    env,_=prepared
    old="2026-12-25 10:00:00"
    row={"gmtOpEnd":old,"result":"success","percentage":100,"failCount":0,"successCount":2}
    response=[100,{"A":row}]
    monkeypatch.setattr(ctx,"order_state",lambda *a:tuple(response))
    with DB(env.db) as d:
        job=enqueue(d)
        job.status="running"
        job.state={**job.state,"phase":"poll","baseline":{"A":old},"due":0}
        d.commit()
        assert ctx.process_one(d,env.broker)
        assert job.status=="running" and job.state["reason"]=="Menunggu Verifikasi Marketplace"
        assert ctx.view(job)["progress_done"]==0
        job.state={**job.state,"idle_since":now().timestamp()-121,"due":0}
        d.commit()
        assert ctx.process_one(d,env.broker)
        assert job.status=="failed" and job.state["reason"]=="Marketplace Tidak Mengonfirmasi Sinkronisasi"
    state={}
    row["percentage"]=50
    response[0]=50
    assert ctx.provider_finished(None,[],target().model_dump(),{"A":old},state)==(False,False)
    row["percentage"]=100
    response[0]=100
    assert ctx.provider_finished(None,[],target().model_dump(),{"A":old},state)==(True,False)
    response[0]=50
    assert ctx.provider_finished(None,[],target().model_dump(),{"A":old},state)==(False,False)
    assert "idle_since" not in state


def test_native_status_not_left_running_by_old_pending_snapshot(prepared):
    env,_=prepared
    with DB(env.db) as d:
        t=now()
        slot=SyncDataset(account_id="A",dataset="orders:shopee",status="success",
                         synced_at=t,marketplace_synced_at=t-timedelta(hours=2),
                         marketplace_error="marketplace_pending",updated_at=t)
        d.add(slot)
        pull=MarketplacePull(account_id="A",scope="orders",status="failed",started_at=t,
                             finished_at=t,state={})
        d.add(pull);d.commit()
        state=ctx.snapshot_progress([slot],marketplace=True,pull=pull)
        assert state["progress_status"]=="failed" and not state["pending"]
        assert state["snapshot_at"]>state["synced_at"]
        pull.status="running";d.commit()
        assert ctx.snapshot_progress([slot],marketplace=True,pull=pull)["progress_status"]=="running"


def test_global_progress_preserves_latest_and_oldest_verified_scope(prepared):
    env,_=prepared
    with DB(env.db) as d:
        job=enqueue(d,target("orders"))
        t=now()
        eng.enqueue_many(d,"A",["orders:shopee","orders:tiktok","orders:lazada"])
        for platform in ("shopee","tiktok","lazada"):
            slot=d.get(SyncDataset,("A","orders:"+platform))
            slot.status="success"
            slot.synced_at=t
            slot.updated_at=t
            slot.marketplace_synced_at=None if platform=="lazada" else t
        d.commit()
        first=ctx.status(d,"A","orders")[0]
        assert not first["synced"] and first["snapshot_at"]==ctx.utc(t).isoformat()
        slot=d.get(SyncDataset,("A","orders:lazada"))
        slot.marketplace_synced_at=t-timedelta(hours=7)
        d.commit()
        second=ctx.status(d,"A","orders")[0]
        assert second["synced"] and second["latest_synced_at"]>second["synced_at"]
        assert second["snapshot_at"]==ctx.utc(t).isoformat()
        assert second["progress_status"]=="queued"


def test_worker_expires_overdue_pulls_even_when_not_due(prepared):
    env,_=prepared
    with DB(env.db) as d:
        t=now()
        job=enqueue(d)
        job.status="running"
        job.state={**job.state,"phase":"poll","deadline":t.timestamp()-1,"due":t.timestamp()+300}
        d.add(MarketplacePull(account_id="A",scope="orders",status="running",started_at=t-timedelta(minutes=20),
                              state={"phase":"poll","deadline":t.timestamp()-1,"failed":[]}))
        eng.enqueue_many(d,"A",["orders:shopee"])
        slot=d.get(SyncDataset,("A","orders:shopee"))
        slot.status="success";slot.synced_at=t;slot.marketplace_synced_at=t-timedelta(hours=1)
        slot.marketplace_error="marketplace_pending";slot.snapshot=[];slot.row_count=0
        d.commit()
        d.add(MarketplacePull(account_id="A",scope="products:shopee",status="running",
                              started_at=t-timedelta(minutes=6),state={"phase":"init","failed":[]}))
        d.commit()
        mp.expire_pulls(d)
        assert d.get(MarketplacePull,("A","products:shopee")).status=="failed"
        pull=d.get(MarketplacePull,("A","orders"))
        assert pull.status==job.status=="failed"
        assert job.state["reason"]=="Waktu Verifikasi Habis"
        assert pull.state["error"]=="marketplace_deadline_exceeded"
        status=ctx.snapshot_progress([slot],marketplace=True,pull=pull)
        assert not status["pending"] and status["reason"]=="Waktu Verifikasi Marketplace Habis"
        assert status["synced"] and slot.snapshot==[]
        assert enqueue(d).status=="queued"
        mp.expire_pulls(d)
        assert job.status=="queued"


def test_native_publication_progress_counts_verified_current_run(prepared):
    env,_=prepared
    with DB(env.db) as d:
        t=now()
        pull=MarketplacePull(account_id="A",scope="orders",status="running",started_at=t,state={"phase":"poll"})
        d.add(pull)
        eng.enqueue_many(d,"A",["orders:shopee","orders:tiktok","orders:lazada"])
        slots=[d.get(SyncDataset,("A","orders:"+p)) for p in ("shopee","tiktok","lazada")]
        for s in slots:
            s.status="success";s.synced_at=t;s.marketplace_synced_at=t-timedelta(hours=1)
            s.marketplace_error="marketplace_pending"
        d.commit()
        assert ctx.snapshot_progress(slots,marketplace=True,pull=pull)["progress_done"]==0
        pull.status="success";pull.finished_at=t
        d.commit()
        p=ctx.snapshot_progress(slots,marketplace=True,pull=pull)
        assert (p["progress_done"],p["progress_total"])==(1,4)
        for i,s in enumerate(slots):
            s.marketplace_error=None;s.marketplace_synced_at=t
            d.commit()
            p=ctx.snapshot_progress(slots,marketplace=True,pull=pull)
            assert p["progress_done"]==2+i
        assert p["progress_status"]=="success"


@pytest.mark.parametrize("error,reason",[
    ("marketplace_stock_unverified","Stok Produk Belum Terverifikasi"),
    ("upstream_unavailable","Pembacaan Data Lokal Gagal"),
])
def test_local_terminal_failure_releases_other_platform(prepared,error,reason):
    env,_=prepared
    with DB(env.db) as d:
        job=enqueue(d,target("products"))
        job.status="running"
        job.state={**job.state,"phase":"local","local_since":now().timestamp(),"completed":2}
        eng.enqueue_many(d,"A",ctx.keys_for(job.state["target"]))
        slot=d.get(SyncDataset,("A","products:shopee:onsale"))
        slot.status="failed";slot.error_code=error
        slot.updated_at=now()-timedelta(minutes=1)
        d.commit()
        assert ctx.gate(d,"A","products:tiktok:onsale") is None
        assert ctx.process_one(d,env.broker) and job.status=="running"
        slot.updated_at=now();d.commit();due(d,job)
        assert ctx.process_one(d,env.broker) and job.status=="failed"
        assert job.state["reason"]==reason
        assert ctx.gate(d,"A","products:shopee:onsale") is None


@pytest.mark.parametrize("accepted,missing",[ (True,False),(True,True),(False,False)])
def test_idle_targeted_order_fallback_requires_accepted_dispatch_and_fresh_exact_snapshot(prepared,monkeypatch,accepted,missing):
    env,_=prepared
    old="2026-12-25 10:00:00"
    row={"gmtOpEnd":old,"result":"success","percentage":100,"failCount":0,"successCount":2}
    monkeypatch.setattr(ctx,"order_state",lambda *a:(100,{"A":row}))
    with DB(env.db) as d:
        job=enqueue(d)
        job.status="running"
        job.state={**job.state,"phase":"poll","baseline":{"A":old},"due":0,
                   "dispatch_accepted":accepted,"idle_since":now().timestamp()-121}
        d.commit()
        assert ctx.process_one(d,env.broker)
        if not accepted:
            assert job.status=="failed"
            return
        assert job.state["phase"]=="local" and job.status=="running"
        publish(d,job,[{"shopId":"A","platformOrderSn":"N1"},{"shopId":"B" if missing else "A","platformOrderSn":"N2"}])
        due(d,job);assert ctx.process_one(d,env.broker)
        assert job.status==("failed" if missing else "success")


def test_partial_stock_warning_does_not_block_contextual_success(prepared):
    env,_=prepared
    with DB(env.db) as d:
        job=enqueue(d,target("products"))
        job.status="running"
        job.state={**job.state,"phase":"local","local_since":now().timestamp()}
        eng.enqueue_many(d,"A",ctx.keys_for(job.state["target"]))
        publish(d,job)
        slots=[d.get(SyncDataset,("A",key)) for key in ctx.keys_for(job.state["target"])]
        for slot in slots:
            slot.marketplace_synced_at=now()
        slots[0].marketplace_error="marketplace_stock_unverified"
        d.commit()
        assert ctx.snapshot_progress(slots,marketplace=True)["progress_status"]=="success"
        assert ctx.process_one(d,env.broker) and job.status=="success"


@pytest.mark.parametrize("accepted,reset,advanced,failed,expected",[
    (True,False,True,False,(True,False)),
    (True,False,False,False,(False,False)),
    (True,True,False,False,(True,False)),
    (False,True,True,False,(False,False)),
    (True,False,True,True,(True,True)),
])
def test_contextual_all_orders_shares_account_completion_rule(monkeypatch,accepted,reset,advanced,failed,expected):
    old="2026-12-31 20:58:39"
    new="2026-12-31 21:06:05"
    baseline={"A":old,"B":old}
    row={"gmtOpEnd":old,"result":"success","percentage":100,"failCount":0}
    response=[0,{}] if reset else [100,{}]
    monkeypatch.setattr(ctx,"order_state",lambda *a:tuple(response))
    state={"dispatch_accepted":accepted,"dispatched_at":datetime(2026,12,31,13,6,5,tzinfo=timezone.utc).timestamp()}
    t=target("orders").model_dump()
    if reset:
        assert ctx.provider_finished(None,[],t,baseline,state)==(False,False)
        assert bool(state.get("active_observed"))==accepted
    response[:]=[100,{"A":{**row,"gmtOpEnd":new if advanced else old},"B":{**row,"failCount":int(failed)}}]
    assert ctx.provider_finished(None,[],t,baseline,state)==expected


@pytest.mark.parametrize("mode",["fresh","no_native_stamp","stale","local_error","store_error","missing","active_manual","retrying","real_failure"])
def test_order_warning_requires_fresh_local_success_and_no_operation_evidence(prepared,monkeypatch,mode):
    env,_=prepared
    t=now()
    monkeypatch.setattr(ctx,"now",lambda:t)
    with DB(env.db) as d:
        slot=eng.enqueue(d,"A","orders:shopee")
        slot.status="success"
        slot.snapshot=[];slot.row_count=0
        slot.synced_at=slot.updated_at=t-timedelta(minutes=2)
        slot.marketplace_synced_at=None if mode=="no_native_stamp" else t-timedelta(hours=1)
        slot.marketplace_error="marketplace_unverified"
        pull=MarketplacePull(account_id="A",scope="orders",status="failed",started_at=t-timedelta(minutes=15),
                             finished_at=t,state={"error":"marketplace_unverified","no_operation_evidence":mode!="real_failure",
                                                  "retryable":mode=="retrying"})
        d.add(pull)
        if mode=="stale":
            slot.synced_at=t-timedelta(minutes=41)
        elif mode=="local_error":
            slot.status="failed";slot.error_code="upstream_unavailable"
        elif mode=="store_error":
            slot.status="failed";slot.error_code="marketplace_store_failed";slot.marketplace_failed_stores=["A"]
        elif mode=="real_failure":
            slot.status="failed";slot.error_code="marketplace_unverified"
        d.commit()
        result=ctx.snapshot_progress([slot,None] if mode=="missing" else [slot],marketplace=True,pull=pull,manual_active=mode=="active_manual")
        if mode in ("fresh","no_native_stamp"):
            assert result["progress_status"] is None and not result["pending"]
            assert result["reason"]=="Sinkron Marketplace Belum Terverifikasi"
            assert result["synced"]==(mode=="fresh")
            assert result["progress_done"]<result["progress_total"]
            assert result["snapshot_at"]==ctx.utc(slot.synced_at).isoformat()
            assert result["synced_at"]==(ctx.utc(slot.marketplace_synced_at).isoformat() if mode=="fresh" else None)
        elif mode=="retrying":
            assert result["progress_status"]=="queued" and result["pending"]
        else:
            assert result["reason"]!="Sinkron Marketplace Belum Terverifikasi"
            if mode in ("stale","local_error","store_error","missing","real_failure"):
                assert result["progress_status"]=="failed"


def test_historical_manual_success_does_not_hide_fresh_order_warning(prepared,monkeypatch):
    env,_=prepared
    t=now()
    monkeypatch.setattr(ctx,"now",lambda:t)
    with DB(env.db) as d:
        job=enqueue(d,target("orders"))
        old=t-timedelta(hours=1)
        job.status="success";job.finished_at=old
        job.state={**job.state,"last_success":old.isoformat(),"progress_at":old.isoformat()}
        for slot in eng.enqueue_many(d,"A",ctx.keys_for(job.state["target"])):
            slot.status="success";slot.synced_at=t;slot.updated_at=t
            slot.marketplace_synced_at=old;slot.marketplace_error="marketplace_unverified"
            slot.snapshot=[];slot.row_count=0
        d.add(MarketplacePull(account_id="A",scope="orders",status="failed",started_at=t-timedelta(minutes=15),
                              finished_at=t,state={"error":"marketplace_unverified","no_operation_evidence":True}))
        d.commit()
        item=ctx.status(d,"A","orders")[0]
        assert item["progress_status"] is None and item["reason"]=="Sinkron Marketplace Belum Terverifikasi"
        assert item["synced_at"]==old.isoformat() and not item["pending"]


@pytest.mark.parametrize("interval,age,warning",[
    (30,25,True),(30,39,True),(30,40,False),(30,41,False),
    (5,14,True),(5,16,False),(None,25,True),(None,41,False),
])
def test_order_warning_freshness_follows_each_slot_schedule(prepared,monkeypatch,interval,age,warning):
    env,_=prepared
    t=now()
    monkeypatch.setattr(ctx,"now",lambda:t)
    with DB(env.db) as d:
        slots=eng.enqueue_many(d,"A",["orders:shopee","orders:tiktok","orders:lazada"])
        old=t-timedelta(hours=1)
        for slot in slots:
            slot.status="success";slot.synced_at=t-timedelta(minutes=2);slot.updated_at=t
            slot.marketplace_synced_at=old;slot.marketplace_error="marketplace_unverified"
            slot.snapshot=[];slot.row_count=0
        slots[1].interval_minutes=interval
        slots[1].synced_at=t-timedelta(minutes=age)
        pull=MarketplacePull(account_id="A",scope="orders",status="failed",started_at=old,
                             finished_at=t,state={"error":"marketplace_unverified","no_operation_evidence":True})
        d.add(pull);d.commit()
        for group in (slots,[slots[1]]):
            view=ctx.snapshot_progress(group,marketplace=True,pull=pull)
            assert view["progress_status"]==(None if warning else "failed")
            assert view["reason"]==("Sinkron Marketplace Belum Terverifikasi" if warning else "Sinkronisasi Belum Terverifikasi")
            assert not view["pending"]
            assert view["synced_at"]==old.isoformat()
            assert view["snapshot_at"]==max(ctx.utc(slot.synced_at) for slot in group).isoformat()


@pytest.mark.parametrize("variant,warning",[
    ("legacy",True),("explicit_false",False),("not_accepted",False),("active",False),
    ("progress",False),("advanced",False),("failed_store",False),("missing_observed",False),
    ("missing_active",False),("missing_failed",False),("other_error",False),
    ("local_error",False),("store_error",False),("stale",False),
])
def test_legacy_failed_order_snapshot_warning_without_migration(prepared,monkeypatch,variant,warning):
    env,_=prepared
    t=now()
    monkeypatch.setattr(ctx,"now",lambda:t)
    with DB(env.db) as d:
        slot=eng.enqueue(d,"A","orders:shopee")
        slot.status="failed";slot.error_code=slot.marketplace_error="marketplace_unverified"
        slot.synced_at=t-timedelta(minutes=25);slot.updated_at=t
        slot.marketplace_synced_at=t-timedelta(hours=1)
        slot.snapshot=[];slot.row_count=0
        state={"error":"marketplace_unverified","dispatch_accepted":True,"active_observed":False,
               "last_observed":{"progress":100,"completion_advanced":0},"failed":[]}
        if variant=="explicit_false": state["no_operation_evidence"]=False
        elif variant=="not_accepted": state["dispatch_accepted"]=False
        elif variant=="active": state["active_observed"]=True
        elif variant=="progress": state["last_observed"]["progress"]=99
        elif variant=="advanced": state["last_observed"]["completion_advanced"]=1
        elif variant=="failed_store": state["failed"]=["A"]
        elif variant=="missing_observed": state.pop("last_observed")
        elif variant=="missing_active": state.pop("active_observed")
        elif variant=="missing_failed": state.pop("failed")
        elif variant=="other_error": state["error"]="marketplace_store_failed"
        elif variant=="local_error": slot.error_code="upstream_unavailable"
        elif variant=="store_error": slot.marketplace_failed_stores=["A"]
        elif variant=="stale": slot.synced_at=t-timedelta(minutes=41)
        pull=MarketplacePull(account_id="A",scope="orders",status="failed",started_at=t-timedelta(minutes=25),
                             finished_at=t-timedelta(minutes=10),state=state)
        d.add(pull);d.commit()
        view=ctx.snapshot_progress([slot],marketplace=True,pull=pull)
        assert view["progress_status"]==(None if warning else "failed")
        assert view["reason"]==("Sinkron Marketplace Belum Terverifikasi" if warning else "Sinkronisasi Belum Terverifikasi")
        assert view["snapshot_at"]==ctx.utc(slot.synced_at).isoformat()
        assert slot.status=="failed" and pull.status=="failed" and pull.state==state


def native_order_pull(d,t,**state):
    old="2026-12-30 12:00:00"
    pull=MarketplacePull(account_id="A",scope="orders",status="running",started_at=t-timedelta(minutes=1),
        state={"phase":"poll","automatic":True,"baseline":{"A":old},"failed":[],
               "dispatch_accepted":True,"active_observed":False,"dispatched_at":(t-timedelta(minutes=1)).timestamp(),
               "deadline":(t+timedelta(minutes=14)).timestamp(),"next_poll_at":t.timestamp(),**state})
    d.add(pull);d.commit()
    return pull


@pytest.mark.parametrize("kind,progress,advance",[
    ("order_numbers",100,False),("order_numbers",100,True),("products",100,False),
    ("order_numbers",35,False),("order_numbers",0,False),
])
def test_manual_priority_reconciles_native_pull_before_dispatch(prepared,monkeypatch,kind,progress,advance):
    env,_=prepared
    t=now()
    clock=[t]
    monkeypatch.setattr(ctx,"now",lambda:clock[0])
    monkeypatch.setattr(mp,"now",lambda:clock[0])
    calls=[]
    result=[progress]
    old="2026-12-30 12:00:00"
    end=t.astimezone(timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M:%S") if advance else old
    def status(b,c,m,path,args):
        calls.append(path)
        assert path==mp.ORDER_STATUS
        return {"result":"success","rsyncOpOrderPercentage":result[0],
                "shopIdAndRsyncOpOrderResultMap":{"A":{"gmtOpEnd":end,"result":"success","percentage":100,"failCount":0}}}
    monkeypatch.setattr(mp,"request_json",status)
    monkeypatch.setattr(ctx,"provider_ready",lambda *a:(True,{}))
    monkeypatch.setattr(ctx,"provider_plan",lambda *a:("/manual",{}))
    monkeypatch.setattr(ctx,"dispatch_sync",lambda *a,**kw:(calls.append("/manual") or ("accepted",{})))
    monkeypatch.setattr(ctx,"provider_finished",lambda *a:(False,False))
    with DB(env.db) as d:
        slot=eng.enqueue(d,"A","orders:shopee")
        slot.priority=eng.AUTOMATIC;d.commit()
        pull=native_order_pull(d,t)
        job=enqueue(d,target(kind))
        due(d,job)
        assert ctx.process_one(d,env.broker)
        if progress<100:
            assert job.status=="queued" and job.state["reason"]==ctx.WAITING_AUTOMATIC
            assert pull.status=="running" and pull.state["active_observed"] is True
            assert calls==[mp.ORDER_STATUS]
            # Live status changes to idle: next worker cycle reconciles normally.
            result[0]=100;clock[0]+=timedelta(seconds=8);due(d,job)
            assert ctx.process_one(d,env.broker)
            assert pull.status=="success"
        else:
            assert pull.status==("success" if advance else "failed")
            if not advance:
                assert pull.state["manual_priority_yield"] and pull.state["no_operation_evidence"]
                assert pull.state["error"]=="marketplace_unverified"
        assert job.status=="running" and job.state["dispatch_accepted"]
        assert calls.count("/manual")==1 and mp.ORDER_SYNC not in calls
        due(d,job);assert ctx.process_one(d,env.broker)
        assert calls.count("/manual")==1


def test_queued_manual_blocks_new_native_dispatch_and_other_account_is_serviced(prepared,monkeypatch):
    env,_=prepared
    t=now()
    calls=[]
    monkeypatch.setattr(mp,"request_json",lambda *a:pytest.fail("new automatic dispatch blocked"))
    monkeypatch.setattr(ctx,"provider_ready",lambda *a:(True,{}))
    monkeypatch.setattr(ctx,"provider_plan",lambda *a:("/manual",{}))
    monkeypatch.setattr(ctx,"dispatch_sync",lambda d,b,c,aid,*a,**k:(calls.append(aid) or ("accepted",{})))
    with DB(env.db) as d:
        slot=eng.enqueue(d,"A","orders:shopee")
        slot.priority=eng.AUTOMATIC;d.commit()
        a=enqueue(d)
        d.add(VerifiedStoreDirectory(account_id="B",platform="shopee",store_ids=["B"],removed_ids=[],verified_at=t));d.commit()
        ctx.queue(d,d.get(User,"super"),"B",[target(store_id="B")])
        b=ctx.jobs(d,"B",True)[0]
        a.started_at=t-timedelta(seconds=10);d.commit()
        assert ctx.gate(d,"A","orders:shopee")[0]=="pending"
        assert ctx.gate(d,"A","products:shopee:onsale")[0]=="pending"
        aid,key,lease=eng.claim(d)
        assert mp.step(d,env.broker,aid,key,lease,eng.AUTOMATIC,slot.requested_at)==("pending",None,[],None)
        assert d.get(MarketplacePull,("A","orders")) is None
        # An unknown legacy reservation must wait; account B still runs.
        d.add(MarketplacePull(account_id="A",scope="orders",status="running",started_at=t,state={}))
        d.commit()
        assert ctx.process_one(d,env.broker)
        assert a.status=="queued" and a.state["reason"]==ctx.WAITING_AUTOMATIC
        assert b.status=="running" and calls==["B"]
        assert a.state["deadline"]>t.timestamp()


@pytest.mark.parametrize("phase,busy,changed,remaining",[
    ("init",False,False,False),("next",False,False,True),
    ("poll",False,False,False),("poll",False,True,True),("poll",False,True,False),
    ("poll",True,False,False),("next",True,False,True),
])
def test_manual_priority_yields_product_only_at_safe_boundary(prepared,monkeypatch,phase,busy,changed,remaining):
    env,_=prepared
    calls=[]
    old="2026-12-30 12:00:00"
    monkeypatch.setattr(mp,"product_state",lambda b,c,sid:(calls.append(sid) or (busy,"2026-12-30 12:01:00" if changed else old)))
    monkeypatch.setattr(mp,"dispatch_sync",lambda *a,**k:pytest.fail("no new automatic dispatch during handoff"))
    monkeypatch.setattr(ctx,"provider_ready",lambda *a:(True,{}))
    monkeypatch.setattr(ctx,"provider_plan",lambda *a:("/manual",{}))
    monkeypatch.setattr(ctx,"dispatch_sync",lambda *a,**kw:(calls.append("/manual") or ("accepted",{})))
    with DB(env.db) as d:
        pull=MarketplacePull(account_id="A",scope="products:shopee",status="running",started_at=now(),
            state={"phase":phase,"stores":["A","B"] if remaining else ["A"],"index":1 if phase=="next" else 0,
                   "failed":["A"] if phase=="next" and busy else [],"baseline":old,"deadline":(now()+timedelta(minutes=5)).timestamp()})
        d.add(pull);d.commit()
        job=enqueue(d)
        assert ctx.process_one(d,env.broker)
        if busy:
            assert pull.status=="running" and job.status=="queued" and "/manual" not in calls
        else:
            assert job.status=="running" and calls.count("/manual")==1
            assert pull.status==("success" if phase=="poll" and changed and not remaining else "failed")
            if pull.status=="failed":
                assert pull.state["manual_priority_yield"]


@pytest.mark.parametrize("scope",["orders","products:shopee"])
def test_manual_waits_for_live_idle_even_after_native_reservation_expires(prepared,monkeypatch,scope):
    env,_=prepared
    busy=[True];calls=[]
    monkeypatch.setattr(ctx,"order_state",lambda *a:(30 if busy[0] else 100,{}))
    monkeypatch.setattr(ctx,"product_state",lambda *a:(busy[0],None))
    monkeypatch.setattr(ctx,"provider_ready",lambda *a:(True,{}))
    monkeypatch.setattr(ctx,"provider_plan",lambda *a:("/manual",{}))
    monkeypatch.setattr(ctx,"dispatch_sync",lambda *a,**kw:(calls.append("/manual") or ("accepted",{})))
    with DB(env.db) as d:
        pull=MarketplacePull(account_id="A",scope=scope,status="failed",started_at=now()-timedelta(minutes=20),
                             finished_at=now(),state={"phase":"poll","stores":["A"],"index":0,"failed":[],
                                                      "error":"marketplace_deadline_exceeded"})
        d.add(pull);d.commit()
        job=enqueue(d,target("products" if scope=="orders" else "order_numbers"))
        job.state={**job.state,"waiting_native":[scope]};d.commit()
        assert ctx.process_one(d,env.broker) and job.status=="queued" and not calls
        busy[0]=False;due(d,job)
        assert ctx.process_one(d,env.broker) and job.status=="running" and calls==["/manual"]


def test_manual_priority_respects_rate_limit_and_queue_deadline(prepared,monkeypatch):
    env,_=prepared
    t=now()
    monkeypatch.setattr(ctx,"now",lambda:t)
    monkeypatch.setattr(mp,"now",lambda:t)
    monkeypatch.setattr(mp,"request_json",lambda *a:pytest.fail("rate limit"))
    with DB(env.db) as d:
        pull=native_order_pull(d,t,rate_limit_until=(t+timedelta(seconds=90)).timestamp())
        job=enqueue(d)
        deadline=job.state["deadline"]
        assert ctx.process_one(d,env.broker)
        assert job.status=="queued" and job.state["reason"]=="Batas Permintaan Marketplace"
        assert job.state["due"]>=t.timestamp()+90 and job.state["deadline"]==deadline
        job.state={**job.state,"due":0,"deadline":t.timestamp()-1};d.commit()
        assert ctx.process_one(d,env.broker)
        assert job.status=="failed" and job.state["reason"]=="Waktu Antrean Habis"


@pytest.mark.parametrize("case",["recent_dispatch","rate_limit","unavailable","incomplete","dirty","no_eligible"])
def test_manual_handoff_requires_fresh_safe_observation(prepared,monkeypatch,case):
    env,_=prepared
    t=now()
    monkeypatch.setattr(ctx,"now",lambda:t)
    monkeypatch.setattr(mp,"now",lambda:t)
    calls=[]
    def status(*a):
        calls.append("status")
        if case=="unavailable":
            raise BrokerError("read unavailable")
        return {"result":"success","rsyncOpOrderPercentage":100,
                "shopIdAndRsyncOpOrderResultMap":{} if case=="incomplete" else
                {"A":{"result":"success","percentage":100,"failCount":1,"gmtOpEnd":"2026-12-30 12:00:00"}}}
    monkeypatch.setattr(mp,"request_json",status)
    monkeypatch.setattr(ctx,"provider_ready",lambda *a:(True,{}))
    monkeypatch.setattr(ctx,"provider_plan",lambda *a:("/manual",{}))
    monkeypatch.setattr(ctx,"dispatch_sync",lambda *a,**k:(calls.append("manual") or ("accepted",{})))
    with DB(env.db) as d:
        job=enqueue(d,target("products"))
        if case=="no_eligible":
            # The user can sync products, but not native order datasets.
            original=ctx.eligible
            monkeypatch.setattr(ctx,"eligible",lambda d,a,k:original(d,a,k) and not k.startswith("orders:"))
        extra={}
        if case=="recent_dispatch":extra["dispatched_at"]=t.timestamp()
        if case=="rate_limit":extra["rate_limit_until"]=(t+timedelta(seconds=90)).timestamp()
        pull=native_order_pull(d,t,**extra)
        due(d,job)
        assert ctx.process_one(d,env.broker)
        if case=="dirty":
            assert job.status=="running" and pull.status=="failed"
            assert pull.state["manual_priority_yield"] and pull.state["no_operation_evidence"] is False
            assert calls==["status","manual"]
        else:
            assert job.status=="queued" and pull.status=="running" and "manual" not in calls
            if case in ("recent_dispatch","rate_limit","no_eligible"):
                assert not calls


def test_native_timeout_before_first_manual_checkpoint_is_rechecked(prepared,monkeypatch):
    env,_=prepared
    t=now()
    busy=[True];calls=[]
    monkeypatch.setattr(ctx,"order_state",lambda *a:(30 if busy[0] else 100,{}))
    monkeypatch.setattr(ctx,"provider_ready",lambda *a:(True,{}))
    monkeypatch.setattr(ctx,"provider_plan",lambda *a:("/manual",{}))
    monkeypatch.setattr(ctx,"dispatch_sync",lambda *a,**k:(calls.append("manual") or ("accepted",{})))
    with DB(env.db) as d:
        job=enqueue(d,target("products"))
        job.started_at=t-timedelta(minutes=2)
        pull=MarketplacePull(account_id="A",scope="orders",status="failed",started_at=t-timedelta(minutes=20),
                             finished_at=t,state={"phase":"poll","error":"marketplace_deadline_exceeded"})
        d.add(pull);d.commit()
        assert ctx.process_one(d,env.broker)
        assert job.status=="queued" and job.state["waiting_native"]==["orders"] and not calls
        busy[0]=False;due(d,job)
        assert ctx.process_one(d,env.broker)
        assert job.status=="running" and calls==["manual"]


def test_manual_priority_yields_idle_previous_failed_product_store_without_certifying(prepared,monkeypatch):
    env,_=prepared
    calls=[]
    monkeypatch.setattr(mp,"product_state",lambda b,c,sid:(calls.append(sid) or (False,None)))
    monkeypatch.setattr(ctx,"provider_ready",lambda *a:(True,{}))
    monkeypatch.setattr(ctx,"provider_plan",lambda *a:("/manual",{}))
    monkeypatch.setattr(ctx,"dispatch_sync",lambda *a,**k:(calls.append("manual") or ("accepted",{})))
    with DB(env.db) as d:
        pull=MarketplacePull(account_id="A",scope="products:shopee",status="running",started_at=now(),
                             state={"phase":"next","stores":["A","B"],"index":1,"failed":["A"],
                                    "deadline":(now()+timedelta(minutes=5)).timestamp()})
        d.add(pull);d.commit()
        job=enqueue(d)
        assert ctx.process_one(d,env.broker)
        assert job.status=="running" and calls==["A","manual"]
        assert pull.status=="failed" and pull.state["error"]=="marketplace_store_failed"


@pytest.mark.parametrize("skip", ["account_already_attempted", "future_due", "account_running"])
def test_process_one_skips_ineligible_manual_jobs_and_runs_other_account(prepared, monkeypatch, skip):
    env, _ = prepared
    t = now()
    monkeypatch.setattr(ctx, "now", lambda: t)
    calls = []
    monkeypatch.setattr(ctx, "provider_ready", lambda *a: (True, {}))
    monkeypatch.setattr(ctx, "provider_plan", lambda *a: ("/manual", {}))
    monkeypatch.setattr(ctx, "dispatch_sync",
                        lambda d,b,c,aid,*a,**k: (calls.append(aid) or ("accepted", {})))
    with DB(env.db) as d:
        first = enqueue(d)
        first.started_at = t - timedelta(seconds=20)
        first.state = {**first.state, "due": t.timestamp()}
        skipped = first
        if skip == "account_already_attempted":
            # First job actually encounters a blocked native reservation.
            # A second ready job on A must not get another attempt this cycle.
            skipped = enqueue(d, target(numbers=("N3",)))
            skipped.started_at = t - timedelta(seconds=10)
            skipped.state = {**skipped.state, "due": t.timestamp()}
            d.add(MarketplacePull(account_id="A", scope="orders", status="running",
                                  started_at=t, state={}))
        elif skip == "future_due":
            first.state = {**first.state, "due": (t + timedelta(seconds=60)).timestamp()}
        else:
            running = enqueue(d, target(numbers=("N3",)))
            running.status = "running"
            running.started_at = t - timedelta(seconds=10)
            running.state = {**running.state, "phase":"poll", "due": (t + timedelta(seconds=60)).timestamp()}
        d.add(VerifiedStoreDirectory(account_id="B", platform="shopee", store_ids=["B"],
                                     removed_ids=[], verified_at=t))
        d.commit()
        ctx.queue(d, d.get(User,"super"), "B", [target(store_id="B")])
        other = ctx.jobs(d,"B",True)[0]
        before = dict(skipped.state)
        assert ctx.process_one(d, env.broker)
        assert calls == ["B"] and other.status == "running"
        assert skipped.status == "queued" and skipped.state == before
        if skip == "account_already_attempted":
            assert first.status == "queued" and first.state["reason"] == ctx.WAITING_AUTOMATIC
            assert first.state["due"] > t.timestamp()
        if skip == "account_running":
            assert running.status == "running" and running.state["due"] > t.timestamp()


@pytest.mark.parametrize("kind", ["orders", "order_numbers"])
@pytest.mark.parametrize("handoff", [False, True])
def test_manual_progress_zero_is_idle_except_order_handoff(prepared, monkeypatch, kind, handoff):
    env, _ = prepared
    t = now()
    monkeypatch.setattr(ctx, "now", lambda: t)
    calls = []
    monkeypatch.setattr(ctx, "order_state", lambda *a: (0, {}))
    monkeypatch.setattr(ctx, "provider_plan", lambda *a: ("/manual", {}))
    monkeypatch.setattr(ctx, "dispatch_sync",
                        lambda d,b,c,aid,*a,**k: (calls.append(aid) or ("accepted", {})))
    with DB(env.db) as d:
        job = enqueue(d, target(kind))
        if handoff:
            # Auto already yielded; the final readiness read must still
            # reject 0 after a previously running order reservation.
            d.add(MarketplacePull(account_id="A", scope="orders", status="failed",
                                  started_at=t-timedelta(minutes=5), finished_at=t,
                                  state={"manual_priority_yield":True}))
            job.state = {**job.state, "waiting_native":["orders"]}
        d.commit()
        assert ctx.process_one(d, env.broker)
        if handoff:
            assert job.status == "queued" and job.state["reason"] == ctx.WAITING_AUTOMATIC
            assert not calls
        else:
            assert job.status == "running" and job.state["dispatch_accepted"] is True
            assert calls == ["A"]
