"""Manual invoices and discretionary Super Admin verification; no gateway."""
from datetime import date,datetime,time,timedelta,timezone
from calendar import monthrange
from typing import Literal
from fastapi import APIRouter,Depends,Query
from pydantic import Field,model_validator
from sqlalchemy import select,func
from sqlalchemy.orm import Session as DB
from seller.auth import Input,current,super_admin,db_dep,fail,audit
from seller.models import BillingConfig,BillingRate,BillingInvoice,ServicePlan,ServiceConfig,User,now,uid
from seller.service import service_view,COMMERCIAL_PLANS,TRIAL_PLANS,visible_modules,plan_modules

router=APIRouter(prefix="/api")
WIB=timezone(timedelta(hours=7))

class CommercialSettings(Input):
    bank_name:str=Field(min_length=1,max_length=80)
    bank_account:str=Field(pattern=r"^[0-9]{5,34}$")
    bank_holder:str=Field(min_length=1,max_length=160)
    whatsapp:str=Field(pattern=r"^(?:08[0-9]{8,13}|628[0-9]{8,13})$")
    discount_3:int=Field(ge=0,le=90,strict=True)
    discount_6:int=Field(ge=0,le=90,strict=True)
    annual_free_months:int=Field(ge=0,le=11,strict=True)

class ConfigInput(Input):
    payment_instructions:str=Field(max_length=2000)
    commercial_settings:CommercialSettings|None=None

class CheckoutInput(Input):
    plan_id:Literal["starter","bisnis","pro"]
    duration_months:Literal[1,3,6,12]

DURATIONS=(1,3,6,12)
CODE_RANGE=range(1,1000)

def discounted_total(monthly,months,settings):
    if months==12:
        return monthly*(12-settings["annual_free_months"])
    percent=settings["discount_3"] if months==3 else settings["discount_6"] if months==6 else 0
    return monthly*months*(100-percent)//100

def calendar_add(stamp,months):
    month=stamp.month-1+months
    year=stamp.year+month//12
    month=month%12+1
    return stamp.replace(year=year,month=month,day=min(stamp.day,monthrange(year,month)[1]))

def catalog_view(db):
    settings=db.get(BillingConfig,1).commercial_settings
    plans=[]
    for plan_id in COMMERCIAL_PLANS:
        plan=db.get(ServicePlan,plan_id)
        rate=db.get(BillingRate,plan_id)
        if plan is None or not plan.active or rate is None or rate.amount_idr<=0:
            continue
        monthly=rate.amount_idr
        plans.append({"id":plan.id,"name":plan.name,"modules":visible_modules(plan_modules(plan.id,plan.modules)),"staff_limit":plan.staff_limit,
                      "trial_eligible":plan.id in TRIAL_PLANS,
                      "monthly_idr":monthly,"totals":{str(m):discounted_total(monthly,m,settings) for m in DURATIONS}})
    return {"plans":plans,"trial_days":db.get(ServiceConfig,1).trial_days,
            "discount_3":settings["discount_3"],"discount_6":settings["discount_6"],
            "annual_free_months":settings["annual_free_months"],
            "bank_name":settings["bank_name"],"whatsapp":settings["whatsapp"]}

@router.get("/billing/catalog")
def catalog(db:DB=Depends(db_dep)):
    # Deliberately public: only commercial plan data, never customer records or bank account.
    return catalog_view(db)

class RateInput(Input):
    amount_idr:int=Field(ge=0,le=10**12,strict=True)
    period_days:int=Field(ge=1,le=3660,strict=True)

class InvoiceInput(Input):
    id:str=Field(pattern=r"^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$")
    customer_id:str=Field(min_length=1,max_length=36)
    plan_id:str=Field(min_length=1,max_length=40)
    amount_idr:int=Field(ge=0,le=10**12,strict=True)
    period_start:date
    period_end:date
    due_date:date

    @model_validator(mode="after")
    def valid_period(self):
        if self.period_start==date.min or self.period_end<self.period_start or self.period_end==date.max or (self.period_end-self.period_start).days>=3660:
            raise ValueError("Periode tagihan tidak valid.")
        return self

class PaymentInput(Input):
    revision:int=Field(ge=1,strict=True)
    status:Literal["paid","unpaid"]
    payment_note:str=Field(default="",max_length=1000)

class ApplyInput(Input):
    revision:int=Field(ge=1,strict=True)


