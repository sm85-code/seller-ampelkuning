"""Manual operational sync requests on the existing durable Seller worker.

The native contract is shared with the reviewed MCP actions, but the web
permission is limited to synchronization only. Never dispatch an uncertain
request a second time. A provider completion and local snapshot publication
must both be observed before showing success.
"""
from datetime import timedelta
from hashlib import sha256
import json
from typing import Annotated, Literal
from fastapi import HTTPException
from pydantic import Field, model_validator
from sqlalchemy import select, update
from seller.auth import Input, authorize, audit, fail
from seller.crypto import SecretError
from seller.easyboss import AccountContext, BrokerError, Denied, RateLimited
from seller.mcp_oauth import expired
from seller.models import EasyBossAccount, MarketplacePull, Session, SyncDataset, User, VerifiedStoreDirectory, now
from seller.native_actions import NativeOrderSync, NativeOrderNumberSync, NativeProductSync, plan, store_check
from seller.marketplace_pull import order_state, order_finished, product_state, stamp_changed, utc, dispatch_sync
from seller.store_visibility import is_hidden
from seller.sync_engine import DATASETS, eligible, enqueue_many

ID = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")]
ACTIVE = ("queued", "running")
PREFIX = "ctx:"
WAIT = timedelta(minutes=45)


class Target(Input):
    kind: Literal["orders", "order_numbers", "products"]
    platform: Literal["shopee", "tiktok", "lazada"] | None = None
    store_id: ID | None = None
    order_numbers: list[ID] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def validate_target(self):
        if self.kind == "orders":
            if self.platform or self.store_id or self.order_numbers:
                raise ValueError("Sinkron Semua mencakup akun aktif")
        elif not self.platform or not self.store_id or (self.kind == "products" and self.order_numbers) or (
            self.kind == "order_numbers" and (not self.order_numbers or len(set(self.order_numbers)) != len(self.order_numbers))
        ):
            raise ValueError("Toko dan 1–20 nomor unik wajib sesuai jenis sinkronisasi")
        return self


class Queue(Input):
    account_id: str = Field(min_length=1, max_length=36)
    targets: list[Target] = Field(min_length=1, max_length=20)


def domain(target):
    return "products" if target["kind"] == "products" else "orders"


def keys_for(target):
    return [k for k, (d, p, _) in DATASETS.items() if d == domain(target)
            and (target["platform"] is None or p == target["platform"])]


def job_key(target):
    return PREFIX + sha256(json.dumps(target, sort_keys=True).encode()).hexdigest()[:32]


def jobs(db, aid, active_only=False):
    query = select(MarketplacePull).where(
        MarketplacePull.account_id == aid, MarketplacePull.scope.like(PREFIX + "%"))
    if active_only:
        query = query.where(MarketplacePull.status.in_(ACTIVE))
    return list(db.scalars(query.order_by(MarketplacePull.started_at.desc())))


def validate_access(db, user, aid, target):
    from seller.sync_api import sync_access
    if not user or not user.active:
        fail(403, "Akses Sinkronisasi Ditolak")
    account = sync_access(db, user, aid)
    authorize(db, user, aid, domain(target), "write", target["store_id"])
    if not all(eligible(db, aid, key) for key in keys_for(target)):
        fail(403, "Layanan Sinkronisasi Tidak Aktif")
    if target["store_id"]:
        directory = db.get(VerifiedStoreDirectory, (aid, target["platform"]))
        if not directory or target["store_id"] not in directory.store_ids or is_hidden(db, aid, target["platform"], target["store_id"]):
            fail(403, "Toko Tidak Tersedia Untuk Sinkronisasi")
    return account


def view(job):
    state = job.state
    return {**state["target"], "synced": job.status == "success",
            "pending": job.status in ACTIVE, "synced_at": state.get("last_success"),
            "reason": state.get("reason")}


def status(db, aid, kind):
    return [view(j) for j in jobs(db, aid) if domain(j.state["target"]) == kind]


