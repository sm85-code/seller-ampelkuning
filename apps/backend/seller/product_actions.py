"""Stage 2B: typed, account-bound product detail and confirmed batch writes."""
from copy import deepcopy
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import json
import re
import time
from types import SimpleNamespace
from typing import Literal
from html import escape
from pydantic import Field
from sqlalchemy.exc import IntegrityError, OperationalError
from seller.auth import audit
from seller.crypto import SecretError
from seller.easyboss import AccountContext, BrokerError, Denied, IdentityMismatch, SessionExpired
from seller.mcp_catalog import Args, Products, product_action_binding
from seller.mcp_oauth import expired
from seller.mcp_read import xhr, request_json, project, string_ids, run_account, invalidate_rejected_read_session
from seller.models import EasyBossAccount, Session, StaffScope, User, ProductWriteIntent
from seller.policy import may_read_account, may_write_account
from seller.service import allowed as service_allowed
from seller.store_operations import require_tiktok_active, StoreInactive

ID_PATTERN = r"^[A-Za-z0-9_-]+$"
HINT = "Produk tidak ditemukan atau ambigu; gunakan itemId dan shopId persis dari easyboss_list_products."
INCOMPLETE = "Data harga/stok SKU EasyBoss tidak lengkap atau ambigu. Tidak ada perubahan dikirim."

class ProductDenied(Denied):
    """Only fixed, locally authored messages."""

class ProductTarget(Products):
    account_id: str = Field(min_length=1, max_length=36, pattern=ID_PATTERN, description="ID dari easyboss_list_accounts.")
    store_id: str = Field(min_length=1, max_length=100, pattern=ID_PATTERN, description="shopId dari easyboss_list_products.")
    product_id: str = Field(min_length=1, max_length=100, pattern=ID_PATTERN, description="itemId dari easyboss_list_products, bukan platformItemId.")
    title: str = Field("", max_length=512, description="Judul dari daftar produk untuk pencarian langsung.")
    include_logistics: bool = False
    include_categories: bool = False
    category_lookup_id: str | None = Field(None,pattern=r"^[0-9]{1,30}$")
    brand_query: str = Field("",max_length=100)

class PriceStock(ProductTarget):
    platform_sku_id: str | None = Field(None, min_length=1, max_length=100, pattern=ID_PATTERN, description="platformSkuId dari detail; wajib untuk produk bervarian jika item_sku_id tidak diisi.")
    item_sku_id: str | None = Field(None, min_length=1, max_length=100, pattern=ID_PATTERN, description="itemSkuId alternatif dari detail.")
    price: int | None = Field(None, gt=0, le=10**12, description="Harga baru dalam rupiah.")
    stock: int | None = Field(None, ge=0, le=10**9, description="Stok baru.")
    dry_run: bool = True
    confirm: bool = False
    intent_token: str | None = Field(None, max_length=4096, description="Token preview dengan SKU dan nilai identik; wajib untuk tulis.")

class TitleChange(ProductTarget):
    new_title: str = Field(min_length=1, max_length=255, description="Nama produk baru. Harus diizinkan oleh marketplace.")
    dry_run: bool = True
    confirm: bool = False
    intent_token: str | None = Field(None, max_length=4096)


class PhotoUpload(ProductTarget):
    mime_type: Literal["image/jpeg","image/png"]
    image_base64: str = Field(min_length=12,max_length=4194304)
    dry_run: Literal[False] = False
    confirm: Literal[True]


class CategoryCustomValue(Args):
    value: str = Field(max_length=200)
    unit: str = Field("",max_length=30)

class LiveVariantOption(Args):
    source_index: int = Field(ge=0,le=99)
    name: str = Field(min_length=1,max_length=30)

class LiveVariantAxis(LiveVariantOption):
    options: list[LiveVariantOption] = Field(min_length=1,max_length=100)

class AttributeChange(ProductTarget):
    attribute: Literal["notes","weight","dims","parent_sku","cod","preorder","sku_code","gallery","brand","logistics","sku_image","category","variants"]
    variant_axes: list[LiveVariantAxis] | None = Field(None,min_length=1,max_length=2)
    text: str | None = Field(None,max_length=16000)
    platform_sku_id: str | None = Field(None,min_length=1,max_length=100,pattern=ID_PATTERN)
    image_order: list[int] | None = Field(None,min_length=1,max_length=9)
    brand_id: str | None = Field(None,pattern=r"^[0-9]{1,30}$")
    service_ids: list[str] | None = Field(None,max_length=30)
    image_urls: list[str] | None = Field(None,min_length=1,max_length=9)
    variation_option: list[int] | None = Field(None,min_length=2,max_length=2)
    variation_image: str | None = Field(None,max_length=4096)
    category_id: str | None = Field(None,pattern=r"^[0-9]{1,30}$")
    category_values: dict[str,list[str]] | None = Field(None,max_length=100)
    category_custom_values: dict[str,CategoryCustomValue] | None = Field(None,max_length=100)
    confirm_category_change: bool = False
    description_mode: Literal["append","replace"] = "replace"
    weight_kg: str | None = Field(None,pattern=r"^\d{1,5}(?:\.\d{1,3})?$")
    dimensions_cm: list[str] | None = Field(None,min_length=3,max_length=3)
    enabled: bool | None = None
    days: int | None = Field(None,ge=1,le=30)
    all_variants: bool = False
    dry_run: bool = True
    confirm: bool = False
    intent_token: str | None = Field(None,max_length=4096)

ATTRIBUTE_BATCH = {"notes":"notes","weight":"weight","dims":"packageSize","parent_sku":"itemNum","cod":"cod","preorder":"isPreSale","sku_code":"skuNum","gallery":"images","brand":"brand","logistics":"logistics","sku_image":"skuImages","category":"category"}
# Observed UI save request fields; no arbitrary endpoint or body is accepted.
ATTRIBUTE_METADATA = {
    ("shopee","notes"):("shopName","site"), ("tiktok","notes"):("shopName","site"), ("lazada","notes"):("shopName","site"),
    ("shopee","weight"):("shopName","site"), ("tiktok","weight"):("shopName",), ("lazada","weight"):("shopName","showAll"),
    ("shopee","dims"):("shopName","site"), ("tiktok","dims"):("shopName",), ("lazada","dims"):("shopName","showAll"),
    ("shopee","parent_sku"):("shopName","site","picUrl"), ("tiktok","cod"):("shopName","site"),
    ("shopee","preorder"):("shopName","site","showAll"), ("lazada","preorder"):("shopName",),
    ("shopee","sku_code"):("shopName","site","picUrl","salePropType"),
    ("tiktok","sku_code"):("shopName","site","picUrl","salePropType"),
    ("shopee","gallery"):("title","shopName","site","imgUrls"),
    ("tiktok","gallery"):("title","shopName","site","imgUrls"),
    ("tiktok","brand"):("shopName","site"),
    ("shopee","logistics"):("title","site","weight","cid","shopName","isCb","salePropType","picUrl","newTitle"),
    ("tiktok","logistics"):("shopName","site"),
    ("shopee","category"):("site","cid","shopName","attributeList","brand","failReason"),
    ("tiktok","category"):("site","cid","shopName","isSuppSizechart","isFail","failReason"),
    ("shopee","sku_image"):("title","site","itemNum","weight","cid","shopName","isCb","salePropType","picUrl","newTitle"),
}

