"""Dashboard-only authentication and account control. No MCP or business actions."""
from datetime import timedelta, timezone
from hashlib import sha256, scrypt
from hmac import compare_digest
import os
import json
import math
import secrets
from typing import Annotated, Literal
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr, field_validator, ConfigDict, model_validator
from sqlalchemy import select, delete, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DB
from seller.crypto import SecretBox, SecretError
from seller.db import make_engine
from seller.easyboss import AccountContext, BrokerError
from seller.real_login import RealLoginBroker, LoginProblem
from seller.models import (User, EasyBossAccount, AccountRequest, StaffPermission, StaffScope,
                           DashboardSession, Session, AuditLog, now, uid)

from seller.service import allowed as service_allowed, user_allowed, start_trial, service_view, staff_limit_for, active_staff_ids

router = APIRouter(prefix="/api")
COOKIE = "__Host-seller_session"
MENUS = ("home", "stores", "orders", "products", "collect_box", "reports")
Menu = Literal["home", "stores", "orders", "products", "collect_box", "reports"]
Action = Literal["read", "write"]
Name = Annotated[str, Field(min_length=1, max_length=160)]
Email = Annotated[str, Field(min_length=3, max_length=320)]
Password = Annotated[SecretStr, Field(min_length=1, max_length=1024)]
LocalPassword = Annotated[SecretStr, Field(min_length=12, max_length=1024)]
Status = Literal["pending", "approved", "rejected"]

def fail(code, message):
    raise HTTPException(code, message)

def email_normal(value):
    value = value.strip().casefold()
    if value.count("@") != 1 or any(c.isspace() for c in value) or not all(value.split("@")):
        raise ValueError("Email tidak valid")
    return value

class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

class AccountInput(Input):
    account_label: Annotated[str, Field(min_length=1, max_length=100)]
    easyboss_email: Email
    easyboss_password: Password
    note: Annotated[str, Field(max_length=2000)] | None = None
    _email = field_validator("easyboss_email")(email_normal)

class Signup(AccountInput):
    plan_id: Literal["starter","bisnis","pro"] = "bisnis"
    full_name: Name
    whatsapp: Annotated[str, Field(max_length=40)] | None = None

class Login(Input):
    email: Email
    password: Password
    _email = field_validator("email")(email_normal)

class Reject(Input):
    reason: Annotated[str, Field(max_length=2000)] | None = None

class AccountPatch(Input):
    active: bool | None = None
    read_enabled: bool | None = None
    write_enabled: bool | None = None

StoreIds = Annotated[list[Annotated[str, Field(min_length=1, max_length=100)]], Field(max_length=500)]
Permissions = dict[Menu, list[Action]]
INVALID_PERMISSIONS = "Izin tidak valid: izin tulis memerlukan izin baca dan hanya untuk Pesanan atau Produk."


def validate_permissions(permissions):
    for menu, actions in permissions.items():
        if "write" in actions and ("read" not in actions or menu not in ("orders", "products")):
            raise ValueError(INVALID_PERMISSIONS)
    return permissions


class AccountGrant(Input):
    easyboss_account_id: Annotated[str, Field(min_length=1, max_length=100)]
    store_ids: StoreIds | None = None
    permissions: Permissions
    _permissions = field_validator("permissions")(validate_permissions)


class StaffGrants(Input):
    easyboss_account_ids: Annotated[list[str], Field(min_length=1, max_length=100)] | None = None
    store_ids: StoreIds | None = None
    permissions: Permissions | None = None
    per_account: Annotated[list[AccountGrant], Field(min_length=1, max_length=100)] | None = None

    @model_validator(mode="after")
    def validate_grants(self):
        if self.per_account is not None:
            if self.model_fields_set & {"easyboss_account_ids", "store_ids", "permissions"}:
                raise ValueError("Gunakan satu bentuk izin saja.")
            if len({g.easyboss_account_id for g in self.per_account}) != len(self.per_account):
                raise ValueError("Akun tidak boleh berulang.")
        else:
            if self.easyboss_account_ids is None or self.permissions is None:
                raise ValueError("Akun dan izin wajib diisi.")
            validate_permissions(self.permissions)
        return self

    def by_account(self):
        if self.per_account is not None:
            return {g.easyboss_account_id: g for g in self.per_account}
        return {aid: self for aid in self.easyboss_account_ids}

class StaffCreate(StaffGrants):
    full_name: Name
    email: Email
    password: LocalPassword
    _email = field_validator("email")(email_normal)

