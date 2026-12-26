"""Seller-only store preferences; no upstream mutation or permission changes."""
from sqlalchemy import select
from seller.models import StoreVisibility, SyncDataset
from seller.store_directory import policy

PLATFORMS = ("shopee", "tiktok", "lazada")
INACTIVE = {"inactive", "disabled", "offline", "nonactive", "nonaktif", "expired", "closed", "suspended", "false", "0"}


def inactive(row):
    return any(str(row.get(k, "")).strip().lower() in INACTIVE for k in ("operational_status", "status"))


def overrides(db, aid, platform):
    return {r.store_id: r.hidden for r in db.scalars(select(StoreVisibility).where(
        StoreVisibility.account_id == aid, StoreVisibility.platform == platform))}


def decorate(rows, settings):
    result = []
    for row in rows:
        manual = settings.get(str(row.get("shopId")))
        automatic = inactive(row)
        hidden = automatic if manual is None else manual
        reason = "manual" if manual is True else "inactive" if hidden else None
        result.append({**row, "hidden": hidden, "hidden_reason": reason, "visibility_override": manual})
    return result


def directory(db, aid, platform):
    slot = db.get(SyncDataset, (aid, "stores:" + str(platform)), populate_existing=True)
    return slot.snapshot or [] if slot and slot.synced_at else []


def hidden_ids(db, aid, platform):
    settings = overrides(db, aid, platform)
    return {sid for sid, hidden in settings.items() if hidden} | {
        str(r["shopId"]) for r in decorate(directory(db, aid, platform), settings) if r["hidden"]}


def visible_rows(db, aid, platform, rows):
    return [r for r in decorate(rows, overrides(db, aid, platform)) if not r["hidden"]]


def filter_records(db, aid, platform, rows):
    hidden = hidden_ids(db, aid, platform)
    return [r for r in policy(db, aid).filter(rows, platform) if str(r.get("shopId")) not in hidden]


def is_hidden(db, aid, platform, sid):
    return policy(db, aid).missing(sid, platform) or str(sid) in hidden_ids(db, aid, platform)
