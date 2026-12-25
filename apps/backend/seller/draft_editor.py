"""Native Shopee draft creation/editor metadata and initial publication.
Only explicit domestic-store IDR operations; no global settings modifications.
"""
import json
from itertools import product
from urllib.parse import urlencode
from seller.easyboss import Denied,BrokerError
from seller import product_categories,product_logistics,product_media,product_lifecycle
from seller.mcp_read import request_json,xhr,rows,safe_value
from seller.retail_shelf_actions import one,fingerprint

ROOT="/api/platform/shopee/move/collect_box/"
MOVE="/api/platform/shopee/move/move_collect/"
OPTIONS="easyboss_native_shopee_draft_editor_options"
ACTIONS={"shopee_draft_create","shopee_draft_publish","product_drafts_publish_batch"}

def require(condition,message):
    if not condition:raise Denied(message)

def checked(b,c,method,path,fields):
    return product_lifecycle.checked(request_json(b,c,method,path,fields))

def metadata(b,c,a):
    shop=product_lifecycle.shop(b,c,a)
    require(shop.get("site")=="ID","Toko harus domestik Indonesia")
    tree=product_categories.categories(b,c,"shopee","ID")
    require(a.category_id in tree,"Kategori daun tidak valid")
    fields={"site":"ID","cid":a.category_id}
    attrs=rows(checked(b,c,"POST",ROOT+"getAuthSiteAttributes",fields),"attributes")
    brands=checked(b,c,"POST",ROOT+"getBrandList",fields).get("brandList")
    require(isinstance(brands,list) and 0<len(brands)<=50000,"Daftar merek belum terverifikasi")
    brandmap={str(x["brandId"]):x["brandName"] for x in brands}
    require(len(brandmap)==len(brands),"Identitas merek ambigu")
    sizes=checked(b,c,"POST",ROOT+"getSiteSizeChartLimit",fields).get("sizeChartLimit")
    variations=rows(checked(b,c,"POST","/api/platform/shopee/item/item/getVariationTree",fields),"standardiseVariationList")
    logistics=product_logistics.options(b,c,a,{})
    return tree[a.category_id],attrs,brandmap,sizes,variations,logistics

def options(b,c,a):
    category,attrs,brands,sizes,variations,logistics=metadata(b,c,a)
    secrets=[x["value"] for x in c]
    visible=[]
    for row in attrs:
        visible.append({"id":str(row["attributeId"]),"name":safe_value(row.get("displayAttributeName"),secrets),
            "required":row.get("isMandatory"),"input_type":row.get("inputType"),"unit":row.get("attributeUnit"),
            "options":[{"id":str(v["valueId"]),"name":safe_value(v.get("displayValueName"),secrets)} for v in row.get("attributeValueList",[])[:100]]})
    rules=None
    if a.attribute_values is not None:
        rules=certification_rules(b,c,a,attribute_fields(attrs,a.attribute_values))
        rules=[{k:safe_value(r.get(k),secrets) for k in ("permitId","certificationType","name","isMandatory")} for r in rules]
    return {"category":category,"category_id":a.category_id,"attributes":visible,"certification_rules":rules,
        "brands":[{"id":k,"name":safe_value(v,secrets)} for k,v in brands.items() if a.brand_query.casefold() in v.casefold() or a.brand_query==k][:100],
        "size_chart_required":isinstance(sizes,dict) and sizes.get("sizeChartMandatory")=="1",
        "variant_names":[safe_value(v.get("variationName"),secrets) for v in variations],
        "shipping_services":logistics,"currency":"IDR"}

