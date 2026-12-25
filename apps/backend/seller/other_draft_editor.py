"""Domestic native draft editors and guarded existing draft detail, no automatic publication."""
import json
from itertools import product
from urllib.parse import urlencode,urlsplit
from seller import draft_editor as d, product_categories as pc, product_media, product_lifecycle
from seller.display_data import media_url
from seller.mcp_read import xhr,rows,safe_value
from seller.store_operations import require_tiktok_active
from seller.retail_shelf_actions import one,fingerprint

OPTIONS="easyboss_native_other_draft_options"
DETAIL="easyboss_native_product_draft_detail"
ACTIONS={"other_draft_create","other_draft_publish","other_draft_edit"}
require=d.require

def root(a): return "/api/platform/"+a.platform+"/move/collect_box/"
def move(a): return "/api/platform/"+a.platform+"/move/move_collect/"

def category_tree(b,c,a):
    result=d.checked(b,c,"POST",root(a)+"getCategoryTreeBySite",{"site":"ID",**({"version":"2"} if a.platform=="tiktok" else {})})
    out={}
    def visit(nodes,parents=(),depth=0):
        require(isinstance(nodes,dict) and depth<=8,"Struktur kategori berubah")
        for key,r in nodes.items():
            require(isinstance(r,dict) and str(r.get("cid"))==key and r.get("isLastLevel") in ("0","1"),"Identitas kategori berubah")
            name=pc.label(r.get("name"),[x["value"] for x in c])
            if r.get("disabled") is True:continue
            path=(*parents,name)
            if r["isLastLevel"]=="1":out[key]=" > ".join(path)
            else:visit(r.get("children"),path,depth+1)
    visit(result.get("cateTree"))
    require(a.category_id in out,"Pilih kategori daun aktif")
    return out[a.category_id]

def metadata(b,c,a):
    store=product_lifecycle.shop(b,c,a)
    require(store.get("site")=="ID","Hanya toko Indonesia")
    name=category_tree(b,c,a)
    if a.platform=="tiktok":
        raw=d.checked(b,c,"GET",root(a)+"getCategoryMetadata?"+urlencode({"cid":a.category_id,"site":"ID","shopIds[0]":a.store_id,"categoryVersion":"2"}),None).get("categoryMetadata")
        require(isinstance(raw,dict) and isinstance(raw.get("categoryConfig"),dict),"Metadata TikTok berubah")
        wh=d.checked(b,c,"POST",root(a)+"getShopWarehouseListMap",{"shopIds":[a.store_id]}).get("shopIdWarehouseListMap")
        require(isinstance(wh,dict) and isinstance(wh.get(a.store_id),list),"Gudang TikTok belum terverifikasi")
        warehouses=[{"id":str(w["warehouseId"]),"name":safe_value(w.get("warehouseName"),[x["value"] for x in c])} for w in wh[a.store_id] if str(w.get("shopId"))==a.store_id and w.get("status")=="enable" and w.get("warehouseEffectStatus")=="1"]
        brands=require_tiktok_active(b,c,a.platform,a.store_id)
        return name,raw,warehouses,brands
    raw=d.checked(b,c,"POST",root(a)+"getAttributeRuleList",{"site":"ID","cid":a.category_id})
    return name,{"rules":rows(raw,"attributeRuleList")},[],[]

def options(b,c,a):
    category,raw,warehouses,brands=metadata(b,c,a)
    if a.platform=="tiktok":
        attributes=[{"id":str(r["attrId"]),"name":r["name"],"required":r["isMandatory"],"multiple":r.get("isMultipleSelected"),"options":[{"id":str(v["id"]),"name":v["name"]} for v in r.get("values",[])[:100]]} for r in rows(raw,"categoryProductAttrList")]
        variants=[{"name":r["name"],"custom":r.get("isCustomized")} for r in rows(raw,"categorySaleAttrList")]
        return {"category":category,"currency":"IDR","attributes":attributes,"variant_options":variants,"brands":brands,"warehouses":warehouses,"category_config":{k:v for k,v in raw["categoryConfig"].items() if k in ("isSizeChartMandatory","isSuppCod","isSuppSizechart")}}
    rules=raw["rules"]
    return {"category":category,"currency":"IDR","attributes":[{"id":r["name"],"name":r.get("label"),"required":bool(r["isMandatory"] or r.get("isKeyProp")),"input_type":r["inputType"],"group":r["group"],"options":[{"name":v["name"],**({"id":str(v["brandId"])} if "brandId" in v else {})} for v in r["options"][:100]]} for r in rules],"warehouses":[]}

