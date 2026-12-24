"""Native manual and retail order creation, never auto-shipped or auto-finished."""
from datetime import datetime
from types import SimpleNamespace
from decimal import Decimal,InvalidOperation
from seller.easyboss import Denied,BrokerError
from seller.mcp_read import request_json,xhr,rows
from seller.operational_followup import checked,warehouse,quantity
from seller.retail_shelf_actions import one,retail_list
from seller.warehouse_followup import no_active_stocktake

ROOT="/api/order/offline_order/"
ACTIONS={"offline_manual_create","offline_retail_create"}
READ="easyboss_native_offline_order_options"

def options(b,c,a):
    stores=xhr(b,c,"offline_order_shops",{"platform":a.order_type})
    wh=xhr(b,c,"warehouse_list",{})["warehouses"]
    currencies=xhr(b,c,"manual_order_currencies",{})["values"]
    if not stores["complete"] or "IDR" not in currencies:
        raise Denied("Pilihan toko atau mata uang belum terverifikasi")
    countries=[]
    if a.order_type=="manual":
        raw=checked(request_json(b,c,"POST",ROOT+"getSupportCountryList",{}))
        countries=[{"area_id":str(r["areaId"]),"name":r["areaNameEn"]} for r in rows(raw,"areas") if r.get("areaNameEn")=="Indonesia"]
        if len(countries)!=1:raise Denied("Negara Indonesia tidak terverifikasi")
    return {"shops":stores["rows"],"warehouses":wh,"currencies":["IDR"],"countries":countries}

def amount(value):
    try:
        n=Decimal(str(value))
        if not n.is_finite() or n<0 or n!=n.to_integral_value() or n>1000000000:
            raise ValueError
        return int(n)
    except (InvalidOperation,ValueError):
        raise Denied("Nilai rupiah belum terverifikasi") from None

def plan(b,c,action,a):
    kind="manual" if action=="offline_manual_create" else "retail"
    if not a.acknowledge_order:
        raise Denied("Pembuatan pesanan nyata memerlukan persetujuan")
    available=options(b,c,SimpleNamespace(order_type=kind))
    shop=one(available["shops"],"shopId",a.store_id)
    if shop.get("platform")!=kind or shop.get("status")!="normal" or shop.get("authStatus")!="valid" or shop.get("platformStatus")!="normal":
        raise Denied("Toko offline tidak aktif")
    wh=warehouse(b,c,a.warehouse_id)
    counts=no_active_stocktake(b,c)
    sku=one(xhr(b,c,"warehouse_goods_single",{"page":a.sku_page,"goods_mode":"all"})["goods"],"goodsSkuId",a.goods_sku_id)
    if sku.get("goodsMode") not in ("single","multi") or sku.get("goodsStatus") not in ("normal","1") or not sku.get("goodsSkuOuterId"):
        raise Denied("SKU aktif belum terverifikasi")
    raw=checked(request_json(b,c,"POST","/api/warehouse/goods/searchGoodsSkuWarehouseList",{"warehouseId":a.warehouse_id,"goodsSkuOuterIds":sku["goodsSkuOuterId"],"goodsSkuOuterIdsRp":"eq"}))
    matches=[r for r in rows(raw,"goodsSkuWarehouseList") if str(r.get("goodsSkuId"))==a.goods_sku_id and str(r.get("warehouseId"))==a.warehouse_id]
    if len(matches)!=1 or a.quantity>quantity(matches[0].get("availableStockNum")):
        raise Denied("Stok gudang untuk pesanan tidak cukup atau belum terverifikasi")
    price=a.unit_price
    if kind=="retail":
        registered=one(retail_list(b,c,SimpleNamespace(page=a.retail_page,page_size=20,registered=True))["rows"],"goodsSkuId",a.goods_sku_id)
        tiers=[t for t in registered["quantitySectionPriceList"] if quantity(t.get("min"))<=a.quantity and (t.get("max") in (None,"") or quantity(t["max"])>=a.quantity)]
        if len(tiers)!=1 or amount(tiers[0].get("price"))!=price:
            raise Denied("Harga retail tidak sesuai tingkat kuantitas terdaftar")
    total=price*a.quantity-a.discount
    if total<0:
        raise Denied("Diskon melebihi nilai barang")
    item={"goodsSkuId":a.goods_sku_id,"goodsSkuOuterId":sku["goodsSkuOuterId"],"goodsName":sku["goodsName"],"quantity":a.quantity,"price":price}
    fields={"shopId":a.store_id,"warehouseId":a.warehouse_id,"currency":"IDR","goodsSkuList":[item],"discountAmount":a.discount,"paymentMethod":a.payment_method,"isAutomatic":"0","printTicket":False,"automaticMoveInShipped":0}
    target={"shop_id":a.store_id,"warehouse_id":a.warehouse_id,"sku":item,"available_stock":quantity(matches[0]["availableStockNum"]),"counts":counts,"auto_ship":False,"auto_finish":False}
    if kind=="manual":
        try: datetime.strptime(a.order_time,"%Y-%m-%d %H:%M:%S")
        except ValueError:raise Denied("Tanggal pesanan tidak valid") from None
        if a.country_area_id!=available["countries"][0]["area_id"]:
            raise Denied("Kode wilayah Indonesia tidak terverifikasi")
        existing=checked(request_json(b,c,"POST","/api/order/package/searchOrderPackageList",{"pageSize":5,"page":1,"appPackageTab":"all","platformOrderSns":a.order_number,"platformOrderSnsRp":"eq","shopId":[a.store_id]}))
        if rows(existing,"packageList") or existing.get("total")!=0:
            raise Denied("Nomor pesanan telah digunakan atau tidak terverifikasi")
        fields.update(platformOrderSn=a.order_number,gmtOrderStart=a.order_time,name=a.recipient_name,consigneePhoneCountryCode="+62",phone=a.phone,areaIds=[a.country_area_id],areaStr="Indonesia",zipcode=a.zipcode,address1=a.address,address=a.address,buyerMessage="",estimatedShippingFee=a.shipping_fee,actualShippingCost=0,warehouseType="self",transferMethod="",transferAccount="",logisticsCompany="",logisticsNo="",buyerSelectLogistics="")
        target["order_total"]=total+a.shipping_fee
        return ROOT+"createManualOrder",fields,target
    if a.pay_amount<total:
        raise Denied("Pembayaran retail kurang")
    fields.update(orderAmount=total,payAmount=a.pay_amount,customerId="",sellerNote="",automaticMoveInFinished="0")
    target["order_total"]=total
    target["change"]=a.pay_amount-total
    return ROOT+"createOfflineRetailOrder",fields,target

def dispatch(b,c,action,path,fields):
    if action=="offline_manual_create":
        response=request_json(b,c,"POST",path,fields,files={"manualWaybillFile":(None,"undefined")})
    else:
        response=request_json(b,c,"POST",path,fields)
    response=checked(response)
    if response.get("errorReason"):
        raise BrokerError("Pesanan memerlukan pemeriksaan native; jangan mengulang tanpa verifikasi")
    return response,{"auto_ship":False,"auto_finish":False}