class StaffPatch(Input):
    full_name: Name | None = None
    active: bool | None = None
    grants: StaffGrants | None = None

class Reset(Input):
    password: LocalPassword

def password_hash(password):
    salt = secrets.token_bytes(16)
    return "scrypt$" + salt.hex() + "$" + scrypt(password.encode(), salt=salt, n=32768, r=8, p=1, maxmem=64*1024*1024).hex()

def password_matches(password, encoded):
    try:
        alg, salt, expected = encoded.split("$")
        if alg != "scrypt" or len(salt) != 32 or len(expected) != 128:
            return False
        return compare_digest(scrypt(password.encode(), salt=bytes.fromhex(salt), n=32768, r=8, p=1,
                                     maxmem=64*1024*1024).hex(), expected)
    except (ValueError, AttributeError):
        return False

def bootstrap(engine):
    email, password, hashed = (os.getenv(k) for k in ("SUPER_ADMIN_EMAIL", "SUPER_ADMIN_PASSWORD", "SUPER_ADMIN_PASSWORD_HASH"))
    if not any((email, password, hashed)):
        return
    if not email or bool(password) == bool(hashed) or (password and len(password) < 12):
        raise RuntimeError("Konfigurasi Super Admin tidak valid")
    if hashed:
        try:
            alg, salt, digest = hashed.split("$")
            if alg != "scrypt" or len(bytes.fromhex(salt)) != 16 or len(bytes.fromhex(digest)) != 64:
                raise ValueError()
        except ValueError:
            raise RuntimeError("Format hash Super Admin tidak valid") from None
    email = email_normal(email)
    with DB(engine) as db, db.begin():
        user = db.scalar(select(User).where(User.email == email))
        if user:
            if user.role != "super_admin":
                raise RuntimeError("Email bootstrap sudah digunakan")
            return  # Never silently reset existing credentials or elevate a user.
        db.add(User(email=email, full_name="Super Admin", role="super_admin", active=True,
                    password_hash=hashed or password_hash(password)))

def configure(app, engine=None, box=None, broker=None):
    app.state.engine = engine or make_engine()
    app.state.box = box or SecretBox.from_env()
    app.state.broker = broker or RealLoginBroker(app.state.box)
    bootstrap(app.state.engine)

def db_dep(request: Request):
    if not hasattr(request.app.state, "engine"):
        fail(503, "Layanan autentikasi belum dikonfigurasi.")
    with DB(request.app.state.engine) as db:
        try:
            yield db
        except IntegrityError:
            db.rollback()
            fail(409, "Data sudah digunakan atau berubah. Muat ulang.")
        finally:
            db.rollback()

def token_digest(token):
    return sha256(token.encode()).hexdigest()

def current(request: Request, db: DB = Depends(db_dep)):
    token = request.cookies.get(COOKIE)
    session = db.get(DashboardSession, token_digest(token)) if token and len(token) <= 128 else None
    if not session or session.expires_at.replace(tzinfo=timezone.utc) <= now():
        fail(401, "Silakan login.")
    user = db.get(User, session.user_id)
    if not user or not user.active:
        fail(401, "Akun tidak aktif.")
    return user

def super_admin(user: User = Depends(current)):
    if user.role != "super_admin":
        fail(403, "Hanya Super Admin.")
    return user

def manager(user: User = Depends(current), db: DB = Depends(db_dep)):
    if user.role not in ("super_admin", "account_admin"):
        fail(403, "Tidak memiliki izin mengelola staf.")
    if not user_allowed(db, user, "staff"):
        fail(403, "Modul staf tidak aktif untuk layanan ini.")
    return user

def account_admin(user: User = Depends(current)):
    if user.role not in ("account_admin", "super_admin"):
        fail(403, "Hanya Admin Akun atau Super Admin.")
    return user

SENSITIVE_KEYS = ("password", "cookie", "token", "secret", "authorization", "ciphertext", "credential")


def clean_detail(detail):
    """Accept only bounded JSON primitives from deliberately selected audit fields."""
    def clean(value, depth=0):
        if depth > 5:
            return None
        if isinstance(value, dict):
            return {k[:100]: clean(v, depth+1) for k, v in list(value.items())[:30]
                    if isinstance(k, str) and not any(part in k.casefold() for part in SENSITIVE_KEYS)}
        if isinstance(value, (list, tuple)):
            return [clean(v, depth+1) for v in value[:30]]
        if isinstance(value, str):
            return value[:200]
        if value is None or isinstance(value, (bool, int)):
            return value
        if isinstance(value, float) and math.isfinite(value):
            return value
        return None
    result = clean(detail)
    if len(json.dumps(result, ensure_ascii=True)) > 2048:
        return {"truncated": True}
    return result


