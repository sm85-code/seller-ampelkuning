"""Scoped delivery monitoring from the two complete EasyBoss tracking snapshots."""
from datetime import timedelta, timezone
from typing import Literal
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session as DB
from seller.auth import current, db_dep, Input, fail, audit
from seller.dashboard import scope_for
from seller.models import SyncDataset, User, now
from seller.sync_engine import eligible, enqueue
from seller.store_visibility import hidden_ids, PLATFORMS
from seller.store_directory import policy
from seller.store_display import display_names, store_key
from pydantic import Field

router=APIRouter(prefix="/api/dashboard")
# Codes verified in EasyBoss logistics tracking controls, including zero-count
# status filters. "transitTooLong" is a native duration flag, NOT a promised SLA.
STATUSES={
    "wait":"Menunggu pencarian", "notFound":"Resi tidak ditemukan",
    "inTransit":"Dalam perjalanan", "undelivered":"Pengiriman gagal",
    "pickUp":"Tiba / siap diambil", "delivered":"Diterima",
    "alert":"Diduga bermasalah", "transitTooLong":"Jangka pengiriman lama",
    "returned":"Paket kembali",
}
GROUPS={"shipping":{"inTransit","pickUp"}, "delivered":{"delivered"},
        "failed":{"undelivered"}, "returned":{"returned"},
        "exception":{"alert","notFound","transitTooLong"}, "waiting":{"wait"}}
KEYS=("tracking:normal","tracking:pause")


def snapshot_view(db, account_id, scope, platform, status, store, courier, keyword, page, page_size):
    slots=[db.get(SyncDataset,(account_id,key)) for key in KEYS]
    datasets=[]
    by_id={}
    hidden={p:hidden_ids(db,account_id,p) for p in PLATFORMS}
    current=policy(db,account_id)
    for key,slot in zip(KEYS,slots):
        synced=slot.synced_at if slot else None
        stamp=synced.replace(tzinfo=timezone.utc) if synced else None
        interval=slot.interval_minutes if slot else None
        stale=stamp is None or bool(slot.error_code) or stamp+timedelta(minutes=(interval or 30)+5)<=now()
        datasets.append({"dataset":key,"status":slot.status if slot else "not_synced",
                         "synced_at":synced,"stale":stale,"error_code":slot.error_code if slot else None})
        if not synced:
            continue
        for row in slot.snapshot:
            if current.missing(row.get("shopId"),row.get("platform")) or str(row.get("shopId")) in hidden.get(row.get("platform"),()) or (scope is not None and row.get("shopId") not in scope):
                continue
            ident=row["opOrderPackageLogisticsTraceId"]
            previous=by_id.get(ident)
            # A package can move between normal and paused snapshots.
            if previous is None or previous[0]<stamp:
                by_id[ident]=(stamp,row)
    rows=[{**row,"tracking_status_label":STATUSES.get(row.get("logisticsStatus"),"Status asli belum dipetakan")}
          for _,row in by_id.values()]
    # Match exact scoped store identities to the same directory as the other
    # Seller pages. Keep every store ID separate even when names are shared.
    names=display_names(db,account_id,scope,rows)
    rows=[{**r,"shopDisplay":names[store_key(r)]} for r in rows]
    store_rows={r["shopId"]:r for r in rows if not platform or r.get("platform")==platform}
    stores=[{"id":str(key),"name":row["shopDisplay"],"platform":row.get("platform")} for key,row in sorted(store_rows.items(),key=lambda item:(item[1]["shopDisplay"].casefold(),str(item[1].get("platform")),str(item[0])))]
    couriers=sorted({str(r["logisticsCompany"]) for r in rows if r.get("logisticsCompany")})
    q=keyword.strip().casefold()
    rows=[r for r in rows if (not platform or r.get("platform")==platform)
          and (not store or r.get("shopId")==store)
          and (not courier or r.get("logisticsCompany")==courier)
          and (not q or any(q in str(r.get(k) or "").casefold() for k in ("platformOrderSn","logisticsNo","appPackageNo")))]
    counts={k:sum(r.get("logisticsStatus") in v for r in rows) for k,v in GROUPS.items()}
    counts["unknown"]=sum(r.get("logisticsStatus") not in STATUSES for r in rows)
    if status:
        rows=[r for r in rows if r.get("logisticsStatus") in GROUPS[status]]
    rows.sort(key=lambda r:(str(r.get("gmtLastTrace") or r.get("gmtLastRsync") or ""),r["opOrderPackageLogisticsTraceId"]),reverse=True)
    start=(page-1)*page_size
    return {"source":"EasyBoss snapshot","datasets":datasets,
            "partial":any(x["synced_at"] is None for x in datasets),
            "stale":any(x["stale"] for x in datasets),"counts":counts,"total":len(rows),
            "page":page,"page_size":page_size,"items":rows[start:start+page_size],
            "stores":stores,"couriers":couriers,
            "late_sla_available":False}


@router.get("/tracking-monitor")
def monitor(account_id:str,platform:Literal["","shopee","tiktok","lazada"]="",
            status:Literal["","shipping","delivered","failed","returned","exception","waiting"]="",
            store_id:str=Query("",max_length=100),courier:str=Query("",max_length=160),
            keyword:str=Query("",max_length=100),page:int=Query(1,ge=1,le=1000),
            page_size:int=Query(20,ge=1,le=50),user:User=Depends(current),db:DB=Depends(db_dep)):
    scope=scope_for(db,user,account_id,"orders")
    if store_id:
        scope_for(db,user,account_id,"orders",store_id)
    result=snapshot_view(db,account_id,scope,platform,status,store_id,courier,keyword,page,page_size)
    result["can_refresh"]=user.role in ("super_admin","account_admin") and all(eligible(db,account_id,k) for k in KEYS)
    slots = result["datasets"]
    stamps = [s["synced_at"] for s in slots if s["synced_at"]]
    pending = any(s["status"] in ("queued", "running") for s in slots)
    failed = any(s["error_code"] for s in slots)
    result["sync"] = {"synced": len(stamps) == len(KEYS) and not pending and not result["stale"] and not failed,
                      "synced_at": min(stamps) if len(stamps) == len(KEYS) else None,
                      "pending": pending, "reason": "Pembaruan Pelacakan Gagal" if failed else
                      "Data Belum Lengkap" if result["partial"] else "Data Belum Terbaru" if result["stale"] else None}
    if user.role != "super_admin":
        result.pop("datasets")
    return result


class Refresh(Input):
    account_id:str=Field(min_length=1,max_length=36)


@router.post("/tracking-monitor/refresh",status_code=202)
def refresh(payload:Refresh,user:User=Depends(current),db:DB=Depends(db_dep)):
    scope_for(db,user,payload.account_id,"orders")
    # Staff can reload the scoped view and refresh an individual timeline; they
    # cannot enqueue full-account reads or override the owner's scheduler.
    if user.role not in ("super_admin","account_admin") or not all(eligible(db,payload.account_id,k) for k in KEYS):
        fail(403,"Sinkronisasi akun hanya untuk admin dengan layanan aktif.")
    for key in KEYS:
        enqueue(db,payload.account_id,key)
    audit(db,user.id,"sync_tracking_monitor",account=payload.account_id,detail={"datasets":list(KEYS)})
    db.commit()
    return {"queued":True}
