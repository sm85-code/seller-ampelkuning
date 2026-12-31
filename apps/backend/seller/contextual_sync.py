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
from seller.marketplace_pull import order_state, order_finished, product_state, stamp_changed, utc, dispatch_sync, order_baseline, order_advanced, order_end, order_diagnostics, order_without_operation_evidence, step, defer_order_poll
from seller.store_visibility import is_hidden
from seller.sync_engine import DATASETS, PLATFORMS, eligible, enqueue_many, default_interval, AUTOMATIC

ID = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,100}$")]
ACTIVE = ("queued", "running")
PREFIX = "ctx:"
WAIT = timedelta(minutes=45)
WAITING_AUTOMATIC = "Menunggu Sinkron Otomatis Selesai"
NATIVE_SCOPES = ("orders", "products:shopee", "products:tiktok", "products:lazada")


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
    total = 1 + len(keys_for(state["target"]))
    done = total if job.status == "success" else state.get("completed", 0)
    return {**state["target"], "synced": bool(state.get("last_success")),
            "pending": job.status in ACTIVE, "synced_at": state.get("last_success"),
            "reason": state.get("reason"), "progress_status": job.status,
            "progress_done": done, "progress_total": total, "progress_unit": "Tahap",
            "progress_at": state.get("progress_at") or utc(job.finished_at or job.started_at).isoformat()}


def snapshot_progress(slots, *, marketplace=False, pull=None, manual_active=False):
    """Keep the last confirmed publication separate from the latest attempt."""
    present = [s for s in slots if s is not None]
    stamps = [utc(s.marketplace_synced_at if marketplace else s.synced_at) for s in present]
    stamp = min(stamps) if len(stamps) == len(slots) and stamps and all(stamps) else None
    awaiting = marketplace and any(s.marketplace_error == "marketplace_pending" for s in present)
    native_running = bool(pull and pull.status == "running")
    retrying = bool(pull and pull.status == "failed" and pull.state.get("retryable"))
    running = any(s.status == "running" for s in present) or native_running or (awaiting and manual_active)
    queued = retrying or any(s.status == "queued" for s in present)
    failed = any(s.status == "failed" or (s.error_code and s.status != "queued") for s in present) or (
        awaiting and not running and not queued and bool(pull and pull.status == "failed"))
    # Stale pending metadata after a finished pull is not a running worker.
    queued = queued or (awaiting and not running and not failed)
    expired_pull = bool(pull and pull.status == "failed" and
                        pull.state.get("error") == "marketplace_deadline_exceeded" and not manual_active)
    if expired_pull or (pull and pull.scope == "orders" and pull.status == "failed" and pull.state.get("error") == "marketplace_store_failed" and not manual_active):
        running = queued = False
        failed = True
    done = sum(s.status == "success" and not s.error_code and
               (not marketplace or bool(s.marketplace_synced_at and s.marketplace_error in (None, "marketplace_stock_unverified"))) for s in present)
    total = len(slots)
    if marketplace and pull:
        # Count native confirmation separately from publication for this pull.
        # A previous snapshot is still readable, but is not progress on this run.
        total += 1
        if pull.status == "running":
            done = 0
        elif pull.status == "success":
            finished = utc(pull.finished_at)
            done = 1 + sum(bool(s.marketplace_synced_at and utc(s.marketplace_synced_at) >= finished
                                and s.marketplace_error in (None, "marketplace_stock_unverified") and not s.error_code) for s in present)
            if done < total and not failed:
                queued = queued or not running
    stage = "running" if running else "queued" if queued else "failed" if failed else "success" if done == total else None
    reason = ("Waktu Verifikasi Marketplace Habis" if expired_pull else "Sinkronisasi Belum Terverifikasi") if stage == "failed" else None
    if (marketplace and order_without_operation_evidence(pull)
            and not retrying and not manual_active):
        # Don't call the native attempt successful or move its timestamp.
        # Show a neutral warning only if every local snapshot in scope is
        # complete, recent and free of real read/store errors.
        stamp_now = now()
        if (len(present) == len(slots) and present and all(
                ((s.status == "success" and not s.error_code)
                 # Old workers marked a successful local publication failed
                 # solely because the native operation was unverified.
                 or (s.status == "failed" and s.error_code == s.marketplace_error == "marketplace_unverified"))
                and not s.marketplace_failed_stores
                and s.marketplace_error in (None,"marketplace_pending","marketplace_unverified")
                and s.synced_at and utc(s.synced_at) > stamp_now - timedelta(
                    minutes=(s.interval_minutes if s.interval_minutes is not None else default_interval(s.dataset)) + 10)
                for s in present)):
            # snapshot_at already supplies the separate local data timestamp.
            stage, reason = None, "Sinkron Marketplace Belum Terverifikasi"
        elif stage not in ACTIVE:
            stage, reason = "failed", "Sinkronisasi Belum Terverifikasi"
    return {"synced": stamp is not None, "synced_at": stamp.isoformat() if stamp else None,
            "pending": stage in ACTIVE, "reason": reason,
            "progress_status": stage, "progress_done": done, "progress_total": total, "progress_unit": "Tahap",
            "progress_at": utc(pull.finished_at).isoformat() if expired_pull else max((utc(s.updated_at).isoformat() for s in present), default=None),
            "snapshot_at": max((utc(s.synced_at).isoformat() for s in present if s.synced_at), default=None),
            "latest_synced_at": max((t.isoformat() for t in stamps if t), default=None)}


