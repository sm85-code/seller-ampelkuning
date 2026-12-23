"""Collect Box exact official UI request contracts. Never accept a raw URL or payload."""
from urllib.parse import urlencode
from seller.easyboss import BrokerError,Denied
from seller.mcp_read import xhr,request_json,project,safe_value

DETAIL="/api/move/common_collect_box/getEditCommonBoxDetail"
DELETE="/api/move/common_collect_box/deleteItemByDetailIds"
CLAIM="/api/move/common_collect_box/claimedToShop"

def target(broker,cookies,args):
    data=xhr(broker,cookies,"collect_box_items",{"page":args.page,"tab":args.tab,"page_size":20})
    matches=[row for row in data["items"] if row.get("commonCollectBoxDetailId")==args.detail_id]
    if len(matches)!=1:
        raise Denied("Item Collect Box tidak ditemukan pada halaman/tab akun ini")
    return matches[0]

def detail(broker,cookies,args):
    row=target(broker,cookies,args)
    if row.get("status")!="success":
        raise Denied("Editor detail hanya untuk item hasil koleksi sukses")
    result=request_json(broker,cookies,"GET",DETAIL+"?"+urlencode({"detailId":args.detail_id}),None)
    if result.get("result") not in ("success",True):
        raise BrokerError("Detail Collect Box tidak tersedia")
    data=result.get("editCommonBoxDetail")
    if not isinstance(data,dict) or not {"title","currency","skuMap","colorMap","sizeMap"}<=data.keys():
        raise BrokerError("Skema editor Collect Box berubah")
    if "commonCollectBoxDetailId" in data and str(data["commonCollectBoxDetailId"])!=args.detail_id:
        raise BrokerError("Identitas detail Collect Box tidak sesuai")
    secrets=[c["value"] for c in cookies]
    fields=("title","currency","oriCurrency","price","salePrice","stock","packageHeight","packageLength","packageWidth","weight","notesText","colorName","sizeName")
    value=project(data,fields,secrets)
    for field,allowed in (("skuMap",("price","stock","salePrice","itemNum")),("colorMap",("name",)),("sizeMap",("name",))):
        mapping=data[field]
        if not isinstance(mapping,dict) or len(mapping)>1000:
            raise BrokerError("Skema varian Collect Box berubah")
        mapped=[]
        for key,item in mapping.items():
            if safe_value(key,secrets,100) is None:
                raise BrokerError("Identitas varian Collect Box berubah")
            mapped.append({"key":key,**project(item,allowed,secrets)})
        value[field]=mapped
    return {"detail_id":args.detail_id,"item":value,"source":"EasyBoss native editor","evidence":"official_ui_schema_no_populated_live_response"}

def plan(broker,cookies,action,args,store_check):
    row=target(broker,cookies,args)
    if action=="collect_delete":
        if row.get("status") not in ("success","fail","skip"):
            raise Denied("Status item tidak dapat dihapus")
        return DELETE,{"detailIds":[args.detail_id]},row
    if row.get("status")!="success":
        raise Denied("Klaim hanya untuk item hasil koleksi sukses")
    store_check(broker,cookies,args)
    return CLAIM,{"detailSerialNumberShopIdList":[{"detailId":args.detail_id,"serialNumber":1,"shopId":args.store_id}]},row

def check_claim_response(response):
    # Official BatchClaimProgressDialog uses these counters; never call an uncertain result complete.
    if type(response.get("successCnt")) is not int or response["successCnt"]!=1 or type(response.get("failCnt")) is not int or response["failCnt"]!=0:
        raise BrokerError("Hasil klaim belum terverifikasi; periksa draf sebelum mencoba lagi")
