"""Bounded, allowlisted display projections of the verified EasyBoss read contracts.

Never project cookies, account secrets, unreviewed links, internal raw blobs or
buyer contact data into MCP list/detail results. The authenticated dashboard
order-detail endpoint may request recipient fields after its existing scope check.
"""
import re
from seller.mcp_read import project, safe_value, string_ids

ITEM_FIELDS = ("opOrderItemId","platformItemId","platformSkuId","platformOuterSkuId","title",
               "skuSubName","quantity","itemQuantity","originalPrice","discountedPrice",
               "picUrl","picUrlThumb","weight","trackingCode","shipmentProvider","isRefund",
               "warehouseName")
AMOUNT_FIELDS = ("actualShippingCost","escrowAmount","payAmount","estimatedShippingFee",
                 "refundAmount","discountAmount","discountedAmount","buyerPaidShippingFee",
                 "productAmount","orderAmount","commissionFee")
INCOME_FIELDS = ("totalAmount","coin","voucher","voucherSeller","sellerRebate","actualShippingCost",
                 "buyerPaidShippingFee","shippingFeeRebate","commissionFee","sellerTransactionFee",
                 "serviceFee","sellerCoinCashBack","finalShippingFee","sellerReturnRefundAmount",
                 "buyerTotalAmount","insurancePremium","buyerServiceFee","sellerOrderProcessingFee",
                 "sellerDiscount","platformDiscount","affiliateCommission","platformCommission",
                 "paymentFee","salesFee","flatFee","vat","settlementAmount","hasSettleAmount",
                 "shippingFee","actualProductPaidPrice","discountAmount","escrowAmount")
RECIPIENT_FIELDS = ("name","phone","fullAddress","countryName","state","city","district","town","zipcode")

def media_url(value,secrets):
    v=safe_value(value,secrets,4096)
    return v if isinstance(v,str) and re.fullmatch(r"https://[^\s/@?#]+(?:/[^\s]*)?",v) else None

def masked_name(value,secrets):
    v=safe_value(value,secrets)
    if not isinstance(v,str) or not v.strip():
        return None
    return v if "*" in v else v[0]+"***"

def order_phase(item):
    source=str(item.get("platformOrderStatus") or "").lower()
    package=str(item.get("platformPackageStatus") or "").lower()
    base=item["order_status"]
    platform=item.get("platform")
    if base in ("return","unpaid","hold"):
        return base
    if base=="cancelled":
        return "cancel_requested" if source=="in_cancel" else base
    if str(item.get("isOnHoldOrder")).lower() in ("true","1"):
        return "hold"
    if platform=="lazada":
        native=package or source
        return {"packed":"packed","ready_to_ship":"ready_to_ship","delivered":"delivered"}.get(native,base)
    if platform=="shopee" and source=="processed":
        return "to_process_easyboss" if base=="to_process" else "awaiting_collection"
    if platform=="tiktok":
        return {"awaiting_collection":"awaiting_collection","partially_shipping":"partially_shipping",
                "delivered":"completed" if base=="completed" else "delivered"}.get(source,base)
    if source=="to_confirm_receive":
        return "awaiting_receipt"
    return base

def enrich_order(item,raw,secrets,*,detail=False,recipient=False):
    info=raw["orderInfo"]
    from seller.order_actions import label_allowed
    item["order_phase"]=order_phase(item)
    item["labelAvailable"]=bool(label_allowed(raw,info))
    item["buyerDisplay"]=masked_name(info.get("buyerUsername"),secrets)
    address=raw.get("consigneeInfo")
    if isinstance(address,dict):
        item.update(project(address,("city","state","district"),secrets))
        if detail and recipient:
            item["recipient"]=project(address,RECIPIENT_FIELDS,secrets)
    values=raw.get("items")
    if isinstance(values,dict):
        item["items"]=[string_ids(project(v,ITEM_FIELDS,secrets),
                       ("opOrderItemId","platformItemId","platformSkuId","platformOuterSkuId"))
                       for v in values.values() if isinstance(v,dict)]
        for line in item["items"]:
            line["picUrl"]=media_url(line.get("picUrl") or line.get("picUrlThumb"),secrets)
            line.pop("picUrlThumb",None)
    # Shopee income is reported by EasyBoss, not calculated from order gross.
    # Require matching order/package/income amounts for an unsplit IDR order.
    if info.get("platform")=="shopee" and info.get("currency")=="IDR" and raw.get("isSplit")==0:
        amounts=raw.get("orderPackageAmountDetail")
        if isinstance(amounts,dict) and isinstance(amounts.get("incomeDetail"),dict):
            from decimal import Decimal, InvalidOperation
            sources=[safe_value(info.get("escrowAmount"),secrets),safe_value(amounts.get("escrowAmount"),secrets),
                     safe_value(amounts["incomeDetail"].get("escrowAmount"),secrets)]
            try:
                values=[Decimal(str(v)) for v in sources]
                if all(v.is_finite() and v>=0 for v in values) and len(set(values))==1:
                    item["shopeeNetIncome"]=str(values[0])
                    item["shopeeIncomeSettled"]=bool(info.get("gmtSettlement"))
            except InvalidOperation:
                pass
    if detail:
        amounts=raw.get("orderPackageAmountDetail")
        if isinstance(amounts,dict):
            item["amountDetail"]=project(amounts,AMOUNT_FIELDS,secrets)
            income=amounts.get("incomeDetail")
            if isinstance(income,dict):
                item["incomeDetail"]=project(income,INCOME_FIELDS,secrets)
    if raw.get("gmtLastDelivery"):
        item["gmtLastDelivery"]=safe_value(raw["gmtLastDelivery"],secrets)
    string_ids(item,("opOrderPackageId","shopId","platformOrderSn","platformPackageId"))

