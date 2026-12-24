"""Account-scoped Web Push; credentials are encrypted and provider URLs restricted."""
import base64
import json
import os
import re
from collections import defaultdict
from datetime import timedelta, timezone
from hashlib import sha256
from urllib.parse import urlsplit
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi import HTTPException
import requests
from pywebpush import webpush, WebPushException
from sqlalchemy import select
from seller.crypto import SecretError
from seller.models import PushDevice, PushDelivery, PushSeenOrder, SyncDataset, User, now, uid

COOKIE = "__Host-seller_push_device"
PROVIDERS = {"fcm.googleapis.com", "jmt17.google.com", "updates.push.services.mozilla.com", "web.push.apple.com"}
PLATFORMS = {"shopee":"Shopee", "tiktok":"TikTok", "lazada":"Lazada"}


def decode(value):
    if not re.fullmatch(r"[A-Za-z0-9_-]+={0,2}", value):
        raise ValueError("invalid key")
    return base64.b64decode(value.rstrip("=")+"="*(-len(value.rstrip("="))%4), altchars=b"-_", validate=True)


def config():
    private = os.getenv("SELLER_VAPID_PRIVATE_KEY", "")
    subject = os.getenv("SELLER_VAPID_SUBJECT", "")
    try:
        if not subject.startswith(("mailto:", "https://")):
            return None
        raw = decode(private)
        if len(raw) != 32:
            return None
        public = ec.derive_private_key(int.from_bytes(raw,"big"),ec.SECP256R1()).public_key().public_bytes(Encoding.X962,PublicFormat.UncompressedPoint)
        return private, subject, base64.urlsafe_b64encode(public).decode().rstrip("=")
    except ValueError:
        return None


def valid_subscription(sub):
    try:
        url = urlsplit(sub["endpoint"])
        if (url.scheme != "https" or url.netloc not in PROVIDERS or not url.path.startswith("/")
                or len(url.path)<10 or url.fragment or url.query):
            return False
        # Chromium non-stable channels can use the official legacy FCM staging host.
        if url.netloc=="jmt17.google.com" and not re.fullmatch(r"/fcm/send/[A-Za-z0-9_:-]{10,2000}",url.path):
            return False
        public = decode(sub["keys"]["p256dh"])
        auth = decode(sub["keys"]["auth"])
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(),public)
        return len(auth)==16 and len(public)==65
    except (ValueError, KeyError, TypeError):
        return False


class DirectSession(requests.Session):
    def post(self, url, **kwargs):
        return super().post(url, allow_redirects=False, **kwargs)


def send(box, device, payload, cfg):
    """Return HTTP status, or 0 for a transient/unknown network error. Never log endpoint."""
    try:
        sub = box.open(device.subscription_ciphertext, purpose="push", account_id=device.id)
        if not valid_subscription(sub):
            return 410
        with DirectSession() as session:
            session.trust_env = False
            response = webpush(sub, data=json.dumps(payload,ensure_ascii=False), vapid_private_key=cfg[0],
                vapid_claims={"sub":cfg[1]}, ttl=600, timeout=5, requests_session=session)
            return response.status_code
    except WebPushException as exc:
        return exc.response.status_code if exc.response is not None else 0
    except (requests.RequestException, ValueError, SecretError):
        return 0


def device_for(db, request, user, *, lock=False):
    device = db.get(PushDevice, request.cookies.get(COOKIE, ""), with_for_update=lock, populate_existing=True)
    return device if device and device.user_id == user.id else None


def forget_device(db, request, new_user_id=None):
    """A shared browser cannot keep another user's push identity after login/logout."""
    device = db.get(PushDevice, request.cookies.get(COOKIE, ""), with_for_update=True)
    if device and device.user_id != new_user_id:
        db.delete(device)


def permitted(db, user, account_id, store_id):
    from seller.auth import authorize
    try:
        if not user:
            return False
        authorize(db,user,account_id,"orders",store_id=store_id)
        return True
    except HTTPException:
        return False


def order_keys(records):
    result = {}
    for row in records or []:
        store, order = row.get("shopId"),row.get("platformOrderSn")
        if store is None or order is None or not str(store) or not str(order) or len(str(store))>100:
            continue
        key = sha256(json.dumps([str(store),str(order)],separators=(",",":")).encode()).hexdigest()
        result[key] = (str(store),str(row.get("shopName") or row.get("platformShopName") or store)[:100])
    return result


def queue_orders(db, slot, records):
    """Caller holds the account lock; merge both old snapshots before deduplicating.

    First sync of each dataset is a silent baseline. Subsequent completed syncs
    queue only previously unseen order numbers, not package/status changes.
    """
    platform=slot.dataset.split(":")[1]
    previous=set()
    for old in db.scalars(select(SyncDataset).where(SyncDataset.account_id==slot.account_id,
          SyncDataset.dataset.in_([f"orders:{platform}",f"orders:{platform}:waitProcess"]))):
        previous.update(order_keys(old.snapshot))
    current=order_keys(records)
    known=set(db.scalars(select(PushSeenOrder.order_hash).where(PushSeenOrder.account_id==slot.account_id,PushSeenOrder.platform==platform,PushSeenOrder.order_hash.in_(previous | current.keys()))))
    for key in (previous | current.keys())-known:
        db.add(PushSeenOrder(account_id=slot.account_id,platform=platform,order_hash=key))
    if slot.synced_at is None:
        return
    grouped=defaultdict(list)
    for key in current.keys()-known-previous:
        store,label=current[key]
        grouped[store].append(label)
    if not grouped:
        return
    devices=db.scalars(select(PushDevice)).all()
    for store,labels in grouped.items():
        for device in devices:
            user=db.get(User,device.user_id)
            if permitted(db,user,slot.account_id,store):
                db.add(PushDelivery(device_id=device.id,account_id=slot.account_id,store_id=store,
                    payload={"title":f"Pesanan Baru • {PLATFORMS[platform]}",
                             "body":f"{labels[0]}: {len(labels)} pesanan baru."}))


def deliver_one(db, box):
    cfg=config()
    if not cfg:
        return False
    candidate=db.execute(select(PushDelivery.id,PushDelivery.device_id).where(PushDelivery.due_at<=now()).order_by(PushDelivery.due_at).limit(1)).first()
    if not candidate:
        db.commit()
        return False
    device=db.get(PushDevice,candidate.device_id,with_for_update=True,populate_existing=True)
    row=db.get(PushDelivery,candidate.id,with_for_update=True,populate_existing=True)
    if not device or not row:
        db.commit()
        return True
    if (not permitted(db,db.get(User,device.user_id),row.account_id,row.store_id)
            or row.created_at.replace(tzinfo=timezone.utc)<now()-timedelta(hours=1)):
        db.delete(row)
    else:
        status=send(box,device,{**row.payload,"tag":row.id},cfg)
        if status in (404,410):
            db.delete(device)
        elif 200<=status<300 or (400<=status<500 and status!=429) or row.attempts>=2:
            db.delete(row)
        else:
            row.attempts+=1
            row.due_at=now()+timedelta(minutes=2**row.attempts)
    db.commit()
    return True