def attribute_fields(attrs,values):
    ids={str(x["attributeId"]):x for x in attrs}
    require(len(ids)==len(attrs) and set(values)<=set(ids),"Atribut tidak sesuai kategori")
    out={}
    for aid,a in ids.items():
        selected=values.get(aid,[])
        require(type(a.get("isMandatory")) is bool and (not a["isMandatory"] or selected),"Atribut wajib belum diisi")
        if not selected:continue
        require(a.get("inputType") in ("DROP_DOWN","COMBO_BOX","MULTIPLE_SELECT","MULTIPLE_SELECT_COMBO_BOX")
            and not a.get("attributeUnit") and not a.get("parentAttributeList"),"Gunakan editor native untuk atribut bebas/satuan/bersyarat")
        opts={str(v["valueId"]):v for v in a.get("attributeValueList",[])}
        require(len(set(selected))==len(selected) and set(selected)<=set(opts) and (len(selected)==1 or a["inputType"].startswith("MULTIPLE_")),
            "Pilihan atribut tidak valid")
        require(all(not opts[k].get("parentAttributeList") for k in selected),"Atribut bersyarat belum didukung")
        out[aid]={"attributeId":a["attributeId"],"attributeName":a.get("attributeNameAlias") or a["displayAttributeName"],
            "isRequire":a["isMandatory"],"unit":"","valueList":[{"valueId":opts[k]["valueId"],"valueName":opts[k]["displayValueName"],
                "originalValueName":opts[k]["originalValueName"],"valueUnit":""} for k in selected]}
    return out

def certification_rules(b,c,a,attribute_maps):
    return rows(checked(b,c,"POST",ROOT+"getProductCertificationRuleList",{"shopId":a.store_id,"categoryId":a.category_id,"attributeMaps":json.dumps(attribute_maps,separators=(",",":"),ensure_ascii=False)}),"certificationRuleList")

def variant_fields(a,variations):
    axes=a.variant_axes
    lines=a.variants
    if not axes:
        require(not lines,"Varian memerlukan nama dan opsi variasi")
        return {"salePropType":"singleItem","colorMap":{},"sizeMap":{},"skuMap":{},"colorPropName":"","sizePropName":""}
    require(len({axis.name for axis in axes})==len(axes) and all(len(set(axis.options))==len(axis.options) for axis in axes),"Variasi atau opsi duplikat")
    known={x["variationName"]:x for x in variations}
    require(all(axis.name not in known or not known[axis.name].get("variationGroupList") for axis in axes),
        "Variasi standar dengan grup wajib gunakan editor native")
    expected=set(product(*(axis.options for axis in axes)))
    actual={tuple(v.options) for v in lines}
    require(actual==expected and len(lines)==len(expected) and len({v.sku for v in lines})==len(lines),"Seluruh kombinasi harus memiliki SKU unik")
    maps=[{x:{"imgUrl":"","index":i,"mapKey":x,"name":x} for i,x in enumerate(axis.options)} for axis in axes]
    skus={}
    for v in lines:
        color=v.options[0];size=v.options[1] if len(axes)==2 else ""
        skus[f";{color};{size};"]={"colorPropName":color,"sizePropName":size,"itemNum":v.sku,"price":v.price,"stock":v.stock,"weight":a.weight_kg}
    return {"salePropType":"multiple","colorMap":maps[0],"sizeMap":maps[1] if len(maps)==2 else {},"skuMap":skus,
        "colorPropName":axes[0].name,"sizePropName":axes[1].name if len(axes)==2 else ""}

