"""Bounded domestic IDR template form from the native Shopee UI."""
import json
from math import isfinite
from seller.easyboss import BrokerError, Denied
from seller.mcp_read import request_json, xhr, project, rows
from seller.retail_shelf_actions import fingerprint, one

ROOT="/api/platform/shopee/move/price_template/"
READ="easyboss_native_calculate_shopee_price_template"


def checked(raw):
    if raw.get("result") not in (True,"success") or raw.get("errors"):
        raise BrokerError("EasyBoss menolak operasi template harga")
    return raw


def fields(s):
    if sum((s.platform_charge_percent,s.payment_charge_percent,s.activity_charge_percent,s.withdraw_charge_percent,s.wastage_charge_percent))>=100:
        raise Denied("Total persentase biaya harus kurang dari 100 persen")
    return {"name":s.name,"site":"ID","currency":"IDR","displayWeightUnit":"KG",
        "platformChargePercent":s.platform_charge_percent,"wastageChargePercent":s.wastage_charge_percent,
        "paymentChargePercent":s.payment_charge_percent,"activityChargePercent":s.activity_charge_percent,
        "withdrawChargePercent":s.withdraw_charge_percent,"otherChargeAmount":s.other_charge_amount,
        "isFreeShip":"1" if s.shipping_cost else "0","logisticsComputeType":"fixed" if s.shipping_cost else "weight",
        "logisticsFirstWeightCharge":"","logisticsFirstWeightInterval":"","logisticsContinuedWeightCharge":"",
        "logisticsContinuedWeightInterval":"","logisticsFixedCharge":s.shipping_cost if s.shipping_cost else "",
        "weightRefType":"sku","profitType":"fixedProfit","profitPercent":"","fixedProfitAmount":s.fixed_profit_amount,
        "discountPercent":s.discount_percent,"priceProcessDecimalType":"round","priceTail":"","affiliateChargePercent":"0",
        "lightCargo":"","smart":"","lightCargoType":"all","lightCargoCoefficient":6000,"lightCargoUnitCharge":""}


def verify_site(broker,cookies):
    account=checked(request_json(broker,cookies,"GET","/api/auth/account/getAccountInfo",None))
    if not isinstance(account.get("extConfig"),dict) or account["extConfig"].get("currency")!="IDR":
        raise Denied("Mata uang akun bukan IDR")
    shops=checked(request_json(broker,cookies,"POST","/api/auth/shop/getShopList",{"platform":"shopee","pageNo":1,"pageSize":1000}))
    data=rows(shops,"shopList")
    if type(shops.get("total")) is not int or shops["total"]!=len(data) or not any(r.get("platform")=="shopee" and r.get("site")=="ID" and r.get("currency") in (None,"IDR") and r.get("status")=="normal" and r.get("authStatus")=="valid" and r.get("platformStatus")=="normal" and r.get("isCb")=="0" and r.get("isCnsc")=="0" and r.get("isSip") in (None,"0") for r in data):
        raise Denied("Site Shopee Indonesia domestik aktif belum terverifikasi")


def calculate(broker,cookies,args):
    verify_site(broker,cookies)
    form=fields(args.settings)
    raw=checked(request_json(broker,cookies,"POST",ROOT+"calculatePrice",{
        "price":args.cost,"weight":args.weight_kg,"currency":"IDR","displayWeightUnit":"KG",
        "length":args.length_cm,"width":args.width_cm,"height":args.height_cm,
        "priceTemplateInfo":json.dumps(form,separators=(",",":"),ensure_ascii=False)}))
    value=project(raw,("price","promotionPrice","profit","logisticsChargeAmount","platformChargeAmount","paymentChargeAmount","activityChargeAmount","withdrawChargeAmount","otherChargeAmount","siteCurrency"),[c["value"] for c in cookies])
    if value.get("siteCurrency")!="IDR" or any(type(value.get(k)) not in (int,float) or not isfinite(value[k]) for k in ("price","promotionPrice","profit")):
        raise BrokerError("Hasil kalkulator harga native tidak lengkap")
    return {"calculation":value,"currency":"IDR","marketplace_modified":False}


def plan(broker,cookies,action,args):
    if not args.acknowledge_template:
        raise Denied("Persetujuan penyimpanan template diperlukan")
    verify_site(broker,cookies)
    form=fields(args.settings)
    if action=="price_template_create":
        # Read-only calculation validates the same complete form before a save.
        preview=calculate(broker,cookies,args)
        return ROOT+"addPriceTemplate",{**form,"priceTemplateId":""},{"calculation":preview,"template_only":True}
    row=one(xhr(broker,cookies,"price_templates_shopee",{"page":args.page})["rows"],"priceTemplateId",args.record_id)
    old=checked(request_json(broker,cookies,"POST",ROOT+"getPriceTemplate",{"priceTemplateId":args.record_id})).get("priceTemplateInfo")
    if not isinstance(old,dict) or old.get("site")!="ID" or old.get("currency")!="IDR" or str(old.get("priceTemplateId"))!=args.record_id or not set(form)<=set(old):
        raise Denied("Konfigurasi lama template tidak lengkap atau bukan IDR Indonesia")
    # Preserve existing complex configurations by refusing them; only full explicit
    # replacement of the supported fixed-profit / fixed-or-no-shipping form.
    if old.get("profitType")!="fixedProfit" or old.get("logisticsComputeType") not in ("weight","fixed") or (str(old.get("isFreeShip"))=="1" and old.get("logisticsComputeType")!="fixed"):
        raise Denied("Template kompleks tidak dapat diganti oleh form terbatas")
    preview=calculate(broker,cookies,args)
    return ROOT+"updatePriceTemplate",{**form,"priceTemplateId":args.record_id},{"record":row,"previous_sha256":fingerprint(old),"calculation":preview,"template_only":True}
