import re
import httpx
import pytest
from datetime import timedelta
from sqlalchemy import select
from sqlalchemy.orm import Session as DB
from seller import native_actions as native
from seller.easyboss import Denied, BrokerError
from seller.models import EasyBossAccount,NativeDispatch,Session,User,now
from seller.mcp_main import invoke,directory
from seller.mcp_oauth import SCOPE,LEGACY_SCOPE
from test_foundation import db
from test_mcp import mcp_env,login,call


@pytest.fixture
def native_env(mcp_env,monkeypatch):
    env=mcp_env
    state={"result":{"result":"success"},"complete":True,"store_status":"normal","trace":True,
           "order_status":{"result":"success","rsyncOpOrderPercentage":100,"shopIdAndRsyncOpOrderResultMap":{"S":{"percentage":100,"successCount":2,"platformShopName":"Synthetic","password":"secret"}}},
           "product_status":{"result":"success","shopFullItemRsycingInfoMap":{"S":{"shopId":"S","isExistsRsyncQueue":False,"gmtRsyncItemEnd":123}}}}
    seen=[]
    def xhr(b,c,key,args):
        if key=="stores":
            return {"stores":[{"shopId":"S","status":state["store_status"]}],"complete":state["complete"]}
        assert key=="tracking" and args["status"] in ("normal","pause") and args["order_number"]=="ORDER"
        state["last_tracking_status"]=args["status"]
        return {"tracking":[{"shopId":"S","opOrderPackageLogisticsTraceId":"T"}] if state["trace"] else [],"complete":state["complete"]}
    def request(b,c,method,path,data):
        assert method=="POST"
        seen.append((path,data))
        if path==native.ORDER_STATUS:return state["order_status"]
        if path==native.PRODUCT_STATUS:return state["product_status"]
        if state.get("transport_error"):raise BrokerError("synthetic failure")
        return state["result"]
    monkeypatch.setattr(native,"xhr",xhr)
    monkeypatch.setattr(native,"request_json",request)
    monkeypatch.setattr(native.lifecycle,"shop",lambda *a:{"site":"ID","platformShopId":"PLATFORM-S"})
    monkeypatch.setattr(native,"require_tiktok_active",lambda b,c,p,s:None)
    _,auth=login(env.client)
    return env,state,seen,auth["access_token"]


def writes(seen):
    return [(p,d) for p,d in seen if p in (native.ORDER_SYNC,native.ORDER_NUMBER_SYNC,native.PRODUCT_SYNC,native.TRACKING_REQUERY,native.TRACKING_REACTIVATE)]


@pytest.mark.parametrize("name,args,path",[
    ("easyboss_native_sync_orders",{"days":7},native.ORDER_SYNC),
    ("easyboss_native_sync_orders",{"days":0,"start_modified":"2026-01-01 00:00:00","end_modified":"2026-01-02 00:00:00"},native.ORDER_SYNC),
    ("easyboss_native_sync_order_numbers",{"platform":"shopee","store_id":"S","order_numbers":["ORDER","ORDER2"]},native.ORDER_NUMBER_SYNC),
    ("easyboss_native_sync_products",{"platform":"shopee","store_id":"S"},native.PRODUCT_SYNC),
    ("easyboss_native_retry_tracking",{"order_number":"ORDER","store_id":"S","trace_id":"T"},native.TRACKING_REQUERY),
    ("easyboss_native_reactivate_tracking",{"order_number":"ORDER","store_id":"S","trace_id":"T"},native.TRACKING_REACTIVATE)])