def create_plan(b,c,a):
    require(a.acknowledge_draft,"Konfirmasi pembuatan draft diperlukan")
    category,attrs,brands,sizes,variations,logistics=metadata(b,c,a)
    require(a.brand_id in brands and isinstance(sizes,dict) and sizes.get("sizeChartMandatory")=="0","Merek tidak valid atau size chart wajib")
    attribute_maps=attribute_fields(attrs,a.attribute_values)
    require(certification_rules(b,c,a,attribute_maps)==[],"Sertifikasi memerlukan editor native")
    services={x["id"] for x in logistics}
    require(set(a.service_ids)<=services and len(set(a.service_ids))==len(a.service_ids),"Layanan logistik tidak valid")
    images=product_media.gallery_urls("shopee",a.image_urls,[],[x["value"] for x in c])
    variants=variant_fields(a,variations)
    item={"collectBoxDetailId":"","shopId":a.store_id,"site":"ID","cid":a.category_id,"title":a.title,"itemNum":a.sku,
        "isUse":0,"attributeMaps":attribute_maps,"brand":{"brandId":int(a.brand_id),"brandName":brands[a.brand_id]},
        "logisticList":[{"isFree":0,"logisticId":v} for v in a.service_ids],"wholesaleList":[],"isPreOrder":0,"daysToShip":5,
        "mainImgAppVideoId":"","mainImgVideoExpire":0,"mainImgVideoUrl":"","notes":a.description,
        "packageHeight":a.height_cm,"packageLength":a.length_cm,"packageWidth":a.width_cm,"weight":a.weight_kg,
        "price":a.price if not a.variant_axes else "","stock":a.stock if not a.variant_axes else "",
        "sourceItemMetaInfo":{},"imgUrls":images,"promotionId":"","standardiseVariationList":[],
        "sizeChartInfo":{"sizeChartId":0,"sizeChart":""},**variants}
    return ROOT+"createCollectBoxItem",{"collectItemInfo":json.dumps(item,separators=(",",":"),ensure_ascii=False)},{
        "draft_only":True,"store_id":a.store_id,"title":a.title,"category":category,"variant_count":len(a.variants),"currency":"IDR",
        "snapshot_sha256":fingerprint(item)}

def publish_plan(b,c,a):
    require(a.acknowledge_publish,"Publikasi ke marketplace memerlukan persetujuan")
    shop=product_lifecycle.shop(b,c,a)
    require(shop.get("site")=="ID","Toko harus domestik Indonesia")
    data=xhr(b,c,"drafts_shopee",{"platform":"shopee","status":"unpublished","page":a.page,"page_size":20},[a.store_id])
    row=one(data["drafts"],"collectBoxDetailId",a.record_id)
    require(row.get("shopId")==a.store_id and row.get("title")==a.expected_title,"Identitas draft atau judul berubah")
    detail=checked(b,c,"GET",ROOT+"getCollectItemInfo?"+urlencode({"detailId":a.record_id}),None).get("collectItemInfo")
    require(isinstance(detail,dict) and str(detail.get("collectBoxDetailId"))==a.record_id and str(detail.get("shopId"))==a.store_id
        and detail.get("title")==a.expected_title and detail.get("site")=="ID" and detail.get("promotionId") in (None,"","0",0),"Detail draft berubah atau terikat promosi")
    settings=checked(b,c,"GET",MOVE+"getMoveCollectSetting",None).get("moveCollectSetting")
    require(isinstance(settings,dict) and settings.get("isTiming")=="0" and str(settings.get("intervalMinute"))=="0"
        and settings.get("itemStatus")=="NORMAL" and settings.get("mainImageIsShopNameWatermark")=="0"
        and settings.get("isAddPromotion") in (None,"0",0) and settings.get("siteAndSettingMap")==[],
        "Pengaturan publikasi akun bukan immediate standar; gunakan UI native")
    quota=checked(b,c,"GET","/api/auth/account/getCurrMonthPublishInfo",None)
    require(type(quota.get("totalNum")) is int and type(quota.get("usedNum")) is int and 0<=quota["usedNum"]<quota["totalNum"],"Kuota publikasi tidak mencukupi")
    return MOVE+"saveMoveCollectTask",{"detailIds":[a.record_id],"isCheckPriceWarning":"0","isPublishRemainNum":0},{
        "record_id":a.record_id,"title":a.expected_title,"store_id":a.store_id,"snapshot_sha256":fingerprint(detail),
        "settings_sha256":fingerprint(settings),"publishes_to_marketplace":True,"account_settings_unchanged":True}