def audit(db, actor, operation, outcome="ok", account=None, request=None, order_id=None,
          *, channel="dashboard", store_id=None, target_id=None, detail=None, created_at=None):
    db.add(AuditLog(actor_id=actor, operation=operation, outcome=outcome, account_id=account,
                    request_id=request, order_id=order_id, channel=channel, store_id=store_id,
                    target_id=target_id, detail=clean_detail(detail), created_at=created_at or now()))

def account_view(a):
    return {"id": a.id, "owner_id": a.owner_id, "account_label": a.alias, "easyboss_email": a.login_email,
            "state": a.state, "read_enabled": a.read_enabled, "write_enabled": a.write_enabled}

def user_view(u):
    return {"id": u.id, "email": u.email, "full_name": u.full_name, "whatsapp": u.whatsapp, "role": u.role, "active": u.active}

def request_view(db, r):
    requester = db.get(User, r.requester_id)
    return {"id": r.id, "requester_id": r.requester_id, "requester_name": requester.full_name,
            "requester_whatsapp": requester.whatsapp, "kind": r.kind, "easyboss_email": r.login_email,
            "account_label": r.account_label, "status": r.status, "note": r.note, "reason": r.rejection_reason,
            "account_id": r.account_id, "reviewer_id": r.reviewer_id, "created_at": r.created_at, "reviewed_at": r.reviewed_at}

def add_request(db, box, user, payload, kind):
    if user.role == "super_admin" and payload.easyboss_email == user.email:
        fail(409, "Email Super Admin tidak boleh digunakan untuk login EasyBoss.")
    if db.scalar(select(User.id).where(User.email == payload.easyboss_email, User.id != user.id)) or db.scalar(
        select(EasyBossAccount.id).where(EasyBossAccount.login_email == payload.easyboss_email)) or db.scalar(
        select(AccountRequest.id).where(AccountRequest.login_email == payload.easyboss_email, AccountRequest.status == "pending")):
        fail(409, "Akun EasyBoss sudah terdaftar atau sedang ditinjau.")
    r = AccountRequest(id=uid(), requester_id=user.id, kind=kind, login_email=payload.easyboss_email,
                       account_label=payload.account_label, note=payload.note)
    r.credential_ciphertext = box.seal({"email": r.login_email, "password": payload.easyboss_password.get_secret_value()},
                                       purpose="request", account_id=r.id)
    db.add(r)
    db.flush()
    audit(db, user.id, "account_request", "pending", request=r.id)
    db.commit()
    return request_view(db, r)

@router.post("/auth/signup", status_code=201)
def signup(payload: Signup, request: Request, db: DB = Depends(db_dep)):
    if db.scalar(select(User.id).where(User.email == payload.easyboss_email)):
        fail(409, "Email sudah terdaftar.")
    u = User(email=payload.easyboss_email, role="account_admin", active=False, service_status="pending", service_plan_id=payload.plan_id, full_name=payload.full_name, whatsapp=payload.whatsapp)
    db.add(u)
    db.flush()
    return add_request(db, request.app.state.box, u, payload, "signup")

def verify(request, account_id, email, password, upstream=None, cached_cookie=None):
    broker = request.app.state.broker
    try:
        ciphertext = broker.seal_credentials(account_id, email, password)
        identity, cookie = broker.verify_easyboss_login(AccountContext(account_id, email, upstream),
            credential_ciphertext=ciphertext, cookie_ciphertext=cached_cookie,
            require_fresh_password=cached_cookie is None, lock_timeout=2.0)
        return identity, cookie, ciphertext
    except LoginProblem as exc:
        fail(503 if exc.code in ("source_unavailable", "rate_limited", "form_changed") else 422, str(exc))
    except (BrokerError, SecretError):
        fail(422, "Login atau identitas EasyBoss tidak dapat diverifikasi. Akun tidak diaktifkan.")

def persist_session(db, a, cookie):
    a.cookie_ciphertext = cookie
    row = db.get(Session, a.id)
    if not row:
        row = Session(account_id=a.id, cookie_ciphertext=cookie)
        db.add(row)
    row.cookie_ciphertext = cookie
    row.verified_at = now()
    row.expires_at = None