def test_native_dispatch_confirm_and_no_replay(native_env,name,args,path):
    env,state,seen,token=native_env
    args={"account_id":"A",**args}
    with DB(env.db) as d:
        assert invoke(d,env.broker,d.get(User,"super"),name,args,LEGACY_SCOPE)["isError"]
        assert invoke(d,env.broker,d.get(User,"staff"),name,args,SCOPE)["isError"]
    assert name not in {x["name"] for x in directory(LEGACY_SCOPE)}
    assert call(env.client,token,name,{**args,"dry_run":False})["isError"]
    assert call(env.client,token,name,{**args,"dry_run":False,"confirm":True,"intent_token":"bad"})["isError"]
    preview=call(env.client,token,name,args)["structuredContent"]
    assert not preview["upstream_dispatched"] and writes(seen)==[]
    confirmed={**args,"dry_run":False,"confirm":True,"intent_token":preview["intent_token"]}
    assert call(env.client,token,name,{**confirmed,"account_id":"B"})["isError"]
    value=call(env.client,token,name,confirmed)["structuredContent"]
    assert value["dispatch_status"]=="accepted" and not value["completion_verified"]
    assert len(writes(seen))==1 and writes(seen)[0][0]==path
    data=writes(seen)[0][1]
    if path==native.ORDER_SYNC:
        assert data["rsyncDays"]==str(args["days"])
        if args["days"]==0:assert data["gmtStartModified"]==args["start_modified"] and data["gmtEndModified"]==args["end_modified"]
        assert set(data)=={"rsyncDays","gmtStartModified","gmtEndModified"}
        assert all(re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}",data[k]) for k in ("gmtStartModified","gmtEndModified"))
        assert preview["scope"]=="entire_account"
    elif path==native.ORDER_NUMBER_SYNC:
        assert data=={"platform":"shopee","shopId":"S","platformShopId":"PLATFORM-S","isSip":"0","platformOrderSnList":"ORDER,ORDER2"}
        assert preview["scope"]=="single_store_order_numbers"
    elif path==native.PRODUCT_SYNC:
        assert data=={"shopIds":["S"]}
    else:
        assert data=={"opOrderPackageLogisticsTraceIds":["T"]}
        assert state["last_tracking_status"]==("pause" if path==native.TRACKING_REACTIVATE else "normal")
    assert call(env.client,token,name,confirmed)["isError"]
    assert len(writes(seen))==1
    with DB(env.db) as d:
        row=d.scalar(select(NativeDispatch))
        assert row.status=="accepted" and row.account_id=="A"
        assert preview["intent_token"]!=row.token_hash