def access(db, actor, target, write):
    u = db.get(User, actor, populate_existing=True)
    a = db.get(EasyBossAccount, target.account_id, populate_existing=True)
    if not u or not a or not a.upstream_id:
        raise ProductDenied("account_id tidak tersedia; gunakan id dari easyboss_list_accounts.")
    from seller.store_directory import policy
    if policy(db,a.id).missing(target.store_id,target.platform):
        raise ProductDenied("Toko sudah tidak terdaftar di EasyBoss.")
    if not service_allowed(db, u, a.owner_id, "products"):
        raise ProductDenied("Modul atau masa layanan tidak aktif.")
    grants = []
    if u.role == "staff":
        s = db.get(StaffScope, (actor, a.id), populate_existing=True)
        if not s or (s.store_ids is not None and target.store_id not in s.store_ids):
            raise ProductDenied("store_id di luar izin staf; gunakan shopId toko yang diizinkan.")
        grants = [SimpleNamespace(user_id=actor, account_id=a.id, permission=p)
                  for p in s.menus.get("products", [])]
    if not may_read_account(u, a, grants):
        raise ProductDenied("Izin baca produk ditolak.")
    if write and not may_write_account(u, a, grants):
        raise ProductDenied("Izin tulis produk ditolak; periksa write_enabled dan grant products/write.")
    s = db.get(Session, a.id, populate_existing=True)
    if not s or (s.expires_at and expired(s)):
        raise SessionExpired("Sesi tidak tersedia")
    result = AccountContext(a.id, a.login_email, a.upstream_id), s.cookie_ciphertext
    db.rollback()
    return result


def number(value):
    try:
        if type(value) not in (str, int, float):
            raise ValueError()
        n = Decimal(str(value))
        if not n.is_finite() or n < 0 or n != n.to_integral_value() or n > 10**12:
            raise ValueError()
        return int(n)
    except (InvalidOperation, ValueError):
        raise ProductDenied(INCOMPLETE) from None

def object_rows(value):
    if not isinstance(value, list) or not value or len(value) > 1000 or any(not isinstance(x, dict) for x in value):
        raise ProductDenied(INCOMPLETE)
    return value

def valid_id(value):
    return type(value) in (str, int) and bool(re.fullmatch(ID_PATTERN, str(value))) and len(str(value)) <= 100

def pause(platform):
    if platform == "lazada":
        time.sleep(1.1)

def search(broker, cookies, target, keyword, *, stop_on_match=False):
    matches = []
    for page in range(1, 1001):
        pause(target.platform)
        data = xhr(broker, cookies, "products_"+target.platform, {
            "platform":target.platform, "status":target.status, "keyword":keyword[:100],
            "page":page, "page_size":50}, [target.store_id])
        matches.extend(p for p in data["products"]
                       if valid_id(p.get("itemId")) and valid_id(p.get("shopId"))
                       and str(p["itemId"]) == target.product_id and str(p["shopId"]) == target.store_id)
        if len(matches) > 1:
            raise ProductDenied(HINT)
        # The read-only Lazada editor can stop at an exact account/store/item
        # match. The detail response must independently confirm the store.
        if stop_on_match and len(matches)==1 and valid_id(matches[0].get("platformItemId")):
            return matches[0]
        if data["complete"]:
            if len(matches) != 1 or not valid_id(matches[0].get("platformItemId")):
                raise ProductDenied(HINT)
            return matches[0]
    raise ProductDenied("Pencarian produk belum lengkap; isi judul persis.")

def sku_snapshot(row):
    skus = object_rows(row.get("skus"))
    if number(row.get("skuCount")) != len(skus):
        raise ProductDenied(INCOMPLETE)
    result = {}
    for s in skus:
        pid, iid = s.get("platformSkuId"), s.get("itemSkuId")
        if not valid_id(pid) or not valid_id(iid) or str(pid) in result or any(v["item_sku_id"] == str(iid) for v in result.values()):
            raise ProductDenied(INCOMPLETE)
        result[str(pid)] = {"item_sku_id":str(iid),
                            "price":number(s.get("salePrice") if s.get("salePrice") is not None else s.get("originalPrice")),
                            "stock":number(s.get("stock"))}
    return result

def verified_snapshot(row, platform, detail):
    """Prefer the exact live Shopee model detail over the cached listing.

    The listing provides the internal SKU identity. Live detail supplies the
    regular price and current stock. The independently read batch must still
    agree before writing; this does not bypass a mismatch or warehouse guard.
    """
    # Real Shopee non-variant listings contain zero SKU rows while the exact
    # live detail contains one model 0. Do not invent an internal SKU ID.
    if platform == "shopee" and number(row.get("skuCount")) == 0 and row.get("skus") in (None, []):
        models = object_rows(detail.get("modelList"))
        if (detail.get("hasModel") is not False or len(models) != 1 or str(models[0].get("modelId")) != "0"
                or str(detail.get("platformItemId")) != str(row.get("platformItemId"))
                or str(detail.get("shopId")) != str(row.get("shopId"))
                or not valid_id(row.get("platformItemId")) or not valid_id(row.get("shopId"))):
            raise ProductDenied(INCOMPLETE)
        price, stock = models[0].get("priceInfo"), models[0].get("stockInfo")
        if not isinstance(price, dict) or not isinstance(stock, dict):
            raise ProductDenied(INCOMPLETE)
        return {"0": {"item_sku_id": None, "price": number(price.get("originalPrice")),
                      "stock": number(stock.get("currentStock"))}}
    snapshot=sku_snapshot(row)
    if platform!="shopee" or "modelList" not in detail:
        return snapshot
    models=object_rows(detail["modelList"])
    seen=set()
    for model in models:
        identifier=str(model.get("modelId"))
        if identifier not in snapshot or identifier in seen:
            raise ProductDenied(INCOMPLETE)
        seen.add(identifier)
        price,stock=model.get("priceInfo"),model.get("stockInfo")
        if not isinstance(price,dict) or not isinstance(stock,dict):
            raise ProductDenied(INCOMPLETE)
        snapshot[identifier]["price"]=number(price.get("originalPrice"))
        snapshot[identifier]["stock"]=number(stock.get("currentStock"))
    if seen!=set(snapshot):
        raise ProductDenied(INCOMPLETE)
    return snapshot

def current_snapshot(broker,cookies,target,row,pid,detail=None):
    if target.platform=="shopee" and detail is None:
        detail=detail_view(product_xhr(broker,cookies,target,"detail",pid),target.platform,pid,cookies)
    return verified_snapshot(row,target.platform,detail or {})

