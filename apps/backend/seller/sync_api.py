"""Account-scoped management and local snapshot reads; no upstream write endpoints."""
from typing import Literal
from fastapi import APIRouter, Depends, Query
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session as DB
from seller.auth import Input, current, db_dep, authorize, fail, audit
from seller.store_directory import policy
from seller.models import EasyBossAccount, SyncDataset, User
from seller.service import allowed
from seller.sync_engine import DATASETS, eligible, enqueue, enqueue_many, status_view, dataset_menu, PLATFORMS, MANUAL

router = APIRouter(prefix="/api/sync")
Dataset = Literal["stores:shopee", "stores:tiktok", "stores:lazada",
                  "orders:shopee", "orders:tiktok", "orders:lazada",
                  "orders:shopee:waitProcess", "orders:tiktok:waitProcess", "orders:lazada:waitProcess",
                  "orders:shopee:submitPlatform", "orders:tiktok:submitPlatform", "orders:lazada:submitPlatform",
                  "products:shopee:onsale", "products:shopee:offline",
                  "products:tiktok:onsale", "products:tiktok:offline",
                  "products:lazada:onsale", "products:lazada:offline", "tracking:normal", "tracking:pause"]


class AccountRefresh(Input):
    account_id: str = Field(min_length=1, max_length=36)


class RefreshInput(AccountRefresh):
    dataset: Dataset
    interval_minutes: int | None = Field(default=None, ge=5, le=1440)


def sync_access(db, user, account_id):
    # Stage 2 account-wide snapshots must not be exposed to store-scoped staff.
    account = db.get(EasyBossAccount, account_id)
    if (user.role not in ("super_admin", "account_admin") or not account
            or account.state != "active" or not account.read_enabled
            or (user.role != "super_admin" and account.owner_id != user.id)
            or not allowed(db, user, account.owner_id, "sync")):
        fail(403, "Akses sinkronisasi ditolak.")
    return account


@router.get("/datasets")
def datasets(account_id: str, user: User = Depends(current), db: DB = Depends(db_dep)):
    technical_access(user)
    account = sync_access(db, user, account_id)
    slots = {s.dataset: s for s in db.scalars(select(SyncDataset).where(SyncDataset.account_id == account.id))}
    return {"account_id": account.id, "datasets": [
        status_view(slots[key]) if key in slots else {"dataset": key, "status": "not_synced",
            "attempts": 0, "priority": 0, "requested_at": None, "updated_at": None, "synced_at": None,
            "row_count": None, "error_code": None, "interval_minutes": None, "next_due_at": None}
        for key, (domain, _, _) in DATASETS.items() if allowed(db, user, account.owner_id, dataset_menu(key))]}


def queue(payload: RefreshInput, user: User = Depends(current), db: DB = Depends(db_dep)):
    account = sync_access(db, user, payload.account_id)
    authorize(db, user, account.id, dataset_menu(payload.dataset))
    change_schedule = "interval_minutes" in payload.model_fields_set
    if change_schedule and user.role != "super_admin":
        fail(403, "Hanya Super Admin dapat mengubah interval.")
    if not eligible(db, account.id, payload.dataset):
        fail(403, "Layanan atau modul pelanggan tidak aktif.")
    slot = enqueue(db, account.id, payload.dataset, schedule=payload.interval_minutes,
                   change_schedule=change_schedule)
    audit(db, user.id, "sync_enqueue", account=account.id, detail={"dataset": slot.dataset,
          "interval_minutes": slot.interval_minutes})
    db.commit()
    return status_view(slot)


def technical_access(user):
    if user.role != "super_admin":
        fail(403, "Rincian Teknis Hanya Untuk Super Admin")


@router.post("/datasets", status_code=202)
def queue_http(payload: RefreshInput, user: User = Depends(current), db: DB = Depends(db_dep)):
    technical_access(user)
    return queue(payload, user, db)