def snapshot_baselines(db, aid, kind):
    # A store directory timestamp is NOT an order or catalog timestamp.
    # The platform-wide verified pull is the only fallback for visible stores.
    slots = {s.dataset: s for s in db.scalars(select(SyncDataset).where(SyncDataset.account_id == aid))}
    baselines = []
    active = any(domain(j.state["target"]) == kind for j in jobs(db, aid, active_only=True))
    if kind == "orders":
        keys = [f"orders:{p}" for p in PLATFORMS]
        if any(k in slots for k in keys):
            baselines.append({"kind": "orders", "platform": None, "store_id": None, "order_numbers": [],
                              "baseline": True, **snapshot_progress([slots.get(k) for k in keys], marketplace=True,
                                  pull=db.get(MarketplacePull, (aid, "orders")), manual_active=active)})
    for platform in PLATFORMS:
        keys = [f"orders:{platform}"] if kind == "orders" else [f"products:{platform}:{v}" for v in ("onsale", "offline")]
        if not any(k in slots for k in keys):
            continue
        directory = db.get(VerifiedStoreDirectory, (aid, platform))
        if not directory:
            continue
        relevant = [slots.get(k) for k in keys]
        state = snapshot_progress(relevant, marketplace=True,
                                  pull=db.get(MarketplacePull, (aid, "orders" if kind == "orders" else "products:" + platform)),
                                  manual_active=active)
        for sid in directory.store_ids:
            if is_hidden(db, aid, platform, sid):
                continue
            item = {"kind": "order_numbers" if kind == "orders" else "products", "platform": platform,
                    "store_id": sid, "order_numbers": [], "baseline": True, **state}
            if any(s and sid in (s.marketplace_failed_stores or []) for s in relevant):
                item.update(synced=False, synced_at=None, latest_synced_at=None, progress_status="failed", pending=False,
                            reason="Sinkronisasi Toko Belum Terverifikasi")
            baselines.append(item)
    return baselines