def selected_sku(target, snapshot):
    matches = [k for k,v in snapshot.items()
               if (target.platform_sku_id is None or target.platform_sku_id == k)
               and (target.item_sku_id is None or target.item_sku_id == v["item_sku_id"])]
    if len(matches) != 1:
        raise ProductDenied("Pilih satu platformSkuId atau itemSkuId yang tepat dari detail produk.")
    return matches[0]

def product_xhr(broker, cookies, target, action, pid, kind=None, old=None, new=None, *, metadata=None):
    # All fields are constructed internally from exact, typed account/store/product resolution.
    if kind=="variants" and action=="save" and target.platform=="shopee":
        return request_json(broker,cookies,"POST","/api/platform/shopee/item/item/saveEditItem",{"shopId":target.store_id,"platformItemId":pid,"itemDetailJson":json.dumps(new,ensure_ascii=False,separators=(",",":"),allow_nan=False)})
    method, path = product_action_binding(target.platform, action)
    item = {"shopId":target.store_id, "platformItemId":pid}
    if action == "detail":
        data = item
    else:
        if action == "save":
            item.update(oldValue=json.dumps(old, ensure_ascii=False, separators=(",",":"), allow_nan=False),
                        newValue=json.dumps(new, ensure_ascii=False, separators=(",",":"), allow_nan=False))
        batch = {"logistics":"deliveryOption","category":"productAttributes"}.get(kind,ATTRIBUTE_BATCH.get(kind,kind)) if target.platform=="tiktok" else ATTRIBUTE_BATCH.get(kind,kind)
        data = {"batchType":batch, "itemList":[item]}
        if metadata is not None:
            expected=("shopName","site") if kind=="title" else ATTRIBUTE_METADATA.get((target.platform,kind))
            if action!="save" or expected is None or set(metadata)!=set(expected):
                raise ProductDenied(INCOMPLETE)
            item.update(metadata)
            data["_notDialog"]=True
    pause(target.platform)
    return request_json(broker,cookies,method,path,data)

def detail_view(result, platform, pid, cookies):
    d = result.get("itemDetail")
    id_field = "productId" if platform == "tiktok" else "platformItemId"
    if result.get("result") != "success" or not isinstance(d,dict) or str(d.get(id_field)) != pid:
        raise ProductDenied("Detail produk tidak tersedia; periksa otorisasi toko atau tautan eksternal EasyBoss.")
    from seller.display_data import product_detail_fields
    return product_detail_fields(d,[c["value"] for c in cookies])

def read_product_core(broker, cookies, target, *, expected_native_id=None, fast_read=False):
    """Shared exact product lookup after caller-specific account authorization.
    No SaaS checks or product writes; both callers retain their own access guard.
    """
    pause(target.platform)
    stores=xhr(broker,cookies,"stores",{"platform":target.platform})
    if not stores["complete"] or sum(valid_id(s.get("shopId")) and str(s["shopId"])==target.store_id for s in stores["stores"])!=1:
        raise ProductDenied("shopId tidak ditemukan atau ambigu pada platform/akun ini.")
    try:
        brand_choices=require_tiktok_active(broker,cookies,target.platform,target.store_id)
    except StoreInactive as exc:
        raise ProductDenied(str(exc)) from None
    fast_lazada=fast_read and target.platform=="lazada"
    if fast_lazada:
        row=search(broker,cookies,target,target.title or target.keyword,stop_on_match=True)
    else:
        row=search(broker,cookies,target,target.title or target.keyword)
    pid=str(row["platformItemId"])
    if expected_native_id is not None and pid != expected_native_id:
        raise ProductDenied(HINT)
    detail=detail_view(product_xhr(broker,cookies,target,"detail",pid),target.platform,pid,cookies)
    if fast_lazada:
        if detail.get("shopId") is None:
            # Older detail responses omit shopId. Retain the complete lookup in that case.
            verified=search(broker,cookies,target,target.title or target.keyword)
            if str(verified["platformItemId"])!=pid:
                raise ProductDenied(HINT)
            row=verified
        elif str(detail["shopId"])!=target.store_id:
            raise ProductDenied(HINT)
    return row,pid,detail,brand_choices


def title_plan(broker,cookies,target,pid,detail):
    from seller.mcp_read import safe_value
    secrets=[c["value"] for c in cookies]
    name=detail.get("itemName") or detail.get("productName") or detail.get("title")
    new_name=target.new_title
    if (not isinstance(name,str) or not name.strip() or not new_name.strip() or new_name!=new_name.strip()
            or any(ord(c)<32 or 0xD800<=ord(c)<=0xDFFF for c in new_name)
            or safe_value(new_name,secrets)!=new_name):
        raise ProductDenied("Nama produk tidak valid.")
    result=product_xhr(broker,cookies,target,"build",pid,"title")
    if result.get("result")!="success":
        raise ProductDenied("EasyBoss menolak persiapan edit nama produk.")
    items=object_rows(result.get("itemList"))
    if len(items)!=1 or str(items[0].get("shopId"))!=target.store_id or str(items[0].get("platformItemId"))!=pid:
        raise ProductDenied(INCOMPLETE)
    item=items[0]
    old=item.get("oldValue")
    expected={"title","skuItemNum","platformSkuId"} if target.platform=="lazada" else {"title"}
    if not isinstance(old,dict) or set(old)!=expected or old.get("title")!=name:
        raise ProductDenied("Nama pada detail dan data batch berbeda; muat ulang.")
    if target.platform=="lazada" and (not valid_id(old.get("platformSkuId")) or not isinstance(old.get("skuItemNum"),str)):
        raise ProductDenied(INCOMPLETE)
    meta={k:safe_value(item.get(k),secrets) for k in ("shopName","site")}
    if not all(isinstance(v,str) and v.strip() for v in meta.values()):
        raise ProductDenied(INCOMPLETE)
    new={**old,"title":new_name}
    return {"kind":"title","before":{"title":name},"after":{"title":new_name},"old":old,"new":new,"metadata":meta}


def numeric_attribute(value,places=3,*,positive=False):
    try:
        if type(value) not in (str,int,float) or not re.fullmatch(r"\d{1,5}(?:\.\d{1,6})?",str(value)):
            raise ValueError()
        n=Decimal(str(value))
        if n>10000 or (positive and n<=0) or n!=n.quantize(Decimal(10)**-places):
            raise ValueError()
        return format(n.normalize(),"f")
    except (InvalidOperation,ValueError):
        raise ProductDenied("Berat/dimensi tidak valid atau satuannya tidak didukung.") from None