@router.post("/auth/login")
def login(payload: Login, request: Request, response: Response, db: DB = Depends(db_dep)):
    u = db.scalar(select(User).where(User.email == payload.email))
    pw = payload.password.get_secret_value()
    # EasyBoss credentials may authenticate account admins, never Super Admin.
    a = db.scalar(select(EasyBossAccount).where(EasyBossAccount.login_email == payload.email, EasyBossAccount.state == "active"))
    if not u and a:
        u = db.get(User, a.owner_id)
        if u and u.role != "account_admin":
            fail(401, "Email/password salah atau akun belum aktif.")
    if not u or not u.active:
        fail(401, "Email/password salah atau akun belum aktif.")
    if u.role == "account_admin":
        if not a or a.owner_id != u.id:
            fail(401, "Akun EasyBoss tidak aktif.")
        # Snapshot only scalars. End the read transaction before waiting on
        # the broker, upstream identity endpoint or browser.
        aid, owner, role = a.id, u.id, u.role
        email, upstream, original_cred = a.login_email, a.upstream_id, a.credential_ciphertext
        row = db.get(Session, aid)
        original = (row.cookie_ciphertext, row.expires_at) if row else (None, None)
        db.rollback()

        cached_cookie = None
        if original[0] and (original[1] is None or original[1].replace(tzinfo=timezone.utc) > now()):
            try:
                stored = request.app.state.box.open(original_cred, purpose="credential", account_id=aid)
                if (isinstance(stored, dict) and stored.get("email") == email
                        and isinstance(stored.get("password"), str)
                        and compare_digest(stored["password"].encode(), pw.encode())):
                    cached_cookie = original[0]
            except SecretError:
                fail(422, "Kredensial EasyBoss tidak dapat diverifikasi.")
        _, cookie, cred = verify(request, aid, email, pw, upstream, cached_cookie=cached_cookie)

        # Revalidate under short locks; don't revive revoked accounts, changed
        # owners/credentials or overwrite a concurrent MCP session refresh.
        a = db.get(EasyBossAccount, aid, populate_existing=True, with_for_update=True)
        u = db.get(User, owner, populate_existing=True, with_for_update=True)
        row = db.get(Session, aid, populate_existing=True)
        if (not a or not u or not u.active or u.role != role or a.state != "active"
                or a.owner_id != owner or a.login_email != email or a.upstream_id != upstream
                or a.credential_ciphertext != original_cred
                or ((row.cookie_ciphertext, row.expires_at) if row else (None, None)) != original):
            fail(409, "Akun atau sesi berubah. Silakan login kembali.")
        if cookie != cached_cookie:
            a.credential_ciphertext = cred
        persist_session(db, a, cookie)
    elif not password_matches(pw, u.password_hash):
        fail(401, "Email/password salah atau akun belum aktif.")
    from seller.web_push import forget_device
    forget_device(db,request,u.id)
    old = request.cookies.get(COOKIE)
    if old:
        db.execute(delete(DashboardSession).where(DashboardSession.token_hash == token_digest(old)))
    token = secrets.token_urlsafe(32)
    db.add(DashboardSession(token_hash=token_digest(token), user_id=u.id, expires_at=now()+timedelta(hours=12)))
    u.last_login_at = now()
    audit(db, u.id, "dashboard_login")
    db.commit()
    response.set_cookie(COOKIE, token, max_age=43200, secure=True, httponly=True, samesite="strict", path="/")
    return user_view(u)

@router.post("/auth/logout")
def logout(request: Request, response: Response, db: DB = Depends(db_dep)):
    token = request.cookies.get(COOKIE)
    if token:
        db.execute(delete(DashboardSession).where(DashboardSession.token_hash == token_digest(token)))
    from seller.web_push import forget_device, COOKIE as PUSH_COOKIE
    forget_device(db,request)
    db.commit()
    response.delete_cookie(PUSH_COOKIE,path="/",secure=True,httponly=True,samesite="strict")
    response.delete_cookie(COOKIE, path="/", secure=True, httponly=True, samesite="strict")
    return {"ok": True}

