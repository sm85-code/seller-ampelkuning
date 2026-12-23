"""Customer service entitlements. Owner User ID is the existing customer boundary."""
from datetime import timedelta, timezone
from sqlalchemy import select
from seller.models import User, ServicePlan, ServiceConfig, EasyBossAccount, StaffScope, now

CORE = ('home','stores','orders','products','reports','collect_box','staff','activity','sync')
OPTIONAL = ('warehouse','inventory','purchases','finance','erp','automation')
MODULES = CORE + OPTIONAL


def effective_status(owner):
    status = owner.service_status
    if status in ('trial','active','grace'):
        end = owner.service_ends_at
        if end is None or end.replace(tzinfo=timezone.utc) <= now():
            return 'expired'
    return status


def modules_for(db, owner):
    if not owner or not owner.active or effective_status(owner) not in ('legacy','trial','active','grace'):
        return set()
    plan = db.get(ServicePlan, owner.service_plan_id) if owner.service_plan_id else None
    base = set(plan.modules) if plan else (set(CORE) if owner.service_status == 'legacy' else set())
    for key, enabled in (owner.module_overrides or {}).items():
        if enabled:
            base.add(key)
        else:
            base.discard(key)
    return base.intersection(MODULES)


def allowed(db, actor, owner_id, module):
    if actor.role == 'super_admin':
        return True
    owner = db.get(User, owner_id)
    return module in modules_for(db, owner)


def user_allowed(db, user, module):
    if user.role == 'staff':
        owners = db.scalars(select(EasyBossAccount.owner_id).join(StaffScope, StaffScope.account_id == EasyBossAccount.id)
                           .where(StaffScope.user_id == user.id).distinct())
        return any(allowed(db,user,oid,module) for oid in owners)
    return allowed(db,user,user.id,module)


def start_trial(db, owner):
    # Approval of additional accounts must never restart a previous trial.
    if owner.trial_started_at is not None or owner.service_status not in ('pending','legacy'):
        return
    stamp = now()
    config = db.get(ServiceConfig,1)
    owner.service_plan_id = 'standard'
    owner.service_status = 'trial'
    owner.trial_started_at = owner.service_started_at = stamp
    owner.trial_ends_at = owner.service_ends_at = stamp + timedelta(days=config.trial_days)


def service_view(db, owner):
    return {'status':effective_status(owner),'stored_status':owner.service_status,'plan_id':owner.service_plan_id,
            'started_at':owner.service_started_at,'ends_at':owner.service_ends_at,
            'trial_started_at':owner.trial_started_at,'trial_ends_at':owner.trial_ends_at,
            'modules':sorted(modules_for(db,owner)), 'overrides':owner.module_overrides or {}}
