"""Typed native Shopee voucher lifecycle, one domestic shop at a time."""
from datetime import date,datetime,timedelta
from io import StringIO
import csv
from zoneinfo import ZoneInfo
from urllib.parse import urlencode
from types import SimpleNamespace
from seller.easyboss import Denied,BrokerError
from seller.mcp_read import request_json,project,string_ids,rows,page_info
from seller.order_export import csv_cell
from seller.product_lifecycle import shop
from seller.retail_shelf_actions import fingerprint
from seller.promotion_details import checked
from seller import promotion_extension

ROOT="/api/platform/shopee/marketing/voucher/"
LIMITS="easyboss_native_shopee_voucher_limits"
DETAIL="easyboss_native_shopee_voucher_detail"
ANALYSIS="easyboss_native_shopee_voucher_analysis"
EDIT="shopee_voucher_edit"
ACTIONS={"shopee_voucher_create","shopee_voucher_percentage_create","shopee_voucher_change",EDIT}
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

STAT_FIELDS=("currentUsage","sellCnt","buyerCnt","orderAmount","avgOrderAmount")
ORDER_FIELDS=("shopeeVoucherOpOrderId","platformOrderSn","currency","orderAmount","payAmount",
              "discountAmount","gmtOrderStart","appOrderStatusText")

def analysis(b,c,a):
    try:
        start,end=date.fromisoformat(a.date_from),date.fromisoformat(a.date_to)
        if not start<=end<=datetime.now(ZoneInfo("Asia/Jakarta")).date() or (end-start).days>30:
            raise ValueError()
    except ValueError:
        raise Denied("Pilih rentang tanggal valid maksimal 31 hari kalender hingga hari ini") from None
    raw=detail(b,c,a)
    secrets=[x["value"] for x in c]
    params={"shopeeVoucherId":a.voucher_id,"gmtStart":start.isoformat(),"gmtEnd":end.isoformat()}
    stat=checked(request_json(b,c,"GET",ROOT+"getVoucherStat?"+urlencode(params),None))
    dates=stat.get("dtStatMap")
    if not isinstance(dates,dict) or len(dates)>31:
        raise BrokerError("Skema tren voucher berubah")
    trend=[]
    for key,value in sorted(dates.items()):
        try:
            day=date.fromisoformat(key)
            if day.isoformat()!=key or not start<=day<=end:
                raise ValueError()
        except (TypeError,ValueError):
            raise BrokerError("Tanggal tren voucher tidak sesuai") from None
        trend.append({"date":key,**project(value,STAT_FIELDS,secrets)})
    totals=project(stat.get("totalStatMap"),STAT_FIELDS,secrets)
    result=checked(request_json(b,c,"GET",ROOT+"getVoucherOrderList?"+urlencode({
        **params,"pageNo":a.page,"pageSize":a.page_size}),None))
    seen=set()
    out=[]
    for item in rows(result,"voucherOrderStatList"):
        row=string_ids(project(item,ORDER_FIELDS,secrets),("shopeeVoucherOpOrderId","platformOrderSn"))
        key=row.get("shopeeVoucherOpOrderId")
        if (not isinstance(key,str) or not key or key in seen or not isinstance(row.get("platformOrderSn"),str)
            or not row["platformOrderSn"] or row.get("currency")!="IDR"
            or str(item.get("shopId",a.store_id))!=a.store_id
            or str(item.get("shopeeVoucherId",a.voucher_id))!=a.voucher_id):
            raise BrokerError("Identitas pesanan voucher tidak cocok")
        seen.add(key)
        out.append(row)
    total=result.get("total")
    if type(total) is not int or total<0 or len(out)!=min(a.page_size,max(0,total-(a.page-1)*a.page_size)):
        raise BrokerError("Pagination pesanan voucher berubah")
    data={"voucher":string_ids(project(raw,FIELDS,secrets),("shopeeVoucherId","platformVoucherId","shopId")),
          "date_from":start.isoformat(),"date_to":end.isoformat(),"date_basis":"native_voucher_stat_calendar",
          "currency":"IDR","summary":totals,"daily":trend,"total":total,
          "missing_values_not_assumed_zero":True,"buyer_personal_data_omitted":True,**page_info(total,a)}
    if a.format=="csv":
        stream=StringIO()
        writer=csv.writer(stream)
        writer.writerow(ORDER_FIELDS)
        writer.writerows([csv_cell(row.get(k)) for k in ORDER_FIELDS] for row in out)
        data.update(csv=stream.getvalue(),columns=list(ORDER_FIELDS))
    else:
        data["rows"]=out
    return data

def voucher_time(value):
    try:
        parsed=datetime.strptime(value,"%Y-%m-%d %H:%M:%S").replace(tzinfo=ZoneInfo("Asia/Jakarta"))
        if parsed.strftime("%Y-%m-%d %H:%M:%S")!=value:
            raise ValueError()
        return parsed
    except (TypeError,ValueError):
        raise Denied("Tanggal voucher native belum terverifikasi") from None