def authorize(db, user, account_id, menu, action="read", store_id=None):
    """Call for every future account operation; store-restricted grants require explicit store."""
    a = db.get(EasyBossAccount, account_id)
    if not user.active or not a or a.state != "active" or menu not in MENUS or action not in ("read", "write"):
        fail(403, "Akses akun ditolak.")
    if not service_allowed(db, user, a.owner_id, menu):
        fail(403, "Modul atau masa layanan tidak aktif.")
    if not (a.read_enabled if action == "read" else a.write_enabled):
        fail(403, "Aksi akun dinonaktifkan.")
    if user.role == "super_admin" or (user.role == "account_admin" and a.owner_id == user.id):
        return a
    if user.role == "staff":
        scope = db.get(StaffScope, (user.id, a.id))
        if scope and action in scope.menus.get(menu, []) and (scope.store_ids is None or store_id in scope.store_ids):
            return a
    fail(403, "Izin akun, toko, atau menu ditolak.")

def require_permission(menu, action="read"):
    def dependency(account_id: str, store_id: str | None = None, db: DB = Depends(db_dep), user: User = Depends(current)):
        return authorize(db, user, account_id, menu, action, store_id)
    return dependency

@router.get("/auth/me")
def me(user: User = Depends(current), db: DB = Depends(db_dep)):
    accounts = select(EasyBossAccount).where(EasyBossAccount.state == "active")
    if user.role == "account_admin":
        accounts = accounts.where(EasyBossAccount.owner_id == user.id)
    if user.role == "staff":
        accounts = accounts.join(StaffScope, StaffScope.account_id == EasyBossAccount.id).where(StaffScope.user_id == user.id)
    from seller.mcp_read import account_status
    result = []
    for a in db.scalars(accounts):
        if user.role == "staff":
            scope = db.get(StaffScope, (user.id, a.id))
            menus = {m: [x for x in actions if (a.read_enabled if x == "read" else a.write_enabled)]
                     for m, actions in scope.menus.items()}
            stores = scope.store_ids
        else:
            menus = {m: ([ "read"] if a.read_enabled else []) + (["write"] if a.write_enabled else []) for m in MENUS}
            stores = None
        menus = {m: actions for m, actions in menus.items() if service_allowed(db,user,a.owner_id,m)}
        if not menus and user.role == "staff":
            continue
        result.append({**account_view(a), "permissions": menus, "store_ids": stores,
                       "session_status": account_status(db, a)["session_status"]})
    return {**user_view(user), "accounts": result, "menus": sorted({m for a in result for m, actions in a["permissions"].items() if actions}),
            "can_manage_staff": user.role in ("super_admin","account_admin") and user_allowed(db,user,"staff"), "can_review_requests": user.role == "super_admin",
            "service": service_view(db,user) if user.role == "account_admin" else None,
            "can_view_activity": user_allowed(db,user,"activity")}

@router.post("/accounts/requests", status_code=201)
def additional(payload: AccountInput, request: Request, user: User = Depends(account_admin), db: DB = Depends(db_dep)):
    if not user_allowed(db,user,"stores"):
        fail(403, "Layanan akun tidak aktif.")
    return add_request(db, request.app.state.box, user, payload, "add_account")

@router.get("/admin/requests")
def requests(status: Status | None = None, user: User = Depends(super_admin), db: DB = Depends(db_dep)):
    q = select(AccountRequest).order_by(AccountRequest.created_at.desc())
    if status:
        q = q.where(AccountRequest.status == status)
    return [request_view(db, r) for r in db.scalars(q)]

def pending(db, id):
    r = db.scalar(select(AccountRequest).where(AccountRequest.id == id).with_for_update())
    if not r:
        fail(404, "Permintaan tidak ditemukan.")
    if r.status != "pending":
        fail(409, "Permintaan sudah diproses.")
    return r