def image_urls(a,c):
    if a.platform=="tiktok":return product_media.gallery_urls("tiktok",a.image_urls,[],[x["value"] for x in c])
    require(len(set(a.image_urls))==len(a.image_urls),"Foto duplikat")
    for v in a.image_urls:
        u=urlsplit(v)
        require(media_url(v,[x["value"] for x in c]) and u.hostname in ("id-test-11.slatic.net","sg-test-11.slatic.net") and u.netloc==u.hostname and not u.fragment,"Gunakan CDN gambar Lazada terverifikasi")
    return a.image_urls

def tiktok_item(a,raw,warehouses,brands,item):
    cfg=raw["categoryConfig"]
    require(cfg.get("isSizeChartMandatory")=="0" and cfg.get("productCertifications")==[],"Kategori memerlukan sertifikasi atau size chart")
    brand=one(brands,"brandId",a.brand_id)
    require(any(w["id"]==a.warehouse_id for w in warehouses),"Pilih gudang TikTok aktif")
    attrs={str(x["attrId"]):x for x in rows(raw,"categoryProductAttrList")}
    require(set(a.attribute_values)<=set(attrs),"Atribut kategori tidak cocok")
    selected=[]
    for k,r in attrs.items():
        values=a.attribute_values.get(k,[])
        require(not r["isMandatory"] or values,"Atribut wajib belum diisi")
        if not values:continue
        opts={str(v["id"]):v["name"] for v in r["values"]}
        require(r.get("attributeType")==3 and len(set(values))==len(values) and set(values)<=set(opts) and (r.get("isMultipleSelected") or len(values)==1),"Pilihan atribut tidak valid")
        selected.append({"attributeId":k,"attributeName":r["name"],"attributeValues":[{"valueId":v,"valueName":opts[v]} for v in values]})
    axes=a.variant_axes
    require(bool(axes)==bool(a.variants),"Varian harus lengkap")
    skus={}
    props=[]
    def sku(code,price,stock):
        return {"itemNum":code,"originPrice":"","price":price,"stock":stock,"systemPrice":price,"identifierCodeType":"1","identifierCode":""}
    if axes:
        allowed={r["name"]:r for r in rows(raw,"categorySaleAttrList")}
        require(len({x.name for x in axes})==len(axes) and all(x.name in allowed and allowed[x.name].get("isCustomized") is True and len(set(x.options))==len(x.options) for x in axes),"Gunakan variasi kategori yang mendukung opsi kustom")
        combos=set(product(*(x.options for x in axes)))
        require(len(combos)==len(a.variants) and combos=={tuple(v.options) for v in a.variants} and len({v.sku for v in a.variants})==len(a.variants),"Kombinasi SKU belum lengkap atau duplikat")
        ids={}
        for i,x in enumerate(axes):
            vals=[]
            for j,v in enumerate(x.options):
                key=str(1700000000000+i*100+j)
                ids[i,v]=key
                vals.append({"attrValue":v,"attrValueId":key,"imgUrl":"","isNew":True})
            props.append({"attrId":allowed[x.name]["attrId"],"attrName":x.name,"attrValueList":vals})
        for v in a.variants:
            key=";"+";".join(ids[i,val] for i,val in enumerate(v.options))+";"
            skus[key]=sku(v.sku,v.price,v.stock)
    else:skus[";;"]=sku(a.sku,a.price,a.stock)
    item.update(brand,skuMap=skus,skuPropertyList=props,salePropType="multiple" if axes else "singleItem",productAttributes=selected,warehouseId=a.warehouse_id,isCodOpen="0",weightUnit="KG",deliveryOptionSetType="default",deliveryOptionIds=[],originCurrency="IDR",sizeChart="",packageHeight=a.height_cm,packageLength=a.length_cm,packageWidth=a.width_cm,weight=a.weight_kg)
    return item