def test_native_guards_and_read_status(native_env,monkeypatch):
    env,state,seen,token=native_env
    orders="easyboss_native_sync_orders"
    products="easyboss_native_sync_products"
    tracking="easyboss_native_retry_tracking"
    oa={"account_id":"A"};pa={**oa,"platform":"shopee","store_id":"S"};ta={**oa,"store_id":"S","order_number":"ORDER","trace_id":"T"}
    for args in ({**oa,"account_id":"missing"},{**oa,"days":2}):assert call(env.client,token,orders,args)["isError"]
    nums="easyboss_native_sync_order_numbers"
    assert call(env.client,token,nums,{**pa,"order_numbers":["ORDER","ORDER"]})["isError"]
    with monkeypatch.context() as m:
        m.setattr(native.lifecycle,"shop",lambda *a:{"site":"MY","platformShopId":"PLATFORM-S"})
        assert call(env.client,token,nums,{**pa,"order_numbers":["ORDER"]})["isError"]
    for dates in ({"days":0},{"days":0,"start_modified":"2026-02-30 00:00:00","end_modified":"2026-03-01 00:00:00"},{"days":0,"start_modified":"2026-01-01 00:00:00","end_modified":"2026-03-01 00:00:00"},{"days":7,"start_modified":"2026-01-01 00:00:00"}):
        assert call(env.client,token,orders,{**oa,**dates})["isError"]
    assert call(env.client,token,products,{**pa,"store_id":"other"})["isError"]
    state["store_status"]="disabled"
    assert call(env.client,token,products,pa)["isError"]
    state["store_status"]="normal";state["complete"]=False
    assert call(env.client,token,products,pa)["isError"]
    assert call(env.client,token,tracking,ta)["isError"]
    state["complete"]=True;state["trace"]=False
    assert call(env.client,token,tracking,ta)["isError"]
    state["trace"]=True
    state["order_status"]["rsyncOpOrderPercentage"]=50
    assert call(env.client,token,orders,oa)["isError"]
    state["order_status"]["rsyncOpOrderPercentage"]=100
    state["product_status"]["shopFullItemRsycingInfoMap"]["S"]["isExistsRsyncQueue"]=True
    assert call(env.client,token,products,pa)["isError"]
    state["product_status"]["shopFullItemRsycingInfoMap"]["S"]["isExistsRsyncQueue"]=False
    with DB(env.db) as d:
        a=d.get(EasyBossAccount,"A");a.write_enabled=False;d.commit()
    assert call(env.client,token,orders,oa)["isError"]
    status=call(env.client,token,"easyboss_native_order_sync_status",oa)["structuredContent"]
    assert status["progress_percent"]==100 and "password" not in str(status)
    assert call(env.client,token,"easyboss_native_product_sync_status",pa)["structuredContent"]["state"]["shopId"]=="S"
    state["order_status"]={"result":"success","rsyncOpOrderPercentage":101}
    assert call(env.client,token,"easyboss_native_order_sync_status",oa)["isError"]
    state["product_status"]={"result":"success","shopFullItemRsycingInfoMap":{"other":{}}}
    assert call(env.client,token,"easyboss_native_product_sync_status",pa)["isError"]
    state["product_status"]={"result":"success","shopFullItemRsycingInfoMap":{"S":{"shopId":"other"}}}
    assert call(env.client,token,"easyboss_native_product_sync_status",pa)["isError"]
    state["product_status"]={"result":"fail"}
    assert call(env.client,token,"easyboss_native_product_sync_status",pa)["isError"]
    with DB(env.db) as d:
        a=d.get(EasyBossAccount,"A");a.write_enabled=True;d.get(Session,"A").expires_at=now()-timedelta(seconds=1);d.commit()
    assert call(env.client,token,orders,oa)["isError"]
    with DB(env.db) as d:
        s=d.get(Session,"A");s.expires_at=None;s.cookie_ciphertext="bad";d.commit()
    assert call(env.client,token,orders,oa)["isError"]
    assert all(p in (native.ORDER_STATUS,native.PRODUCT_STATUS) for p,_ in seen)


def test_native_changed_expired_uncertain_and_not_sent(native_env,monkeypatch):
    env,state,seen,token=native_env
    name="easyboss_native_sync_orders";args={"account_id":"A","days":7}
    def preview():return call(env.client,token,name,args)["structuredContent"]["intent_token"]
    def confirm(t,**kw):return call(env.client,token,name,{**args,"dry_run":False,"confirm":True,"intent_token":t,**kw})
    t=preview()
    assert confirm(t,days=3)["isError"]
    original_time=native.time
    monkeypatch.setattr(native,"time",lambda:original_time()+600)
    assert confirm(t)["isError"]
    monkeypatch.setattr(native,"time",original_time)
    other=env.box.seal([],purpose="request",account_id="A")
    assert confirm(other)["isError"]
    t=preview();state["transport_error"]=True
    assert confirm(t)["isError"] and len(writes(seen))==1
    assert confirm(t)["isError"] and len(writes(seen))==1
    with DB(env.db) as d:assert d.scalar(select(NativeDispatch)).status=="unknown"
    state["transport_error"]=False
    t=preview();original=native.access;calls=0
    def changed(*a):
        nonlocal calls
        calls+=1
        result=original(*a)
        if calls==2:return (result[0],"changed")
        return result
    monkeypatch.setattr(native,"access",changed)
    assert confirm(t)["isError"] and len(writes(seen))==1
    with DB(env.db) as d:assert {r.status for r in d.scalars(select(NativeDispatch))}=={"unknown","not_sent"}
