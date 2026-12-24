"""Exact shop-scoped Auto Continue Promotion form captured with saves blocked."""
from hashlib import sha256
import json
from urllib.parse import urlencode
from seller.easyboss import BrokerError, Denied
from seller.mcp_read import request_json, project, rows
from seller.store_operations import require_tiktok_active

READ="easyboss_native_promotion_extension_settings"
ACTION="promotion_extension_update"
TYPES={"shopee":("discount","voucher","addOnDeal","bundleDeal"),"tiktok":("discount","flashSale"),"lazada":("voucher",)}
FIELDS=("marketingAutoExtensionSettingId","appAccountId","subAppAccountId","platform","bizType","toggle","range","editLogId","gmtCreate","gmtModified")
SHOP_FIELDS=("shopId","shopName","platformShopId","isCnsc")

def root(args):
    if args.biz_type not in TYPES[args.platform]:
        raise Denied("Jenis promosi tidak didukung oleh platform ini")
    return f"/api/platform/{args.platform}/item/marketing_auto_extension/"

def digest(raw):
    return sha256(json.dumps(raw,sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()

def checked(result):
    if result.get("result") not in (True,"success") or result.get("errors"):
        raise BrokerError("Respons pengaturan promosi belum terverifikasi")
    return result

def read_config(broker,cookies,args,upstream_id):
    raw=checked(request_json(broker,cookies,"GET",root(args)+"getAutoExtensionSetting?"+urlencode({"bizType":args.biz_type}),None)).get("autoExtensionSetting")
    if not isinstance(raw,dict) or not set(FIELDS+("shopList","bizList"))<=set(raw):
        raise BrokerError("Skema pengaturan promosi berubah")
    secrets=[c["value"] for c in cookies]
    if not isinstance(raw["appAccountId"],str) or raw["appAccountId"]!=upstream_id:
        raise Denied("Identitas akun pengaturan promosi tidak cocok")
    fields=project(raw,FIELDS,secrets)
    # Verified accountId is an internal wire identifier; never project it into results.
    fields["appAccountId"]=upstream_id
    if (fields["platform"]!=args.platform or fields["bizType"]!=args.biz_type
        or fields["toggle"] not in ("0","1") or not isinstance(fields["range"],str)
        or any(fields[k] is None and raw[k] is not None for k in FIELDS)):
        raise BrokerError("Identitas pengaturan promosi berubah")
    shops=[]
    for item in rows(raw,"shopList"):
        data=project(item,SHOP_FIELDS,secrets)
        if set(data)!=set(SHOP_FIELDS) or any(type(v) not in (str,int) or not str(v) for v in data.values()):
            raise BrokerError("Skema toko promosi berubah")
        if str(data["shopId"]) in {str(s["shopId"]) for s in shops}:
            raise BrokerError("Toko promosi ambigu")
        shops.append(data)
    biz_count=len(rows(raw,"bizList"))
    return raw,fields,shops,biz_count

def status(broker,cookies,args,upstream_id):
    raw,fields,shops,biz_count=read_config(broker,cookies,args,upstream_id)
    return {"platform":args.platform,"biz_type":args.biz_type,"enabled":fields["toggle"]=="1","range":fields["range"],
            "shops":[{"shopId":str(s["shopId"]),"shopName":s["shopName"]} for s in shops],
            "biz_count":biz_count,"config_sha256":digest(raw),
            "editable":fields["range"]=="shop" and not biz_count and set(raw)==set(FIELDS+("shopList","bizList"))}

def plan(broker,cookies,args,upstream_id):
    raw,fields,old_shops,biz_count=read_config(broker,cookies,args,upstream_id)
    if (digest(raw)!=args.expected_config_sha256 or fields["range"]!="shop" or biz_count
        or set(raw)!=set(FIELDS+("shopList","bizList"))):
        raise Denied("Konfigurasi berubah atau memakai cakupan yang belum terverifikasi")
    old_ids=[str(s["shopId"]) for s in old_shops]
    if not args.enabled:
        if args.shop_ids:
            raise Denied("Menonaktifkan mempertahankan pilihan toko sebelumnya; shop_ids harus kosong")
        selected=old_shops
    else:
        if not args.shop_ids or len(set(args.shop_ids))!=len(args.shop_ids):
            raise Denied("Pilih toko aktif secara eksplisit tanpa duplikasi")
        response=checked(request_json(broker,cookies,"POST","/api/auth/shop/getShopList",{"platform":args.platform,"pageNo":1,"pageSize":1000}))
        stores=rows(response,"shopList")
        if type(response.get("total")) is not int or response["total"]!=len(stores):
            raise Denied("Daftar toko belum lengkap")
        selected=[]
        secrets=[c["value"] for c in cookies]
        for sid in args.shop_ids:
            matches=[s for s in stores if str(s.get("shopId"))==sid and s.get("platform")==args.platform and s.get("status")=="normal"]
            if len(matches)!=1:
                raise Denied("Toko tidak terverifikasi atau tidak aktif")
            shop=project(matches[0],("shopId","shopNick","platformShopId","isCnsc"),secrets)
            if set(shop)!={"shopId","shopNick","platformShopId","isCnsc"} or any(type(v) not in (str,int) or not str(v) for v in shop.values()):
                raise BrokerError("Skema pilihan toko berubah")
            require_tiktok_active(broker,cookies,args.platform,sid)
            selected.append({"shopId":shop["shopId"],"shopName":shop["shopNick"],"platformShopId":shop["platformShopId"],"isCnsc":shop["isCnsc"]})
    new_ids=[str(s["shopId"]) for s in selected]
    return root(args)+"saveAutoExtensionSetting",{**fields,"toggle":"1" if args.enabled else "0","shopList":selected,"bizList":[]},{
        "platform":args.platform,"biz_type":args.biz_type,"previous_enabled":fields["toggle"]=="1","enabled":args.enabled,
        "previous_shop_ids":old_ids,"shop_ids":new_ids,"config_sha256":args.expected_config_sha256}