def integer(value):
    require(type(value) is int or (isinstance(value,str) and value.isascii() and value.isdigit() and len(value)<=10),
            "Nilai voucher native belum terverifikasi")
    return int(value)

def edit_form(raw,a):
    import re
    code=raw.get("voucherCode")
    name=raw.get("voucherName")
    channels=raw.get("displayChannelList")
    reward=str(raw.get("rewardType"))
    require(raw.get("status")=="success" and raw.get("activeStatus")=="uncoming" and str(raw.get("voucherType"))=="1"
            and raw.get("platformItemIds")==[] and raw.get("gmtLocalDisplayStart") in ("",None)
            and isinstance(channels,list) and list(map(str,channels))==["1"]
            and reward in ("1","2") and isinstance(name,str) and 1<=len(name.strip())<=100
            and isinstance(code,str) and re.fullmatch(r"[A-Z0-9]{5,9}",code),
            "Hanya voucher toko mendatang dengan form standar tanpa jadwal tampil terpisah")
    start,end=raw.get("gmtLocalStart"),raw.get("gmtLocalEnd")
    require(datetime.now(ZoneInfo("Asia/Jakarta"))<voucher_time(start)<voucher_time(end)
            and voucher_time(end)-voucher_time(start)<=timedelta(days=90),"Periode voucher native tidak sesuai")
    basket,quantity=integer(raw.get("minBasketPrice")),integer(raw.get("usageQuantity"))
    require(basket>0 and quantity>0,"Minimum belanja dan kuota belum terverifikasi")
    amount,percent,cap="", "",0
    if reward=="1":
        amount=integer(raw.get("discountAmount"))
        require(0<amount<basket and raw.get("percentage") in (None,"",0,"0")
                and raw.get("maxPrice") in (None,"",0,"0"),"Reward nominal belum terverifikasi")
    else:
        percent,cap=integer(raw.get("percentage")),integer(raw.get("maxPrice"))
        require(0<percent<100 and cap>0 and cap*100>=basket*percent
                and raw.get("discountAmount") in (None,"",0,"0"),"Reward persentase belum terverifikasi")
    return {"shopeeVoucherId":a.voucher_id,"shopId":a.store_id,"voucherType":"1","voucherName":name,
            "voucherCode":code[4:],"gmtLocalStart":start,"gmtLocalEnd":end,"isDisplayStartTime":"0",
            "gmtLocalDisplayStart":"","autoExtension":"2","rewardType":reward,"discountAmount":amount,
            "minBasketPrice":basket,"usageQuantity":quantity,"percentage":percent,"maxPrice":cap,
            "displayChannelList":"[1]","platformItemIds":[]}

def extension_disabled(b,c,a,upstream_id):
    raw,fields,_,_=promotion_extension.read_config(b,c,SimpleNamespace(platform="shopee",biz_type="voucher"),upstream_id)
    require(fields["toggle"]=="0","Auto Continue Voucher harus sudah nonaktif; pengaturan tidak diubah")
    return fingerprint(raw)

def edit_plan(b,c,a,upstream_id):
    require(a.acknowledge_promotion,"Persetujuan perubahan promosi nyata diperlukan")
    raw=detail(b,c,a)
    fields=edit_form(raw,a)
    original=dict(fields)
    if a.new_name is not None:
        require(a.new_name.strip()==a.new_name and bool(a.new_name) and not any(ord(ch)<32 for ch in a.new_name),
                "Nama voucher tidak valid")
        fields["voucherName"]=a.new_name
    if a.end_at is not None:
        require(voucher_time(fields["gmtLocalStart"])<voucher_time(a.end_at)
                <=voucher_time(fields["gmtLocalStart"])+timedelta(days=90),"Periode voucher maksimal 90 hari")
        fields["gmtLocalEnd"]=a.end_at
    require(original!=fields,"Tidak ada perubahan voucher")
    extension_sha=extension_disabled(b,c,a,upstream_id)
    budget=(fields["discountAmount"] if fields["rewardType"]=="1" else fields["maxPrice"])*fields["usageQuantity"]
    return ROOT+"updateVoucher",fields,{"voucher_id":a.voucher_id,"previous_name":original["voucherName"],
        "name":fields["voucherName"],"previous_end_at":original["gmtLocalEnd"],"end_at":fields["gmtLocalEnd"],
        "maximum_discount_budget":budget,"budget_unchanged":True,"snapshot_sha256":fingerprint(raw),
        "auto_extension_sha256":extension_sha}

def verify_edit(b,c,a,fields,target,upstream_id,response):
    if response.get("failCount",0)!=0 or response.get("successCount",1)!=1:
        raise BrokerError("Hasil perubahan voucher belum terverifikasi")
    actual=edit_form(detail(b,c,a),a)
    if actual!=fields or extension_disabled(b,c,a,upstream_id)!=target["auto_extension_sha256"]:
        raise BrokerError("Readback voucher berbeda; periksa native sebelum mengulang")
    return {"completion_verified":True,"budget_unchanged":True}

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
