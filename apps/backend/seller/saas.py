"""Super Admin service administration; no billing transactions in PR 1."""
from datetime import datetime, timedelta, timezone
from typing import Literal
from fastapi import APIRouter, Depends
from pydantic import Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session as DB
from seller.auth import Input, current, super_admin, db_dep, fail, audit, user_view
from seller.models import User, ServicePlan, ServiceConfig, now
from seller.service import MODULES, CORE, OPTIONAL, COMMERCIAL_PLANS, LEGACY_MODULES, visible_modules, service_view, TRIAL_PLANS, plan_modules

router = APIRouter(prefix='/api')


class PlanInput(Input):
    name: str = Field(min_length=1,max_length=100)
    modules: list[str] = Field(min_length=1,max_length=len(MODULES))
    active: bool = True
    staff_limit: int | None = Field(None,ge=0,le=100000)

    @model_validator(mode='after')
    def check(self):
        if not set(self.modules).issubset(MODULES) or len(set(self.modules)) != len(self.modules):
            raise ValueError('Modul tidak valid.')
        return self


class TrialConfig(Input):
    trial_days: int = Field(ge=1,le=365)


class CustomerPatch(Input):
    plan_id: str | None = Field(default=None,min_length=1,max_length=40)
    status: Literal['trial','active','grace','suspended','cancelled','vip'] | None = None
    ends_at: datetime | None = None
    overrides: dict[str,bool] | None = None

    @model_validator(mode='after')
    def check(self):
        if self.overrides is not None and not set(self.overrides).issubset(MODULES):
            raise ValueError('Modul tidak valid.')
        if self.ends_at is not None and self.ends_at.tzinfo is None:
            raise ValueError('Zona waktu wajib.')
        return self


def plan_view(plan):
    return {'id':plan.id,'name':plan.name,'modules':visible_modules(plan_modules(plan.id,plan.modules)),'active':plan.active,'staff_limit':plan.staff_limit}


@router.get('/admin/service-config')
def config(actor: User = Depends(super_admin), db: DB = Depends(db_dep)):
    return {'trial_days':db.get(ServiceConfig,1).trial_days,'core_modules':CORE,'optional_modules':OPTIONAL}


@router.patch('/admin/service-config')
def update_config(payload: TrialConfig, actor: User = Depends(super_admin), db: DB = Depends(db_dep)):
    row = db.get(ServiceConfig,1,with_for_update=True)
    row.trial_days = payload.trial_days
    audit(db,actor.id,'service_config_update',detail=payload.model_dump())
    db.commit()
    return config(actor,db)


@router.get('/admin/service-plans')
def plans(actor: User = Depends(super_admin), db: DB = Depends(db_dep)):
    order = (*COMMERCIAL_PLANS, 'vip')
    rows = db.scalars(select(ServicePlan).where(ServicePlan.id != 'standard').order_by(ServicePlan.id))
    return [plan_view(p) for p in sorted(rows,key=lambda p: order.index(p.id) if p.id in order else len(order))]


@router.put('/admin/service-plans/{id}')
def save_plan(id: str, payload: PlanInput, actor: User = Depends(super_admin), db: DB = Depends(db_dep)):
    if not 1 <= len(id) <= 40 or not all(c in 'abcdefghijklmnopqrstuvwxyz0123456789_-' for c in id):
        fail(422,'ID paket tidak valid.')
    if id in ('standard','vip'):
        fail(409,'Paket lama diarsipkan dan paket VIP dikelola oleh sistem.')
    payload.modules = plan_modules(id,payload.modules)
    if id in TRIAL_PLANS:
        payload.staff_limit = 0
    row = db.get(ServicePlan,id,with_for_update=True)
    if row is None:
        row = ServicePlan(id=id,**payload.model_dump())
        db.add(row)
    else:
        changes = payload.model_dump(exclude_unset=True)
        # Hidden legacy entitlements survive a round trip through the new editor.
        changes['modules'] = payload.modules + [key for key in row.modules
                                               if key in LEGACY_MODULES and key not in payload.modules]
        for k,v in changes.items():
            setattr(row,k,v)
    audit(db,actor.id,'service_plan_update',target_id=id,detail=payload.model_dump())
    db.commit()
    return plan_view(row)