def status(db, aid, kind):
    manual = [view(j) for j in jobs(db, aid) if domain(j.state["target"]) == kind]
    bases = snapshot_baselines(db, aid, kind)
    for item in manual:
        base = next((b for b in bases if all(b[k] == item[k] for k in ("kind", "platform", "store_id"))), None)
        if not base:
            continue
        item["snapshot_at"] = base["snapshot_at"]
        if not base["synced_at"]:
            continue
        if item["kind"] == "order_numbers":
            main = db.get(SyncDataset, (aid, "orders:" + item["platform"]))
            numbers = {str(r.get("platformOrderSn")) for r in (main.snapshot or [])
                       if str(r.get("shopId")) == item["store_id"]}
            if not set(item["order_numbers"]).issubset(numbers):
                continue
        if not item["synced_at"] or base["synced_at"] > item["synced_at"]:
            item.update(synced=True, synced_at=base["synced_at"])
        if item["kind"] == "orders":
            item["latest_synced_at"] = max(filter(None, (item["synced_at"], base["latest_synced_at"])))
        # A subsequent verified automatic pull supersedes a historical failed attempt.
        if not item["pending"] and (base["synced_at"] > item["progress_at"]
                or (item["progress_status"] == "success" and base["progress_status"] is None
                    and base["reason"] and base["snapshot_at"] and base["snapshot_at"] > item["progress_at"])):
            item.update({k: base[k] for k in ("progress_status", "progress_done", "progress_total", "progress_unit", "progress_at", "pending", "reason")})
    return manual + bases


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


def gate(db, aid, dataset, *, reconciling=False):
    """Reserve manual priority without starving an existing native poll."""
    active = jobs(db, aid, active_only=True)
    for job in active:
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
        if target["kind"] == "products" and state["phase"] == "local":
            continue
        return "pending", None, [], None
    # Manual init waits for either native domain; starting another domain
    # while queued would recreate starvation. Existing polls are read-only
    # and must still be allowed to reconcile.
    if not reconciling and any(j.status == "queued" for j in active):
        return "pending", None, [], None
    return None


def reconcile_native_for_manual(db, broker, aid, state, queued_at):
    """Run only read/reconcile steps of existing native reservations."""
    # expire_pulls runs before this worker checkpoint. Remember reservations
    # that expired while this job was queued, even if we never saw them running.
    pulls = list(db.scalars(select(MarketplacePull).where(MarketplacePull.account_id == aid,
        MarketplacePull.scope.in_(NATIVE_SCOPES),
        (MarketplacePull.status == "running") | ((MarketplacePull.status == "failed")
            & (MarketplacePull.finished_at >= queued_at)))))
    for pull in pulls:
        scope = pull.scope
        if scope not in state.setdefault("waiting_native", []):
            state["waiting_native"].append(scope)
        if pull.status != "running":
            continue
        phases = ("init", "poll") if scope == "orders" else ("init", "next", "poll")
        if pull.state.get("phase") not in phases:
            db.commit()
            return False
        key = next((key for key in DATASETS if key.startswith(scope + ":") and eligible(db, aid, key)), None)
        if key is None:
            db.commit()
            return False
        started = utc(pull.started_at)
        db.commit()
        step(db, broker, aid, key, None, AUTOMATIC, started, poll_only=True, yield_to_manual=True)
        if db.get(MarketplacePull,(aid,scope),populate_existing=True).status == "running":
            db.commit()
            return False
    db.commit()
    return True


def prior_native_idle(db, broker, cookies, aid, state):
    """A timed-out reservation is not proof that the provider stopped."""
    for scope in state.get("waiting_native", []):
        pull = db.get(MarketplacePull,(aid,scope),populate_existing=True)
        # Explicit successful reconciliation or a fresh idle handoff is enough.
        if pull and (pull.status=="success" or pull.state.get("manual_priority_yield")):
            continue
        previous = dict(pull.state) if pull else {}
        db.commit()
        if scope == "orders":
            progress, _ = order_state(broker,cookies)
            if progress != 100:
                return False
        else:
            stores = list(previous.get("failed", []))
            if previous.get("phase") == "poll":
                stores.append(previous["stores"][previous["index"]])
            for sid in dict.fromkeys(stores):
                busy, _ = product_state(broker,cookies,sid)
                if busy:
                    return False
    db.commit()
    return True


def save(db, job, state, result="running", reason=None, delay=8):
    state = {**state, "due": (now() + timedelta(seconds=delay)).timestamp(), "reason": reason}
    if (result != job.status or any(state.get(k) != job.state.get(k)
            for k in ("phase", "completed", "reason", "provider_progress"))):
        state["progress_at"] = now().isoformat()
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
    return path, fields