def lazada_item(a,raw,item):
    rules={r["name"]:r for r in raw["rules"]}
    require("brand" in rules,"Pilihan merek belum terverifikasi")
    brand=one(rules["brand"]["options"],"brandId",a.brand_id)
    supplied={"brand":[brand["name"]],**a.attribute_values}
    require(supplied["brand"]==[brand["name"]],"Merek tidak sesuai")
    sub={}
    known_base={"title","notes","shortNotes","packageHeight","packageLength","packageWidth","weight"}
    known_sku={"price","stock","itemNum"}
    require(set(supplied)<=set(rules),"Atribut Lazada tidak tersedia")
    axes=a.variant_axes
    require(bool(axes)==bool(a.variants),"Varian harus lengkap")
    sale_rules={k:r for k,r in rules.items() if r["group"]=="saleProp"}
    axis_names={x.name for x in axes}
    require(len(axis_names)==len(axes) and axis_names<=set(sale_rules),"Dimensi variasi tidak sesuai kategori")
    for k,r in rules.items():
        if r["group"]=="saleProp":
            require(k not in supplied and (not r["isMandatory"] or k in axis_names),"Atribut variasi wajib belum terisi")
        elif r["group"]=="subProp":
            values=supplied.get(k,[])
            require(not (r["isMandatory"] or (r.get("isKeyProp") and r["options"])) or values,"Isi atribut wajib/key prop")
            if not values:continue
            opts={x["name"] for x in r["options"]}
            require(set(values)<=opts and len(set(values))==len(values),"Nilai atribut Lazada tidak tersedia")
            multi=r["inputType"] in ("multiEnumInput","multiSelect")
            require(multi or (r["inputType"] in ("enumInput","singleSelect") and len(values)==1),"Tipe atribut Lazada belum didukung")
            sub[k]=values if multi else values[0]
        else:require(k not in supplied and (not r["isMandatory"] or k in known_base|known_sku),"Kategori memerlukan isian tambahan")
    sku={"itemNum":a.sku,"originPrice":"","price":a.price,"stock":a.stock,"systemPrice":a.price,"specialFromDate":"","specialToDate":"","specialPrice":"","weight":a.weight_kg,"packageHeight":a.height_cm,"packageLength":a.length_cm,"packageWidth":a.width_cm}
    config=[]; value_map={}; skus={";;;":sku}
    if axes:
        combinations=set(product(*(x.options for x in axes)))
        require(len(combinations)==len(a.variants) and combinations=={tuple(v.options) for v in a.variants} and len({v.sku for v in a.variants})==len(a.variants),"Kombinasi SKU belum lengkap atau duplikat")
        keys={}
        for i,x in enumerate(axes):
            rule=sale_rules[x.name]; kind=rule["inputType"]
            allowed={v["name"] for v in rule["options"]}
            require(kind in ("text","enumInput","multiEnumInput","singleSelect","multiSelect") and len(set(x.options))==len(x.options) and (kind=="text" or set(x.options)<=allowed),"Opsi variasi Lazada belum terverifikasi")
            has_image=int(i==0 and x.name!="size")
            config.append({"name":x.name,"customize":0,"hasImage":has_image})
            value_map[x.name]={}
            for j,value in enumerate(x.options):
                key=value if kind in ("singleSelect","multiSelect") else x.name+str(1700000000000+i*100+j)
                keys[i,value]=key
                value_map[x.name][key]={"name":value,"imgUrls":[]}
        skus={";"+";".join(keys[i,v] for i,v in enumerate(line.options))+";":{**sku,"itemNum":line.sku,"price":line.price,"systemPrice":line.price,"stock":line.stock} for line in a.variants}
    item.update(notes=a.description,shortNotes=a.description,skuMap=skus,salePropType="multiple" if axes else "singleItem",saleAttributeConfigList=config,saleAttributeValueMap=value_map,subAttributeValueMap=sub,dangers=[],originPrice="",originSalePrice="",packageContent="",preorderDays="",preorderEnable="No",thumbnail="",video="",warranty="",warrantyProduct="",warrantyType="",sizeChart="",sourceItemMetaInfo={},packageHeight=a.height_cm,packageLength=a.length_cm,packageWidth=a.width_cm,weight=a.weight_kg)
    return item

def create_plan(b,c,a):
    require(a.acknowledge_draft,"Pembuatan draft memerlukan persetujuan")
    category,raw,warehouses,brands=metadata(b,c,a)
    item={"cid":a.category_id,"shopId":a.store_id,"collectBoxDetailId":"","site":"ID","title":a.title,"notes":a.description,"imgUrls":image_urls(a,c)}
    item=tiktok_item(a,raw,warehouses,brands,item) if a.platform=="tiktok" else lazada_item(a,raw,item)
    fields={"collectItemInfo":json.dumps(item,separators=(",",":"),ensure_ascii=False)}
    if a.platform=="lazada":fields["collectBoxDetailId"]=""
    return root(a)+"createCollectBoxItem",fields,{"draft_only":True,"platform":a.platform,"store_id":a.store_id,"title":a.title,"category":category,"sku_count":len(item["skuMap"]),"currency":"IDR","snapshot_sha256":fingerprint(item)}