@router.get('/admin/customers')
def customers(actor: User = Depends(super_admin), db: DB = Depends(db_dep)):
    return [{**user_view(u),'service':service_view(db,u)} for u in db.scalars(select(User).where(User.role=='account_admin').order_by(User.created_at.desc()))]


@router.patch('/admin/customers/{id}')
def update_customer(id: str, payload: CustomerPatch, actor: User = Depends(super_admin), db: DB = Depends(db_dep)):
    u = db.get(User,id,with_for_update=True)
    if not u or u.role != 'account_admin':
        fail(404,'Pelanggan tidak ditemukan.')
    if not u.active or u.service_status == 'pending':
        fail(409,'Pelanggan harus disetujui dan aktif terlebih dahulu.')
    before = service_view(db,u)
    if payload.plan_id is not None:
        plan = db.get(ServicePlan,payload.plan_id)
        if not plan or not plan.active:
            fail(422,'Paket tidak tersedia.')
        u.service_plan_id = plan.id
    if payload.overrides is not None:
        u.module_overrides = {**{key: enabled for key, enabled in (u.module_overrides or {}).items()
                                 if key in LEGACY_MODULES}, **payload.overrides}
    if (payload.status or u.service_status) == 'trial' and u.service_plan_id not in TRIAL_PLANS and u.service_plan_id != 'vip':
        fail(422,'Uji coba hanya tersedia untuk Starter dan Bisnis.')
    if u.service_plan_id == 'vip' and payload.status not in ('suspended','cancelled'):
        if payload.status not in (None,'vip') or payload.ends_at is not None:
            fail(422,'VIP tidak memiliki tanggal akhir. Pilih paket publik untuk layanan berjangka.')
        u.service_status = 'vip'
        u.service_started_at = u.service_started_at or now()
        u.service_ends_at = None
        u.module_overrides = {}
    elif payload.status == 'vip' or (u.service_status == 'vip' and payload.status is None):
        fail(422,'Pilih VIP atau tetapkan status dan masa aktif paket pengganti.')
    elif payload.status in ('trial','active','grace'):
        if payload.status == 'trial' and u.service_status != 'trial':
            fail(409,'Trial tidak dapat dimulai ulang.')
        if payload.ends_at is None or payload.ends_at <= now():
            fail(422,'Tanggal akhir layanan harus di masa depan.')
        if payload.status == 'trial' and (not u.trial_started_at or payload.ends_at > u.trial_started_at.replace(tzinfo=timezone.utc) + timedelta(days=db.get(ServiceConfig,1).trial_days)):
            fail(422,'Tanggal akhir trial melebihi durasi standar sejak mulai trial.')
        u.service_plan_id = u.service_plan_id or 'bisnis'
        u.service_status = payload.status
        u.service_started_at = u.service_started_at or now()
        u.service_ends_at = payload.ends_at.astimezone(timezone.utc)
        if payload.status == 'trial':
            u.trial_ends_at = u.service_ends_at
    elif payload.status is not None:
        if payload.ends_at is not None:
            fail(422,'Tanggal akhir hanya untuk layanan trial, aktif atau masa tenggang.')
        u.service_status = payload.status
    elif payload.ends_at is not None:
        fail(422,'Pilih status layanan bersama tanggal akhir.')
    after = service_view(db,u)
    # Store serializable audit metadata only, no credentials.
    audit(db,actor.id,'customer_service_update',target_id=id,detail={'before':before['stored_status'],
        'after':after['stored_status'],'plan_id':after['plan_id'],'overrides':after['overrides'],
        'ends_at':str(after['ends_at']) if after['ends_at'] else None})
    db.commit()
    return {**user_view(u),'service':service_view(db,u)}


@router.get('/service/me')
def own_service(user: User = Depends(current), db: DB = Depends(db_dep)):
    if user.role != 'account_admin':
        fail(403,'Hanya Admin Akun.')
    return service_view(db,user)
