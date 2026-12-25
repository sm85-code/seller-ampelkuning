"""Search the last complete, account-bound product snapshot before pagination."""
from datetime import timedelta,timezone
from typing import Literal
from fastapi import APIRouter,Depends,Query
from sqlalchemy.orm import Session as DB
from seller.auth import current,db_dep,fail
from seller.dashboard import scope_for
from seller.mcp_catalog import Platform
from seller.models import SyncDataset,User,now
from seller.sync_engine import eligible, valid_product_snapshot

router=APIRouter(prefix="/api/dashboard")


def fields(row,mode):
    if mode in ("all","title"):
        yield row.get("itemTitle")
        yield row.get("title")
    if mode in ("all","id"):
        yield row.get("itemId")
        yield row.get("platformItemId")
    if mode in ("all","sku"):
        yield row.get("itemNum")
        yield row.get("itemSku")
        yield row.get("outerSkuId")
        for sku in row.get("skus") or []:
            yield sku.get("outerSkuId")
            yield sku.get("itemSkuId")
            yield sku.get("platformSkuId")
            yield sku.get("skuSubName")


def search_snapshot(db,account_id,scope,platform,status,store_id,keyword,mode,page,page_size,native_status=""):
    slot=db.get(SyncDataset,(account_id,f"products:{platform}:{status}"))
    if not slot or slot.synced_at is None or not valid_product_snapshot(slot,status):
        fail(404,"Snapshot katalog belum tersedia. Sinkronkan produk terlebih dahulu.")
    stamp=slot.synced_at.replace(tzinfo=timezone.utc)
    stale=bool(slot.error_code) or stamp+timedelta(minutes=(slot.interval_minutes or 60)+5)<=now()
    q=keyword.strip().casefold()
    rows=[r for r in slot.snapshot
          if (scope is None or str(r.get("shopId")) in scope)
          and (not store_id or str(r.get("shopId"))==store_id)
          and (not q or any(q in str(v).casefold() for v in fields(r,mode) if v is not None))]
    statuses=sorted({str(r["status"]) for r in rows if r.get("status") is not None})
    if native_status:
        rows=[r for r in rows if str(r.get("status"))==native_status]
    total=len(rows)
    start=(page-1)*page_size
    complete=start+page_size>=total
    return {"products":rows[start:start+page_size],"total":total,"page":page,"page_size":page_size,
            "complete":complete,"next_page":None if complete or page>=1000 else page+1,
            "source":"EasyBoss snapshot","synced_at":slot.synced_at,"stale":stale,
            "error_code":slot.error_code,"sync_status":slot.status,"search_by":mode,"native_statuses":statuses,"scoped_total":scope is not None or bool(store_id)}


@router.get("/product-catalog")
def catalog(account_id:str,platform:Platform="shopee",status:Literal["onsale","offline"]="onsale",
            keyword:str=Query("",max_length=100),search_by:Literal["all","title","sku","id"]="all",
            store_id:str=Query("",max_length=100),native_status:str=Query("",max_length=100),page:int=Query(1,ge=1,le=1000),page_size:int=Query(20,ge=1,le=50),
            user:User=Depends(current),db:DB=Depends(db_dep)):
    scope=scope_for(db,user,account_id,"products")
    if store_id:
        scope_for(db,user,account_id,"products",store_id)
    result=search_snapshot(db,account_id,scope,platform,status,store_id,keyword,search_by,page,page_size,native_status)
    result["can_refresh"]=user.role in ("super_admin","account_admin") and eligible(db,account_id,f"products:{platform}:{status}")
    return result