@router.post("/admin/requests/{id}/approve")
def approve(id: str, request: Request, user: User = Depends(super_admin), db: DB = Depends(db_dep)):
    r = pending(db, id)
    owner = db.scalar(select(User).where(User.id == r.requester_id).with_for_update())
    if (owner.role != "account_admin" and not (owner.role == "super_admin" and r.kind == "add_account")) or (r.kind == "add_account" and not owner.active):
        fail(409, "Pemilik akun tidak memenuhi syarat.")
    try:
        cred = request.app.state.box.open(r.credential_ciphertext, purpose="request", account_id=r.id)
        if cred["email"] != r.login_email:
            raise SecretError("request mismatch")
    except (SecretError, KeyError, TypeError):
        fail(422, "Kredensial permintaan tidak dapat diverifikasi.")
    aid = uid()
    try:
        identity, cookie, ciphertext = verify(request, aid, r.login_email, cred["password"])
    except HTTPException:
        audit(db, user.id, "request_approve", "failed", request=r.id)
        db.commit()
        raise
    if db.scalar(select(User.id).where(User.email == r.login_email, User.id != owner.id)) or db.scalar(select(EasyBossAccount.id).where((EasyBossAccount.upstream_id == identity.upstream_id) |
                                                  (EasyBossAccount.login_email == r.login_email))):
        fail(409, "Identitas EasyBoss sudah terdaftar.")
    if owner.role == "super_admin":
        if r.login_email == owner.email:
            fail(409, "Email Super Admin tidak boleh digunakan untuk login EasyBoss.")
        owner = User(id=uid(), email=r.login_email, full_name=r.account_label, role="account_admin", active=True, service_status="pending")
        db.add(owner)
        db.flush()
    a = EasyBossAccount(id=aid, owner_id=owner.id, alias=r.account_label, upstream_id=identity.upstream_id,
                       login_email=r.login_email, credential_ciphertext=ciphertext, state="active")
    db.add(a)
    db.flush()
    persist_session(db, a, cookie)
    owner.active = True
    if owner.service_status == "pending":
        start_trial(db, owner)
    from seller.sync_engine import seed_account
    seed_account(db, aid)
    r.status, r.reviewer_id, r.reviewed_at, r.account_id, r.credential_ciphertext = "approved", user.id, now(), aid, None
    audit(db, user.id, "request_approve", "approved", account=aid, request=r.id)
    db.commit()
    return request_view(db, r)

@router.post("/admin/requests/{id}/reject")
def reject(id: str, payload: Reject = Reject(), user: User = Depends(super_admin), db: DB = Depends(db_dep)):
    r = pending(db, id)
    r.status, r.reviewer_id, r.reviewed_at, r.credential_ciphertext = "rejected", user.id, now(), None
    r.rejection_reason = payload.reason
    audit(db, user.id, "request_reject", "rejected", request=r.id)
    db.commit()
    return request_view(db, r)

@router.get("/admin/users")
def users(user: User = Depends(super_admin), db: DB = Depends(db_dep)):
    return [{**user_view(u), "created_at": u.created_at, "last_login_at": u.last_login_at,
             "staff_owner_id": u.staff_owner_id, "owned_account_count": db.scalar(
                 select(func.count()).select_from(EasyBossAccount).where(EasyBossAccount.owner_id == u.id))}
            for u in db.scalars(select(User))]

@router.get("/admin/accounts")
def accounts(user: User = Depends(super_admin), db: DB = Depends(db_dep)):
    return [account_view(a) for a in db.scalars(select(EasyBossAccount))]

@router.patch("/admin/accounts/{id}")
def account_patch(id: str, payload: AccountPatch, user: User = Depends(super_admin), db: DB = Depends(db_dep)):
    a = db.scalar(select(EasyBossAccount).where(EasyBossAccount.id == id).with_for_update())
    if not a:
        fail(404, "Akun tidak ditemukan.")
    if payload.active is True and a.state != "active":
        if a.state != "revoked" or not a.upstream_id or not a.cookie_ciphertext:
            fail(409, "Akun harus diverifikasi ulang sebelum diaktifkan.")
        a.state = "active"
    if payload.active is False:
        a.state = "revoked"
    for field in ("read_enabled", "write_enabled"):
        value = getattr(payload, field)
        if value is not None:
            setattr(a, field, value)
    audit(db, user.id, "account_update", account=a.id, detail={"changes": payload.model_dump(exclude_none=True)})
    db.commit()
    return account_view(a)

@router.get("/admin/audit-logs")
def logs(user: User = Depends(super_admin), db: DB = Depends(db_dep)):
    from seller.store_directory import visible_history
    return [{"id": a.id, "actor_id": a.actor_id, "account_id": a.account_id, "request_id": a.request_id,
             "operation": a.operation, "outcome": a.outcome, "order_id": a.order_id, "created_at": a.created_at}
            for a in db.scalars(select(AuditLog).where(visible_history(db,AuditLog.account_id,AuditLog.store_id)).order_by(AuditLog.created_at.desc()))]

def grant_accounts(db, actor, grants):
    ids = set(grants.by_account())
    rows = list(db.scalars(select(EasyBossAccount).where(EasyBossAccount.id.in_(ids))))
    if len(rows) != len(ids) or any(a.state != "active" or (actor.role != "super_admin" and a.owner_id != actor.id) for a in rows):
        fail(403, "Akun EasyBoss di luar kewenangan.")
    if actor.role != "super_admin":
        for a in rows:
            if any(actions and not service_allowed(db,actor,a.owner_id,menu) for menu,actions in grants.by_account()[a.id].permissions.items()):
                fail(403, "Tidak dapat memberikan modul yang tidak aktif.")
    return rows