def queue(db, user, aid, targets):
    # Validate the full selection before creating any job. Group duplicate
    # requests by exact store/order identity, not package ID.
    actor_id = user.id
    normalized = []
    for target in targets:
        data = target.model_dump()
        data["order_numbers"] = sorted(data["order_numbers"])
        validate_access(db, user, aid, data)
        normalized.append(data)
    if len({job_key(t) for t in normalized}) != len(normalized):
        fail(422, "Pilihan Sinkronisasi Duplikat")
    if any(t["kind"] == "orders" for t in normalized) and len(normalized) != 1:
        fail(422, "Sinkron Semua Harus Dijalankan Sendiri")
    grouped = {}
    for target in normalized:
        identity = (target["kind"], target["platform"], target["store_id"])
        if identity in grouped:
            fail(422, "Gabungkan Maksimal 20 Nomor Pesanan Dalam Satu Toko")
        grouped[identity] = True
    db.get(EasyBossAccount, aid, with_for_update=True)
    results = []
    for target in normalized:
        key = job_key(target)
        job = db.get(MarketplacePull, (aid, key), populate_existing=True)
        if job and job.status in ACTIVE:
            results.append(view(job))
            continue
        state = {"target": target, "actor_id": actor_id, "phase": "init",
                 "due": now().timestamp(), "deadline": (now() + WAIT).timestamp(),
                 "last_success": job.state.get("last_success") if job else None}
        if job is None:
            job = MarketplacePull(account_id=aid, scope=key, status="queued",
                                  started_at=now(), state=state)
            db.add(job)
        else:
            job.status, job.started_at, job.finished_at, job.state = "queued", now(), None, state
        audit(db, actor_id, "contextual_sync_enqueue", account=aid, store_id=target["store_id"],
              detail={"kind": target["kind"], "count": len(target["order_numbers"])})
        results.append(view(job))
    db.commit()
    return results


def gate(db, aid, dataset):
    """The existing dataset worker remains the sole publisher of snapshots."""
    for job in jobs(db, aid, active_only=True):
        if job.status != "running":
            continue
        state = job.state
        target = state["target"]
        if DATASETS[dataset][0] != domain(target):
            continue
        if state["phase"] == "local" and dataset in keys_for(target):
            if target["kind"] == "orders":
                return "success", job.started_at, [], None
            return "local_only", None, [], None
        # No account-wide provider pull during a targeted dispatch.
        return "pending", None, [], None
    return None


def save(db, job, state, result="running", reason=None, delay=8):
    state = {**state, "due": (now() + timedelta(seconds=delay)).timestamp(), "reason": reason}
    if result == "success":
        state["last_success"] = now().isoformat()
    job.state, job.status = state, result
    job.finished_at = None if result in ACTIVE else now()
    db.commit()
    return True


