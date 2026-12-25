"""Native listing/delisting/deletion using the official three platform batch forms.

Explicitly selected domestic-store products, exact current native status,
and single-use confirmation. Batch listing/delisting is limited to one verified page. Never pass caller-provided upstream payloads.
"""
from types import SimpleNamespace
from seller.easyboss import BrokerError, Denied
from seller.mcp_read import request_json, rows, project, string_ids, page_info
from seller.retail_shelf_actions import fingerprint, one
from seller.store_operations import require_tiktok_active

READ="easyboss_native_lifecycle_products"
ACTION="product_lifecycle"
COPY_ACTION="cross_platform_draft_copy"
COPY_READ="easyboss_native_product_copy_tasks"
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
    return matches[0]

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
    batch=getattr(args,"product_ids",None)
    if batch is not None:
        if not args.acknowledge_batch or len(set(batch))!=len(batch):
            raise Denied("Persetujuan aksi massal dan ID produk unik wajib")
        ids=batch
    else:
        ids=[args.product_id]
    products=status(broker,cookies,args)["products"]
    selected=[one(products,"itemId",pid) for pid in ids]
    if len({r["platformItemId"] for r in selected})!=len(selected) or any(
        not r["eligible"] or (args.platform=="shopee" and r.get("isCnsc") is not False) for r in selected):
        raise Denied("Produk ambigu, global atau terikat promosi tidak memenuhi syarat")
    if args.operation=="delete" and not args.acknowledge_delete:
        raise Denied("Penghapusan produk pada marketplace memerlukan persetujuan dampak")
    data={"items":[{"shopId":args.store_id,"platformItemId":r["platformItemId"]} for r in selected]}
    if args.platform=="shopee":
        for item in data["items"]:
            item["isCnsc"]=False
        if args.operation=="delete":
            data["skipPromotionItem"]=True
        else:
            data["status"]="onsale" if args.operation=="list" else "forsale"
    target={"products":selected,"count":len(selected),"operation":args.operation,"snapshot_sha256":fingerprint(selected)} if batch is not None else {"product":selected[0],"operation":args.operation,"snapshot_sha256":fingerprint(selected[0])}
    return ROOT+args.platform+"/item/item/"+PATHS[args.operation],data,target

def check_response(response,fields):
    expected={str(row["platformItemId"]) for row in fields["items"]}
    success=response.get("successPlatformItemIds")
    failed=response.get("failedPlatformItemIds")
    if not isinstance(success,list) or len(success)!=len(expected) or {str(v) for v in success}!=expected or failed!=[] or response.get("errorMap"):
        raise BrokerError("Hasil perubahan status/hapus belum terverifikasi; jangan ulang sebelum memeriksa produk")

def copy_tasks(broker,cookies,args):
    result=checked(request_json(broker,cookies,"POST",ROOT+args.platform+"/item/item_move/getItemMoveTaskProgressInfo",{"originPlatform":args.platform}))
    tasks=rows(result,"itemMoveTaskProgressInfoList")
    secrets=[c["value"] for c in cookies]
    result_rows=[string_ids(project(row,("itemMoveTaskId","originPlatform","targetPlatform","status","totalCount","successCount","failCount","progressPercent","gmtCreate","gmtModified"),secrets),("itemMoveTaskId",)) for row in tasks]
    if any(not r.get("itemMoveTaskId") or r.get("originPlatform") not in (None,args.platform) for r in result_rows):
        raise BrokerError("Identitas tugas salin berubah")
    return {"platform":args.platform,"tasks":result_rows,"total":len(result_rows)}

def copy_plan(broker,cookies,args):
    if args.platform==args.target_platform or args.store_id==args.target_store_id or not args.acknowledge_draft_copy:
        raise Denied("Pilih platform berbeda dan konfirmasi salin draft")
    source=shop(broker,cookies,args)
    destination=shop(broker,cookies,SimpleNamespace(platform=args.target_platform,store_id=args.target_store_id))
    if source.get("site")!="ID" or destination.get("site")!="ID":
        raise Denied("Hanya toko Indonesia domestik aktif")
    batch=getattr(args,"product_ids",None)
    if batch is not None:
        if not args.acknowledge_batch or len(set(batch))!=len(batch):
            raise Denied("Persetujuan salin massal dan ID produk unik wajib")
        ids=batch
    else:
        ids=[args.product_id]
    products=listing(broker,cookies,args)["products"]
    selected=[one(products,"itemId",pid) for pid in ids]
    if len({row["platformItemId"] for row in selected})!=len(selected) or any(
        not row["eligible"] or (args.platform=="shopee" and row.get("isCnsc") is not False) for row in selected):
        raise Denied("Produk ambigu, global atau terikat promosi tidak memenuhi syarat")
    fields={"targetShopIds":[args.target_store_id],"shopIdAndPlatformItemIdsMap":{args.store_id:[row["platformItemId"] for row in selected]},
            "platformAndRuleMap":{args.target_platform:{"isUseClaimSetting":"0","skipClaimed":"1","skipZeroStock":"0","skipZeroSales":"0"}}}
    source_target={"sources":selected,"count":len(selected),"snapshot_sha256":fingerprint(selected)} if batch is not None else {"source":selected[0]}
    return ROOT+args.platform+"/item/item_move/claimedToShop",fields,{**source_target,"source_platform":args.platform,
        "target_platform":args.target_platform,"target_store_id":args.target_store_id,"draft_only":True,"skip_duplicates":True,"use_claim_setting":False}
