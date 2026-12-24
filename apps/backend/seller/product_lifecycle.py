"""Native listing/delisting/deletion using the official three platform batch forms.

A single explicitly selected domestic-store product, exact current native status,
and single-use confirmation. Never pass caller-provided upstream payloads.
"""
from seller.easyboss import BrokerError, Denied
from seller.mcp_read import request_json, rows, project, string_ids, page_info
from seller.retail_shelf_actions import fingerprint, one
from seller.store_operations import require_tiktok_active

READ="easyboss_native_lifecycle_products"
ACTION="product_lifecycle"
ROOT="/api/platform/"
PATHS={"list":"updateItemStatusOnsaleBatch","delist":"updateItemStatusForsaleBatch","delete":"deleteItemBatch"}
FIELDS=("itemId","platformItemId","shopId","title","itemTitle","status","platformStatus","platformPromotionId","promotionItemId","isCnsc")
def checked(result):
    if result.get("result") not in ("success",True) or result.get("errors"):
        raise BrokerError("Respons siklus produk belum terverifikasi")
    return result

def shop(broker,cookies,args):
    result=checked(request_json(broker,cookies,"POST","/api/auth/shop/getShopList",{"platform":args.platform,"pageNo":1,"pageSize":1000}))
    items=rows(result,"shopList")
    if type(result.get("total")) is not int or result["total"]!=len(items):
        raise Denied("Daftar toko belum lengkap")
    matches=[r for r in items if str(r.get("shopId"))==args.store_id and r.get("platform")==args.platform and r.get("status")=="normal" and r.get("authStatus")=="valid" and r.get("platformStatus")=="normal"]
    if len(matches)!=1 or matches[0].get("isCb")!="0" or matches[0].get("isCnsc")!="0" or matches[0].get("isSip") not in (None,"0"):
        raise Denied("Toko domestik aktif dan non-global tidak terverifikasi")
    require_tiktok_active(broker,cookies,args.platform,args.store_id)

def listing(broker,cookies,args):
    result=checked(request_json(broker,cookies,"POST",ROOT+args.platform+"/item/item/searchItemList",{
        "status":args.current_status,"sortType":"desc","sortField":"platformCreate","keywordType":"title","keywordContent":args.keyword,
        "shopId":[args.store_id],"pageNo":args.page,"pageSize":20}))
    secrets=[c["value"] for c in cookies]
    items=[]
    for raw in rows(result,"itemList"):
        value=string_ids(project(raw,FIELDS,secrets),("itemId","platformItemId","shopId"))
        if (not value.get("itemId") or not value.get("platformItemId") or value.get("shopId")!=args.store_id or value.get("status")!=args.current_status
            or any(k in raw and raw[k] is not None and value.get(k) is None for k in ("platformPromotionId","promotionItemId","isCnsc"))):
            raise BrokerError("Identitas/status produk berubah")
        value["eligible"]=value.get("isCnsc") in (None,False) and all(value.get(k) in (None,"","0",0) for k in ("platformPromotionId","promotionItemId"))
        items.append(value)
    total=result.get("total")
    if type(total) is not int or total<0 or len(items)!=min(20,max(0,total-(args.page-1)*20)):
        raise BrokerError("Pagination produk berubah")
    return {"products":items,"total":total,**page_info(total,args)}

def status(broker,cookies,args):
    shop(broker,cookies,args)
    return listing(broker,cookies,args)

def plan(broker,cookies,args):
    expected="onsale" if args.operation=="delist" else "forsale"
    if args.current_status!=expected:
        raise Denied("Status asal produk tidak sesuai aksi")
    row=one(status(broker,cookies,args)["products"],"itemId",args.product_id)
    if not row["eligible"] or (args.platform=="shopee" and row.get("isCnsc") is not False):
        raise Denied("Produk global atau terikat promosi tidak memenuhi syarat")
    if args.operation=="delete" and not args.acknowledge_delete:
        raise Denied("Penghapusan produk pada marketplace memerlukan persetujuan dampak")
    item={"shopId":args.store_id,"platformItemId":row["platformItemId"]}
    data={"items":[item]}
    if args.platform=="shopee":
        item["isCnsc"]=False
        if args.operation=="delete":
            data["skipPromotionItem"]=True
        else:
            data["status"]="onsale" if args.operation=="list" else "forsale"
    return ROOT+args.platform+"/item/item/"+PATHS[args.operation],data,{"product":row,"operation":args.operation,"snapshot_sha256":fingerprint(row)}

def check_response(response,fields):
    pid=fields["items"][0]["platformItemId"]
    success=response.get("successPlatformItemIds")
    failed=response.get("failedPlatformItemIds")
    if not isinstance(success,list) or len(success)!=1 or str(success[0])!=pid or failed!=[] or response.get("errorMap"):
        raise BrokerError("Hasil perubahan status/hapus belum terverifikasi; jangan ulang sebelum memeriksa produk")
