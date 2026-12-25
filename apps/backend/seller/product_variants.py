"""Shopee native live variant editor: preserve every model identity.
The official full editor saves itemDetailJson, not the generic batch SKU form.
Existing custom and verified category-standard axes can be reordered; no SKU creation or deletion.
"""
from copy import deepcopy
from itertools import product
from seller.mcp_read import request_json, safe_value, rows
from seller.easyboss import Denied

ROOT="/api/platform/shopee/item/item/"

def require(ok):
    if not ok:
        raise Denied("Struktur varian tidak memenuhi kontrak aman; gunakan editor resmi untuk perubahan ini.")

def read(b,c,a,pid):
    require(a.platform=="shopee")
    r=request_json(b,c,"POST",ROOT+"getItemDetail",{"shopId":a.store_id,"platformItemId":pid,"apiVersion":2})
    d=r.get("itemDetail")
    require(r.get("result")=="success" and isinstance(d,dict) and str(d.get("platformItemId"))==pid and str(d.get("shopId"))==a.store_id)
    require(d.get("site")=="ID" and d.get("isCnsc") is False and d.get("salePropType")=="multiple" and d.get("promotionId") in (None,"",0,"0"))
    return d

def name(v,c):
    require(isinstance(v,str) and v.strip()==v and 1<=len(v)<=30 and safe_value(v,[x["value"] for x in c],30)==v and all(ord(x)>=32 for x in v))
    return v

def identity(v):
    require(type(v) in (int,str) and str(v).isascii() and str(v).isdigit() and len(str(v))<=30)
    return str(v)

def axis_ids(axis):
    vid=identity(axis.get("variationId"))
    gid=identity(axis.get("variationGroupId") or 0)
    return vid,gid

def verify_standard(axis,standard,c):
    vid,gid=axis_ids(axis)
    matches=[a for a in standard if str(a.get("variationId"))==vid and a["variationName"]==axis["variationName"]]
    require(len(matches)==1)
    groups=matches[0].get("variationGroupList") or []
    require(isinstance(groups,list) and all(isinstance(g,dict) for g in groups))
    options=[]
    if groups:
        matched=[g for g in groups if str(g.get("variationGroupId",0))==gid]
        require(len(matched)==1)
        options=matched[0].get("variationOptionList") or []
    else:
        require(gid=="0")
    require(isinstance(options,list) and all(isinstance(o,dict) for o in options))
    for opt in axis["variationOptionList"]:
        oid=identity(opt["variationOptionId"])
        choices=[o for o in options if o.get("variationOptionName")==opt["variationOptionName"]]
        require((oid=="0" and not choices) or (len(choices)==1 and str(choices[0].get("variationOptionId"))==oid))

def stable(d):
    """Canonicalize only identified unordered collections, never variant options."""
    value=deepcopy(d)
    # Native getItemDetail creates a different backup path on each read.
    # It is not part of the product; the latest value is sent unchanged.
    value.pop("backupOssPath",None)
    for key,identity in (("modelList","modelId"),("attributeList","attributeId"),("logisticList","logisticId")):
        items=value.get(key)
        if isinstance(items,list) and all(isinstance(x,dict) and x.get(identity) is not None for x in items):
            value[key]=sorted(items,key=lambda x:str(x[identity]))
            if key=="logisticList":
                # Quote estimates vary even when enabled/free/size settings do not.
                for item in value[key]:
                    item.pop("estimatedShippingFee",None)
    return value