def provider_ready(broker, cookies, target, require_idle_100=False):
    if target["kind"] == "products":
        busy, old = product_state(broker, cookies, target["store_id"])
        return not busy, old
    progress, shops = order_state(broker, cookies)
    return (progress == 100 if require_idle_100 else progress in (0, 100)), order_baseline(shops)


def provider_finished(broker, cookies, target, baseline, state):
    if target["kind"] == "products":
        busy, end = product_state(broker, cookies, target["store_id"])
        return not busy and stamp_changed(baseline, end), False
    progress, shops = order_state(broker, cookies)
    if progress == 100:
        state.setdefault("idle_since", now().timestamp())
    else:
        state.pop("idle_since", None)
    state["provider_diagnostics"] = order_diagnostics(baseline, progress, shops)
    if target["kind"] == "orders":
        state["provider_progress"] = progress
        if state.get("dispatch_accepted") is True and progress < 100:
            state["active_observed"] = True
        done, failures = order_finished(baseline, progress, shops, active_observed=state.get("active_observed", False),
                                        dispatched_at=state.get("dispatched_at"), dispatch_accepted=state.get("dispatch_accepted",False))
        return done, bool(failures)
    sid = target["store_id"]
    row = shops.get(sid, {})
    percentage = str(row.get("percentage", ""))
    if percentage.isdecimal() and 0 <= int(percentage) <= 100:
        state["provider_progress"] = int(percentage)
        if 0 < int(percentage) < 100 and 0 < progress < 100:
            state["target_active_observed"] = True
    end = row.get("gmtOpEnd")
    advanced = order_advanced(baseline.get(sid), row)
    observed = state.get("target_active_observed") and end == order_end(baseline.get(sid)) and stamp_changed(None, end)
    # Accepted targeted requests can finish without changing the global
    # marker. Require a fresh local snapshot with every exact requested ID.
    local_fallback = (state.get("dispatch_accepted") and progress == 100
                      and row.get("result") == "success" and percentage == "100"
                      and str(row.get("failCount")) == "0"
                      and now().timestamp() - state["idle_since"] >= 120)
    if progress != 100 or not (advanced or observed or local_fallback):
        return False, False
    if local_fallback and not (advanced or observed):
        return True, False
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
    """Advance one ready job, allowing other accounts past blocked init jobs."""
    pending = list(db.scalars(select(MarketplacePull).where(
        MarketplacePull.scope.like(PREFIX + "%"), MarketplacePull.status.in_(ACTIVE)
    ).order_by(MarketplacePull.started_at)))
    running = {j.account_id for j in pending if j.status == "running"}
    worked = False
    attempted = set()
    for job in pending:
        if (job.account_id in attempted or job.state["due"] > now().timestamp()
                or (job.status != "running" and job.account_id in running)):
            continue
        attempted.add(job.account_id)
        result = process_job(db, broker, job)
        if result is not None:
            return result
        # A blocked account has been rescheduled; give the next account
        # a chance in the same cycle, not just the oldest queue entry.
        worked = True
    db.commit()
    return worked


