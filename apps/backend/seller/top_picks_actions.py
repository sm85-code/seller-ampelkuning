"""Manual Shopee Top Picks, never activate or replace an active campaign."""
from types import SimpleNamespace
from urllib.parse import urlencode
import re
from seller.easyboss import Denied,BrokerError
from seller.mcp_read import request_json,rows
from seller.promotion_details import checked
from seller.retail_shelf_actions import one,fingerprint
from seller import marketing_operations,product_lifecycle

READ="easyboss_native_shopee_top_picks_detail"
CREATE="top_picks_create"
EDIT="top_picks_edit"
ACTIONS={CREATE,EDIT}
ROOT="/api/platform/shopee/marketing/top_picks/"

def campaigns(b,c,store_id):
    result=marketing_operations.listing(b,c,SimpleNamespace(kind="shopee_top_picks",store_id=store_id,page=1,page_size=20))
    if not result["complete"]:
        raise Denied("Daftar Top Picks harus lengkap pada satu halaman")
    return result["rows"]

def read_detail(b,c,store_id,row):
    rid=row["topPicksId"]
    raw=checked(request_json(b,c,"GET",ROOT+"getTopPicksInfo?"+urlencode({"shopId":store_id,"topPicksId":rid}),None)).get("topPicksInfo")
    if not isinstance(raw,dict) or str(raw.get("shopId"))!=store_id or str(raw.get("topPicksId"))!=rid or raw.get("topPicksName")!=row.get("topPicksName") or str(raw.get("isActivated"))!=str(row.get("isActivated")):
        raise BrokerError("Identitas detail Top Picks berubah")
    ids=[str(r.get("platformItemId","")) for r in rows(raw,"itemList")]
    original=raw.get("platformItemIds")
    if not isinstance(original,list) or [str(v) for v in original]!=ids or not 4<=len(ids)<=8 or len(set(ids))!=len(ids) or any(not re.fullmatch(r"[A-Za-z0-9_-]+",v) for v in ids):
        raise BrokerError("Daftar produk Top Picks belum terverifikasi")
    return {"campaign":row,"product_ids":ids,"snapshot_sha256":fingerprint({"campaign":row,"product_ids":ids})}

def detail(b,c,a):
    return read_detail(b,c,a.store_id,one(campaigns(b,c,a.store_id),"topPicksId",a.record_id))

def manual_inactive(row):
    return str(row.get("isActivated"))=="0" and str(row.get("isAutoTopPicks"))=="0"

def plan(b,c,action,a):
    if not a.acknowledge_promotion or len(set(a.product_ids))!=len(a.product_ids):
        raise Denied("Persetujuan promosi dan daftar produk unik wajib")
    existing=campaigns(b,c,a.store_id)
    rid=a.record_id if action==EDIT else ""
    if any(r["topPicksId"]!=rid and str(r.get("topPicksName","")).casefold()==a.name.casefold() for r in existing):
        raise Denied("Nama Top Picks sudah ada")
    old=[]
    before=None
    if action==EDIT:
        row=one(existing,"topPicksId",rid)
        if not manual_inactive(row):
            raise Denied("Hanya Top Picks manual nonaktif dapat diedit")
        before=read_detail(b,c,a.store_id,row)
        if before["snapshot_sha256"]!=a.expected_snapshot_sha256:
            raise Denied("Snapshot Top Picks berubah")
        old=before["product_ids"]
        if row["topPicksName"]==a.name and old==a.product_ids:
            raise Denied("Tidak ada perubahan Top Picks")
    else:
        checked(request_json(b,c,"GET",ROOT+"checkShopTopPicksMaxCntLimit?"+urlencode({"shopId":a.store_id}),None))
    products=product_lifecycle.listing(b,c,SimpleNamespace(platform="shopee",store_id=a.store_id,current_status="onsale",keyword=a.keyword,page=a.product_page,page_size=20))["products"]
    selected=[one(products,"platformItemId",pid) for pid in a.product_ids]
    if any(not r["eligible"] or r.get("isCnsc") is not False for r in selected):
        raise Denied("Produk global atau terikat promosi tidak memenuhi syarat")
    fields={"shopId":a.store_id,"topPicksId":rid,"topPicksName":a.name,"isActivated":"0","platformItemIds":old,"selectPlatformItemIds":a.product_ids}
    return ROOT+("updateTopPicks" if action==EDIT else "addTopPicks"),fields,{"before":before,"campaigns_sha256":fingerprint(existing),"products":selected,"activation":False}

def verify(b,c,action,a):
    rows_now=campaigns(b,c,a.store_id)
    row=one(rows_now,"topPicksId",a.record_id) if action==EDIT else one(rows_now,"topPicksName",a.name)
    if not manual_inactive(row) or row["topPicksName"]!=a.name:
        raise BrokerError("Top Picks belum terverifikasi; periksa native sebelum mengulang")
    result=read_detail(b,c,a.store_id,row)
    if result["product_ids"]!=a.product_ids:
        raise BrokerError("Produk Top Picks belum terverifikasi; periksa native sebelum mengulang")
    return {"completion_verified":True,**result}
