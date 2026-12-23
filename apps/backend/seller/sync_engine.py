"""Durable local refresh of verified EasyBoss read projections only.

One queue slot per account/dataset; no marketplace mutations. Previous snapshots
are retained until a complete, bounded refresh succeeds. A worker lease fences
late writes after process failure. Scheduler is opt-in per dataset.
"""
from datetime import timedelta
import json
import time
from sqlalchemy import and_, or_, select
from seller.models import EasyBossAccount, User, SyncDataset, now, uid
from seller.service import modules_for
from seller.mcp_read import run_account
from seller.easyboss import BrokerError, Denied

PLATFORMS = ("shopee", "tiktok", "lazada")
DATASETS = {f"{domain}:{platform}{suffix}": (domain, platform, suffix.lstrip(":"))
            for platform in PLATFORMS
            for domain, suffixes in (("stores", ("",)), ("orders", ("",)), ("products", (":onsale", ":offline")))
            for suffix in suffixes}
MAX_PAGES = 100
PAGE_SIZE = 50
MAX_BYTES = 16 * 1024 * 1024
LEASE = timedelta(minutes=5)
MAX_ATTEMPTS = 3


class SyncError(Exception):
    """Fixed reason code, never raw upstream response or exception text."""


def eligible(db, account_id, dataset):
    account = db.get(EasyBossAccount, account_id, populate_existing=True)
    if not account or account.state != "active" or not account.read_enabled:
        return False
    owner = db.get(User, account.owner_id, populate_existing=True)
    return {"sync", DATASETS[dataset][0]}.issubset(modules_for(db, owner))


def enqueue(db, account_id, dataset, *, schedule=None, change_schedule=False):
    # Serialize new slot creation and repeat clicks per account; no upstream calls under lock.
    db.get(EasyBossAccount, account_id, with_for_update=True)
    slot = db.get(SyncDataset, (account_id, dataset), with_for_update=True)
    stamp = now()
    if slot is None:
        slot = SyncDataset(account_id=account_id, dataset=dataset, status="queued",
                           attempts=0, due_at=stamp, requested_at=stamp, updated_at=stamp)
        db.add(slot)
    elif slot.status not in ("queued", "running"):
        slot.status, slot.attempts = "queued", 0
        slot.due_at = slot.requested_at = stamp
        slot.error_code = None
        slot.updated_at = stamp
    if change_schedule:
        slot.interval_minutes = schedule
    db.commit()
    return slot


def claim(db):
    stamp = now()
    due = or_(and_(SyncDataset.status == "queued", SyncDataset.due_at <= stamp),
              and_(SyncDataset.status == "running", SyncDataset.lease_until <= stamp),
              and_(SyncDataset.status == "success", SyncDataset.interval_minutes.is_not(None),
                   SyncDataset.due_at <= stamp))
    slot = db.scalar(select(SyncDataset).where(due).order_by(SyncDataset.due_at, SyncDataset.account_id,
        SyncDataset.dataset).limit(1).with_for_update(skip_locked=True))
    if slot is None:
        db.commit()
        return None
    if slot.status == "success":
        slot.attempts = 0
        slot.requested_at = stamp
    if slot.attempts >= MAX_ATTEMPTS or not eligible(db, slot.account_id, slot.dataset):
        slot.status = "failed"
        slot.error_code = "lease_exhausted" if slot.attempts >= MAX_ATTEMPTS else "access_disabled"
        slot.lease_token = slot.lease_until = None
        slot.updated_at = stamp
        db.commit()
        return None
    slot.status = "running"
    slot.attempts += 1
    slot.lease_token = uid()
    slot.lease_until = stamp + LEASE
    slot.updated_at = stamp
    result = (slot.account_id, slot.dataset, slot.lease_token)
    db.commit()
    return result


def owned_slot(db, account_id, dataset, token):
    slot = db.get(SyncDataset, (account_id, dataset), populate_existing=True, with_for_update=True)
    if not slot or slot.status != "running" or slot.lease_token != token:
        db.rollback()
        raise SyncError("lease_lost")
    return slot