def process_job(db, broker, job):
    state = {**job.state, "waiting_native": list(job.state.get("waiting_native", []))}
    aid, target = job.account_id, state["target"]
    if now().timestamp() >= state["deadline"]:
        return save(db, job, state, "failed", "Waktu Antrean Habis" if state["phase"] == "init" else "Waktu Verifikasi Habis")
    try:
        actor = db.get(User, state["actor_id"], populate_existing=True)
        if not actor or not actor.active:
            raise Denied("actor")
        account = validate_access(db, actor, aid, target)
        if state["phase"] == "local":
            for key in keys_for(target):
                slot = db.get(SyncDataset, (aid, key))
                if (slot and slot.status == "failed" and
                        utc(slot.updated_at).timestamp() >= state["local_since"]):
                    reason = ("Stok Produk Belum Terverifikasi" if slot.error_code == "marketplace_stock_unverified"
                              else "Pembacaan Data Lokal Gagal")
                    return save(db, job, state, "failed", reason)
            done, failed = local_done(db, job, state)
            if done:
                return save(db, job, state, "failed" if failed else "success", "Pesanan Belum Terverifikasi" if failed else None)
            state["completed"] = 1 + sum(
                bool(s and s.synced_at and utc(s.synced_at).timestamp() >= state["local_since"]
                     and s.status == "success" and not s.error_code)
                for s in (db.get(SyncDataset, (aid, key)) for key in keys_for(target)))
            return save(db, job, state)
        if state["phase"] == "init":
            native = db.get(MarketplacePull,(aid,"orders"))
            until = native.state.get("rate_limit_until",0) if native else 0
            if until > now().timestamp():
                save(db,job,state,"queued","Batas Permintaan Marketplace",delay=max(8,int(until-now().timestamp())+1))
                return None
            if not reconcile_native_for_manual(db, broker, aid, state, utc(job.started_at)):
                save(db, job, state, "queued", WAITING_AUTOMATIC)
                return None
        db.commit()
        with broker._locked(aid):
            account = validate_access(db, db.get(User, state["actor_id"]), aid, target)
            session = db.get(Session, aid, populate_existing=True)
            if not session or (session.expires_at and expired(session)):
                raise Denied("session")
            context = AccountContext(aid, account.login_email, account.upstream_id)
            cipher = session.cookie_ciphertext
            cookies = broker._box.open(cipher, purpose="cookie", account_id=aid)
            db.commit()
            broker._identity(context, cookies, "cookie")
            if state["phase"] == "init":
                if not prior_native_idle(db, broker, cookies, aid, state):
                    save(db, job, state, "queued", WAITING_AUTOMATIC)
                    return None
                ready, baseline = provider_ready(broker, cookies, target, "orders" in state["waiting_native"])
                if not ready:
                    save(db, job, state, "queued", WAITING_AUTOMATIC if state["waiting_native"] else None)
                    return None
                path, fields = provider_plan(broker, cookies, aid, target)
                state.update(phase="poll", baseline=baseline, dispatched_at=now().timestamp(), deadline=(now() + WAIT).timestamp())
                save(db, job, state)  # durable reservation before any dispatch
                actor = db.get(User, state["actor_id"], populate_existing=True)
                current = validate_access(db, actor, aid, target)
                fresh_session = db.get(Session, aid, populate_existing=True)
                if not fresh_session or fresh_session.cookie_ciphertext != cipher or current.upstream_id != context.upstream_id:
                    raise Denied("session changed")
                db.commit()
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
                state["dispatch_accepted"] = outcome == "accepted"
                return save(db, job, state)
            done, failed = provider_finished(broker, cookies, target, state["baseline"], state)
            if not done:
                idle = state.get("idle_since")
                if idle is not None:
                    if now().timestamp() - idle >= 120:
                        audit(db, state["actor_id"], "contextual_sync_verification", "timeout", account=aid,
                              store_id=target["store_id"], detail=state.get("provider_diagnostics", {}))
                        return save(db, job, state, "failed", "Marketplace Tidak Mengonfirmasi Sinkronisasi")
                    return save(db, job, state, reason="Menunggu Verifikasi Marketplace")
                return save(db, job, state)
            if failed:
                return save(db, job, state, "failed", "Sinkronisasi Marketplace Gagal")
            state.update(phase="local", local_since=now().timestamp(), completed=1)
            state["progress_at"] = now().isoformat()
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
        defer_order_poll(db,aid,retry_at)
        result = save(db, job, state, "running" if state["phase"] != "init" else "queued", "Batas Permintaan Marketplace", delay)
        return result if state["phase"] != "init" else None
    except BrokerError:
        db.rollback()
        # No dispatch has occurred in init. In poll, only retry the read.
        result = save(db, job, state, "running" if state["phase"] != "init" else "queued", "Marketplace Belum Merespons")
        return result if state["phase"] != "init" else None
