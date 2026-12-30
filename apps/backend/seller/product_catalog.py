"""Search the last complete, account-bound product snapshot before pagination."""
from datetime import timedelta,timezone
from typing import Literal
from fastapi import APIRouter,Depends,Query,Request,HTTPException
from sqlalchemy.orm import Session as DB
from seller.auth import current,db_dep,fail,audit
from seller.dashboard import scope_for
from seller.store_visibility import filter_records, hidden_ids, inactive, overrides
from seller.mcp_catalog import Platform, native_product_status
from seller.models import SyncDataset,User,now
from seller.sync_engine import eligible, valid_product_snapshot, fetch_snapshot, SyncError, empty_store_stamp
from seller.easyboss import BrokerError, Denied
from seller.mcp_read import run_account, xhr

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
        empty_stamp=empty_store_stamp(db,account_id,platform)
        if empty_stamp is not None:
            return {**filter_rows([],scope,store_id,keyword,mode,page,page_size,native_status),
                    "source":"EasyBoss snapshot","synced_at":empty_stamp,"stale":False,
                    "error_code":None,"sync_status":"success","no_stores":True}
        fail(404,"Snapshot katalog belum tersedia. Sinkronkan produk terlebih dahulu.")
    hidden=hidden_ids(db,account_id,platform)
    stamp=slot.synced_at.replace(tzinfo=timezone.utc)
    stale=bool(slot.error_code) or stamp+timedelta(minutes=(slot.interval_minutes or 60)+5)<=now()
    return {**filter_rows(filter_records(db,account_id,platform,slot.snapshot),scope,store_id,keyword,mode,page,page_size,native_status),
            "source":"EasyBoss snapshot","synced_at":slot.synced_at,"stale":stale,
            "error_code":slot.error_code,"sync_status":slot.status,
            "marketplace_synced_at":slot.marketplace_synced_at,"marketplace_error":slot.marketplace_error,
            "marketplace_failed_stores":[sid for sid in (slot.marketplace_failed_stores or []) if str(sid) not in hidden and (scope is None or sid in scope)]}


def filter_rows(records,scope,store_id,keyword,mode,page,page_size,native_status):
    q=keyword.strip().casefold()
    rows=[r for r in records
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
            "search_by":mode,"native_statuses":statuses,"scoped_total":scope is not None or bool(store_id)}


def live_catalog(broker,cookies,arguments):
    """Read only verified shops. Ordinary fallback requests one page; an exact
    local-style keyword search needs a complete bounded result before filtering.
    Never substitute a title search for SKU, ID or variant search.
    """
    q=arguments["query"]
    platform,status=q["platform"],q["status"]
    allowed=arguments["shop_ids"]
    shops=xhr(broker,cookies,"stores",{"platform":platform})
    if not shops["complete"] or any(r.get("shopId") is None for r in shops["stores"]):
        raise BrokerError("Daftar toko belum lengkap")
    ids=[str(r["shopId"]) for r in shops["stores"] if (allowed is None or str(r["shopId"]) in allowed) and str(r["shopId"]) not in arguments.get("hidden_ids",()) and (not inactive(r) or str(r["shopId"]) in arguments.get("shown_ids",()))]
    args=(allowed,"",arguments["keyword"],arguments["mode"],q["page"],q["page_size"],arguments["native_status"])
    if not ids or (arguments["native_status"] and arguments["native_status"]!=native_product_status(status)):
        return filter_rows([], *args)
    def read(key,query):
        data=xhr(broker,cookies,key,query,ids)
        if any(str(r.get("shopId")) not in ids for r in data["products"]):
            raise BrokerError("Identitas toko produk tidak sesuai")
        if arguments.get("verify_stock"):
            from seller.product_stock_read import verify_stocks
            data={**data,"products":verify_stocks(broker,cookies,platform,data["products"])}
        return data
    if arguments["keyword"].strip():
        records=fetch_snapshot(f"products:{platform}:{status}",read)
        return filter_rows(records,*args)
    result=read("products_"+platform,q)
    total=result["total"]
    if type(total) is not int or total<0 or len(result["products"])!=min(q["page_size"],max(0,total-(q["page"]-1)*q["page_size"])):
        raise BrokerError("Pagination katalog belum terverifikasi")
    return {**result,"native_statuses":[native_product_status(status)] if total else [],
            "search_by":arguments["mode"],"scoped_total":allowed is not None}


@router.get("/product-catalog")
def catalog(request:Request,account_id:str,platform:Platform="shopee",status:Literal["onsale","offline"]="onsale",
            keyword:str=Query("",max_length=100),search_by:Literal["all","title","sku","id"]="all",
            store_id:str=Query("",max_length=100),native_status:str=Query("",max_length=100),page:int=Query(1,ge=1,le=1000),page_size:int=Query(20,ge=1,le=50),
            fallback_live:bool=False,user:User=Depends(current),db:DB=Depends(db_dep)):
    scope=scope_for(db,user,account_id,"products")
    allowed=scope_for(db,user,account_id,"products",store_id) if store_id else scope
    dataset=f"products:{platform}:{status}"
    try:
        result=search_snapshot(db,account_id,scope,platform,status,store_id,keyword,search_by,page,page_size,native_status)
    except HTTPException as exc:
        if exc.status_code!=404 or not fallback_live:
            raise
        outcome="failed"
        try:
            result=run_account(db,request.app.state.broker,account_id,"_dashboard_product_catalog",{
                "query":{"platform":platform,"status":status,"keyword":"","page":page,"page_size":page_size},
                "shop_ids":allowed,"hidden_ids":hidden_ids(db,account_id,platform),"shown_ids":[sid for sid,hide in overrides(db,account_id,platform).items() if not hide],"keyword":keyword,"mode":search_by,"native_status":native_status,"verify_stock":True})
            db.refresh(user)
            db.flush()
            db.expire_all()
            if scope_for(db,user,account_id,"products",store_id or None)!=allowed:
                fail(403,"Izin toko berubah. Muat ulang katalog.")
            from seller.store_directory import filter_response
            result=filter_response(db,account_id,platform,result)
            slot=db.get(SyncDataset,(account_id,dataset))
            result={**result,"source":"live","synced_at":now(),"stale":False,
                    "sync_status":slot.status if slot else "not_synced","error_code":slot.error_code if slot else None,"marketplace_synced_at":None,"marketplace_error":"marketplace_unverified"}
            outcome="ok"
        except Denied:
            fail(403,"Akun atau parameter tidak diizinkan.")
        except (BrokerError,SyncError):
            fail(503,"Data katalog EasyBoss belum tersedia.")
        finally:
            audit(db,user.id,"dashboard_product_catalog",outcome,account=account_id)
            db.commit()
    result["can_refresh"]=user.role in ("super_admin","account_admin") and eligible(db,account_id,dataset)
    if user.role != "super_admin":
        result.pop("marketplace_failed_stores", None)
        result["marketplace_error"] = bool(result.get("marketplace_error"))
        result.pop("error_code", None)
    return result
