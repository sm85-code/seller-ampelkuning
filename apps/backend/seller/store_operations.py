"""Store operational evidence, independent of EasyBoss connection status."""
from concurrent.futures import ThreadPoolExecutor
import re
from seller.easyboss import RateLimited, BrokerError, Denied, SessionExpired
from seller.mcp_read import request_json, safe_value

BRAND_PATH="/api/platform/tiktok/item/item/searchBrandList"
INACTIVE="Precondition Required. This operation requires an active seller account (the current seller account is inactive). Please activate the seller account and retry."

class StoreInactive(Denied):
    pass

def tiktok_brand_catalog(broker,cookies,store_id):
    if not isinstance(store_id,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}",store_id):
        raise Denied("ID toko tidak valid.")
    result=request_json(broker,cookies,"POST",BRAND_PATH,{"shopId":store_id})
    if result.get("result")=="fail" and result.get("reason")==INACTIVE:
        return "inactive",[]
    if result.get("result")!="success" or not isinstance(result.get("brandList"),list):
        raise BrokerError("Status operasional toko TikTok belum terverifikasi.")
    secrets=[c["value"] for c in cookies]
    choices=[]
    for row in result["brandList"]:
        if not isinstance(row,dict):
            raise BrokerError("Skema merek TikTok berubah.")
        if row.get("authorizedStatus")!="AUTHORIZED" or row.get("brandStatus")!="AVAILABLE":
            continue
        identifier=row.get("brandId")
        name=safe_value(row.get("brandName"),secrets)
        if not isinstance(identifier,str) or not re.fullmatch(r"[0-9]{1,30}",identifier) or not isinstance(name,str) or not name:
            raise BrokerError("Skema merek TikTok berubah.")
        if any(x["brandId"]==identifier for x in choices):
            raise BrokerError("Pilihan merek TikTok ambigu.")
        choices.append({"brandId":identifier,"brandName":name})
    return "active",choices

def require_tiktok_active(broker,cookies,platform,store_id):
    if platform!="tiktok":
        return []
    status,brands=tiktok_brand_catalog(broker,cookies,store_id)
    if status=="inactive":
        raise StoreInactive("Toko TikTok nonaktif. Fitur pengelolaan tidak tersedia.")
    return brands

def enrich_tiktok_stores(broker,cookies,data):
    """Read-only, bounded parallel checks; unknown is not an inactive finding."""
    def probe(row):
        try:
            state,_=tiktok_brand_catalog(broker,cookies,str(row.get("shopId") or ""))
        except (SessionExpired,RateLimited):
            raise
        except BrokerError:
            state="unknown"
        return {**row,"operational_status":state}
    # The standalone worker uses a main-thread wall-clock request budget;
    # keep its probes serial and leave the existing API/auto-accept path alone.
    if getattr(broker, "sync_worker", False):
        return {**data,"stores":[probe(row) for row in data["stores"]]}
    with ThreadPoolExecutor(max_workers=4) as pool:
        return {**data,"stores":list(pool.map(probe,data["stores"]))}
