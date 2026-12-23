"""Exact read contracts from authenticated EasyBoss UI, 24 Dec 2026 WIB.

No sync/activation or mutation endpoints. Empty lists use bounded UI field projections;
unverified nested data is deliberately omitted.
"""
from dataclasses import dataclass
from seller.easyboss import BrokerError, Denied

@dataclass(frozen=True)
class Read:
    method: str
    path: str
    group: str
    mode: str
    fields: tuple
    description: str
    params: tuple = ()
    platform: str = ""
    shop_filter: str = ""
    total_key: str = "total"
    row_platform: str = ""

def page(method,path,group,fields,description,params=(),platform="",shop_filter="",total_key="total"):
    return Read(method,path,group,"page",tuple(fields.split()),description,params,platform,shop_filter,total_key)

def simple(method,path,group,mode,fields,description,params=(),platform=""):
    return Read(method,path,group,mode,tuple(fields.split()),description,params,platform)

SH="/api/platform/shopee"
TT="/api/platform/tiktok"
CB="/api/move/common_collect_box"
PIC="/api/picture/picture"
PROMOTION="tiktokPromotionId shopId platformPromotionId title promotionType productType status beginTime endTime effectiveItemCount effectiveSkuCount addFailItemCount addFailSkuCount platformCreateTime platformUpdateTime gmtCreate gmtModified localBeginTime localEndTime"
DEAL_COUNTS="allCount ongoingCount upcomingCount expiredCount"

