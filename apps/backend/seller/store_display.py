"""Display-only store names derived from account-scoped verified snapshots.

Store IDs and platform identities are never combined, renamed upstream or used
interchangeably for filters. A shared verified EasyBoss alias is used solely to
choose a consistent display name across marketplaces.
"""
from collections import defaultdict
from seller.models import SyncDataset

PLATFORMS=("shopee","tiktok","lazada")

def clean(value):
    return " ".join(str(value or "").split())

def safe_name(value):
    name=clean(value)
    return name if "@" not in name else ""

def store_key(row):
    return (str(row.get("platform") or ""),str(row.get("shopId") or ""))

def display_names(db,account_id,scope,live_rows=()):
    # Snapshot directory is the same source used by the other Seller pages.
    slots=[db.get(SyncDataset,(account_id,key)) for key in
           (*("stores:"+p for p in PLATFORMS),"tracking:normal","tracking:pause")]
    directory=[r for slot in slots[:3] if slot and slot.synced_at for r in slot.snapshot or []]
    tracking=[r for slot in slots[3:] if slot and slot.synced_at for r in slot.snapshot or []]
    rows=[r for r in [*tracking,*directory,*live_rows] if r.get("shopId") and
          (scope is None or str(r["shopId"]) in scope)]
    names={}
    aliases=defaultdict(set)
    for row in rows:
        key=store_key(row)
        official=safe_name(row.get("platformShopName"))
        alias=safe_name(row.get("shopName"))
        if alias:
            aliases[key].add(alias)
        names[key]=official or names.get(key) or alias or "Toko "+key[1]
    # Cross-platform display grouping requires a single unambiguous alias for
    # each identity and no duplicate platform in that alias group.
    groups=defaultdict(list)
    for key,values in aliases.items():
        if len(values)==1:
            groups[next(iter(values)).casefold()].append(key)
    for keys in groups.values():
        if len(keys)>1 and len({k[0] for k in keys})==len(keys):
            preferred=sorted(keys,key=lambda k:(names[k].startswith("Toko "+k[1]),PLATFORMS.index(k[0]) if k[0] in PLATFORMS else len(PLATFORMS),k[1]))[0]
            for key in keys:
                names[key]=names[preferred]
    return names