def set_grants(db, staff, grants, rows):
    db.execute(delete(StaffScope).where(StaffScope.user_id == staff.id))
    db.execute(delete(StaffPermission).where(StaffPermission.user_id == staff.id))
    by_account = grants.by_account()
    for a in rows:
        grant = by_account[a.id]
        db.add(StaffScope(user_id=staff.id, account_id=a.id, store_ids=grant.store_ids, menus=grant.permissions))
        # Foundation read policy must not expose account-wide reads to store-restricted users.
        if grant.store_ids is None and any("read" in v for v in grant.permissions.values()):
            db.add(StaffPermission(user_id=staff.id, account_id=a.id, permission="read"))

def staff_view(db, u):
    grants = []
    for s in db.scalars(select(StaffScope).where(StaffScope.user_id == u.id)):
        account = db.get(EasyBossAccount, s.account_id)
        writable = any("write" in actions for actions in s.menus.values())
        grants.append({"easyboss_account_id": s.account_id, "store_ids": s.store_ids, "permissions": s.menus,
                       "access_level": "baca_tulis" if writable else "baca",
                       "account_label": account.alias, "account_write_enabled": account.write_enabled})
    if any(g["access_level"] == "baca_tulis" for g in grants):
        summary = "Baca & Tulis"
    elif any("read" in actions for g in grants for actions in g["permissions"].values()):
        summary = "Baca saja"
    else:
        summary = "Tanpa akses"
    return {**user_view(u), "grants": grants, "last_login_at": u.last_login_at,
            "created_at": u.created_at, "access_summary": summary}

def staff_target(db, actor, id):
    u = db.scalar(select(User).where(User.id == id, User.role == "staff").with_for_update())
    if not u or (actor.role != "super_admin" and u.staff_owner_id != actor.id):
        fail(404, "Staf tidak ditemukan.")
    if actor.role != "super_admin" and db.scalar(select(StaffScope.user_id).join(EasyBossAccount, EasyBossAccount.id == StaffScope.account_id)
        .where(StaffScope.user_id == u.id, EasyBossAccount.owner_id != actor.id)):
        fail(403, "Staf di luar kewenangan.")
    return u

@router.get("/staff")
def staff_list(actor: User = Depends(manager), db: DB = Depends(db_dep)):
    q = select(User).where(User.role == "staff")
    if actor.role != "super_admin":
        q = q.where(User.staff_owner_id == actor.id)
    return [staff_view(db, u) for u in db.scalars(q) if actor.role == "super_admin" or not db.scalar(
        select(StaffScope.user_id).join(EasyBossAccount, EasyBossAccount.id == StaffScope.account_id)
        .where(StaffScope.user_id == u.id, EasyBossAccount.owner_id != actor.id))]

def ensure_staff_capacity(db,owner_ids,staff_id=None):
    for owner_id in sorted(owner_ids):
        owner=db.get(User,owner_id,with_for_update=True,populate_existing=True)
        limit=staff_limit_for(db,owner)
        if limit is not None and len([id for id in active_staff_ids(db,owner_id) if id!=staff_id])>=limit:
            fail(409,"Batas staf paket telah tercapai. Nonaktifkan staf atau ganti paket.")

@router.post("/staff", status_code=201)
def staff_create(payload: StaffCreate, actor: User = Depends(manager), db: DB = Depends(db_dep)):
    rows = grant_accounts(db, actor, payload)
    if (db.scalar(select(User.id).where(User.email == payload.email))
        or db.scalar(select(EasyBossAccount.id).where(EasyBossAccount.login_email == payload.email))
        or db.scalar(select(AccountRequest.id).where(AccountRequest.login_email == payload.email, AccountRequest.status == "pending"))):
        fail(409, "Email sudah digunakan.")
    owners = {a.owner_id for a in rows}
    ensure_staff_capacity(db,owners)
    staff = User(email=payload.email, full_name=payload.full_name, role="staff", active=True,
                 password_hash=password_hash(payload.password.get_secret_value()), staff_owner_id=next(iter(owners)) if len(owners) == 1 else None)
    db.add(staff)
    db.flush()
    set_grants(db, staff, payload, rows)
    audit(db, actor.id, "staff_create", target_id=staff.id, detail={"staff_id": staff.id})
    db.commit()
    return staff_view(db, staff)

