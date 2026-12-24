"""Native TikTok promotion detail/items and explicit single-promotion stop;
Shopee per-store boost toggle. Exact UI contracts, no arbitrary payloads.
"""
from types import SimpleNamespace
from seller.easyboss import BrokerError, Denied
from seller.mcp_read import request_json, xhr, rows, project, string_ids
from seller.retail_shelf_actions import fingerprint, one
from seller import product_lifecycle
from seller.product_marketing_reads import PROMOTION

DETAIL="easyboss_native_tiktok_promotion_detail"
ITEMS="easyboss_native_tiktok_promotion_items"
ACTIONS={"tiktok_promotion_stop","shopee_shop_boost_toggle"}
ROOT="/api/platform/tiktok/item/promotion/"
BOOST="/api/platform/shopee/marketing/boost_item/"
ITEM_FIELDS=tuple("tiktokPromotionItemId shopId platformPromotionId platformItemId title currency discount numLimit userLimit originalPrice promotionPrice minPrice maxPrice priceIncludeVat stock status itemStatus sellCnt errorType".split())
SKU_FIELDS=tuple("platformSkuId skuSubName currency priceIncludeVat promotionPrice discount numLimit userLimit stock status".split())

def checked(value):
    if value.get("result") not in ("success",True) or value.get("errors"):
        raise BrokerError("Respons promosi belum terverifikasi")
    return value

def promotion(broker,cookies,args):
    stores=xhr(broker,cookies,"stores",{"platform":"tiktok"})
    if not stores["complete"] or sum(str(r.get("shopId"))==args.store_id for r in stores["stores"])!=1:
        raise Denied("Toko TikTok tidak terverifikasi")
    raw=checked(request_json(broker,cookies,"POST",ROOT+"getPromotionInfo",{"shopId":args.store_id,"platformPromotionId":args.promotion_id})).get("promotion")
    if not isinstance(raw,dict) or str(raw.get("shopId"))!=args.store_id or str(raw.get("platformPromotionId"))!=args.promotion_id or str(raw.get("status")) not in ("1","2","3","4"):
        raise Denied("Identitas/status promosi tidak cocok")
    return raw

def status(broker,cookies,name,args):
    raw=promotion(broker,cookies,args)
    secrets=[c["value"] for c in cookies]
    details=string_ids(project(raw,tuple(PROMOTION.split()),secrets),("tiktokPromotionId","shopId","platformPromotionId"))
    if name==DETAIL:
        return {"promotion":details,"snapshot_sha256":fingerprint(raw)}
    result=checked(request_json(broker,cookies,"POST",ROOT+"getPromotionItemList",{"shopId":args.store_id,"platformPromotionId":args.promotion_id,"limit":20,"cursor":(args.page-1)*20,"excludePlatformItemIds":[]}))
    items=[]
    for item in rows(result,"promotionItemList"):
        if str(item.get("shopId"))!=args.store_id or str(item.get("platformPromotionId"))!=args.promotion_id or not item.get("platformItemId"):
            raise BrokerError("Identitas produk promosi berubah")
        value=string_ids(project(item,ITEM_FIELDS,secrets),("tiktokPromotionItemId","shopId","platformPromotionId","platformItemId"))
        value["skuList"]=[string_ids(project(sku,SKU_FIELDS,secrets),("platformSkuId",)) for sku in rows(item,"skuList")]
        items.append(value)
    total=result.get("total")
    if type(total) is not int or total<0 or len(items)!=min(20,max(0,total-(args.page-1)*20)) or len({i["platformItemId"] for i in items})!=len(items):
        raise BrokerError("Pagination produk promosi berubah")
    return {"promotion":details,"items":items,"total":total,"page":args.page,"page_size":20,"complete":args.page*20>=total}

def boost_row(broker,cookies,args):
    product_lifecycle.shop(broker,cookies,SimpleNamespace(platform="shopee",store_id=args.store_id))
    cfg=xhr(broker,cookies,"boost_config_shopee",{})["values"]
    data=xhr(broker,cookies,"boost_shops_shopee",{"page":args.page})
    row=one(data["rows"],"shopId",args.store_id)
    if cfg.get("toggle")!="0" or row.get("parseStatus")!="normal" or str(row.get("toggle")) not in ("0","1"):
        raise Denied("Boost akun aktif, toko sedang sinkron, atau status belum terverifikasi")
    return row

def plan(broker,cookies,action,args):
    if action=="tiktok_promotion_stop":
        product_lifecycle.shop(broker,cookies,SimpleNamespace(platform="tiktok",store_id=args.store_id))
        raw=promotion(broker,cookies,args)
        if str(raw.get("status")) not in ("1","2") or not args.acknowledge_end_promotion:
            raise Denied("Hanya promosi mendatang/aktif dengan persetujuan penghentian")
        return ROOT+"deactivatePromotion",{"promotionList":[{"shopId":args.store_id,"platformPromotionId":args.promotion_id}]},{"store_id":args.store_id,"promotion_id":args.promotion_id,"status":str(raw["status"]),"snapshot_sha256":fingerprint(raw)}
    row=boost_row(broker,cookies,args)
    if not args.acknowledge_boost_change or str(row["toggle"])==("1" if args.enabled else "0") or (args.enabled and (type(row.get("boostItemNum")) is not int or row["boostItemNum"]<=0)):
        raise Denied("Konfirmasi perubahan diperlukan; status sama atau produk boost belum tersedia")
    return BOOST+"saveBoostShopToggle",{"shopId":args.store_id,"toggle":1 if args.enabled else 0},{"store":row,"enabled":args.enabled,"fixed_items_unchanged":True}

def verify(broker,cookies,action,args):
    if action=="tiktok_promotion_stop":
        if str(promotion(broker,cookies,args).get("status"))!="4":
            raise BrokerError("Penghentian belum terverifikasi; periksa promosi sebelum mencoba ulang")
    elif str(boost_row(broker,cookies,args)["toggle"])!=("1" if args.enabled else "0"):
        raise BrokerError("Status boost belum terverifikasi; periksa toko sebelum mencoba ulang")
    return True
