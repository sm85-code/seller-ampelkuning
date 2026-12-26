"""Only complete successful account-bound directory reads establish absence.

Historical audit/intent evidence is retained, but deleted identities are not
presented as current Seller data. No EasyBoss mutation is performed here.
"""
from sqlalchemy import select, delete, and_, or_, not_, true
from seller.models import (VerifiedStoreDirectory, AutoOrderRule, StoreVisibility,
                           SyncDataset, PushDelivery, StaffScope, now)
from seller.easyboss import BrokerError

PLATFORMS = ("shopee", "tiktok", "lazada")


def store_ids(rows, platform):
    ids = set()
    for row in rows:
        sid = row.get("shopId")
        if (not isinstance(sid, (str, int)) or isinstance(sid, bool) or
                not str(sid).strip() or len(str(sid)) > 100 or
                row.get("platform", platform) != platform or str(sid) in ids):
            raise BrokerError("Daftar toko tidak valid")
        ids.add(str(sid))
    return ids


class DirectoryPolicy:
    def __init__(self, directories):
        self.current = {r.platform: set(r.store_ids) for r in directories}
        self.retired = {sid for r in directories for sid in r.removed_ids}
        self.present = set().union(*self.current.values())

    def missing(self, sid, platform=None):
        if sid is None or str(sid) == "":
            return False
        sid = str(sid)
        if platform in PLATFORMS:
            return platform in self.current and sid not in self.current[platform]
        if sid in self.present:
            return False
        return sid in self.retired or all(p in self.current for p in PLATFORMS)

    def filter(self, rows, platform=None):
        return [r for r in rows if not self.missing(r.get("shopId", r.get("store_id")),
                                                     r.get("platform") or platform)]


def policy(db, aid):
    return DirectoryPolicy(list(db.scalars(select(VerifiedStoreDirectory).where(
        VerifiedStoreDirectory.account_id == aid))))


def reconcile(db, aid, platform, rows):
    """Caller owns account lock and successful snapshot transaction."""
    present = store_ids(rows, platform)
    key = (aid, platform)
    old = db.get(VerifiedStoreDirectory, key)
    previous = set(old.store_ids) | set(old.removed_ids) if old else set()
    directory = db.get(SyncDataset, (aid, "stores:" + platform))
    if directory and directory.synced_at:
        previous.update(str(r["shopId"]) for r in directory.snapshot or [] if r.get("shopId"))
    for model in (AutoOrderRule, StoreVisibility):
        scoped = (model.account_id == aid, model.platform == platform)
        previous.update(db.scalars(select(model.store_id).where(*scoped)))
        db.execute(delete(model).where(*scoped, model.store_id.not_in(present)))
    slots = list(db.scalars(select(SyncDataset).where(SyncDataset.account_id == aid)))
    for slot in slots:
        parts = slot.dataset.split(":")
        if parts[0] in ("products", "orders") and parts[1] == platform:
            previous.update(str(r["shopId"]) for r in slot.snapshot or [] if r.get("shopId"))
    retired = previous - present
    if old is None:
        old = VerifiedStoreDirectory(account_id=aid, platform=platform)
        db.add(old)
    old.store_ids, old.removed_ids, old.verified_at = sorted(present), sorted(retired), now()
    db.flush()
    current = policy(db, aid)
    for slot in slots:
        domain, plat, *_ = slot.dataset.split(":")
        if domain == "stores":
            continue
        if slot.synced_at and isinstance(slot.snapshot, list):
            retained = current.filter(slot.snapshot, plat if domain != "tracking" else None)
            if len(retained) != len(slot.snapshot):
                slot.snapshot, slot.row_count = retained, len(retained)
        if domain in ("products", "orders") and slot.marketplace_failed_stores:
            slot.marketplace_failed_stores = [sid for sid in slot.marketplace_failed_stores
                                               if not current.missing(sid, plat if domain == "products" else None)]
    # Old pending notifications and restricted grants have no platform field.
    # Remove only when the identity is proven absent account-wide.
    for delivery in db.scalars(select(PushDelivery).where(PushDelivery.account_id == aid)):
        if current.missing(delivery.store_id):
            db.delete(delivery)
    for grant in db.scalars(select(StaffScope).where(StaffScope.account_id == aid)):
        if grant.store_ids is not None:
            grant.store_ids = [sid for sid in grant.store_ids if not current.missing(sid)]


def visible_history(db, account_col, store_col):
    """SQL predicate before count/pagination; keep unscoped audit entries."""
    grouped = {}
    for row in db.scalars(select(VerifiedStoreDirectory)):
        grouped.setdefault(row.account_id, []).append(row)
    clauses = []
    for aid, rows in grouped.items():
        current = DirectoryPolicy(rows)
        if all(p in current.current for p in PLATFORMS):
            excluded = store_col.not_in(current.present)
        else:
            excluded = store_col.in_(current.retired - current.present)
        clauses.append(and_(account_col == aid, store_col.is_not(None), excluded))
    return or_(account_col.is_(None), not_(or_(*clauses))) if clauses else true()


def filter_response(db, aid, platform, value):
    """Filter store-bound list projections without inventing aggregate totals."""
    current = policy(db, aid)
    result = dict(value)
    for key, rows in value.items():
        if isinstance(rows, list) and rows and all(isinstance(r, dict) for r in rows):
            retained = current.filter(rows, platform)
            if len(retained) != len(rows):
                result[key] = retained
                if "total" in value:
                    result["total"] = len(retained) if value.get("complete") is True and value.get("page",1)==1 else None
                if key == "sources" and "source_count" in value:
                    result["source_count"] = len(retained)
    return result
