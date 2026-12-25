import base64
import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock
import requests
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from pywebpush import WebPushException
from sqlalchemy import select
from sqlalchemy.orm import Session as DB
from seller import web_push as push, sync_engine as eng
from seller.models import PushDevice, PushDelivery, PushSeenOrder, StaffScope, now
from test_dashboard import dashboard
from test_foundation import db
from test_mcp import mcp_env

def b64(value):
    return base64.urlsafe_b64encode(value).decode().rstrip("=")

def configure_push(monkeypatch):
    monkeypatch.setenv("SELLER_VAPID_PRIVATE_KEY",b64(ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value.to_bytes(32,"big")))
    monkeypatch.setenv("SELLER_VAPID_SUBJECT","https://seller.ampelkuning.com")

def subscription(label="one"):
    pub=ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(Encoding.X962,PublicFormat.UncompressedPoint)
    return {"endpoint":"https://fcm.googleapis.com/fcm/send/synthetic-"+label,"keys":{"p256dh":b64(pub),"auth":b64(os.urandom(16))}}

def test_push_api_and_provider(dashboard,monkeypatch):
    env,session=dashboard
    a,b=session("admin"),session("other")
    path="/api/notifications/device";test="/api/notifications/test"
    monkeypatch.delenv("SELLER_VAPID_PRIVATE_KEY",raising=False)
    monkeypatch.delenv("SELLER_VAPID_SUBJECT",raising=False)
    assert a.get(path).json()=={"configured":False,"public_key":None,"registered":False}
    sub=subscription()
    assert a.put(path,json=sub).status_code==503
    assert a.post(test).status_code==503
    configure_push(monkeypatch)
    assert len(a.get(path).json()["public_key"])==87
    assert a.post(test).status_code==409
    assert a.put(path,json={**sub,"endpoint":"https://example.invalid/invalid"}).status_code==422
    assert a.put(path,json=sub).status_code==200
    device_id=a.cookies.get(push.COOKIE)
    assert a.get(path).json()["registered"]
    assert a.put(path,json=sub).status_code==200 and a.cookies.get(push.COOKIE)==device_id
    assert not b.get(path).json()["registered"]
    with DB(env.db) as d:
        device=d.get(PushDevice,device_id)
        assert sub["endpoint"] not in device.subscription_ciphertext
        assert env.box.open(device.subscription_ciphertext,purpose="push",account_id=device_id)==sub
    calls=[]
    def post(self,url,**kw):
        calls.append((url,kw))
        assert kw["allow_redirects"] is False
        assert kw["headers"]["content-encoding"]=="aes128gcm"
        assert "vapid" in kw["headers"]["authorization"].lower()
        assert b"Tes Notifikasi" not in kw["data"]
        r=requests.Response();r.status_code=201;r._content=b"";return r
    monkeypatch.setattr(requests.Session,"post",post)
    result=a.post(test).json()
    assert result["accepted"] is True and isinstance(result["tag"],str) and result["tag"]
    assert calls[0][0]==sub["endpoint"]
    assert a.post(test).status_code==429
    assert b.post(test).status_code==409
    assert b.delete(path).json()=={"registered":False}
    assert b.put(path,json=sub).status_code==200
    assert not a.get(path).json()["registered"]
    assert b.get(path).json()["registered"]
    monkeypatch.setattr(push,"send",lambda *args:410)
    assert b.post(test).status_code==502
    assert not b.get(path).json()["registered"]
    assert b.put(path,json=subscription("two")).status_code==200
    monkeypatch.setattr(push,"send",lambda *args:0)
    assert b.post(test).status_code==502
    assert b.get(path).json()["registered"]
    assert b.delete(path).status_code==200
    assert b.put(path,json=subscription("three")).status_code==200
    assert b.post("/api/auth/logout").status_code==200
    with DB(env.db) as d:
        assert not d.scalars(select(PushDevice)).all()