def enrich_product(item,raw,secrets):
    item["picUrl"]=media_url(raw.get("picUrl"),secrets)
    shop=raw.get("shopInfo")
    if isinstance(shop,dict) and str(shop.get("shopId"))==str(raw.get("shopId")):
        item.update(project(shop,("platformShopName","shopName","shopNick"),secrets))
    for sku in item.get("skus") or []:
        sku["picUrl"]=media_url(sku.get("picUrl"),secrets)

# Explicit product detail keys observed across Shopee, TikTok and Lazada.
# Nested product attribute/variation names are accepted only within the three
# reviewed Lazada dynamic maps. They are never interpreted as executable input.
DETAIL_FIELDS=set("""
platformItemId productId shopId categoryId cid itemName productName title description descriptionEn
descriptionType notes shortNotes shortDescriptionEn nameEn itemSku packageContent packageContentsEn
itemStatus productStatus platformStatus status hasModel salePropType currency site createTime updateTime
imageUrls imgUrls images imageUrl picUrl colorThumbnail video videoInfo productVideo videoId fileUrl
weight dimension packageWeight packageWeightUnit packageDimensionUnit packageLength packageWidth packageHeight
attributeList attributeId attributeName attributeValueList attributeValues valueId valueName customValue valueUnit
productAttributes categoryList localDisplayName parentId id isLeaf brand brandId brandName
logisticList logisticId logisticName enabled isFree estimatedShippingFee sizeId deliveryServices deliveryServiceId deliveryOptionName deliveryOptionIds
preOrder isPreOrder daysToShip preorderEnable preorderDays preOrderType wholesaleList condition
sizeChart sizeChartId sizeChartInfo sizeChartObj sizeChartType itemDangerous
modelList modelId modelSku modelStatus tierIndexList stockInfo currentStock normalStock reservedStock sellerStock
priceInfo currentPrice originalPrice inflatedPriceOfCurrentPrice inflatedPriceOfOriginalPrice price salePrice
standardiseTierVariation variationId variationName variationGroupId variationOptionList variationOptionId
variationOptionName imageId skuMap skus platformSkuId skuName skuSubName sellerSku outerSkuId
stockInfos warehouseId warehouseCode warehouseType availableStock stock quantity sellableQuantity
totalQuantity occupyQuantity withholdQuantity multiWarehouseInventories channelInventories
salesAttributes identifierCode identifierCodeType productIdentifierCode externalSkuId
isCodOpen isPreOwned isNotForSale isRequiredIdentifierCode isUseProductIdentifierCode
subAttributeValueMap saleAttributeConfigList saleAttributeValueMap name customize hasImage
warrantyType warranty warrantyProduct dangers taxClass specialPrice specialFromDate specialToDate itemNum
gtinCode itemWithoutGtin certificationInfoList productCertifications
extraInfo sale views likes ratingStar commentCount qualityLevel qualityLevelTitle issueSuggestionList
itemDiagnosisInfo productContentScoreData productTitle score total items label group key latest
sourceOriginPrice sourceOriginSalePrice sourceClaimOriginPrice sourceOriginCurrency
productTags sellingFormat shippingInsuranceRequirement subscribeInfo subscribeStatus supportSubscribe
discountLevel subscribePromotionConfig priceIncludeVat audit notSubmittedReasons preApprovedReasons qcReasons
""".split())
DYNAMIC_FIELDS={"subAttributeValueMap","saleAttributeValueMap","skuMap"}
IMAGE_FIELDS={"imageUrls","imgUrls","images","imageUrl","picUrl","colorThumbnail"}
LONG_FIELDS={"description","descriptionEn","notes","shortNotes","shortDescriptionEn"}
SECRET_KEY=re.compile(r"password|passwd|cookie|token|secret|authorization|api[_-]?key",re.I)

def product_detail_fields(value,secrets,*,depth=0,dynamic=False,field=""):
    if depth>8:
        return None
    if isinstance(value,list):
        return [product_detail_fields(v,secrets,depth=depth+1,dynamic=dynamic,field=field) for v in value[:1000]]
    if isinstance(value,dict):
        result={}
        for key,v in list(value.items())[:1000]:
            if not isinstance(key,str) or SECRET_KEY.search(key) or safe_value(key,secrets) is None:
                continue
            if dynamic or key in DETAIL_FIELDS:
                result[key]=product_detail_fields(v,secrets,depth=depth+1,
                    dynamic=key in DYNAMIC_FIELDS or (dynamic and key not in DETAIL_FIELDS),field=key)
        return result
    if field in IMAGE_FIELDS:
        return media_url(value,secrets)
    value=safe_value(value,secrets,65536 if field in LONG_FIELDS else 512)
    if type(value) is int and (field.lower().endswith("id") or field in ("cid","id")):
        return str(value)
    return value
