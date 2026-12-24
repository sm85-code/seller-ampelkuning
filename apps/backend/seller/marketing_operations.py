"""Shop-scoped native campaign lists and explicit lifecycle controls."""
from types import SimpleNamespace
from urllib.parse import urlencode
from seller.easyboss import Denied,BrokerError
from seller.mcp_read import request_json,rows,project,string_ids,page_info
from seller.product_lifecycle import shop
from seller.promotion_details import checked
from seller.retail_shelf_actions import fingerprint,one

READ="easyboss_native_marketing_campaigns"
ACTIONS={"marketing_campaign_change"}
SH="/api/platform/shopee/marketing/"
SPECS={
 "shopee_discount":("shopee","GET","/api/promotion/common/searchPromotionList","promotionList","promotionId","total","shopId",{"promotionActiveStatus":"","keywordType":"title","keywordContentRp":"ss"},"page","activeStatus","uncoming","/api/promotion/common/","endPromotion","deletePromotion","promotionIds"),
 "shopee_addon":("shopee","GET",SH+"add_on_deal/searchAddOnDealList","addOnDealList","shopeeAddOnDealId","total","shopIds[]",{"addOnDealActiveStatus":""},"pageNo","activeStatus","upcoming",SH+"add_on_deal/","batchEndAddOnDeal","batchDelAddOnDeal","shopeeAddOnDealIds"),
 "shopee_bundle":("shopee","POST",SH+"bundle_deal/searchBundleDealList","bundleDealList","shopeeBundleDealId","total","shopIds",{"bundleDealActiveStatus":"","keywordType":"itemTitle","keywordContentRp":"ss","sortType":"desc","sortField":"gmtCreate"},"pageNo","activeStatus","upcoming",SH+"bundle_deal/","batchEndBundleDeal","batchDelBundleDeal","shopeeBundleDealIds"),
 "shopee_top_picks":("shopee","POST",SH+"top_picks/searchTopPicksList","topPicksList","topPicksId","topPicksTotal","shopIds",{"isActivated":"","topPicksName":""},"pageNo","isActivated","0",SH+"top_picks/","toggleTopPicksActivated","deleteTopPicksBatch","topPicksList"),
 "lazada_voucher":("lazada","POST","/api/platform/lazada/item/voucher/searchVoucherList","voucherList","lazadaVoucherId","total","shopIds",{"status":"ALL","voucherName":"","voucherDiscountType":""},"page","status","NOT_START","/api/platform/lazada/item/voucher/","updateVoucherActiveStatus","","")
}
FIELDS=tuple("shopId site name promotionId shopeeAddOnDealId shopeeBundleDealId topPicksId lazadaVoucherId platformPromotionId platformAddOnDealId platformBundleDealId platformVoucherId activeStatus status isActivated isAutoTopPicks addOnDealName topPicksName voucherName voucherType voucherDiscountType criteriaOverMoney offeringMoneyValueOff offeringPercentageDiscountOff limit issued orderUsedBudget gmtLocalStart gmtLocalEnd gmtLocalPeriodStartTime gmtLocalPeriodEndTime gmtModified".split())

def listing(b,c,a):
    platform,method,path,group,idkey,totalkey,shopkey,filters,pagekey,*_=SPECS[a.kind]
    if shop(b,c,SimpleNamespace(platform=platform,store_id=a.store_id)).get("site")!="ID":
        raise Denied("Hanya toko Indonesia aktif")
    params={**filters,pagekey:a.page,"pageSize":20,shopkey:a.store_id if shopkey=="shopId" else [a.store_id]}
    raw=checked(request_json(b,c,method,path+"?"+urlencode(params,doseq=True) if method=="GET" else path,None if method=="GET" else params))
    items=[]
    for item in rows(raw,group):
        if str(item.get("shopId"))!=a.store_id or not item.get(idkey):
            raise BrokerError("Identitas kampanye tidak cocok")
        items.append(string_ids(project(item,FIELDS,[x["value"] for x in c]),tuple(k for k in FIELDS if k.endswith("Id"))))
    total=raw.get(totalkey)
    if type(total) is not int or total<0 or len(items)!=min(20,max(0,total-(a.page-1)*20)) or len({r[idkey] for r in items})!=len(items):
        raise BrokerError("Pagination kampanye berubah")
    return {"kind":a.kind,"rows":items,"total":total,**page_info(total,a)}

def plan(b,c,action,a):
    _,_,_,_,idkey,_,_,_,_,statuskey,upcoming,root,stop,delete,ids=SPECS[a.kind]
    row=one(listing(b,c,a)["rows"],idkey,a.record_id)
    if not a.acknowledge_promotion:
        raise Denied("Perubahan promosi nyata perlu persetujuan eksplisit")
    state=str(row.get(statuskey))
    if a.kind=="lazada_voucher":
        if a.operation!="stop" or state not in ("NOT_START","ONGOING"):
            raise Denied("Hanya voucher Lazada mendatang/aktif yang dapat dihentikan")
        fields={idkey:a.record_id,"isActiveStatus":0}
    elif a.kind=="shopee_top_picks":
        if a.operation=="stop" and state=="1":
            fields={idkey:a.record_id,"shopId":a.store_id,"isActivated":"0"}
        elif a.operation=="delete" and state=="0":
            fields={ids:[{idkey:a.record_id,"shopId":a.store_id}]}
        else:
            raise Denied("Top Picks harus aktif untuk dihentikan atau nonaktif untuk dihapus")
    else:
        if not ((a.operation=="stop" and state=="ongoing") or (a.operation=="delete" and state==upcoming)):
            raise Denied("Hanya kampanye aktif untuk dihentikan atau mendatang untuk dihapus")
        fields={ids:[a.record_id]}
    return root+(stop if a.operation=="stop" else delete),fields,{"campaign":row,"snapshot_sha256":fingerprint(row),"operation":a.operation}

def check_response(response):
    if response.get("failCount",0)!=0 or response.get("successCount",1)!=1:
        raise BrokerError("Hasil perubahan kampanye belum terverifikasi")
