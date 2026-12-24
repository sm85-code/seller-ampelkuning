"""Authenticated current-device registration, removal and real server test."""
from datetime import timedelta, timezone
from hashlib import sha256
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from seller.auth import current, db_dep, fail
from seller.models import PushDevice, User, now, uid
from seller import web_push as push

router=APIRouter(prefix="/api/notifications")

class Keys(BaseModel):
    model_config=ConfigDict(extra="forbid")
    p256dh: str=Field(min_length=80,max_length=100)
    auth: str=Field(min_length=20,max_length=30)

class Subscription(BaseModel):
    model_config=ConfigDict(extra="forbid")
    endpoint: str=Field(min_length=20,max_length=2048)
    keys: Keys


@router.get("/device")
def status(request: Request,user: User=Depends(current),db: Session=Depends(db_dep)):
    cfg=push.config()
    return {"configured":bool(cfg),"public_key":cfg[2] if cfg else None,
            "registered":bool(push.device_for(db,request,user))}


@router.put("/device")
def register(payload: Subscription,request: Request,response: Response,user: User=Depends(current),db: Session=Depends(db_dep)):
    if not push.config():
        fail(503,"Web Push belum dikonfigurasi.")
    sub=payload.model_dump()
    if not push.valid_subscription(sub):
        fail(422,"Subscription perangkat tidak valid atau penyedia belum didukung.")
    endpoint_hash=sha256(sub["endpoint"].encode()).hexdigest()
    device=push.device_for(db,request,user)
    existing=db.scalar(select(PushDevice).where(PushDevice.endpoint_hash==endpoint_hash).with_for_update())
    if existing and (not device or existing.id!=device.id):
        db.delete(existing)
        db.flush()
    push.forget_device(db,request,user.id)
    if not device:
        device=PushDevice(id=uid(),user_id=user.id,endpoint_hash=endpoint_hash)
        db.add(device)
    device.endpoint_hash=endpoint_hash
    device.subscription_ciphertext=request.app.state.box.seal(sub,purpose="push",account_id=device.id)
    db.commit()
    response.set_cookie(push.COOKIE,device.id,max_age=31536000,secure=True,httponly=True,samesite="strict",path="/")
    return {"registered":True}


@router.delete("/device")
def unregister(request: Request,response: Response,user: User=Depends(current),db: Session=Depends(db_dep)):
    device=push.device_for(db,request,user)
    if device:
        db.delete(device)
        db.commit()
    response.delete_cookie(push.COOKIE,secure=True,httponly=True,samesite="strict",path="/")
    return {"registered":False}


@router.post("/test")
def test_notification(request: Request,user: User=Depends(current),db: Session=Depends(db_dep)):
    cfg=push.config()
    if not cfg:
        fail(503,"Web Push belum dikonfigurasi.")
    device=push.device_for(db,request,user,lock=True)
    if not device:
        fail(409,"Aktifkan Notifikasi Perangkat terlebih dahulu.")
    if device.last_test_at and device.last_test_at.replace(tzinfo=timezone.utc)>now()-timedelta(seconds=15):
        fail(429,"Tunggu 15 detik sebelum mencoba kembali.")
    device.last_test_at=now()
    tag=uid()
    status=push.send(request.app.state.box,device,{"title":"Tes Notifikasi Seller","body":"Web Push dari server Seller berfungsi.","tag":tag},cfg)
    if status in (404,410):
        db.delete(device)
    db.commit()
    if not 200<=status<300:
        fail(502,"Push belum diterima penyedia. Aktifkan ulang notifikasi bila diperlukan.")
    return {"accepted":True,"tag":tag}
