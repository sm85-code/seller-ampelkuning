"""Explicit one-SKU matching using the native warehouse product matching form."""
from seller.mcp_read import request_json, rows, project, string_ids, xhr, page_info
from seller.operational_followup import checked
from seller.product_lifecycle import shop
from seller.retail_shelf_actions import one
from seller.warehouse_followup import no_active_stocktake
from seller.easyboss import Denied, BrokerError

ROOT="/api/warehouse/goods/"
READ="easyboss_native_sku_match_list"
ACTIONS={"sku_match","sku_unmatch"}
FIELDS=("itemSkuId","shopId","platform","platformItemId","platformSkuId","platformOuterSkuId","title","skuSubName","matchStatus","goodsSkuMatchShopItemId")

def listing(b,c,a):
    shop(b,c,a)
    z=checked(request_json(b,c,"POST",ROOT+"searchItemSkuList",{"page":a.page,"pageSize":20,"shopId":a.store_id,"platform":a.platform,"matchStatus":a.match_status,"keywordType":"platformOuterSkuId","keywordRp":"ss","statusList":["onsale","forsale","suspendSales","draft"]}))
    result=[]
    for raw in rows(z,"itemSkuList"):
        r=string_ids(project(raw,FIELDS,[v["value"] for v in c]),("itemSkuId","shopId","platformItemId","platformSkuId","goodsSkuMatchShopItemId"))
        if r.get("shopId")!=a.store_id or r.get("platform")!=a.platform or not r.get("itemSkuId") or r.get("matchStatus") not in ("no_match","has_match","wait_check"):
            raise BrokerError("Identitas/status SKU tidak terverifikasi")
        if a.match_status and r["matchStatus"]!=a.match_status:
            raise BrokerError("Filter status SKU tidak sesuai")
        result.append(r)
    total=z.get("total")
    if type(total) is not int or total<0 or len(result)!=min(20,max(0,total-(a.page-1)*20)):
        raise BrokerError("Pagination SKU berubah")
    return {"rows":result,"total":total,**page_info(total,a)}

def plan(b,c,action,a):
    if not a.acknowledge_matching:
        raise Denied("Konfirmasi dampak pencocokan SKU diperlukan")
    r=one(listing(b,c,a)["rows"],"itemSkuId",a.record_id)
    counts=no_active_stocktake(b,c)
    if action=="sku_unmatch":
        if r["matchStatus"]!="has_match" or not r.get("goodsSkuMatchShopItemId"):
            raise Denied("Pencocokan aktif belum terverifikasi")
        return ROOT+"unMatchGoodsSkuMatchShopItem",{"goodsSkuMatchShopItemIdList":[r["goodsSkuMatchShopItemId"]]},{"sku":r,"counts":counts}
    if r["matchStatus"]!="no_match" or not all(r.get(k) for k in ("platformItemId","platformSkuId","platformOuterSkuId")):
        raise Denied("SKU asal belum cocok atau kode SKU kosong")
    g=one(xhr(b,c,"warehouse_goods_single",{"page":a.sku_page,"goods_mode":"all"})["goods"],"goodsSkuId",a.goods_sku_id)
    if g.get("goodsMode") not in ("single","multi") or g.get("goodsStatus") not in ("normal","1") or not g.get("goodsSkuOuterId"):
        raise Denied("SKU gudang aktif belum terverifikasi")
    return ROOT+"manualMatchShopItemToGoodsSku",{"goodsSkuId":a.goods_sku_id,"platformItemId":r["platformItemId"],"platformSkuId":r["platformSkuId"],"shopId":a.store_id,"matchRelateId":r["platformOuterSkuId"]},{"sku":r,"warehouse_sku":g,"counts":counts}