def attribute_plan(broker,cookies,target,pid,detail):
    from seller.mcp_read import safe_value
    from seller.display_data import media_url
    kind=target.attribute
    platform=target.platform
    if kind=="variants":
        from seller.product_variants import plan
        if set(target.model_fields_set)-set(ProductTarget.model_fields)-{"attribute","variant_axes","dry_run","confirm","intent_token"}:
            raise ProductDenied("Isi hanya struktur varian.")
        return plan(broker,cookies,target,pid)
    if target.variant_axes is not None:
        raise ProductDenied("Struktur varian memerlukan aksi variants.")
    fields=ATTRIBUTE_METADATA.get((platform,kind))
    if fields is None:
        raise ProductDenied("Edit atribut ini belum didukung untuk marketplace tersebut.")
    provided={k for k in ("text","weight_kg","dimensions_cm","enabled","days","platform_sku_id","image_order","brand_id","service_ids","image_urls","variation_option","variation_image","category_id","category_values","category_custom_values") if getattr(target,k) is not None}
    required={"notes":{"text"},"parent_sku":{"text"},"weight":{"weight_kg"},"dims":{"dimensions_cm"},"cod":{"enabled"},
              "preorder":{"enabled","days"} if target.enabled else {"enabled"},
              "sku_code":{"text","platform_sku_id"},"gallery":{"image_urls"} if target.image_urls is not None else {"image_order"},"brand":{"brand_id"},"logistics":{"service_ids"},"sku_image":{"variation_option","variation_image"},"category":{"category_id","category_values"}|({"brand_id"} if target.brand_id is not None else set())|({"category_custom_values"} if target.category_custom_values is not None else set())}[kind]
    if provided!=required or (platform=="lazada" and kind in ("weight","dims"))!=target.all_variants:
        raise ProductDenied("Isi hanya atribut yang dipilih; Lazada berat/dimensi memerlukan persetujuan seluruh varian.")
    secrets=[c["value"] for c in cookies]
    result=product_xhr(broker,cookies,target,"build",pid,kind)
    if result.get("result")!="success":
        raise ProductDenied("EasyBoss menolak persiapan edit atribut.")
    items=object_rows(result.get("itemList"))
    if len(items)!=1 or str(items[0].get("shopId"))!=target.store_id or str(items[0].get("platformItemId"))!=pid:
        raise ProductDenied(INCOMPLETE)
    item=items[0]
    old=item.get("oldValue")
    if not isinstance(old,dict):
        raise ProductDenied(INCOMPLETE)
    if kind=="category":
        from seller.product_categories import plan
        before,after,new,meta=plan(broker,cookies,target,detail,item,old)
        return {"kind":kind,"before":{"attribute":before},"after":{"attribute":after},"old":old,"new":new,"metadata":meta}
    if kind=="logistics":
        from seller.product_logistics import plan
        before,after,old,new,meta=plan(broker,cookies,target,detail,item,old)
        return {"kind":kind,"before":{"attribute":before},"after":{"attribute":after},"old":old,"new":new,"metadata":meta}
    if kind=="sku_image":
        from seller.product_media import sku_image_plan
        before,after,new,meta=sku_image_plan(target,detail,item,old,secrets)
        return {"kind":kind,"before":{"attribute":before},"after":{"attribute":after},"old":old,"new":new,"metadata":meta}
    meta={k:(False if k=="showAll" else media_url(item.get(k),secrets) if k=="picUrl" else old.get("imgUrls") if k=="imgUrls" else safe_value(item.get(k),secrets)) for k in fields}
    if any(k not in ("showAll","imgUrls") and (not isinstance(v,str) or not v.strip()) for k,v in meta.items()):
        raise ProductDenied(INCOMPLETE)
    new=deepcopy(old)
    def exact(obj,keys):
        if not isinstance(obj,dict) or set(obj)!=set(keys):
            raise ProductDenied(INCOMPLETE)
    def same(a,b):
        if a!=b:
            raise ProductDenied("Detail dan batch atribut berbeda; muat ulang.")
    def rep_sku():
        if not valid_id(old.get("platformSkuId")) or not isinstance(old.get("skuItemNum"),str):
            raise ProductDenied(INCOMPLETE)
        same(safe_value(old["skuItemNum"],secrets),old["skuItemNum"])
    def norm_map(obj,keys,places=2):
        return {k:numeric_attribute(obj.get(k),places) for k in keys}
    if kind=="notes":
        exact(old,("notes","imgUrls","descriptionType","isSupportRichTextDesc") if platform=="shopee" else ("notes","imgUrls","skuItemNum","platformSkuId") if platform=="lazada" else ("notes","imgUrls"))
        if platform=="lazada":rep_sku()
        if platform=="shopee" and (old["descriptionType"]!="normal" or old["isSupportRichTextDesc"] is not False):
            raise ProductDenied("Deskripsi kaya Shopee memerlukan editor khusus; tidak ada perubahan.")
        before=old["notes"]
        if not isinstance(before,str) or safe_value(before,secrets,65536)!=before or not isinstance(old["imgUrls"],list) or any(not media_url(u,secrets) for u in old["imgUrls"]):
            raise ProductDenied(INCOMPLETE)
        displayed=detail.get("notes" if platform=="lazada" else "description")
        # Lazada detail rewrites its own CDN image URLs to WebP; batch uses the
        # original JPG. Only normalize this exact observed image-src suffix,
        # not arbitrary content, other hosts, or URLs elsewhere in the text.
        if platform=="lazada" and isinstance(displayed,str):
            displayed=re.sub(r'(<img\s+src="https://[a-z0-9-]+\.slatic\.net/p/[a-f0-9]+\.jpg)_webp(")',r'\1\2',displayed)
        same(before,displayed)
        text=target.text
        if not text or not text.strip() or safe_value(text,secrets,16000)!=text or any(ord(c)<32 and c not in "\n\r\t" for c in text):
            raise ProductDenied("Deskripsi baru tidak valid.")
        content=text if platform=="shopee" else "<p>"+escape(text).replace("\r\n","\n").replace("\n","<br>")+"</p>"
        after=(before+("\n" if platform=="shopee" else "")+content) if target.description_mode=="append" else content
        if len(after)>65536:
            raise ProductDenied("Deskripsi terlalu panjang.")
        new["notes"]=after
    elif kind=="parent_sku":
        exact(old,("itemNum",))
        before=old["itemNum"]
        after=target.text
        if not isinstance(before,str) or safe_value(before,secrets)!=before or after!=after.strip() or len(after)>100 or safe_value(after,secrets)!=after or any(ord(c)<32 for c in after):
            raise ProductDenied("SKU induk tidak valid.")
        same(before,detail.get("itemSku"))
        new["itemNum"]=after
    elif kind=="sku_code":
        key,codefield,namefield,detailkey,detailid,detailcode=(
            ("skus","skuItemNum","name","modelList","modelId","modelSku") if platform=="shopee"
            else ("skuList","sellerSku","skuName","skus","id","sellerSku"))
        exact(old,(key,"sourceItemInfo"))
        source=old["sourceItemInfo"]
        source_fields={"source","sourceNameFw","sourceAddress","sourceAddressFw","oriItemNum","price","sourceItemId","sourceSite"}
        if source!=[] and (not isinstance(source,dict) or set(source)!=source_fields or any(safe_value(v,secrets,4096)!=v for v in source.values())):
            raise ProductDenied(INCOMPLETE)
        if meta["salePropType"] not in ("multiple","singleItem") or meta["salePropType"]!=detail.get("salePropType"):
            raise ProductDenied(INCOMPLETE)
        models=object_rows(detail.get(detailkey))
        modelmap={str(v.get(detailid)):v for v in models}
        entries=object_rows(old[key])
        if len(models)!=len(modelmap) or len(entries)!=len(modelmap):
            raise ProductDenied(INCOMPLETE)
        before={}
        for entry in entries:
            exact(entry,("skuId",namefield,"skuNameList",codefield))
            sid=str(entry["skuId"])
            code=entry[codefield]
            if not valid_id(entry["skuId"]) or sid in before or sid not in modelmap or not isinstance(code,str) or safe_value(code,secrets)!=code:
                raise ProductDenied(INCOMPLETE)
            if not isinstance(entry[namefield],str) or safe_value(entry[namefield],secrets)!=entry[namefield] or not isinstance(entry["skuNameList"],list) or any(not isinstance(x,str) or safe_value(x,secrets)!=x for x in entry["skuNameList"]):
                raise ProductDenied(INCOMPLETE)
            same(code,modelmap[sid].get(detailcode))
            before[sid]=code
        code=target.text
        sid=target.platform_sku_id
        if sid not in before or code!=code.strip() or len(code)>100 or safe_value(code,secrets)!=code or any(ord(c)<32 for c in code) or (code and any(s!=sid and v==code for s,v in before.items())):
            raise ProductDenied("Kode SKU baru tidak valid atau sudah digunakan varian lain.")
        after={**before,sid:code}
        for entry in new[key]:
            if str(entry["skuId"])==sid:
                entry[codefield]=code
    elif kind=="gallery":
        exact(old,("imgUrls",))
        before=old["imgUrls"]
        if not isinstance(before,list) or not 1<=len(before)<=9 or any(not media_url(v,secrets) for v in before) or len(set(before))!=len(before):
            raise ProductDenied(INCOMPLETE)
        same(before,detail.get("imageUrls" if platform=="shopee" else "imgUrls"))
        same(meta["title"],detail.get("itemName" if platform=="shopee" else "productName"))
        if target.image_urls is not None:
            from seller.product_media import gallery_urls
            after=gallery_urls(platform,target.image_urls,before,secrets)
        else:
            if sorted(target.image_order)!=list(range(1,len(before)+1)):
                raise ProductDenied("Urutan foto harus memuat semua foto yang sudah ada, masing-masing tepat satu kali.")
            after=[before[i-1] for i in target.image_order]
        new["imgUrls"]=after
    elif kind=="brand":
        exact(old,("brandId","brandName"))
        before={"brandId":str(old["brandId"]),"brandName":old["brandName"]}
        same(before,{"brandId":str(detail.get("brandId")),"brandName":detail.get("brandName")})
        choices=require_tiktok_active(broker,cookies,platform,target.store_id)
        available=[b for b in choices if b["brandId"]==target.brand_id]
        if len(available)!=1:
            raise ProductDenied("Merek tidak tersedia atau tidak diotorisasi oleh toko.")
        after=available[0]
        new.update(after)
    elif kind=="cod":
        exact(old,("isCodOpen",))
        if str(old["isCodOpen"]) not in ("0","1"):
            raise ProductDenied(INCOMPLETE)
        before=str(old["isCodOpen"])=="1"
        same(str(old["isCodOpen"]),str(detail.get("isCodOpen")))
        after=target.enabled
        new["isCodOpen"]="1" if after else "0"
    elif kind=="preorder":
        if platform=="shopee":
            exact(old,("preOrderType","isPreSale","daysToShip"))
            if old["preOrderType"]!="spu" or type(old["isPreSale"]) is not bool:
                raise ProductDenied("Preorder per SKU belum didukung.")
            pre=detail.get("preOrder")
            if not isinstance(pre,dict):
                raise ProductDenied(INCOMPLETE)
            before={"enabled":old["isPreSale"],"days":number(old["daysToShip"])}
            same(before,{"enabled":pre.get("isPreOrder"),"days":number(pre.get("daysToShip"))})
            after={"enabled":target.enabled,"days":target.days if target.enabled else 1}
            new.update(isPreSale=after["enabled"],daysToShip=after["days"])
        else:
            exact(old,("platformSkuId","skuItemNum","preorderEnable","preorderDays"))
            rep_sku()
            if old["preorderEnable"] not in ("Yes","No"):
                raise ProductDenied(INCOMPLETE)
            before={"enabled":old["preorderEnable"]=="Yes","days":number(old["preorderDays"]) if old["preorderDays"] not in ("",None) else None}
            same((old["preorderEnable"],str(old["preorderDays"])),(detail.get("preorderEnable"),str(detail.get("preorderDays"))))
            # The exact EasyBoss UI sends Yes and a string day count; Lazada
            # remains the authority for store-specific whitelist eligibility.
            after={"enabled":target.enabled,"days":target.days if target.enabled else None}
            new.update(preorderEnable="Yes" if target.enabled else "No",preorderDays=str(target.days) if target.enabled else "")
    else:
        dimkeys=("packageLength","packageWidth","packageHeight")
        value=numeric_attribute(target.weight_kg,3 if platform=="shopee" else 2,positive=True) if kind=="weight" else [numeric_attribute(v,2,positive=True) for v in target.dimensions_cm]
        if platform=="lazada":
            exact(old,("skus",))
            entries=object_rows(old["skus"])
            models=detail.get("skuMap")
            if not isinstance(models,dict) or len(models)!=len(entries):
                raise ProductDenied(INCOMPLETE)
            modelmap={str(v.get("platformSkuId")):v for v in object_rows(list(models.values()))}
            if len(modelmap)!=len(entries):
                raise ProductDenied(INCOMPLETE)
            before={};after={}
            for o,n in zip(entries,new["skus"]):
                keys=("weight",) if kind=="weight" else ("length","width","height")
                exact(o,("skuId","name","itemNum",*keys))
                sid=str(o["skuId"])
                if not valid_id(o["skuId"]) or sid in before or sid not in modelmap or not isinstance(o["itemNum"],str):
                    raise ProductDenied(INCOMPLETE)
                same(o["itemNum"],modelmap[sid].get("itemNum"))
                oldvals=[numeric_attribute(o[k],2) for k in keys]
                same(oldvals,[numeric_attribute(modelmap[sid].get(k),2) for k in (("weight",) if kind=="weight" else dimkeys)])
                before[sid]=oldvals[0] if kind=="weight" else oldvals
                after[sid]=value
                if kind=="weight":n["weight"]=format(Decimal(value),".2f")
                else:n.update({k:float(v) for k,v in zip(keys,value)})
            same(set(before),set(modelmap))
        elif platform=="shopee":
            if kind=="weight":
                exact(old,("weight",))
                before=numeric_attribute(old["weight"])
                same(before,numeric_attribute(detail.get("weight")))
                after=value
                new["weight"]=format(Decimal(value),".3f")
            else:
                exact(old,("dimension",));exact(old["dimension"],dimkeys)
                before=list(norm_map(old["dimension"],dimkeys).values())
                if not isinstance(detail.get("dimension"),dict):
                    raise ProductDenied(INCOMPLETE)
                same(before,list(norm_map(detail["dimension"],dimkeys).values()))
                after=value
                new["dimension"]={k:float(v) for k,v in zip(dimkeys,value)}
        else:
            exact(old,(*dimkeys,"packageDimensionUnit",*(("weight",) if kind=="weight" else ())))
            if old["packageDimensionUnit"]!="metric" or detail.get("packageDimensionUnit")!="metric" or detail.get("packageWeightUnit")!="KILOGRAM":
                raise ProductDenied("Satuan TikTok selain kg/cm belum didukung.")
            same(norm_map(old,dimkeys),norm_map(detail,dimkeys))
            if kind=="weight":
                before=numeric_attribute(old["weight"],2)
                same(before,numeric_attribute(detail.get("packageWeight"),2))
                after=value
                new["weight"]=format(Decimal(value),".2f")
            else:
                before=list(norm_map(old,dimkeys).values())
                after=value
                new.update({k:v for k,v in zip(dimkeys,value)})
    return {"kind":kind,"before":{"attribute":before},"after":{"attribute":after},"old":old,"new":new,"metadata":meta}