def publish_batch_plan(b,c,a):
    """Queue 2–10 explicitly identified drafts, never auto-create or change settings."""
    ids=[v.record_id for v in a.drafts]
    require(a.acknowledge_publish and len(set(ids))==len(ids),
            "Persetujuan publikasi massal dan ID draft unik wajib")
    require(product_lifecycle.shop(b,c,a).get("site")=="ID","Hanya toko Indonesia")
    root="/api/platform/"+a.platform+"/move/collect_box/"
    move="/api/platform/"+a.platform+"/move/move_collect/"
    data=xhr(b,c,"drafts_"+a.platform,{"platform":a.platform,"status":"unpublished","page":a.page,"page_size":20},[a.store_id])
    selected=[]
    for item in a.drafts:
        row=one(data["drafts"],"collectBoxDetailId",item.record_id)
        require(row.get("shopId")==a.store_id and row.get("title")==item.expected_title,
                "Identitas draft atau judul berubah")
        detail=checked(b,c,"GET",root+"getCollectItemInfo?"+urlencode({"detailId":item.record_id}),None).get("collectItemInfo")
        require(isinstance(detail,dict) and str(detail.get("collectBoxDetailId"))==item.record_id
                and str(detail.get("shopId"))==a.store_id and detail.get("title")==item.expected_title
                and detail.get("site")=="ID" and detail.get("promotionId") in (None,"","0",0),
                "Detail draft berubah atau terikat promosi")
        selected.append({"record_id":item.record_id,"title":item.expected_title,"snapshot_sha256":fingerprint(detail)})
    settings=checked(b,c,"GET",move+"getMoveCollectSetting",None).get("moveCollectSetting")
    require(isinstance(settings,dict) and settings.get("isTiming")=="0" and str(settings.get("intervalMinute"))=="0",
            "Pengaturan publikasi tidak langsung")
    if a.platform=="shopee":
        require(settings.get("itemStatus")=="NORMAL" and settings.get("mainImageIsShopNameWatermark")=="0"
                and settings.get("isAddPromotion") in (None,"0",0) and settings.get("siteAndSettingMap")==[],
                "Pengaturan publikasi Shopee bukan immediate standar")
    quota=checked(b,c,"GET","/api/auth/account/getCurrMonthPublishInfo",None)
    require(type(quota.get("totalNum")) is int and type(quota.get("usedNum")) is int
            and 0<=quota["usedNum"]<=quota["totalNum"]-len(ids),"Kuota publikasi massal tidak mencukupi")
    repeat=checked(b,c,"POST",move+"checkRepeatMoveCollectBoxDetail",{"detailIds":ids})
    require(repeat.get("repeatMoveCollectBoxDetailList")==[],"Draft duplikat atau pemeriksaan tidak diketahui")
    warning=checked(b,c,"POST",move+"checkMoveCollectBoxDetailByPriceWarning",{"detailIds":ids})
    require(warning.get("priceWarningMoveCollectBoxDetailList")==[],"Peringatan harga belum diselesaikan")
    return move+"saveMoveCollectTask",{"detailIds":ids,"isCheckPriceWarning":"1","isPublishRemainNum":0},{
        "platform":a.platform,"store_id":a.store_id,"drafts":selected,"count":len(ids),
        "remaining_quota":quota["totalNum"]-quota["usedNum"],
        "settings_sha256":fingerprint(settings),"publishes_to_marketplace":True,"account_settings_unchanged":True}


def plan(b,c,action,a):
    if action=="product_drafts_publish_batch":
        return publish_batch_plan(b,c,a)
    return create_plan(b,c,a) if action=="shopee_draft_create" else publish_plan(b,c,a)

def check_response(action,result):
    if action=="shopee_draft_create":
        require(bool(result.get("collectBoxDetailId")),"ID draft belum dikembalikan; periksa daftar sebelum mengulang")
        return {"draft_id":str(result["collectBoxDetailId"])}
    return {}
