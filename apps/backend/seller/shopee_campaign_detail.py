"""Read-only detail from official Shopee discount, regular flash sale and ad screens."""
from datetime import date,datetime,timedelta
from types import SimpleNamespace
from urllib.parse import urlencode
from zoneinfo import ZoneInfo
from seller.easyboss import Denied,BrokerError
from seller.mcp_read import request_json,xhr,project,rows,string_ids
from seller.promotion_details import checked
from seller.retail_shelf_actions import one,fingerprint
from seller import marketing_operations,product_lifecycle

DISCOUNT="easyboss_native_shopee_discount_detail"
FLASH="easyboss_native_shopee_flash_sale_detail"
ADS="easyboss_native_shopee_ad_campaign_detail"
READS={DISCOUNT,FLASH,ADS}
FLASH_ROOT="/api/platform/shopee/marketing/flash_sale/"
DISCOUNT_ROOT="/api/promotion/common/"
ADS_ROOT="/api/platform/shopee/ads/ads/"
ITEM_FIELDS=tuple("platformItemId title status itemStatus purchaseLimit originalPrice promotionPrice inputPromotionPrice stock campaignStock isEnable".split())
SKU_FIELDS=tuple("platformSkuId skuName skuSubName enable isEnable originalPrice promotionPrice inputPromotionPrice stock campaignStock status".split())
PERF_FIELDS=tuple("date currency impression clicks ctr broadOrder broadOrderAmount broadGmv expense broadRoi broadCir cr cpc directOrder directOrderAmount directGmv directRoi directCir directCr cpdc broadGmvCurrency expenseCurrency".split())

def get(b,c,path,params):
    return checked(request_json(b,c,"GET",path+"?"+urlencode(params),None))

def scoped(raw,store_id,field,rid):
    if not isinstance(raw,dict) or str(raw.get("shopId"))!=store_id or str(raw.get(field))!=rid:
        raise BrokerError("Identitas detail Shopee tidak cocok")

def items(raw,group,secrets):
    output=[]
    for r in rows(raw,group):
        item=string_ids(project(r,ITEM_FIELDS,secrets),("platformItemId",))
        if not item.get("platformItemId"):
            raise BrokerError("Identitas produk promosi tidak cocok")
        skus=[string_ids(project(s,SKU_FIELDS,secrets),("platformSkuId",)) for s in rows(r,"skus")] if r.get("skus") is not None else []
        if any(not s.get("platformSkuId") for s in skus) or len({s["platformSkuId"] for s in skus})!=len(skus):
            raise BrokerError("Identitas variasi promosi tidak cocok")
        output.append({**item,"skus":skus})
    if len({r["platformItemId"] for r in output})!=len(output):
        raise BrokerError("Produk promosi duplikat")
    return output

def detail(b,c,name,a):
    secrets=[v["value"] for v in c]
    if name==DISCOUNT:
        row=one(marketing_operations.listing(b,c,SimpleNamespace(kind="shopee_discount",store_id=a.store_id,page=a.page,page_size=20))["rows"],"promotionId",a.record_id)
        raw=get(b,c,DISCOUNT_ROOT+"getPromotionInfo",{"promotionId":a.record_id}).get("promotion")
        scoped(raw,a.store_id,"promotionId",a.record_id)
        if raw.get("site")!="ID" or raw.get("name")!=row.get("name"):
            raise BrokerError("Detail diskon bukan toko Indonesia terverifikasi")
        data=items(get(b,c,DISCOUNT_ROOT+"getAllPromotionItems",{"promotionId":a.record_id}),"promotionItems",secrets)
        header=string_ids(project(raw,marketing_operations.FIELDS,secrets),("shopId","promotionId","platformPromotionId"))
        return {"promotion":header,"items":data,"snapshot_sha256":fingerprint({"promotion":header,"items":data})}
    if product_lifecycle.shop(b,c,SimpleNamespace(platform="shopee",store_id=a.store_id)).get("site")!="ID":
        raise Denied("Hanya toko Shopee Indonesia terverifikasi")
    key="shopee_flash_sales" if name==FLASH else "shopee_ad_campaigns"
    idfield="flashSaleId" if name==FLASH else "platformCampaignId"
    row=one(xhr(b,c,key,{"page":a.page,"page_size":20},[a.store_id])["rows"],idfield,a.record_id)
    if row.get("shopId")!=a.store_id:
        raise Denied("Toko kampanye tidak sesuai")
    if name==FLASH:
        response=get(b,c,FLASH_ROOT+"get_flash_sale",{"flashSaleId":a.record_id})
        raw=response.get("flashSale")
        scoped(raw,a.store_id,idfield,a.record_id)
        header=string_ids(project(raw,tuple("shopId shopeeFlashSaleId flashSaleId platformFlashSaleId timeslotId startTime endTime gmtStartTime gmtEndTime runStatus status itemCount enableItemCount isEnabled".split()),secrets),("shopId","shopeeFlashSaleId","flashSaleId","platformFlashSaleId","timeslotId"))
        data=items(response,"items",secrets)
        return {"flash_sale":header,"items":data,"snapshot_sha256":fingerprint({"flash_sale":header,"items":data})}
    try:
        start=date.fromisoformat(a.date_from)
        end=date.fromisoformat(a.date_to)
    except ValueError:
        raise Denied("Tanggal iklan tidak valid") from None
    today=datetime.now(ZoneInfo("Asia/Jakarta")).date()
    if end>today or start<today-timedelta(days=180) or not 0<=(end-start).days<31:
        raise Denied("Rentang iklan maksimal 31 hari dalam 180 hari terakhir")
    response=checked(request_json(b,c,"POST",ADS_ROOT+"getProductCampaignDailyPerformanceStatDetail",{"platformCampaignId":a.record_id,"shopId":a.store_id,"startDate":a.date_from,"endDate":a.date_to}))
    raw=response.get("productCampaign")
    scoped(raw,a.store_id,idfield,a.record_id)
    currency=raw.get("currency")
    if currency!="IDR":
        raise BrokerError("Mata uang kampanye bukan IDR")
    header=string_ids(project(raw,tuple("shopId platformCampaignId shopeeAdsProductCampaignId adName currency biddingMethod campaignPlacement showCampaignStatus campaignStatus campaignBudget gmtStartTime gmtEndTime".split()),secrets),("shopId","platformCampaignId","shopeeAdsProductCampaignId"))
    totals=project(response.get("dailyPerformanceStatInfo"),PERF_FIELDS,secrets)
    daily=[project(r,PERF_FIELDS,secrets) for r in rows(response,"dailyPerformanceList")]
    if any(not isinstance(r.get("date"),str) or not a.date_from<=r["date"]<=a.date_to or r.get("currency") not in (None,"IDR") for r in daily) or len({r["date"] for r in daily})!=len(daily) or totals.get("currency") not in (None,"IDR"):
        raise BrokerError("Tanggal atau mata uang statistik iklan tidak cocok")
    return {"campaign":header,"totals":totals,"daily":daily,"currency":currency,"date_from":a.date_from,"date_to":a.date_to}