def batch_values(result, target, pid, kind, sku, snapshot, value):
    if result.get("result") != "success":
        raise ProductDenied("EasyBoss menolak pembacaan batch; periksa otorisasi toko atau tautan eksternal EasyBoss.")
    items = object_rows(result.get("itemList"))
    if len(items) != 1 or str(items[0].get("shopId")) != target.store_id or str(items[0].get("platformItemId")) != pid:
        raise ProductDenied(INCOMPLETE)
    old = items[0].get("oldValue")
    if not isinstance(old,dict):
        raise ProductDenied(INCOMPLETE)
    # Reject non-JSON values before a durable claim or any write.
    try:
        json.dumps(old,allow_nan=False)
    except (ValueError,TypeError):
        raise ProductDenied(INCOMPLETE) from None
    new = deepcopy(old)
    platform = target.platform
    skus = object_rows(new.get("skuList" if platform == "tiktok" else "skus"))
    # A Shopee stock item summary is not a second variant.
    variants = [s for s in skus if s.get("isItem") not in (1,"1")] if platform == "shopee" and kind == "stock" else skus
    if not variants and len(snapshot) == 1:
        variants = skus
    if len(variants) != len(snapshot):
        raise ProductDenied(INCOMPLETE)
    mapping = {}
    for s in variants:
        sid = str(s.get("skuId"))
        candidates = [k for k,v in snapshot.items() if sid in (k,v["item_sku_id"])]
        if not candidates and len(snapshot) == 1 and sid == pid and s.get("isItem") in (1,"1"):
            candidates = list(snapshot)
        if len(candidates) != 1 or candidates[0] in mapping:
            raise ProductDenied(INCOMPLETE)
        mapping[candidates[0]] = s
    field = "originalPrice" if platform == "tiktok" and kind == "price" else kind
    for k,s in mapping.items():
        if number(s.get(field)) != snapshot[k][kind]:
            raise ProductDenied("Nilai batch dan daftar SKU berbeda; ulangi pembacaan.")
    def set_value(row, field, n):
        if field not in row:
            raise ProductDenied(INCOMPLETE)
        number(row[field])
        row[field] = str(n) if isinstance(row[field],str) else n
    selected = mapping[sku]
    set_value(selected, field, value)
    if kind == "stock":
        if platform in ("shopee","tiktok"):
            location_field = "sellerStock" if platform == "shopee" else "stockInfos"
            stock_field = "stock" if platform == "shopee" else "availableStock"
            locations = selected.get(location_field)
            if locations is not None:
                locations = object_rows(locations)
                if len(locations) != 1:
                    raise ProductDenied("Stok multi-gudang memerlukan alokasi eksplisit; tidak ada tulis.")
                set_value(locations[0],stock_field,value)
            elif platform == "tiktok" or selected.get("isItem") not in (1,"1"):
                raise ProductDenied(INCOMPLETE)
            if platform == "shopee" and len(snapshot) == 1:
                for s in skus:
                    if s.get("isItem") in (1,"1"):
                        set_value(s,"stock",value)
        if platform == "tiktok":
            stocks = [number(s["stock"]) for s in variants]
            for name,n in (("itemStock",sum(stocks)),("minSkuStock",min(stocks)),("maxSkuStock",max(stocks))):
                set_value(new,name,n)
    if kind == "price" and platform == "tiktok" and len(snapshot) == 1:
        set_value(new,"itemOriginalPrice",value)
    return old,new