def fetch_detail(b,c,a,expected_title):
    detail=d.checked(b,c,"GET",root(a)+"getCollectItemInfo?"+urlencode({"detailId":a.record_id}),None).get("collectItemInfo")
    require(isinstance(detail,dict) and str(detail.get("collectBoxDetailId"))==a.record_id and str(detail.get("shopId"))==a.store_id and detail.get("title")==expected_title and detail.get("site")=="ID","Detail draft berubah")
    return detail

def existing_detail(b,c,a):
    require(product_lifecycle.shop(b,c,a).get("site")=="ID","Hanya toko Indonesia")
    data=xhr(b,c,"drafts_"+a.platform,{"platform":a.platform,"status":"unpublished","page":a.page,"page_size":20},[a.store_id])
    r=one(data["drafts"],"collectBoxDetailId",a.record_id)
    require(r["shopId"]==a.store_id and r["title"]==a.expected_title,"Identitas draft berubah")
    return fetch_detail(b,c,a,a.expected_title)

def detail(b,c,a):
    item=existing_detail(b,c,a)
    secrets=[x["value"] for x in c]
    skus=item.get("skuMap") or {}
    require(isinstance(skus,dict) and all(isinstance(v,dict) for v in skus.values()),"Skema SKU draft berubah")
    return {"draft_id":a.record_id,"platform":a.platform,"store_id":a.store_id,"status":"unpublished",
            "snapshot_sha256":fingerprint(item),"title":safe_value(item.get("title"),secrets),
            "description":safe_value(item.get("notes"),secrets,3000),"category_id":safe_value(str(item.get("cid","")),secrets),
            "sku":safe_value(item.get("itemNum"),secrets),"price":safe_value(item.get("price"),secrets),"stock":safe_value(item.get("stock"),secrets),
            "variant_count":len(skus),"variants_complete":len(skus)<=50,"variants":[{k:safe_value(v.get(k),secrets) for k in ("itemNum","price","stock")} for v in list(skus.values())[:50]]}

def publish_plan(b,c,a):
    require(a.acknowledge_publish,"Publikasi memerlukan persetujuan eksplisit")
    detail=existing_detail(b,c,a)
    settings=d.checked(b,c,"GET",move(a)+"getMoveCollectSetting",None).get("moveCollectSetting")
    require(isinstance(settings,dict) and settings.get("isTiming")=="0" and str(settings.get("intervalMinute"))=="0","Pengaturan publikasi tidak langsung")
    quota=d.checked(b,c,"GET","/api/auth/account/getCurrMonthPublishInfo",None)
    require(type(quota.get("totalNum")) is int and type(quota.get("usedNum")) is int and 0<=quota["usedNum"]<quota["totalNum"],"Kuota publikasi tidak cukup")
    repeat=d.checked(b,c,"POST",move(a)+"checkRepeatMoveCollectBoxDetail",{"detailIds":[a.record_id]})
    require(repeat.get("repeatMoveCollectBoxDetailList")==[],"Draft duplikat atau hasil pemeriksaan tidak diketahui")
    warn=d.checked(b,c,"POST",move(a)+"checkMoveCollectBoxDetailByPriceWarning",{"detailIds":[a.record_id]})
    require(warn.get("priceWarningMoveCollectBoxDetailList")==[],"Peringatan harga belum diselesaikan")
    return move(a)+"saveMoveCollectTask",{"detailIds":[a.record_id],"isCheckPriceWarning":"1","isPublishRemainNum":0},{"draft_id":a.record_id,"platform":a.platform,"store_id":a.store_id,"title":a.expected_title,"snapshot_sha256":fingerprint(detail),"settings_sha256":fingerprint(settings),"publishes_to_marketplace":True}

def sku_integer(value):
    require(type(value) is int or (isinstance(value,str) and value.isascii() and value.isdigit() and len(value)<=10),
            "Nilai SKU draft belum terverifikasi")
    return int(value)