@router.post("/datasets/all", status_code=202)
def queue_all(payload: AccountRefresh, user: User = Depends(current), db: DB = Depends(db_dep)):
    technical_access(user)
    account = sync_access(db, user, payload.account_id)
    keys = [key for key in DATASETS if eligible(db, account.id, key)
            and allowed(db, user, account.owner_id, dataset_menu(key))]
    if not keys:
        fail(403, "Tidak ada dataset yang dapat disinkronkan.")
    # Same account lock and transaction for all eligible slots; schedules unchanged.
    slots = enqueue_many(db, account.id, keys)
    audit(db, user.id, "sync_enqueue_all", account=account.id, detail={"datasets": keys})
    db.commit()
    return {"account_id": account.id, "datasets": [status_view(slot) for slot in slots]}


@router.get("/snapshot")
def snapshot(account_id: str, dataset: Dataset, page: int = Query(1, ge=1),
             page_size: int = Query(50, ge=1, le=100), user: User = Depends(current),
             db: DB = Depends(db_dep)):
    technical_access(user)
    account = sync_access(db, user, account_id)
    authorize(db, user, account.id, dataset_menu(dataset))
    slot = db.get(SyncDataset, (account.id, dataset))
    if not slot or slot.synced_at is None:
        fail(404, "Snapshot belum tersedia.")
    start = (page - 1) * page_size
    rows=policy(db,account.id).filter(slot.snapshot, dataset.split(":")[1] if not dataset.startswith("tracking:") else None)
    return {**status_view(slot), "row_count":len(rows), "items": rows[start:start + page_size],
            "page": page, "page_size": page_size}


class StoreRefresh(AccountRefresh):
    platform: Literal["", "shopee", "tiktok", "lazada"] = ""


def store_keys(db, account, user, platform):
    authorize(db, user, account.id, "stores")
    keys = [f"stores:{p}" for p in PLATFORMS if not platform or p == platform]
    return keys


def store_sync_view(db, account, keys):
    slots = [db.get(SyncDataset, (account.id, key)) for key in keys]
    stamps = [slot.synced_at for slot in slots if slot and slot.synced_at]
    pending = any(slot and (slot.status == "running" or
                  (slot.status == "queued" and slot.priority >= MANUAL and not slot.error_code))
                  for slot in slots)
    failed = any(slot and slot.error_code for slot in slots)
    return {"synced": len(stamps) == len(keys) and not failed and not pending,
            "synced_at": min(stamps) if len(stamps) == len(keys) else None,
            "pending": pending,
            "reason": "Pembaruan Daftar Toko Gagal" if failed else None}


@router.get("/stores")
def store_sync_status(account_id: str, platform: Literal["", "shopee", "tiktok", "lazada"] = "",
                      user: User = Depends(current), db: DB = Depends(db_dep)):
    account = sync_access(db, user, account_id)
    return store_sync_view(db, account, store_keys(db, account, user, platform))


@router.post("/stores", status_code=202)
def queue_store_sync(payload: StoreRefresh, user: User = Depends(current), db: DB = Depends(db_dep)):
    account = sync_access(db, user, payload.account_id)
    keys = store_keys(db, account, user, payload.platform)
    enqueue_many(db, account.id, keys)
    audit(db, user.id, "sync_enqueue_stores", account=account.id, detail={"datasets": keys})
    db.commit()
    return store_sync_view(db, account, keys)


from seller import contextual_sync


@router.get("/operations")
def operation_status(account_id: str, domain: Literal["orders", "products"],
                     user: User = Depends(current), db: DB = Depends(db_dep)):
    account = sync_access(db, user, account_id)
    authorize(db, user, account.id, domain)
    return {"items": contextual_sync.status(db, account.id, domain)}


@router.post("/operations", status_code=202)
def queue_operations(payload: contextual_sync.Queue, user: User = Depends(current), db: DB = Depends(db_dep)):
    return {"items": contextual_sync.queue(db, user, payload.account_id, payload.targets)}