PRODUCT_READS={
    "flash_sales_shopee": page("POST",SH+"/marketing/flash_sale/search","flashSaleList",
        "shopeeFlashSaleId flashSaleId platformFlashSaleId shopId timeslotId startTime endTime gmtStartTime gmtEndTime gmtLocalStartTime gmtLocalEndTime itemCount enableItemCount remindmeCount clickCount status gmtLastRsync gmtCreate gmtModified shopName failItemCount isEnabled runStatus isEnableAutoExtension",
        "Daftar flash sale Shopee; tidak memicu sinkron",(("filter[runStatus]",""),("filter[keywordType]","title"),("filter[keywordContentRp]","ss")),"shopee","filter[shopIds]"),
    "watermark_groups": simple("POST","/api/watermark/watermark/getWatermarkGroupList","group","list",
        "watermarkGroupId name parentId level watermarkTotal","Daftar grup watermark tingkat teratas"),
    "ad_campaigns_shopee": page("POST",SH+"/ads/ads/searchProductCampaignList","promotionList",
        "shopeeAdsProductCampaignId shopId platformCampaignId adType region biddingMethod campaignPlacement adName campaignStatus startTime endTime gmtStartTime gmtEndTime gmtLocalStartTime gmtLocalEndTime campaignBudget impression clicks ctr expense broadGmv broadOrder broadOrderAmount broadRoi broadCir cr cpc directOrder directOrderAmount directGmv directRoi directCir directCr cpdc gmtLastRsyncDailyPerformance currency showCampaignStatus",
        "Daftar kampanye iklan produk Shopee dengan metrik yang tersedia; tidak sinkron atau mengubah iklan",(("campaignStatus",""),),"shopee","shopIds"),
    "ad_campaign_counts_shopee": Read("POST",SH+"/ads/ads/getProductCampaignStatusCntMap","productCampaignStateCntMap","counts",
        tuple("paused scheduled ongoing ended".split()),"Jumlah kampanye iklan produk Shopee per status",(("campaignStatus",""),),"shopee","shopIds"),
    "flash_sale_counts_shopee": Read("POST",SH+"/marketing/flash_sale/state_run_status","runStatusAndCountMap","counts",
        tuple("upcoming ongoing expired".split()),"Jumlah flash sale Shopee pada toko terverifikasi",(("keywordType","title"),("keywordContentRp","ss")),"shopee","shopIds"),
    "flash_sale_extension_shopee": simple("GET",SH+"/marketing/flash_sale/get_auto_extension","autoExtension","settings",
        "isEnable selectType","Status auto-extension flash sale Shopee; tidak mengaktifkan"),
    "scrape_form_options": simple("GET",CB+"/getCollectBoxCollectSettingForm","","options",
        "skipCollected skipCollectedType skipOffSale skipPostFee skipHasBrandName skipZeroStockSku skipPreSale","Opsi form scrape, bukan pengaturan yang tersimpan"),
    "scrape_templates": simple("GET",CB+"/getCollectBoxCollectSettingTemplateList","collectBoxCollectSettingList","list",
        "collectBoxCollectSettingId templateName templatePermission templateType","Daftar template scrape"),
    "claim_templates_shopee": simple("GET",CB+"/getCollectBoxClaimSettingTemplateList","collectBoxClaimSettingList","list",
        "collectBoxClaimSettingId templateName templatePermission templateType","Daftar template upload Shopee",(("platform","shopee"),)),
    "product_templates_shopee": page("GET",SH+"/item/item_template/searchTemplateList","itemTemplateList",
        "itemTemplateId name site gmtCreate gmtModified templatePermission","Daftar template produk Shopee",(("name",""),("templatePermission",""))),
    "product_copy_groups_shopee": simple("GET",SH+"/item/item/getCollectBoxGroupTree","groupTree","list",
        "collectBoxGroupId name parentId level itemTotal","Grup koleksi untuk salin produk Shopee; proyeksi tingkat teratas"),
    "product_copy_task_counts_shopee": simple("POST",SH+"/item/item_move/getItemMoveTaskProgressInfo","itemMoveTaskIds","tasks",
        "","Jumlah task penyalinan Shopee; tidak memulai task",(("originPlatform","shopee"),)),
    "price_templates_shopee": page("POST",SH+"/move/price_template/getPriceTemplateList","priceTemplateList",
        "priceTemplateId name siteName gmtCreate gmtModified","Daftar template harga Shopee",(("sortType",""),)),
    "picture_categories": simple("GET",PIC+"/getAppPictureCategoryList","category","list",
        "appPictureCategoryId name parentId level isSystem","Daftar kategori gambar tingkat teratas"),
    "picture_system_list": page("POST",PIC+"/searchPictures","pictures","appPictureId width height size",
        "Daftar gambar useType system; tanpa URL",(("useType","system"),)),
    "product_linkage_platform_counts": simple("GET","/api/item/item_info_united/getItemUnitedGroupPlatformAndShopListMap","platformAndShopListMap","mapcounts",
        "","Jumlah toko per platform pada pilihan tautan informasi produk"),
    "shop_category_rules_shopee": page("POST",SH+"/item/shop_category/searchShopCategoryRuleList","shopCategoryRuleList",
        "shopeeShopCategoryRuleId ruleName site isValid","Daftar aturan kategori Shopee"),
    "shop_categories_shopee": page("POST",SH+"/item/shop_category/searchShopCategoryList","shopCategoryList",
        "shopeeShopCategoryId shopId platformShopCategoryId sortWeight name status type gmtCreate gmtModified site platformShopName itemCount isAutoClassify",
        "Kategori satu toko Shopee terverifikasi",platform="shopee",shop_filter="shopId"),
    "unsalable_task_shopee": simple("POST",SH+"/item/unsalable/getLastUnsalableTask","task","presence",
        "","Keberadaan task analisis produk tidak laku terakhir; bukan daftar hasil"),
    "boost_config_shopee": simple("GET",SH+"/marketing/boost_item/getAccountBoostConfig","boostItemConfig","settings",
        "toggle itemRangeType createDaysValue sellCntValue sellCntOp gmtCreate gmtModified","Konfigurasi boost Shopee; baca saja"),
    "boost_shops_shopee": page("GET",SH+"/marketing/boost_item/getBoostShopList","boostShopList",
        "shopId shopName boostItemNum toggle parseStatus isCnsc isDirectShop","Daftar toko dan status boost Shopee",platform="shopee"),
    "top_picks_shopee": page("POST",SH+"/marketing/top_picks/searchTopPicksList","topPicksList",
        "topPicksId shopId topPicksName isActivated","Daftar Top Picks Shopee",(("isActivated",""),("topPicksName","")),"shopee","shopIds","topPicksTotal"),
    "vouchers_shopee": page("POST",SH+"/marketing/voucher/searchVoucherList","voucherList",
        "shopeeVoucherId platformVoucherId voucherName voucherType discountAmount percentage rewardType site",
        "Daftar voucher Shopee",(("voucherName",""),("voucherType",""),("voucherActiveStatus",""))),
    "add_on_deals_shopee": page("GET",SH+"/marketing/add_on_deal/searchAddOnDealList","addOnDealList",
        "shopeeAddOnDealId platformAddOnDealId shopId addOnDealName promotionType status shopName","Daftar add-on deal Shopee",
        (("addOnDealActiveStatus",""),),"shopee","shopIds[]"),
    "add_on_counts_shopee": Read("GET",SH+"/marketing/add_on_deal/getAddOnDealCount","","counts",tuple(DEAL_COUNTS.split()),
        "Jumlah add-on deal Shopee",(("addOnDealActiveStatus",""),),"shopee","shopIds[]"),
    "bundle_deals_shopee": page("POST",SH+"/marketing/bundle_deal/searchBundleDealList","bundleDealList",
        "shopeeBundleDealId platformBundleDealId shopId status","Daftar bundle deal Shopee",
        (("bundleDealActiveStatus",""),("keywordType","itemTitle"),("keywordContentRp","ss"),("sortType","desc"),("sortField","gmtCreate")),"shopee","shopIds"),
    "bundle_counts_shopee": Read("GET",SH+"/marketing/bundle_deal/getBundleDealCount","","counts",tuple(DEAL_COUNTS.split()),
        "Jumlah bundle deal Shopee",(("keywordType","itemTitle"),("keywordContentRp","ss"),("sortType","desc"),("sortField","gmtCreate")),"shopee","shopIds[]"),
    "discounts_tiktok": page("POST",TT+"/item/promotion/searchPromotionList","promotionList",PROMOTION,
        "Daftar promosi pada halaman discount TikTok",(("status",""),),"tiktok","shopIds"),
    "flash_sales_tiktok": page("POST",TT+"/item/promotion/searchPromotionList","promotionList",PROMOTION,
        "Daftar flash sale TikTok",(("status",""),("erpPromotionType","flashSale")),"tiktok","shopIds"),
    "flash_sale_counts_tiktok": simple("POST",TT+"/item/promotion/getPromotionCount","","counts",
        "allCount upcomingCount ongoingCount expiredCount deactivatedCount","Jumlah flash sale TikTok tingkat akun",(("erpPromotionType","flashSale"),)),
    "vouchers_tiktok": page("POST",TT+"/item/coupon/search","tiktokCoupons",
        "tiktokCouponId shopId couponId title displayType status createTime updateTime claimDurationStartTime claimDurationEndTime gmtLocalClaimDurationStart gmtLocalClaimDurationEnd redemptionDurationType redemptionDurationRelativeTime gmtLocalRedemptionDurationStart gmtLocalRedemptionDurationEnd targetBuyerSegment usageLimitsSingleBuyerClaimLimit usageLimitsTotalClaimLimit usageLimitsRedemptionLimit usageStatsClaimedCount usageStatsRedeemedCount discountType discountReductionAmountAmount discountReductionAmountCurrency discountPercentage discountMaxDiscountAmount discountMaxDiscountCurrency thresholdType thresholdMinSpendAmount thresholdMinSpendCurrency productScope creationSource gmtCreate gmtModified",
        "Daftar voucher TikTok; tanpa kode voucher privat",(("status",""),("displayType",""),("title",""),("couponIdKeyword","")),"tiktok"),
    "voucher_counts_tiktok": simple("GET",TT+"/item/coupon/getStatusAndCountMap","statusAndCountMap","counts",
        "NOT_START ONGOING EXPIRED DEACTIVATED all","Jumlah voucher TikTok"),
    "voucher_sync_status_tiktok": simple("GET",TT+"/item/coupon/checkRsyncFinish","","bool",
        "isFinish","Status sinkron voucher TikTok; tidak memulai sinkron"),
}
for platform,biz in (("lazada","voucher"),("shopee","discount"),("shopee","voucher"),("shopee","addOnDeal"),("shopee","bundleDeal"),("tiktok","discount"),("tiktok","flashSale")):
    PRODUCT_READS[f"auto_extension_{platform}_{biz.lower()}"]=simple("GET",
        f"/api/platform/{platform}/item/marketing_auto_extension/getAutoExtensionToggle","","toggle","toggle",
        f"Status auto-extension {platform} {biz}; tidak mengaktifkan",(("bizType",biz),))

