"""Typed native Shopee voucher lifecycle, one domestic shop at a time."""
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from urllib.parse import urlencode
from types import SimpleNamespace
from seller.easyboss import Denied,BrokerError
from seller.mcp_read import request_json,project,string_ids
from seller.product_lifecycle import shop
from seller.retail_shelf_actions import fingerprint
from seller.promotion_details import checked

ROOT="/api/platform/shopee/marketing/voucher/"
LIMITS="easyboss_native_shopee_voucher_limits"
DETAIL="easyboss_native_shopee_voucher_detail"
ACTIONS={"shopee_voucher_create","shopee_voucher_percentage_create","shopee_voucher_change"}
FIELDS=tuple("shopeeVoucherId platformVoucherId shopId site voucherName voucherType rewardType discountAmount minBasketPrice usageQuantity percentage maxPrice activeStatus status gmtLocalStart gmtLocalEnd gmtLocalDisplayStart".split())

def require(ok,message):
    if not ok:raise Denied(message)

def store(b,c,a):
    row=shop(b,c,SimpleNamespace(platform="shopee",store_id=a.store_id))
    require(row.get("site")=="ID","Hanya toko Shopee Indonesia aktif")

def limits(b,c):
    r=checked(request_json(b,c,"GET",ROOT+"getLimitInfo",None))
    out={}
    for key,field in (("discount_amount","siteAndDiscountAmountLimitMap"),("min_basket","siteAndMinBasketPriceLimitMap"),("percentage","siteAndPercentageLimitMap"),("max_price","siteAndMaxPriceLimitMap"),("quantity","usageQuantityLimit")):
        row=r.get(field)
        row=row.get("ID") if field.startswith("siteAnd") and isinstance(row,dict) else row
        require(isinstance(row,dict) and type(row.get("minLimit")) is int and type(row.get("maxLimit")) is int and 0<=row["minLimit"]<=row["maxLimit"],"Batas voucher belum terverifikasi")
        out[key]={k:v for k,v in row.items() if k in ("minLimit","maxLimit","maxLimitWarnPercent") and type(v) is int}
    return out

def detail(b,c,a):
    store(b,c,a)
    raw=checked(request_json(b,c,"GET",ROOT+"getVoucherInfo?"+urlencode({"shopeeVoucherId":a.voucher_id}),None)).get("voucher")
    require(isinstance(raw,dict) and str(raw.get("shopeeVoucherId"))==a.voucher_id and str(raw.get("shopId"))==a.store_id and raw.get("site")=="ID","Voucher tidak cocok dengan toko")
    return raw

def status(b,c,name,a):
    if name==LIMITS:
        store(b,c,a)
        return {"store_id":a.store_id,"currency":"IDR","limits":limits(b,c)}
    return {"voucher":string_ids(project(detail(b,c,a),FIELDS,[x["value"] for x in c]),("shopeeVoucherId","platformVoucherId","shopId"))}

def plan(b,c,action,a):
    if action in ("shopee_voucher_create","shopee_voucher_percentage_create"):
        store(b,c,a)
        require(a.acknowledge_promotion,"Persetujuan membuat promosi nyata diperlukan")
        lim=limits(b,c)
        try:
            start=datetime.fromisoformat(a.start_at).replace(tzinfo=ZoneInfo("Asia/Jakarta"))
            end=datetime.fromisoformat(a.end_at).replace(tzinfo=ZoneInfo("Asia/Jakarta"))
        except ValueError:
            raise Denied("Tanggal voucher tidak valid") from None
        require(datetime.now(ZoneInfo("Asia/Jakarta"))<start<end and end-start<=timedelta(days=90),"Periode voucher harus mendatang, maksimal 90 hari")
        for key,value in (("min_basket",a.min_basket),("quantity",a.quantity)):
            require(lim[key]["minLimit"]<=value<=lim[key]["maxLimit"],"Nilai voucher di luar batas akun")
        percent=action=="shopee_voucher_percentage_create"
        if percent:
            require(lim["percentage"]["minLimit"]<=a.percentage<=lim["percentage"]["maxLimit"] and a.percentage<=lim["percentage"].get("maxLimitWarnPercent",0),"Persentase di luar batas atau ambang peringatan akun")
            require(lim["max_price"]["minLimit"]<=a.max_price<=lim["max_price"]["maxLimit"] and 100*a.max_price>=a.min_basket*a.percentage,"Batas maksimum diskon tidak valid")
            amount=""
            percentage,max_price,budget=a.percentage,a.max_price,a.max_price*a.quantity
        else:
            require(lim["discount_amount"]["minLimit"]<=a.discount_amount<=lim["discount_amount"]["maxLimit"],"Nilai voucher di luar batas akun")
            require(a.min_basket>0 and a.discount_amount<a.min_basket and 100*a.discount_amount<=lim["discount_amount"].get("maxLimitWarnPercent",0)*a.min_basket,"Diskon melebihi ambang aman atau minimum belanja")
            amount,percentage,max_price,budget=a.discount_amount,"",0,a.discount_amount*a.quantity
        fields={"voucherType":"1","voucherName":a.name,"voucherCode":a.code,"gmtLocalStart":a.start_at,"gmtLocalEnd":a.end_at,"isDisplayStartTime":"0","gmtLocalDisplayStart":"","autoExtension":"2","rewardType":"2" if percent else "1","discountAmount":amount,"minBasketPrice":a.min_basket,"usageQuantity":a.quantity,"percentage":percentage,"maxPrice":max_price,"displayChannelList":"[1]","shopIds":[a.store_id],"shopIdAndPlatformItemIdsMap":{}}
        return ROOT+"addMultiShopVoucher",fields,{"store_id":a.store_id,"currency":"IDR","maximum_discount_budget":budget,"creates_promotion":True,"auto_extension":False}
    raw=detail(b,c,a)
    require(a.acknowledge_promotion and raw.get("status")=="success" and raw.get("activeStatus")==("ongoing" if a.operation=="stop" else "uncoming"),"Hanya voucher aktif untuk dihentikan atau mendatang untuk dihapus")
    return ROOT+("batchEndVoucher" if a.operation=="stop" else "batchDelVoucher"),{"shopeeVoucherIds":[a.voucher_id]},{"voucher":string_ids(project(raw,FIELDS,[x["value"] for x in c]),("shopeeVoucherId","shopId","platformVoucherId")),"snapshot_sha256":fingerprint(raw),"operation":a.operation}

def check_response(r):
    if r.get("successCount")!=1 or r.get("failCount",0)!=0 or r.get("errors"):
        raise BrokerError("Hasil voucher belum terverifikasi; periksa daftar sebelum mengulang")