def test_push_sync_and_retry(dashboard,monkeypatch):
    env,session=dashboard
    configure_push(monkeypatch)
    for user in ("admin","other","staff","super"):
        assert session(user).put("/api/notifications/device",json=subscription(user)).status_code==200
    def order(n,store="A",**kw):
        return {"opOrderPackageId":"P"+n,"platformOrderSn":"O"+n,"shopId":store,"shopName":"Store "+store,
                "platform":"shopee","platformOrderStatus":"READY_TO_SHIP","platformPackageStatus":"LOGISTICS_NOT_START",
                "appPackageOperateStatus":"wait_audit","order_status":"to_process","order_phase":"to_process",
                "gmtOrderStart":now().astimezone(push.NATIVE_TZ).strftime("%Y-%m-%d %H:%M:%S"),**kw}
    records=[order("1")]
    def read(*args):
        return {"orders":records,"total":len(records),"complete":True}
    monkeypatch.setattr(eng,"run_account",read)
    def refresh(d,key):
        eng.enqueue(d,"A",key)
        assert eng.refresh_one(d,env.broker)
    with DB(env.db) as d:
        assert push.deliver_one(d,env.box) is False
        refresh(d,"orders:shopee")
        assert not d.scalars(select(PushDelivery)).all()
        refresh(d,"orders:shopee:waitProcess")
        assert not d.scalars(select(PushDelivery)).all()
        stale=order("6",gmtOrderStart=(now()-timedelta(hours=25)).astimezone(push.NATIVE_TZ).strftime("%Y-%m-%d %H:%M:%S"))
        rejected=[stale,order("7",gmtOrderStart=None),order("8",gmtOrderStart="invalid"),
                  order("9",platformOrderStatus="SHIPPED",order_status="shipping"),
                  order("10",platformOrderStatus="COMPLETED",order_status="completed"),
                  order("11",platformOrderStatus="CANCELLED",order_status="cancelled"),
                  order("12",returnOrder="1",order_status="return"),
                  order("13",platformOrderStatus="PROCESSED",platformPackageStatus="LOGISTICS_REQUEST_CREATED",logisticsNo="TEST"),
                  order("14",gmtOrderStart=(now()+timedelta(hours=1)).astimezone(push.NATIVE_TZ).strftime("%Y-%m-%d %H:%M:%S")),
                  order("15",isOnHoldOrder="1"),order("16",platformOrderStatus="UNPAID"),
                  order("17",platformPackageStatus="LOGISTICS_PICKUP_DONE"),
                  order("18",isShipped="1"),order("19",appPackageOperateStatus="wait_ship")]
        records[:]=[order("1"),order("2"),order("3","X"),*rejected]
        refresh(d,"orders:shopee")
        assert not d.scalars(select(PushDelivery)).all()
        assert len(d.scalars(select(PushSeenOrder)).all())==1+len(rejected)
        # Even if All discovers a fresh pending order first, waitProcess can notify it.
        # Stale rows first appearing in waitProcess must also be silently recorded.
        rejected.append(order("20",gmtOrderStart=""))
        records.append(rejected[-1])
        refresh(d,"orders:shopee:waitProcess")
        deliveries=d.scalars(select(PushDelivery)).all() 
        actual={(d.get(PushDevice,x.device_id).user_id,x.store_id) for x in deliveries}
        assert actual=={("admin","A"),("admin","X"),("super","A"),("super","X"),("staff","A")}
        assert all(x.payload["title"]=="Pesanan Baru • Shopee" for x in deliveries)
        assert all("1 pesanan baru" in x.payload["body"] for x in deliveries)
        refresh(d,"orders:shopee:waitProcess")
        refresh(d,"orders:shopee")
        assert len(d.scalars(select(PushDelivery)).all())==5
        records[:]=[order("1")]
        refresh(d,"orders:shopee")
        records[:]=[order("1"),order("2")]
        refresh(d,"orders:shopee")
        assert len(d.scalars(select(PushDelivery)).all())==5
        assert len(d.scalars(select(PushSeenOrder)).all())==3+len(rejected)
        assert set(d.scalars(select(PushSeenOrder.order_hash)))==set(push.order_keys([order("1"),order("2"),order("3","X"),*rejected]))
        d.delete(d.get(StaffScope,("staff","A")));d.commit()
        sent=[]
        monkeypatch.setattr(push,"send",lambda b,dev,payload,cfg:sent.append((dev.user_id,payload)) or 201)
        while push.deliver_one(d,env.box):pass
        assert len(sent)==4 and all(u in ("admin","super") for u,p in sent)
        assert all(set(p)=={"title","body","tag"} for u,p in sent)
        # Legacy outbox records and expired policy-v2 records must never reach FCM.
        device=d.scalar(select(PushDevice).where(PushDevice.user_id=="admin"))
        for payload in ({"title":"Pesanan Baru","body":"legacy"},
                        {"title":"Pesanan Baru","body":"bad expiry","_policy":push.PUSH_POLICY_VERSION},
                        {"title":"Pesanan Baru","body":"expired","_policy":push.PUSH_POLICY_VERSION,"_expires_at":now().timestamp()-1}):
            d.add(PushDelivery(device_id=device.id,account_id="A",store_id="A",payload=payload))
        d.commit()
        while push.deliver_one(d,env.box):pass
        assert len(sent)==4
        records.append(order("4"))
        refresh(d,"orders:shopee:waitProcess")
        monkeypatch.setattr(push,"send",lambda *args:429)
        assert push.deliver_one(d,env.box)
        item=d.scalar(select(PushDelivery).where(PushDelivery.attempts==1))
        item.due_at=now()-timedelta(seconds=1);item.attempts=2;d.commit()
        assert push.deliver_one(d,env.box)
        item=d.scalar(select(PushDelivery))
        item.due_at=now()-timedelta(seconds=1);item.created_at=now()-timedelta(hours=2);d.commit()
        assert push.deliver_one(d,env.box)
        assert not d.scalars(select(PushDelivery)).all()
        records.append(order("5"));refresh(d,"orders:shopee:waitProcess")
        monkeypatch.setattr(push,"send",lambda *args:410)
        while push.deliver_one(d,env.box):pass
        assert len(d.scalars(select(PushDevice)).all())==2
        assert push.order_keys([{},{"shopId":"","platformOrderSn":"O"},{"shopId":"S","platformOrderSn":""}])=={}