# Fixed platform bindings; the account session establishes the authorization scope.
# No authorization URL, credentials, tokens or arbitrary platform are accepted.
OTHER_AUTH_PLATFORMS=("daraz","akulaku","tokopediaTk","tokopedia")
for platform in (*OTHER_AUTH_PLATFORMS,"shopee"):
    PRODUCT_READS[f"store_groups_{platform}"]=Read("GET","/api/auth/account/getShopGroupList","shopGroupList","list",
        tuple("shopGroupId platform groupName gmtCreate gmtModified shopCount".split()),
        f"Daftar grup toko {platform}",(("platform",platform),),row_platform=platform)
for platform in OTHER_AUTH_PLATFORMS:
    PRODUCT_READS[f"authorized_stores_{platform}"]=Read("POST","/api/auth/shop/getShopList","shopList","page",
        tuple("shopId platform platformShopName shopNick site status authStatus platformStatus gmtExpire gmtLastAuth gmtLastRsync sort".split()),
        f"Daftar otorisasi toko {platform}; tanpa data autentikasi",(("platform",platform),("site",""),("keyword",""),("isCnsc",""),("onlyReauthorization","0"),("isAuthInvalid","")),row_platform=platform)

EMPTY_LIVE={"product_templates_shopee","price_templates_shopee","picture_system_list","shop_category_rules_shopee",
            "top_picks_shopee","vouchers_shopee","add_on_deals_shopee","bundle_deals_shopee","flash_sales_tiktok"} | {f"{prefix}_{platform}" for prefix in ("store_groups","authorized_stores") for platform in OTHER_AUTH_PLATFORMS}