def sku_state(item,platform):
    skus=item.get("skuMap")
    require(item.get("salePropType")=="multiple" and isinstance(skus,dict) and 2<=len(skus)<=50
            and (platform=="lazada" or item.get("originCurrency")=="IDR")
            and all(item.get(k) in (None,"") for k in ("price","systemPrice","stock")),
            "Hanya draft variasi IDR tanpa harga/stok agregat terpisah")
    by_code={}
    normalized={}
    for key,row in skus.items():
        require(isinstance(key,str) and key.startswith(";") and key.endswith(";") and isinstance(row,dict),
                "Skema varian draft berubah")
        code=row.get("itemNum")
        require(isinstance(code,str) and 1<=len(code)<=100 and code not in by_code
                and all(row.get(k) in (None,"",0,"0") for k in ("originPrice","specialPrice","specialFromDate","specialToDate")),
                "SKU duplikat, tidak valid, atau memiliki harga khusus")
        price,system,stock=(sku_integer(row.get(k)) for k in ("price","systemPrice","stock"))
        require(0<price<=1000000000 and system==price and 0<=stock<=100000,
                "Harga dasar atau stok draft belum terverifikasi")
        by_code[code]=key
        normalized[key]={**row,"price":price,"systemPrice":system,"stock":stock}
    axes=("skuPropertyList",) if platform=="tiktok" else ("saleAttributeConfigList","saleAttributeValueMap")
    require(all(isinstance(item.get(k),(dict,list)) for k in axes),"Struktur dimensi SKU belum terverifikasi")
    return by_code,{"skuMap":normalized,**{k:item[k] for k in axes}}

def edit_skus(detail,a,updates):
    require(a.expected_snapshot_sha256 is not None,"Baca snapshot draft terlebih dahulu")
    by_code,_=sku_state(detail,a.platform)
    require(len({v.sku for v in updates})==len(updates) and all(v.sku in by_code and (v.price is not None or v.stock is not None) for v in updates),
            "Pilih SKU draft unik yang sudah ada dan nilai perubahan eksplisit")
    changed=[]
    for update in updates:
        row=detail["skuMap"][by_code[update.sku]]
        before={k:sku_integer(row[k]) for k in ("price","stock")}
        after={"price":before["price"] if update.price is None else update.price,
               "stock":before["stock"] if update.stock is None else update.stock}
        if before!=after:
            if before["price"]!=after["price"]:
                row.update(price=after["price"],systemPrice=after["price"])
            if before["stock"]!=after["stock"]:
                row["stock"]=after["stock"]
            changed.append({"sku":update.sku,"before":before,"after":after})
    require(bool(changed),"Tidak ada perubahan harga atau stok SKU")
    return changed

def edit_plan(b,c,a):
    updates=getattr(a,"sku_updates",[])
    require(a.acknowledge_draft and (a.title is not None or a.description is not None or updates),"Pilih perubahan draft dan persetujuan eksplisit")
    detail=existing_detail(b,c,a)
    old=fingerprint(detail)
    require(a.expected_snapshot_sha256 is None or a.expected_snapshot_sha256==old,"Snapshot draft berubah; baca ulang detail")
    require(detail.get("promotionId") in (None,"","0",0),"Draft terikat promosi")
    if a.title is not None:detail["title"]=a.title
    if a.description is not None:detail["notes"]=a.description
    sku_changes=edit_skus(detail,a,updates) if updates else []
    fields={("collectItemInfoJson" if a.platform=="tiktok" else "collectItemInfo"):json.dumps(detail,separators=(",",":"),ensure_ascii=False)}
    if a.platform!="shopee":fields["collectBoxDetailId"]=a.record_id
    return root(a)+"saveCollectItemInfo",fields,{"draft_id":a.record_id,"platform":a.platform,"store_id":a.store_id,"snapshot_sha256":old,"draft_only":True,"changes":{k:v for k,v in (("title",a.title),("notes",a.description)) if v is not None},"sku_changes":sku_changes}

def verify_edit(b,c,a,fields=None):
    item=fetch_detail(b,c,a,a.title if a.title is not None else a.expected_title)
    require(a.description is None or item.get("notes")==a.description,"Readback deskripsi draft belum cocok; periksa sebelum mengulang")
    if getattr(a,"sku_updates",[]):
        expected=json.loads(fields["collectItemInfoJson" if a.platform=="tiktok" else "collectItemInfo"])
        require(sku_state(item,a.platform)==sku_state(expected,a.platform),"Readback SKU atau variasi draft belum cocok; periksa sebelum mengulang")
    return {"readback_verified":True}

def plan(b,c,action,a):
    if action=="other_draft_edit":return edit_plan(b,c,a)
    return create_plan(b,c,a) if action=="other_draft_create" else publish_plan(b,c,a)

def check_response(action,result):
    if action=="other_draft_create":
        require(bool(result.get("collectBoxDetailId")),"ID draft tidak dikembalikan; periksa daftar sebelum mengulang")
        return {"draft_id":str(result["collectBoxDetailId"])}
    return {}