def provider_plan(broker, cookies, aid, target):
    params = {k: v for k, v in target.items() if k != "kind" and v is not None and (k != "order_numbers" or v)}
    cls = {"orders": NativeOrderSync, "order_numbers": NativeOrderNumberSync, "products": NativeProductSync}[target["kind"]]
    args = cls(account_id=aid, **params, **({"days": 30} if target["kind"] == "orders" else {}))
    if target["kind"] == "products":
        store_check(broker, cookies, args)
    path, fields = plan(broker, cookies, target["kind"], args)
    if target["kind"] == "orders":
        from zoneinfo import ZoneInfo
        end = now().astimezone(ZoneInfo("Asia/Jakarta"))
        fields.update(gmtStartModified=(end-timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"),
                      gmtEndModified=end.strftime("%Y-%m-%d %H:%M:%S"))
    return path, fields


def provider_ready(broker, cookies, target):
    if target["kind"] == "products":
        busy, old = product_state(broker, cookies, target["store_id"])
        return not busy, old
    progress, shops = order_state(broker, cookies)
    return progress in (0, 100), {sid: r.get("gmtOpEnd") for sid, r in shops.items()}


def provider_finished(broker, cookies, target, baseline):
    if target["kind"] == "products":
        busy, end = product_state(broker, cookies, target["store_id"])
        return not busy and stamp_changed(baseline, end), False
    progress, shops = order_state(broker, cookies)
    if target["kind"] == "orders":
        done, failures = order_finished(baseline, progress, shops)
        return done, bool(failures)
    sid = target["store_id"]
    row = shops.get(sid, {})
    if progress != 100 or not stamp_changed(baseline.get(sid), row.get("gmtOpEnd")):
        return False, False
    count = str(row.get("successCount", ""))
    failed = (row.get("result") != "success" or str(row.get("percentage")) != "100"
              or str(row.get("failCount")) != "0" or not count.isdecimal()
              or int(count) < len(target["order_numbers"]))
    return True, failed


def local_done(db, job, state):
    target = state["target"]
    slots = [db.get(SyncDataset, (job.account_id, key)) for key in keys_for(target)]
    stamp = state["local_since"]
    if not all(s and s.synced_at and utc(s.synced_at).timestamp() >= stamp and s.status == "success" and not s.error_code for s in slots):
        return False, False
    if target["kind"] == "order_numbers":
        main = db.get(SyncDataset, (job.account_id, "orders:" + target["platform"]))
        numbers = {str(r.get("platformOrderSn")) for r in main.snapshot if str(r.get("shopId")) == target["store_id"]}
        return True, not set(target["order_numbers"]).issubset(numbers)
    return True, False


def process_one(db, broker):
    """Run at most one due manual job; no independent process or new scheduler."""
    pending = list(db.scalars(select(MarketplacePull).where(
        MarketplacePull.scope.like(PREFIX + "%"), MarketplacePull.status.in_(ACTIVE)
    ).order_by(MarketplacePull.started_at)))
    running = {j.account_id for j in pending if j.status == "running"}
    job = next((j for j in pending if j.state["due"] <= now().timestamp()
                and (j.status == "running" or j.account_id not in running)), None)
    if job is None:
        db.commit()
        return False
    state = dict(job.state)
    aid, target = job.account_id, state["target"]
    if now().timestamp() >= state["deadline"]:
        return save(db, job, state, "failed", "Waktu Verifikasi Habis")
    try:
        actor = db.get(User, state["actor_id"], populate_existing=True)
        if not actor or not actor.active:
            raise Denied("actor")
        account = validate_access(db, actor, aid, target)
        if state["phase"] == "local":
            done, failed = local_done(db, job, state)
            if done:
                return save(db, job, state, "failed" if failed else "success", "Pesanan Belum Terverifikasi" if failed else None)
            return save(db, job, state)
        if state["phase"] == "init":
            existing = db.scalar(select(MarketplacePull).where(MarketplacePull.account_id == aid,
                MarketplacePull.status == "running", MarketplacePull.scope.in_(["orders", "products:shopee", "products:tiktok", "products:lazada"])).limit(1))
            if existing:
                # Leave queued so the existing pull can finish.
                return save(db, job, state, "queued")
        with broker._locked(aid):
            session = db.get(Session, aid, populate_existing=True)
            if not session or (session.expires_at and expired(session)):
                raise Denied("session")
            context = AccountContext(aid, account.login_email, account.upstream_id)
            cookies = broker._box.open(session.cookie_ciphertext, purpose="cookie", account_id=aid)
            broker._identity(context, cookies, "cookie")
            if state["phase"] == "init":
                ready, baseline = provider_ready(broker, cookies, target)
                if not ready:
                    return save(db, job, state, "queued")
                path, fields = provider_plan(broker, cookies, aid, target)
                state.update(phase="poll", baseline=baseline)
                cipher = session.cookie_ciphertext
                save(db, job, state)  # durable reservation before any dispatch
                actor = db.get(User, state["actor_id"], populate_existing=True)
                current = validate_access(db, actor, aid, target)
                fresh_session = db.get(Session, aid, populate_existing=True)
                if not fresh_session or fresh_session.cookie_ciphertext != cipher or current.upstream_id != context.upstream_id:
                    raise Denied("session changed")
                outcome, detail = dispatch_sync(db, broker, cookies, aid, "contextual_" + target["kind"], path, fields, store_id=target["store_id"])
                if outcome == "rejected":
                    return save(db, job, state, "failed", "Permintaan Ditolak Marketplace")
                if outcome == "session_expired":
                    return save(db, job, state, "failed", "Sesi Tidak Tersedia")
                if outcome == "rate_limited":
                    delay = max(8, min(detail["retry_after"], 86400))
                    retry_at = now() + timedelta(seconds=delay)
                    db.execute(update(SyncDataset).where(SyncDataset.account_id == aid,
                        SyncDataset.status != "running", SyncDataset.due_at < retry_at).values(due_at=retry_at))
                    return save(db, job, state, reason="Batas Permintaan Marketplace", delay=delay)
                return True
            done, failed = provider_finished(broker, cookies, target, state["baseline"])
            if not done:
                return save(db, job, state)
            if failed:
                return save(db, job, state, "failed", "Sinkronisasi Marketplace Gagal")
            state.update(phase="local", local_since=now().timestamp())
            job.state = state
            enqueue_many(db, aid, keys_for(target))
            return save(db, job, state)
    except (Denied, HTTPException, SecretError):
        db.rollback()
        return save(db, job, state, "failed", "Akses Atau Sesi Tidak Tersedia")
    except RateLimited as exc:
        db.rollback()
        delay = max(8, min(exc.retry_after, 86400))
        retry_at = now() + timedelta(seconds=delay)
        db.execute(update(SyncDataset).where(SyncDataset.account_id == aid,
            SyncDataset.status != "running", SyncDataset.due_at < retry_at).values(due_at=retry_at))
        return save(db, job, state, "running" if state["phase"] != "init" else "queued", "Batas Permintaan Marketplace", delay)
    except BrokerError:
        db.rollback()
        # No dispatch has occurred in init. In poll, only retry the read.
        return save(db, job, state, "running" if state["phase"] != "init" else "queued", "Marketplace Belum Merespons")