def snapshot(d,c):
    from seller.product_actions import number, valid_id, digest
    axes=d.get("standardiseTierVariation")
    models=d.get("modelList")
    require(isinstance(axes,list) and 1<=len(axes)<=2 and isinstance(models,list) and 2<=len(models)<=100)
    for axis in axes:
        require(isinstance(axis,dict))
        vid,gid=axis_ids(axis)
        require(vid!="0" or gid=="0")
        name(axis.get("variationName"),c)
        opts=axis.get("variationOptionList")
        require(isinstance(opts,list) and 1<=len(opts)<=100)
        for opt in opts:
            require(isinstance(opt,dict))
            oid=identity(opt.get("variationOptionId"))
            require(vid!="0" or oid=="0")
            name(opt.get("variationOptionName"),c)
        require(len({o["variationOptionName"].casefold() for o in opts})==len(opts))
    require(len({a["variationName"].casefold() for a in axes})==len(axes))
    combos=set(product(*(range(len(a["variationOptionList"])) for a in axes)))
    seen=set();ids=set();out={}
    for m in models:
        require(isinstance(m,dict) and valid_id(m.get("modelId")) and str(m["modelId"])!="0" and str(m["modelId"]) not in ids and m.get("platformPromotionId") in (None,"",0,"0"))
        idx=m.get("tierIndexList")
        require(isinstance(idx,list) and len(idx)==len(axes) and all(type(x) is int for x in idx) and tuple(idx) in combos and tuple(idx) not in seen)
        require(isinstance(m.get("priceInfo"),dict) and isinstance(m.get("stockInfo"),dict))
        sku=m.get("modelSku")
        require(sku is None or isinstance(sku,str) and safe_value(sku,[x["value"] for x in c],100)==sku)
        seen.add(tuple(idx));ids.add(str(m["modelId"]))
        out[str(m["modelId"])]={"indices":idx,"sku":sku,"price":number(m["priceInfo"].get("originalPrice")),"stock":number(m["stockInfo"].get("currentStock")),"reserved":number(m["stockInfo"].get("reservedStock",0))}
    require(seen==combos)
    return {"other_fields_sha256":digest(stable({k:d.get(k) for k in ("itemName","description","categoryId","attributeList","brand","imageUrls","logisticList","dimension","weight","preOrder","sizeChartInfo","certificationInfoList","itemSku")})),"axes":[{"name":a["variationName"],"variation_id":axis_ids(a)[0],"group_id":axis_ids(a)[1],"options":[o["variationOptionName"] for o in a["variationOptionList"]],"option_ids":[identity(o["variationOptionId"]) for o in a["variationOptionList"]]} for a in axes],"models":out}

def plan(b,c,a,pid):
    d=read(b,c,a,pid)
    before=snapshot(d,c)
    requested=a.variant_axes
    require(requested is not None and sorted(x.source_index for x in requested)==list(range(len(before["axes"]))))
    # Native utility maps names to standard variation IDs. Do not rewrite
    # category-standard axes as custom ones; only verified custom names.
    r=request_json(b,c,"POST",ROOT+"getVariationTree",{"site":"ID","cid":str(d.get("categoryId"))})
    require(r.get("result")=="success")
    standard=rows(r,"standardiseVariationList")
    require(all(isinstance(x,dict) and isinstance(x.get("variationName"),str) for x in standard))
    blocked={x["variationName"].casefold() for x in standard}
    new=deepcopy(d)
    axes=[];maps=[]
    for spec in requested:
        axis=deepcopy(d["standardiseTierVariation"][spec.source_index])
        opts=axis["variationOptionList"]
        require(sorted(x.source_index for x in spec.options)==list(range(len(opts))))
        vid,_=axis_ids(axis)
        if vid=="0":
            require(axis["variationName"].casefold() not in blocked and spec.name.casefold() not in blocked)
            axis.pop("variationGroupId",None)
        else:
            verify_standard(axis,standard,c)
            require(spec.name==axis["variationName"])
        axis["variationName"]=name(spec.name,c)
        mapped=[]
        for option in spec.options:
            o=deepcopy(opts[option.source_index])
            require(vid=="0" or option.name==o["variationOptionName"])
            o["variationOptionName"]=name(option.name,c);mapped.append(o)
        axis["variationOptionList"]=mapped;axes.append(axis)
        maps.append({o.source_index:i for i,o in enumerate(spec.options)})
    new["standardiseTierVariation"]=axes
    for model in new["modelList"]:
        old=model["tierIndexList"]
        model["tierIndexList"]=[maps[i][old[spec.source_index]] for i,spec in enumerate(requested)]
    new["modelList"].sort(key=lambda x:tuple(x["tierIndexList"]))
    after=snapshot(new,c)
    # The native editor sends the complete freshly read product, not an
    # arbitrary caller supplied object. All other fields are retained.
    return {"kind":"variants","before":{"attribute":before},"after":{"attribute":after},"old":d,"new":new,"metadata":{}}