def build_edit_plans(broker,cookies,target,pid,detail,snapshot):
    """Shared preparation for Seller execution and ERP preview; no save call."""
    if isinstance(target,AttributeChange):
        return "attribute",[attribute_plan(broker,cookies,target,pid,detail)]
    if isinstance(target,TitleChange):
        return "title",[title_plan(broker,cookies,target,pid,detail)]
    sku=selected_sku(target,snapshot)
    plans=[]
    for kind in ("price","stock"):
        value=getattr(target,kind)
        if value is None:
            continue
        old,new=batch_values(product_xhr(broker,cookies,target,"build",pid,kind),
                             target,pid,kind,sku,snapshot,value)
        before=values(snapshot,kind)
        after={**before,sku:value}
        plans.append({"kind":kind,"before":before,"after":after,"old":old,"new":new})
    return sku,plans


def strict_success(result):
    return (result.get("result") == "success" and type(result.get("successNum")) is int
            and result["successNum"] == 1 and type(result.get("failNum")) is int
            and result["failNum"] == 0 and result.get("errReasonMap") in ([],{}))

def explicit_rejection(result):
    return ((type(result.get("failNum")) is int and result["failNum"] > 0)
            or (isinstance(result.get("errReasonMap"),(dict,list)) and bool(result["errReasonMap"]))
            or result.get("result") in ("error","fail","failure"))

def upstream_error(result):
    # Never pass arbitrary upstream error text through to clients or audit.
    reason = result.get("errReasonMap")
    if isinstance(reason,dict) and "seller is inactived" in json.dumps(reason):
        return "Toko tidak aktif (seller is inactived)."
    return "EasyBoss tidak mengonfirmasi satu perubahan berhasil."

