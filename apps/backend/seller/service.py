"""Customer service entitlements. Owner User ID is the existing customer boundary."""
from datetime import timedelta, timezone
from sqlalchemy import select
from seller.models import User, ServicePlan, ServiceConfig, EasyBossAccount, StaffScope, now

CORE = ('home','stores','orders','products','reports','collect_box','staff','activity','sync')
OPTIONAL = ('automation',)
ACTIVE_MODULES = CORE + OPTIONAL
# Legacy IDs remain accepted and stored for compatibility, not advertised as features.
LEGACY_MODULES = ('warehouse','inventory','purchases','finance','erp')
MODULES = ACTIVE_MODULES + LEGACY_MODULES


def visible_modules(modules):
    return [key for key in modules if key in ACTIVE_MODULES]


def visible_overrides(overrides):
    return {key: enabled for key, enabled in (overrides or {}).items() if key in ACTIVE_MODULES}
COMMERCIAL_PLANS = ("starter","bisnis","pro")
TRIAL_PLANS = ("starter","bisnis")
REMOVED_MODULES = {
    "starter": {"reports", "staff", "collect_box"},
    "bisnis": {"reports", "staff", "collect_box"},
    "pro": {"collect_box"},
}


def plan_modules(plan_id, modules):
    return [key for key in modules if key not in REMOVED_MODULES.get(plan_id, ())]


def effective_status(owner):
    status = owner.service_status
    if status == 'trial' and owner.service_plan_id not in TRIAL_PLANS:
        return 'expired'
    if status in ('trial','active','grace'):
        end = owner.service_ends_at
        if end is None or end.replace(tzinfo=timezone.utc) <= now():
            return 'expired'
    return status


def modules_for(db, owner):
    if not owner or not owner.active or effective_status(owner) not in ('legacy','trial','active','grace','vip'):
        return set()
    if owner.service_plan_id == 'vip' and owner.service_status == 'vip':
        return set(MODULES)
    plan = db.get(ServicePlan, owner.service_plan_id) if owner.service_plan_id else None
    base = set(plan.modules) if plan else (set(CORE) if owner.service_status == 'legacy' else set())
    # Existing legacy/standard customers retain their previously available automation.
    if owner.service_plan_id in (None,"standard") and "orders" in base:
        base.add("automation")
    for key, enabled in (owner.module_overrides or {}).items():
        if enabled:
            base.add(key)
        else:
            base.discard(key)
    return set(plan_modules(owner.service_plan_id, base)).intersection(MODULES)


def staff_limit_for(db, owner):
    if owner.service_plan_id in COMMERCIAL_PLANS:
        plan=db.get(ServicePlan,owner.service_plan_id)
        return plan.staff_limit if "staff" in modules_for(db,owner) else 0
    return None


def active_staff_ids(db, owner_id):
    scoped=select(StaffScope.user_id).join(EasyBossAccount,EasyBossAccount.id==StaffScope.account_id).where(EasyBossAccount.owner_id==owner_id)
    return list(db.scalars(select(User.id).where(User.role=="staff",User.active==True,User.id.in_(scoped)).order_by(User.created_at,User.id)))


def allowed(db, actor, owner_id, module):
    if actor.role == 'super_admin':
        return True
    owner = db.get(User, owner_id)
    if module not in modules_for(db, owner):
        return False
    if actor.role=="staff":
        limit=staff_limit_for(db,owner)
        if limit is not None:
            return actor.id in active_staff_ids(db,owner_id)[:limit]
    return True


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
    if owner.service_plan_id == 'pro':
        # Approved and allowed to purchase, but never granted free Pro access.
        owner.service_status = 'expired'
        return
    config = db.get(ServiceConfig,1)
    owner.service_plan_id = owner.service_plan_id if owner.service_plan_id in TRIAL_PLANS else 'bisnis'
    owner.service_status = 'trial'
    owner.trial_started_at = owner.service_started_at = stamp
    owner.trial_ends_at = owner.service_ends_at = stamp + timedelta(days=config.trial_days)


def service_view(db, owner):
    return {'status':effective_status(owner),'stored_status':owner.service_status,'plan_id':owner.service_plan_id,
            'started_at':owner.service_started_at,'ends_at':owner.service_ends_at,
            'trial_started_at':owner.trial_started_at,'trial_ends_at':owner.trial_ends_at,
            'modules':visible_modules(sorted(modules_for(db,owner))), 'overrides':visible_overrides({key: value for key, value in (owner.module_overrides or {}).items() if key in plan_modules(owner.service_plan_id, (key,))})}