def product_payload(key,args,shop_ids=()):
    spec=PRODUCT_READS[key]
    data=dict(spec.params)
    if spec.mode=="page":
        data.update(pageNo=args.page,pageSize=20)
    if spec.shop_filter:
        if not shop_ids:
            raise Denied("Daftar toko terverifikasi kosong")
        data[spec.shop_filter]=args.shop_id if spec.shop_filter=="shopId" else list(shop_ids)
    return data if data or spec.method=="POST" else None

def output_product(key,result,args,secrets):
    from seller.mcp_read import project,rows,string_ids,safe_value,page_info
    spec=PRODUCT_READS[key]
    base={"operation":key}
    if spec.mode=="options":
        options={field:project(result.get(field),("trueValue","falseValue"),secrets) for field in spec.fields}
        if any(set(v)!={"trueValue","falseValue"} or any(type(x) is not str for x in v.values()) for v in options.values()):
            raise BrokerError("Skema opsi berubah")
        return {**base,"options":options}
    if spec.mode in ("settings","counts","toggle","bool"):
        data=project(result.get(spec.group) if spec.group else result,spec.fields,secrets)
        if set(data)!=set(spec.fields) or any(v is None for v in data.values()):
            raise BrokerError("Skema konfigurasi produk berubah")
        if spec.mode=="counts":
            for field,value in data.items():
                if type(value) is str and value.isascii() and value.isdigit() and len(value)<=18:
                    value=int(value)
                if type(value) is not int or value<0:
                    raise BrokerError("Skema jumlah berubah")
                data[field]=value
        elif spec.mode=="bool" and type(data["isFinish"]) is not bool:
            raise BrokerError("Skema status berubah")
        elif spec.mode=="toggle" and type(data["toggle"]) is not str:
            raise BrokerError("Skema toggle berubah")
        return {**base, "values":data}
    if spec.mode=="tasks":
        return {**base,"task_count":len(rows(result,spec.group)),"progress_record_count":len(rows(result,"itemMoveTaskProgressInfoList"))}
    if spec.mode in ("presence","mapcounts"):
        value=result.get(spec.group)
        if not isinstance(value,dict):
            raise BrokerError("Skema objek berubah")
        if spec.mode=="presence":
            return {**base,"task_present":bool(value)}
        counts={}
        for platform,shops in value.items():
            if not platform or safe_value(platform,secrets,40)!=platform or not isinstance(shops,list) or len(shops)>1000:
                raise BrokerError("Skema pilihan platform berubah")
            counts[platform]=len(shops)
        return {**base,"platform_shop_counts":counts}
    items=[]
    for raw in rows(result,spec.group):
        row=string_ids(project(raw,spec.fields,secrets),tuple(k for k in spec.fields if k.endswith("Id")))
        if not isinstance(row.get(spec.fields[0]),str) or not row[spec.fields[0]]:
            raise BrokerError("Identitas produk/pemasaran berubah")
        if spec.row_platform and row.get("platform")!=spec.row_platform:
            raise BrokerError("Identitas platform otorisasi berubah")
        items.append(row)
    if spec.mode=="list":
        return {**base,"rows":items,"total":len(items),"complete":True}
    total=result.get(spec.total_key)
    if type(total) is not int or total<0 or len(items)!=min(20,max(0,total-(args.page-1)*20)):
        raise BrokerError("Skema pagination produk berubah")
    return {**base,"rows":items,"total":total,**page_info(total,args)}

def verified_product_read(broker,cookies,key,args,arguments):
    from seller.mcp_read import xhr
    spec=PRODUCT_READS[key]
    shops=xhr(broker,cookies,"stores",{"platform":spec.platform})
    if not shops["complete"] or any(not row.get("shopId") for row in shops["stores"]):
        raise BrokerError("Daftar toko belum lengkap")
    ids={str(row["shopId"]) for row in shops["stores"]}
    if not ids:
        raise Denied("Tidak ada toko marketplace terverifikasi")
    if spec.shop_filter=="shopId":
        if args.shop_id not in ids:
            raise Denied("Toko tidak terverifikasi pada akun ini")
        ids={args.shop_id}
    value=xhr(broker,cookies,key,arguments,sorted(ids))
    if any(row.get("shopId") not in ids for row in value.get("rows",[])):
        raise BrokerError("Identitas toko produk/pemasaran tidak sesuai")
    return value
