"""Admin-scoped local rule settings and read-only preview."""
from fastapi import APIRouter,Depends,Request
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session as DB
from seller.auth import Input,current,db_dep,authorize,fail,audit
from seller.models import AutoOrderRule,User,uid,now
from seller.mcp_catalog import Platform
from seller.easyboss import Denied,BrokerError
from seller.store_visibility import is_hidden
from seller.auto_orders import verify_store,native_conflict,scan,view
from seller.auto_order_history import public_orders, history, due

router=APIRouter(prefix="/api/dashboard/order-automation")

class RuleInput(Input):
    account_id:str=Field(min_length=1,max_length=36)
    store_id:str=Field(min_length=1,max_length=100,pattern=r"^[A-Za-z0-9_-]+$")
    platform:Platform
    enabled:bool=False
    confirm:bool=False
    start_hour:int=Field(0,ge=0,le=23)
    end_hour:int=Field(24,ge=1,le=24)
    courier:str=Field("",max_length=100)

def access(db,user,aid,write=False):
    if user.role not in ("super_admin","account_admin"):
        fail(403,"Hanya admin yang dapat mengatur otomasi pesanan.")
    account=authorize(db,user,aid,"orders")
    from seller.service import allowed
    if not allowed(db,user,account.owner_id,"automation"):
        fail(403,"Proses Otomatis memerlukan paket Bisnis atau Pro.")
    if write:
        authorize(db,user,aid,"orders","write")

@router.get("")
def rules(account_id:str,user:User=Depends(current),db:DB=Depends(db_dep)):
    access(db,user,account_id)
    items=db.scalars(select(AutoOrderRule).where(AutoOrderRule.account_id==account_id).order_by(AutoOrderRule.store_id))
    return {"rules":[{**view(r),"orders":public_orders(db,r)} for r in items if not is_hidden(db,account_id,r.platform,r.store_id)]}

def validate(payload):
    if payload.start_hour>=payload.end_hour:
        fail(422,"Jam selesai harus setelah jam mulai (WIB).")

@router.post("/preview")
def preview(payload:RuleInput,request:Request,user:User=Depends(current),db:DB=Depends(db_dep)):
    return preview_rule(payload,request.app.state.broker,user,db)

def preview_rule(payload,broker,user,db):
    access(db,user,payload.account_id)
    validate(payload)
    try:
        verify_store(db,broker,payload)
        if native_conflict(db,broker,payload):
            return {"eligible":0,"scan_complete":False,"native_rule_conflict":True,"writes":0}
        excluded={order for order,item in history(db,payload.account_id,payload.store_id).items() if not due(item) or item["state"] in ("review","waiting_tracking")}
        orders,complete=scan(db,broker,payload,excluded=excluded)
        return {"eligible":len(orders),"scan_complete":complete,"native_rule_conflict":False,"writes":0}
    except (Denied,BrokerError):
        fail(409,"Toko atau antrean EasyBoss belum dapat diverifikasi.")

@router.post("")
def save(payload:RuleInput,request:Request,user:User=Depends(current),db:DB=Depends(db_dep)):
    return save_rule(payload,request.app.state.broker,user,db)

def save_rule(payload,broker,user,db):
    access(db,user,payload.account_id,payload.enabled)
    validate(payload)
    if payload.enabled and not payload.confirm:
        fail(403,"Aktivasi memerlukan konfirmasi eksplisit.")
    key=(payload.account_id,payload.store_id)
    old=db.get(AutoOrderRule,key)
    if payload.enabled or old is None:
        try:
            verify_store(db,broker,payload)
            if payload.enabled and native_conflict(db,broker,payload):
                fail(409,"Aturan EasyBoss aktif mencakup toko ini. Hindari otomasi ganda.")
        except (Denied,BrokerError):
            fail(409,"Toko atau aturan EasyBoss belum dapat diverifikasi.")
    from seller.models import EasyBossAccount
    db.get(EasyBossAccount,payload.account_id,with_for_update=True)
    access(db,user,payload.account_id,payload.enabled)
    from seller.store_directory import policy
    if policy(db,payload.account_id).missing(payload.store_id,payload.platform):
        fail(409,"Toko sudah tidak terdaftar di EasyBoss.")
    rule=db.get(AutoOrderRule,key,populate_existing=True)
    if rule is None:
        rule=AutoOrderRule(account_id=key[0],store_id=key[1],platform=payload.platform)
        db.add(rule)
    if rule.platform!=payload.platform:
        fail(409,"Platform aturan tidak sesuai toko.")
    rule.actor_id=user.id;rule.enabled=payload.enabled;rule.generation=uid()
    rule.start_hour=payload.start_hour;rule.end_hour=payload.end_hour;rule.courier=payload.courier.strip()
    rule.next_due_at=now();rule.last_result=None;rule.last_run_at=None
    audit(db,user.id,"auto_order_rule",account=key[0],store_id=key[1],detail={"enabled":payload.enabled,"platform":payload.platform})
    db.commit()
    return view(rule)