def digest(data):
    return sha256(json.dumps(data,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def intent_payload(actor, target, pid, sku, plans, ciphertext):
    from seller.product_variants import stable
    plans=[{**p,"old":stable(p["old"]),"new":stable(p["new"])} if p["kind"]=="variants" else p for p in plans]
    return {"type":"product_write","actor":actor,"store":target.store_id,"platform":target.platform,
            "product":target.product_id,"platform_item":pid,"sku":sku,
            "plan":digest([(p["kind"],p["before"],p["after"],p.get("old") if "metadata" in p else None,p.get("new") if "metadata" in p else None,p.get("metadata")) for p in plans]),
            "session":sha256(ciphertext.encode()).hexdigest()}

def confirm_intent(broker, actor, target, pid, sku, plans, ciphertext):
    payload = intent_payload(actor,target,pid,sku,plans,ciphertext)
    if target.dry_run:
        return broker._box.seal({**payload,"expires":int(time.time())+300},purpose="request",account_id=target.account_id)
    try:
        token = broker._box.open(target.intent_token or "",purpose="request",account_id=target.account_id)
    except SecretError:
        raise ProductDenied("Token intent wajib; lakukan dry run.") from None
    if (not isinstance(token,dict) or type(token.get("expires")) is not int or token["expires"] < time.time()
            or {k:v for k,v in token.items() if k!="expires"} != payload):
        raise ProductDenied("Token intent kedaluwarsa atau data berubah; ulangi dry run.")
    return None

def values(snapshot, kind):
    return {k:v[kind] for k,v in snapshot.items()}

def observed(broker,cookies,target,keyword,pid,kind,before,after):
    try:
        if kind=="variants":
            from seller.product_variants import read,snapshot
            current={"attribute":snapshot(read(broker,cookies,target,pid),cookies)}
        elif kind=="title" or kind in ATTRIBUTE_BATCH:
            detail=detail_view(product_xhr(broker,cookies,target,"detail",pid),target.platform,pid,cookies)
            current=(title_plan if kind=="title" else attribute_plan)(broker,cookies,target,pid,detail)["before"]
        else:
            row=search(broker,cookies,target,keyword)
            if str(row["platformItemId"]) != pid:
                return "unknown"
            snapshot=current_snapshot(broker,cookies,target,row,pid)
            # Require the separate native batch read to agree after a write,
            # not merely the possibly cached listing. No second save occurs.
            sample=next(iter(snapshot))
            batch_values(product_xhr(broker,cookies,target,"build",pid,kind),
                         target,pid,kind,sample,snapshot,snapshot[sample][kind])
            current=values(snapshot,kind)
    except BrokerError:
        return "unknown"
    if current == after:
        return "applied"
    if current == before:
        return "not_applied"
    return "unknown"

def save_plan(db,broker,actor,target,context,ciphertext,cookies,pid,sku,keyword,plan, *, channel="dashboard"):
    kind,before,after = plan["kind"],plan["before"],plan["after"]
    key = (target.account_id,target.store_id,pid,kind,digest([sku,after[sku]]))
    existing = db.get(ProductWriteIntent,key)
    if existing:
        status = existing.status
        old_before, old_after = existing.before_value,existing.after_value
        db.rollback()
        if status != "pending":
            # Reconcile only; NEVER send another mutation for a previously claimed value.
            status=observed(broker,cookies,target,keyword,pid,kind,old_before,old_after)
            db.get(ProductWriteIntent,key).status=status
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                status="unknown"
        return {"kind":kind,"status":"unknown" if status=="pending" else status,"replayed":False,
                "message":"Intent sudah ada; hanya rekonsiliasi, tidak dikirim ulang."}
    db.rollback()
    if before == after:
        return {"kind":kind,"status":"unchanged","message":"Nilai sudah identik; tidak ada mutasi."}
    from seller.models import now
    stamp = now()
    db.add(ProductWriteIntent(account_id=key[0],store_id=key[1],product_id=key[2],kind=key[3],
                              value_hash=key[4],status="pending",before_value=before,after_value=after,created_at=stamp))
    audit(db,actor,"product_"+kind,"started",account=target.account_id,channel=channel,created_at=stamp,
          store_id=target.store_id,target_id=pid,detail={"kind":kind,"sku":sku,"before":before.get(sku),"after":after.get(sku)})
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ProductDenied("Intent sudah ada atau produk sedang menunggu rekonsiliasi.") from None
    try:
        if access(db,actor,target,True) != (context,ciphertext):
            raise ProductDenied("Sesi berubah; tidak ada mutasi.")
        require_tiktok_active(broker,cookies,target.platform,target.store_id)
        # The durable reservation also protects this recheck across REST/MCP processes.
        current=search(broker,cookies,target,keyword)
        if str(current["platformItemId"]) != pid:
            raise ProductDenied("Nilai SKU berubah setelah reservasi; tidak ada mutasi.")
        if kind=="title" or kind in ATTRIBUTE_BATCH or kind=="variants":
            detail=detail_view(product_xhr(broker,cookies,target,"detail",pid),target.platform,pid,cookies)
            fresh=(title_plan if kind=="title" else attribute_plan)(broker,cookies,target,pid,detail)
            from seller.product_variants import stable
            same=lambda v,w:stable(v)==stable(w) if kind=="variants" else v==w
            if fresh["before"]!=before or not same(fresh["old"],plan["old"]) or not same(fresh["new"],plan["new"]) or fresh["metadata"]!=plan["metadata"]:
                raise ProductDenied("Nama atau identitas batch berubah; ulangi pratinjau.")
            old,new=fresh["old"],fresh["new"]
        else:
            snapshot=current_snapshot(broker,cookies,target,current,pid)
            if values(snapshot,kind) != before:
                raise ProductDenied("Nilai SKU berubah setelah reservasi; tidak ada mutasi.")
            old,new=batch_values(product_xhr(broker,cookies,target,"build",pid,kind),
                                 target,pid,kind,sku,snapshot,after[sku])
        if access(db,actor,target,True) != (context,ciphertext):
            raise ProductDenied("Sesi berubah; tidak ada mutasi.")
    except BrokerError:
        db.delete(db.get(ProductWriteIntent,key))
        db.commit()
        raise
    from seller.erp_provider_fence import lease
    from contextlib import ExitStack
    # Acquire only after the local exact-target plan is validated. If denied,
    # the local intent was never dispatched and can be safely removed.
    with ExitStack() as stack:
        try:
            shared = stack.enter_context(lease(target.account_id, target.store_id, "product_" + kind))
        except BrokerError:
            db.delete(db.get(ProductWriteIntent,key))
            db.commit()
            raise
        # Claim committed before any mutation. No database lock across HTTP.
        message="Respons tulis tidak pasti; rekonsiliasi tanpa retry."
        rejected=success=False
        try:
            response=product_xhr(broker,cookies,target,"save",pid,kind,old,new,**({"metadata":plan["metadata"]} if "metadata" in plan else {}))
            success=(response.get("result")=="success" and not response.get("failDataModules")) if kind=="variants" else strict_success(response)
            rejected=explicit_rejection(response)
            if success or rejected:
                message="Respons tulis sukses." if success else upstream_error(response)
        except BrokerError:
            pass  # no retry; always reconcile before any subsequent decision
        status=observed(broker,cookies,target,keyword,pid,kind,before,after)
        if rejected and status == "applied":
            status="unknown"
        if success and status != "applied":
            message="Respons sukses tetapi nilai SKU belum terverifikasi; jangan ulangi."
        db.get(ProductWriteIntent,key).status=status
        from seller.sync_engine import invalidate_product_snapshot
        verified=(target.store_id,target.product_id,pid,kind,after) if status=="applied" else None
        invalidate_product_snapshot(db,target.account_id,target.platform,verified=verified)
        audit(db,actor,"product_"+kind,status,account=target.account_id,channel=channel,
              store_id=target.store_id,target_id=pid,detail={"kind":kind,"sku":sku,"before":before.get(sku),"after":after.get(sku)})
        db.commit()
        if shared is not None:
            shared["verified"] = status in ("applied", "not_applied") and (status == "applied" or rejected)
        return {"kind":kind,"status":status,"message":message,"upstream_confirmed":success,
                "reconciled":not success}

def execute_product(db, broker, user, target, write=False, *, channel="dashboard"):
    if write and not target.dry_run:
        return _execute_product_once(db, broker, user, target, write, channel=channel)
    recovery = {}
    try:
        return _execute_product_once(db, broker, user, target, write, channel=channel, recovery=recovery)
    except SessionExpired:
        run_account(db, broker, target.account_id, "status", {},
                    rejected_cookie=recovery.get("ciphertext"))
        recovery = {}
        try:
            return _execute_product_once(db, broker, user, target, write, channel=channel, recovery=recovery)
        except SessionExpired:
            invalidate_rejected_read_session(db, target.account_id, recovery.get("ciphertext"))
            raise


def _execute_product_once(db, broker, user, target, write, *, channel, recovery=None):
    actor=user.id
    aid=target.account_id if db.get(EasyBossAccount,target.account_id) else None
    title_edit=isinstance(target,TitleChange)
    attribute_edit=isinstance(target,AttributeChange)
    photo_upload=isinstance(target,PhotoUpload)
    general_edit=title_edit or attribute_edit or photo_upload
    operation="product_photo_upload" if photo_upload else "product_"+target.attribute if attribute_edit else "product_title" if title_edit else "product_price_stock" if write else "product_detail"
    outcome="denied"
    try:
        access(db,actor,target,write)
        if write:
            if not general_edit and target.price is None and target.stock is None:
                raise ProductDenied("Isi price atau stock.")
            if target.status != "onsale":
                raise ProductDenied("Aksi tulis hanya untuk produk aktif.")
            if not target.dry_run and not target.confirm:
                raise ProductDenied("confirm=true wajib untuk eksekusi.")
        with broker._locked(target.account_id):
            context,ciphertext=access(db,actor,target,write)
            if recovery is not None:
                recovery["ciphertext"] = ciphertext
            cookies=broker._box.open(ciphertext,purpose="cookie",account_id=target.account_id)
            broker._identity(context,cookies,"cookie")
            if target.platform=="lazada" and not write and not general_edit:
                row,pid,detail,brand_choices=read_product_core(broker,cookies,target,fast_read=True)
            else:
                row,pid,detail,brand_choices=read_product_core(broker,cookies,target)
            keyword=str(row.get("itemTitle") or row.get("title") or target.title or target.keyword)
            if photo_upload:
                from seller.product_media import upload
                if access(db,actor,target,True)!=(context,ciphertext):
                    raise ProductDenied("Sesi berubah; tidak ada unggahan.")
                from seller.erp_provider_fence import lease
                with lease(target.account_id, target.store_id, "product_photo_upload") as shared:
                    image=upload(broker,cookies,target)
                    if shared is not None:
                        shared["verified"] = True
                outcome="ok"
                return {"image_url":image,"product_changed":False}
            snapshot={} if general_edit else current_snapshot(broker,cookies,target,row,pid,detail)
            if snapshot and target.platform=="shopee" and "modelList" in detail:
                row["stock"]=sum(v["stock"] for v in snapshot.values())
                for sku_row in row.get("skus") or []:
                    value=snapshot[str(sku_row["platformSkuId"])]
                    sku_row["originalPrice"]=value["price"]
                    sku_row["stock"]=value["stock"]
            if target.platform=="tiktok":
                detail["brandOptions"]=brand_choices
            if target.include_categories:
                from seller.product_categories import editor_options
                detail["categoryEditor"]=editor_options(broker,cookies,target,detail)
            if target.include_logistics:
                from seller.product_logistics import options
                detail["logisticsOptions"]=options(broker,cookies,target,detail)
            result={"product":row,"detail":detail,"detail_level":"platform_detail","sku_available":bool(snapshot)}
            if write:
                sku,plans=build_edit_plans(broker,cookies,target,pid,detail,snapshot)
                if access(db,actor,target,True)!=(context,ciphertext):
                    raise ProductDenied("Sesi berubah; ulangi pembacaan.")
                token=confirm_intent(broker,actor,target,pid,sku,plans,ciphertext)
                result.update(dry_run=target.dry_run,applied=False,platform_sku_id=sku,
                              changes=[{k:p[k] for k in ("kind","before","after")} for p in plans])
                if target.dry_run:
                    result["intent_token"]=token
                else:
                    outcomes=[]
                    for plan in plans:
                        # Recheck exact current SKU values before each independent write.
                        current=search(broker,cookies,target,keyword)
                        if str(current["platformItemId"]) != pid or (not general_edit and values(current_snapshot(broker,cookies,target,current,pid),plan["kind"]) != plan["before"]):
                            outcomes.append({"kind":plan["kind"],"status":"unknown","message":"Nilai berubah sebelum tulis; ulangi pembacaan."})
                            break
                        item=save_plan(db,broker,actor,target,context,ciphertext,cookies,pid,sku,keyword,plan,channel=channel)
                        outcomes.append(item)
                        if item["status"] not in ("applied","unchanged"):
                            break
                    result.update(outcomes=outcomes,applied=len(outcomes)==len(plans)
                                  and all(o["status"] in ("applied","unchanged") for o in outcomes)
                                  and any(o["status"]=="applied" for o in outcomes))
            if access(db,actor,target,write)!=(context,ciphertext):
                raise ProductDenied("Sesi berubah; periksa hasil sebelum mengulang.")
            outcome="ok" if not write or target.dry_run or result["applied"] else "not_applied"
            return result
    except (IdentityMismatch,SecretError,SessionExpired) as exc:
        if isinstance(exc, SessionExpired) and recovery is not None:
            # First, read-only attempt: let the shared recovery path refresh.
            outcome = "failed"
            raise
        db.rollback()
        a=db.get(EasyBossAccount,aid,with_for_update=True)
        if a:
            a.state="expired" if isinstance(exc,SessionExpired) else "quarantined"
            a.cookie_ciphertext=None
            session=db.get(Session,aid)
            if session:
                db.delete(session)
        if isinstance(exc,SessionExpired):
            raise
        raise ProductDenied("Identitas akun tidak cocok.") from None
    except Denied:
        raise
    except OperationalError:
        db.rollback()
        outcome="failed"
        raise BrokerError("Database sedang sibuk") from None
    except BrokerError:
        outcome="failed"
        raise
    finally:
        audit(db,actor,operation,outcome,account=aid,channel=channel,store_id=target.store_id,
              target_id=target.product_id)
        db.commit()