@router.get("/staff/{id}")
def staff_get(id: str, actor: User = Depends(manager), db: DB = Depends(db_dep)):
    return staff_view(db, staff_target(db, actor, id))

def revoke(db, user):
    db.execute(delete(DashboardSession).where(DashboardSession.user_id == user.id))

@router.patch("/staff/{id}")
def staff_patch(id: str, payload: StaffPatch, actor: User = Depends(manager), db: DB = Depends(db_dep)):
    staff = staff_target(db, actor, id)
    if payload.grants:
        rows = grant_accounts(db, actor, payload.grants)
        owners = {a.owner_id for a in rows}
        if payload.active is True or (payload.active is None and staff.active):
            ensure_staff_capacity(db,owners,staff.id)
        set_grants(db, staff, payload.grants, rows)
        staff.staff_owner_id = next(iter(owners)) if len(owners) == 1 else None
    if payload.full_name is not None:
        staff.full_name = payload.full_name
    if payload.active is not None:
        if payload.active and not payload.grants:
            owners=set(db.scalars(select(EasyBossAccount.owner_id).join(StaffScope,StaffScope.account_id==EasyBossAccount.id).where(StaffScope.user_id==staff.id)))
            ensure_staff_capacity(db,owners,staff.id)
        if payload.active and not staff.password_hash:
            fail(409, "Reset password staf sebelum mengaktifkan kembali.")
        staff.active = payload.active
        if not staff.active:
            revoke(db, staff)
    audit(db, actor.id, "staff_update", target_id=staff.id, detail={"staff_id": staff.id})
    db.commit()
    return staff_view(db, staff)

@router.delete("/staff/{id}")
def staff_delete(id: str, actor: User = Depends(manager), db: DB = Depends(db_dep)):
    staff = staff_target(db, actor, id)
    staff.active = False
    staff.password_hash = None
    revoke(db, staff)
    db.execute(delete(StaffScope).where(StaffScope.user_id == staff.id))
    db.execute(delete(StaffPermission).where(StaffPermission.user_id == staff.id))
    audit(db, actor.id, "staff_delete", target_id=staff.id, detail={"staff_id": staff.id})
    db.commit()
    return {"ok": True}

@router.post("/staff/{id}/reset-password")
def staff_reset(id: str, payload: Reset, actor: User = Depends(manager), db: DB = Depends(db_dep)):
    staff = staff_target(db, actor, id)
    staff.password_hash = password_hash(payload.password.get_secret_value())
    revoke(db, staff)
    audit(db, actor.id, "staff_reset", target_id=staff.id, detail={"staff_id": staff.id})
    db.commit()
    return {"ok": True}

class ChangePassword(Input):
    current_password: Password
    new_password: LocalPassword


@router.post("/auth/change-password")
def change_password(payload: ChangePassword, request: Request, user: User = Depends(current),
                    db: DB = Depends(db_dep)):
    if user.role != "staff":
        fail(409, "Password akun ini dikelola di EasyBoss/Super Admin.")
    if not password_matches(payload.current_password.get_secret_value(), user.password_hash):
        fail(403, "Password saat ini salah.")
    user.password_hash = password_hash(payload.new_password.get_secret_value())
    db.execute(delete(DashboardSession).where(DashboardSession.user_id == user.id,
        DashboardSession.token_hash != token_digest(request.cookies[COOKIE])))
    audit(db, user.id, "staff_change_password", target_id=user.id)
    db.commit()
    return {"ok": True}


def install(app):
    app.include_router(router)
    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        # Pydantic's normal 422 echoes input, potentially including passwords.
        if request.url.path.startswith("/api/dashboard/product-actions/"):
            return JSONResponse(status_code=422,content={"detail":"Parameter produk tidak valid; gunakan itemId, shopId, dan ID SKU sebagai string."})
        if request.url.path.startswith("/api/staff") and any(
            INVALID_PERMISSIONS in error.get("msg", "") for error in exc.errors()
        ):
            return JSONResponse(status_code=422, content={"detail": INVALID_PERMISSIONS})
        return JSONResponse(status_code=422, content={"detail": "Data permintaan tidak valid."})
    @app.middleware("http")
    async def dashboard_security(request, call_next):
        if request.url.path.startswith("/api/") and request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("origin")
            if request.headers.get("sec-fetch-site") == "cross-site" or (origin and origin != os.getenv("SELLER_BASE_URL", "https://seller.ampelkuning.com")):
                return JSONResponse(status_code=403, content={"detail": "Origin tidak diizinkan."})
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response