def invoice_view(row,admin=False):
    data={k:getattr(row,k) for k in ("id","customer_id","plan_id","plan_name","amount_idr","period_start","period_end","due_date","status","revision","created_at","paid_at","payment_note","service_applied_at","duration_months","unique_code","base_amount_idr","customer_transferred_at")}
    data["number"]="INV-"+row.id.upper()
    data["payment_status"]="paid" if row.status=="paid" else "verifying" if row.customer_transferred_at else row.status
    data["overdue"]=row.status=="unpaid" and row.due_date<now().astimezone(WIB).date()
    if admin:
        data.update(created_by=row.created_by,verified_by=row.verified_by)
    return data


def invoices_page(db,customer_id,status,page,page_size,admin=False):
    q=select(BillingInvoice)
    if customer_id:
        q=q.where(BillingInvoice.customer_id==customer_id)
    if not admin:
        q=q.where(BillingInvoice.status!="cancelled")
    if status=="verifying":
        q=q.where(BillingInvoice.status=="unpaid",BillingInvoice.customer_transferred_at.is_not(None))
    elif status:
        q=q.where(BillingInvoice.status==status)
    total=db.scalar(select(func.count()).select_from(q.subquery()))
    if not admin:
        page=min(page,max(1,(total+page_size-1)//page_size))
    rows=db.scalars(q.order_by(BillingInvoice.created_at.desc(),BillingInvoice.id).offset((page-1)*page_size).limit(page_size))
    return {"items":[invoice_view(r,admin) for r in rows],"total":total,"page":page,"page_size":page_size}


@router.get("/admin/billing/config")
def config(actor:User=Depends(super_admin),db:DB=Depends(db_dep)):
    rates={r.plan_id:{"amount_idr":r.amount_idr,"period_days":r.period_days} for r in db.scalars(select(BillingRate).where(BillingRate.plan_id.not_in(("standard","vip"))))}
    row=db.get(BillingConfig,1)
    return {"payment_instructions":row.payment_instructions,"commercial_settings":row.commercial_settings,"rates":rates}


@router.put("/admin/billing/config")
def save_config(payload:ConfigInput,actor:User=Depends(super_admin),db:DB=Depends(db_dep)):
    row=db.get(BillingConfig,1,with_for_update=True)
    row.payment_instructions=payload.payment_instructions
    if payload.commercial_settings is not None:
        row.commercial_settings=payload.commercial_settings.model_dump()
    audit(db,actor.id,"billing_config_update",detail={"configured":bool(row.payment_instructions)})
    db.commit()
    return config(actor,db)


@router.put("/admin/billing/rates/{plan_id}")
def save_rate(plan_id:str,payload:RateInput,actor:User=Depends(super_admin),db:DB=Depends(db_dep)):
    plan=db.get(ServicePlan,plan_id,with_for_update=True)
    if not plan or plan_id in ("standard","vip"):
        fail(404,"Paket tidak ditemukan.")
    rate=db.get(BillingRate,plan_id)
    if rate is None:
        db.add(BillingRate(plan_id=plan_id,**payload.model_dump()))
    else:
        rate.amount_idr=payload.amount_idr
        rate.period_days=payload.period_days
    audit(db,actor.id,"billing_rate_update",target_id=plan_id,detail=payload.model_dump())
    db.commit()
    return payload.model_dump()


@router.get("/admin/billing/invoices")
def list_invoices(customer_id:str="",status:Literal["","paid","unpaid","verifying","cancelled"]="",page:int=Query(1,ge=1,le=10000),
                  page_size:int=Query(20,ge=1,le=100),actor:User=Depends(super_admin),db:DB=Depends(db_dep)):
    return invoices_page(db,customer_id,status,page,page_size,True)


@router.post("/admin/billing/invoices",status_code=201)
def create_invoice(payload:InvoiceInput,actor:User=Depends(super_admin),db:DB=Depends(db_dep)):
    owner=db.get(User,payload.customer_id,with_for_update=True)
    if not owner or owner.role!="account_admin" or owner.service_status=="pending":
        fail(409,"Pelanggan harus disetujui terlebih dahulu.")
    row=db.get(BillingInvoice,payload.id)
    if row:
        if any(getattr(row,k)!=v for k,v in payload.model_dump().items()):
            fail(409,"Nomor permintaan tagihan sudah digunakan.")
        return invoice_view(row,True)
    plan=db.get(ServicePlan,payload.plan_id)
    if not plan or not plan.active or plan.id == "vip":
        fail(422,"Paket tidak tersedia.")
    row=BillingInvoice(**payload.model_dump(),plan_name=plan.name,created_by=actor.id)
    db.add(row)
    audit(db,actor.id,"billing_invoice_create",target_id=row.id,detail={"customer_id":owner.id,"amount_idr":row.amount_idr})
    db.commit()
    return invoice_view(row,True)


@router.post("/billing/invoices",status_code=201)
def checkout(payload:CheckoutInput,user:User=Depends(current),db:DB=Depends(db_dep)):
    if user.role!="account_admin":
        fail(403,"Hanya Admin Akun.")
    cfg=db.get(BillingConfig,1,with_for_update=True,populate_existing=True)
    owner=db.get(User,user.id,with_for_update=True,populate_existing=True)
    if owner.service_status=="pending":
        fail(409,"Pelanggan harus disetujui terlebih dahulu.")
    plan=db.get(ServicePlan,payload.plan_id)
    rate=db.get(BillingRate,payload.plan_id)
    if not plan or not plan.active or not rate or rate.amount_idr<=0:
        fail(422,"Paket belum tersedia.")
    previous=db.scalar(select(BillingInvoice).where(BillingInvoice.customer_id==owner.id,
        BillingInvoice.plan_id==plan.id,BillingInvoice.duration_months==payload.duration_months,
        BillingInvoice.status=="unpaid",BillingInvoice.service_applied_at.is_(None)).order_by(BillingInvoice.created_at.desc()).limit(1))
    if previous:
        return invoice_view(previous)
    base=discounted_total(rate.amount_idr,payload.duration_months,cfg.commercial_settings)
    outstanding=list(db.execute(select(BillingInvoice.amount_idr,BillingInvoice.unique_code).where(BillingInvoice.status=="unpaid")))
    amounts={r[0] for r in outstanding}
    codes={r[1] for r in outstanding}
    code=next((n for n in CODE_RANGE if n not in codes and base+n not in amounts),None)
    if code is None:
        fail(409,"Kode pembayaran sedang penuh. Hubungi Super Admin.")
    if base+code>10**12:
        fail(422,"Nominal tagihan melampaui batas.")
    today=now().astimezone(WIB).date()
    start=max(today,owner.service_ends_at.replace(tzinfo=timezone.utc).astimezone(WIB).date()) if owner.service_ends_at else today
    end=calendar_add(start,payload.duration_months)-timedelta(days=1)
    row=BillingInvoice(id=uid(),customer_id=owner.id,plan_id=plan.id,plan_name=plan.name,
        amount_idr=base+code,base_amount_idr=base,unique_code=code,duration_months=payload.duration_months,
        period_start=start,period_end=end,due_date=today+timedelta(days=7),created_by=owner.id)
    db.add(row)
    audit(db,owner.id,"billing_checkout",target_id=row.id,detail={"plan_id":plan.id,"amount_idr":row.amount_idr,"duration_months":row.duration_months})
    db.commit()
    return invoice_view(row)

@router.post("/billing/invoices/{id}/transfer")
def transfer(id:str,payload:ApplyInput,user:User=Depends(current),db:DB=Depends(db_dep)):
    if user.role!="account_admin":
        fail(403,"Hanya Admin Akun.")
    row=db.get(BillingInvoice,id,with_for_update=True,populate_existing=True)
    if not row or row.customer_id!=user.id:
        fail(404,"Tagihan tidak ditemukan.")
    if row.status!="unpaid":
        fail(409,"Tagihan sudah lunas atau dibatalkan.")
    if row.customer_transferred_at:
        return invoice_view(row)
    if row.revision!=payload.revision:
        fail(409,"Tagihan telah berubah. Muat ulang.")
    row.customer_transferred_at=now()
    row.revision+=1
    audit(db,user.id,"billing_transfer_confirm",target_id=id)
    db.commit()
    return invoice_view(row)

@router.post("/billing/invoices/{id}/cancel")
def cancel_invoice(id:str,payload:ApplyInput,user:User=Depends(current),db:DB=Depends(db_dep)):
    if user.role!="account_admin":
        fail(403,"Hanya Admin Akun.")
    row=db.get(BillingInvoice,id,with_for_update=True,populate_existing=True)
    if not row or row.customer_id!=user.id:
        fail(404,"Tagihan tidak ditemukan.")
    if row.status!="unpaid" or row.customer_transferred_at or row.service_applied_at:
        fail(409,"Hanya tagihan belum dibayar dan belum dikonfirmasi transfer yang dapat dibatalkan.")
    if row.revision!=payload.revision:
        fail(409,"Tagihan telah berubah. Muat ulang.")
    row.status="cancelled"
    row.revision+=1
    audit(db,user.id,"billing_invoice_cancel",target_id=id)
    db.commit()
    return invoice_view(row)

def apply_checkout(db,row,actor):
    owner=db.get(User,row.customer_id,with_for_update=True,populate_existing=True)
    plan=db.get(ServicePlan,row.plan_id)
    if not owner or not owner.active or owner.role!="account_admin" or owner.service_status=="pending" or not plan or not plan.active:
        fail(409,"Pelanggan atau paket tidak aktif.")
    stamp=now()
    existing=owner.service_ends_at.replace(tzinfo=timezone.utc) if owner.service_ends_at else stamp
    start=max(stamp,existing).astimezone(WIB)
    end=calendar_add(start,row.duration_months)
    owner.service_plan_id=plan.id
    owner.service_status="active"
    owner.service_started_at=owner.service_started_at or stamp
    owner.service_ends_at=end.astimezone(timezone.utc)
    row.period_start=start.date()
    row.period_end=end.date()-timedelta(days=1)
    row.service_applied_at=stamp
    audit(db,actor.id,"billing_service_apply",target_id=row.id,detail={"customer_id":owner.id,"ends_at":end.isoformat(),"plan_id":plan.id})

def invoice_lock(db,id,revision):
    row=db.get(BillingInvoice,id,with_for_update=True,populate_existing=True)
    if not row:
        fail(404,"Tagihan tidak ditemukan.")
    if row.revision!=revision:
        fail(409,"Tagihan telah berubah. Muat ulang sebelum menyimpan.")
    return row


@router.patch("/admin/billing/invoices/{id}/payment")
def payment(id:str,payload:PaymentInput,actor:User=Depends(super_admin),db:DB=Depends(db_dep)):
    row=invoice_lock(db,id,payload.revision)
    before=row.status
    if before=="cancelled":
        fail(409,"Tagihan telah dibatalkan.")
    if before==payload.status and row.payment_note==payload.payment_note and not (before=="unpaid" and row.customer_transferred_at):
        return invoice_view(row,True)
    row.status=payload.status
    row.payment_note=payload.payment_note
    if row.status=="paid":
        if before!="paid":
            row.paid_at=now()
            row.verified_by=actor.id
            if row.duration_months is not None and row.service_applied_at is None:
                apply_checkout(db,row,actor)
    else:
        row.paid_at=row.verified_by=None
        row.customer_transferred_at=None
    row.revision+=1
    audit(db,actor.id,"billing_payment_update",target_id=id,detail={"customer_id":row.customer_id,"before":before,"after":row.status,"revision":row.revision})
    db.commit()
    return invoice_view(row,True)


@router.post("/admin/billing/invoices/{id}/activate")
def activate(id:str,payload:ApplyInput,actor:User=Depends(super_admin),db:DB=Depends(db_dep)):
    # Lock invoice then owner; creation locks owner but reads an existing invoice
    # without locking it. Recheck payment and service state under lock.
    row=invoice_lock(db,id,payload.revision)
    if row.status!="paid" or row.service_applied_at is not None:
        fail(409,"Tagihan harus lunas dan belum diterapkan ke layanan.")
    owner=db.get(User,row.customer_id,with_for_update=True,populate_existing=True)
    plan=db.get(ServicePlan,row.plan_id)
    if not owner or not owner.active or owner.role!="account_admin" or owner.service_status=="pending" or not plan or not plan.active:
        fail(409,"Pelanggan atau paket tidak aktif.")
    stamp=now()
    end=datetime.combine(row.period_end+timedelta(days=1),time.min,WIB).astimezone(timezone.utc)
    start=datetime.combine(row.period_start,time.min,WIB).astimezone(timezone.utc)
    existing=owner.service_ends_at.replace(tzinfo=timezone.utc) if owner.service_ends_at else None
    if end<=stamp or (start>stamp and (owner.service_status not in ("active","trial","grace") or not existing or existing<start)):
        fail(409,"Periode belum dapat diterapkan atau sudah berakhir.")
    if existing and owner.service_status in ("active","trial","grace") and existing>end:
        fail(409,"Tagihan akan memperpendek masa aktif. Gunakan pengaturan layanan manual.")
    owner.service_plan_id=plan.id
    owner.service_status="active"
    owner.service_started_at=owner.service_started_at or stamp
    owner.service_ends_at=end
    row.service_applied_at=stamp
    row.revision+=1
    audit(db,actor.id,"billing_service_apply",target_id=id,detail={"customer_id":owner.id,"ends_at":end.isoformat(),"plan_id":plan.id})
    db.commit()
    return {"invoice":invoice_view(row,True),"service":service_view(db,owner)}


@router.get("/billing/me")
def own_billing(page:int=Query(1,ge=1,le=10000),page_size:int=Query(20,ge=1,le=100),
                user:User=Depends(current),db:DB=Depends(db_dep)):
    if user.role!="account_admin":
        fail(403,"Hanya Admin Akun.")
    cfg=db.get(BillingConfig,1)
    return {**invoices_page(db,user.id,"",page,page_size),"payment_instructions":cfg.payment_instructions,
            "commercial_settings":cfg.commercial_settings,"service":service_view(db,user),"customer_name":user.full_name}