def renew(db, account_id, dataset, token):
    slot = owned_slot(db, account_id, dataset, token)
    if not eligible(db, account_id, dataset):
        db.rollback()
        raise SyncError("access_disabled")
    slot.lease_until = now() + LEASE
    db.commit()


def fetch_snapshot(dataset, read):
    domain, platform, variant = DATASETS[dataset]
    records, seen = [], set()
    expected_total = None
    size = 0
    for page in range(1, MAX_PAGES + 1):
        args = {"platform": platform}
        key = domain
        if domain != "stores":
            args.update(page=page, page_size=PAGE_SIZE)
        if domain == "orders":
            args["tab"] = "all"
        if domain == "products":
            key = "products_" + platform
            args.update(status=variant, keyword="")
        result = read(key, args)
        batch, total = result.get(domain), result.get("total")
        if not isinstance(batch, list) or type(total) is not int or total < 0:
            raise SyncError("incomplete_source")
        if expected_total is None:
            expected_total = total
        if total != expected_total:
            raise SyncError("source_changed")
        for row in batch:
            if not isinstance(row, dict):
                raise SyncError("incomplete_source")
            if domain == "stores":
                identity = row.get("shopId")
            elif domain == "orders":
                identity = row.get("opOrderPackageId")
            else:
                identity = row.get("itemId") or row.get("platformItemId")
            if identity is None or str(identity) == "":
                raise SyncError("missing_identity")
            key_id = (str(row.get("shopId", "")), str(identity))
            if key_id in seen:
                raise SyncError("source_changed")
            seen.add(key_id)
            # The existing typed projection is the only allowed input; recipient
            # details and unreviewed raw upstream data are never requested.
            row = {k: v for k, v in row.items() if k not in ("recipient", "buyerMessage", "sellerNote")}
            size += len(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode())
            if size > MAX_BYTES:
                raise SyncError("snapshot_limit")
            records.append(row)
        if result.get("complete") is True:
            if len(records) != expected_total:
                raise SyncError("source_changed")
            return records
        if domain == "stores" or not batch or result.get("next_page") != page + 1:
            raise SyncError("incomplete_source")
    raise SyncError("snapshot_limit")


def refresh_one(db, broker):
    job = claim(db)
    if job is None:
        return False
    account_id, dataset, token = job

    def read(key, args):
        if args.get("page", 1) > 1:
            time.sleep(0.5)
        renew(db, account_id, dataset, token)
        result = run_account(db, broker, account_id, key, args)
        db.commit()
        return result

    try:
        records = fetch_snapshot(dataset, read)
        slot = owned_slot(db, account_id, dataset, token)
        if not eligible(db, account_id, dataset):
            db.rollback()
            raise SyncError("access_disabled")
        stamp = now()
        slot.snapshot, slot.row_count = records, len(records)
        slot.status, slot.error_code = "success", None
        slot.synced_at = slot.updated_at = stamp
        slot.due_at = stamp + timedelta(minutes=slot.interval_minutes or 0)
        slot.lease_token = slot.lease_until = None
        db.commit()
    except (SyncError, BrokerError, Denied) as exc:
        db.rollback()
        try:
            slot = owned_slot(db, account_id, dataset, token)
        except SyncError:
            return True  # Another worker owns the slot; do not overwrite its state.
        reason = str(exc) if isinstance(exc, SyncError) else "upstream_unavailable"
        slot.error_code = reason
        slot.updated_at = now()
        slot.status = "queued" if slot.attempts < MAX_ATTEMPTS and reason != "access_disabled" else "failed"
        slot.due_at = slot.updated_at + timedelta(minutes=2 ** slot.attempts)
        slot.lease_token = slot.lease_until = None
        db.commit()
    return True


def status_view(slot):
    return {"dataset": slot.dataset, "status": slot.status, "attempts": slot.attempts,
            "requested_at": slot.requested_at, "updated_at": slot.updated_at,
            "synced_at": slot.synced_at, "row_count": slot.row_count,
            "error_code": slot.error_code, "interval_minutes": slot.interval_minutes,
            "next_due_at": slot.due_at if slot.status == "queued" or (
                slot.status == "success" and slot.interval_minutes is not None) else None}