def test_new_order_age_and_marketplace_status():
    stamp=datetime(2026,12,25,10,0,tzinfo=timezone.utc)
    for platform,raw in push.READY.items():
        row={"platform":platform,"platformOrderStatus":raw,"appPackageOperateStatus":"wait_audit",
             "order_status":"to_process","order_phase":"to_process","shopId":"S","platformOrderSn":"O",
             "gmtOrderStart":"2026-12-24 18:00:00","isShipped":"0","cancelOrder":"0","returnOrder":False}
        assert push.new_order_time(row,platform,stamp)==stamp-timedelta(hours=24)
        for date in ("2026-12-24 17:59:59","2026-12-25 18:00:01",None,""):
            assert push.new_order_time({**row,"gmtOrderStart":date},platform,stamp) is None
        assert push.new_order_time({**row,"gmtOrderStart":"2026-12-25 18:00:00"},platform,stamp)==stamp
        assert push.new_order_time({**row,"order_phase":"hold"},platform,stamp) is None
        assert push.new_order_time({**row,"returnOrder":True},platform,stamp) is None
        assert push.new_order_time({**row,"platformPackageStatus":"shipped"},platform,stamp) is None
        assert push.new_order_time({**row,"gmtDelivery":"2026-12-25 15:00:00"},platform,stamp) is None
        assert push.new_order_time({**row,"platform":"other"},platform,stamp) is None
        assert push.recent_pending_orders([row,{**row,"platformOrderStatus":"COMPLETED"}],platform,stamp)=={}
        assert push.recent_pending_orders([{},row,{**row,"gmtOrderStart":"2026-12-25 18:00:00"}],platform,stamp)=={push.order_key(row):stamp-timedelta(hours=24)}
    assert push.order_key({"shopId":"x"*101,"platformOrderSn":"O"}) is None


def test_push_invalid_config_and_transport(monkeypatch):
    configure_push(monkeypatch)
    monkeypatch.setenv("SELLER_VAPID_PRIVATE_KEY",b64(b"short"))
    assert not push.deliver_one(None,None)
    assert not push.permitted(None,None,"A","S")
    assert push.config() is None
    monkeypatch.setenv("SELLER_VAPID_PRIVATE_KEY","!")
    assert push.config() is None
    configure_push(monkeypatch)
    assert not push.valid_subscription({"endpoint":"https://fcm.googleapis.com/fcm/send/test","keys":{}})
    assert push.valid_subscription({**subscription(),"endpoint":"https://jmt17.google.com/fcm/send/official-staging-test"})
    assert not push.valid_subscription({**subscription(),"endpoint":"https://jmt17.google.com/log/unrelated"})
    assert not push.valid_subscription({**subscription(),"keys":{"p256dh":"a"*87,"auth":"a"*22}})
    device=SimpleNamespace(id="dev",subscription_ciphertext="bad")
    box=Mock();box.open.return_value={}
    cfg=push.config()
    # A device can be removed after the worker reads its outbox candidate.
    race=Mock();race.execute.return_value.first.return_value=SimpleNamespace(id="event",device_id="dev");race.get.return_value=None
    assert push.deliver_one(race,None) and race.commit.called
    assert push.send(box,device,{},cfg)==410
    box.open.return_value=subscription()
    monkeypatch.setattr(push,"webpush",Mock(side_effect=requests.ConnectionError()))
    assert push.send(box,device,{},cfg)==0
    response=requests.Response();response.status_code=410
    monkeypatch.setattr(push,"webpush",Mock(side_effect=WebPushException("expired",response=response)))
    assert push.send(box,device,{},cfg)==410
    monkeypatch.setattr(push,"webpush",Mock(side_effect=WebPushException("unknown")))
    assert push.send(box,device,{},cfg)==0
