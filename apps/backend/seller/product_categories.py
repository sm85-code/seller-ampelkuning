"""Typed category edits using the observed Shopee/TikTok batch and catalogue contracts.

No user-supplied endpoint, raw request or arbitrary field names are accepted.
Existing values are preserved within the same category unless explicitly edited.
"""
from copy import deepcopy
import re
from urllib.parse import urlencode
from seller.easyboss import Denied
from seller.mcp_read import request_json, safe_value

def require(condition):
    if not condition:
        raise Denied("Kategori, pilihan atribut, atau data varian tidak terverifikasi. Muat ulang produk.")

def ident(value):
    require(type(value) in (str,int) and str(value).isascii() and str(value).isdigit() and len(str(value))<=30)
    return str(value)

def label(value,secrets):
    require(isinstance(value,str) and bool(value.strip()) and safe_value(value,secrets)==value)
    return value

def get(broker,cookies,path,data,method="POST"):
    result=request_json(broker,cookies,method,path if method=="POST" else path+"?"+urlencode(data),data if method=="POST" else None)
    require(result.get("result")=="success")
    return result

def categories(broker,cookies,platform,site):
    require(platform in ("shopee","tiktok") and site=="ID")
    secrets=[c["value"] for c in cookies]
    result=get(broker,cookies,f"/api/platform/{platform}/move/collect_box/getCategoryTreeBySite",{"site":site,**({"version":"2"} if platform=="tiktok" else {})})
    out={}
    def visit(nodes,parents=(),depth=0):
        require(isinstance(nodes,dict) and depth<=8)
        for key,row in nodes.items():
            require(isinstance(row,dict) and ident(row.get("cid"))==key and row.get("isLastLevel") in ("0","1"))
            name=label(row.get("name"),secrets)
            path=(*parents,name)
            if row.get("disabled") is True:
                continue
            if row["isLastLevel"]=="1":
                require(key not in out)
                out[key]=" > ".join(path)
            else:
                visit(row.get("children"),path,depth+1)
    visit(result.get("cateTree"))
    require(bool(out))
    return out

def site_for(detail):
    # The integration currently supports Indonesia. TikTok detail can omit site;
    # its Indonesian store is independently verified by the batch metadata.
    site=detail.get("site") or "ID"
    require(site=="ID")
    return site

def parent_rules(raw):
    if not isinstance(raw,list) or len(raw)>100:
        return None
    result=[]
    for p in raw:
        if not isinstance(p,dict) or set(p)!={"parentAttributeId","parentValueId","isMandatory"} or type(p["isMandatory"]) is not bool:
            return None
        result.append({"id":ident(p["parentAttributeId"]),"value":ident(p["parentValueId"]),"required":p["isMandatory"]})
    return result

def matching(rules,selected):
    return [p for p in rules or [] if p["value"] in selected.get(p["id"],[])]

def active(rules,selected):
    return rules is not None and (not rules or bool(matching(rules,selected)))

def mandatory(rules,selected,base):
    return any(p["required"] for p in matching(rules,selected)) if rules else base

def custom_schema(a,secrets):
    # Native Shopee TEXT_FILED serializes custom values with valueId=0.
    if a.get("inputType")!="TEXT_FILED" or a.get("attributeType") not in ("STRING_TYPE","NO_VALIDATE_TYPE","FLOAT_TYPE","INT_TYPE"):
        return None
    if a.get("formatType") not in ("NORMAL","QUANTITATIVE"):
        return None
    units=a.get("attributeUnit")
    parents=a.get("parentAttributeList")
    if not isinstance(units,list) or len(units)>100 or not isinstance(parents,list):
        return None
    if any(not isinstance(u,str) or not u or len(u)>30 or safe_value(u,secrets)!=u for u in units):
        return None
    rules=parent_rules(parents)
    if rules is None:
        return None
    return {"type":a["attributeType"],"units":units,"parent":rules[0] if len(rules)==1 else None,"parents":rules}


def custom_row(spec,value,unit,selected,secrets,required):
    require(spec is not None)
    rules=spec["parents"]
    require(value==value.strip() and safe_value(value,secrets)==value and all(ord(c)>=32 for c in value))
    if not value:
        require(not unit and (not active(rules,selected) or not mandatory(rules,selected,required)))
        return []
    require(active(rules,selected))
    require(unit in spec["units"] if spec["units"] else not unit)
    if spec["type"] in ("FLOAT_TYPE","INT_TYPE"):
        require(bool(re.fullmatch(r"[0-9]{1,12}" if spec["type"]=="INT_TYPE" else r"[0-9]{1,12}(?:\.[0-9]{1,6})?",value)))
    return [{"valueId":0,"valueName":value,"originalValueName":value,"valueUnit":unit}]


def schema(broker,cookies,target,cid,site):
    secrets=[c["value"] for c in cookies]
    if target.platform=="shopee":
        base="/api/platform/shopee/item/item/"
        raw=get(broker,cookies,base+"getCategoryAttributeList",{"cid":cid,"shopId":target.store_id,"site":site},"GET").get("attributeList")
        brands=get(broker,cookies,base+"getBrandList",{"cid":cid,"shopId":target.store_id},"GET").get("brandList")
        require(isinstance(brands,list))
        brandmap={}
        for b in brands:
            require(isinstance(b,dict))
            key=ident(b.get("brandId"))
            require(key not in brandmap)
            brandmap[key]={"brandId":int(key),"brandName":label(b.get("brandName"),secrets)}
        config=None
    else:
        require(target.platform=="tiktok")
        base="/api/platform/tiktok/move/collect_box/"
        data=get(broker,cookies,base+"getCategoryMetadata",{"cid":cid,"site":site,"shopIds[0]":target.store_id},"GET").get("categoryMetadata")
        require(isinstance(data,dict) and isinstance(data.get("categoryConfig"),dict))
        config=data["categoryConfig"]
        raw=data.get("categoryProductAttrList")
        brandmap={}
    require(isinstance(raw,list) and len(raw)<=100)
    attrs={}
    for a in raw:
        require(isinstance(a,dict))
        sh=target.platform=="shopee"
        key=ident(a.get("attributeId" if sh else "attrId"))
        name=label(a.get("attributeName" if sh else "name"),secrets)
        require(key not in attrs and type(a.get("isMandatory")) is bool)
        values=a.get("values")
        require(isinstance(values,list))
        options={}
        for v in values:
            require(isinstance(v,dict))
            vkey=ident(v.get("valueId" if sh else "id"))
            require(vkey not in options)
            original=label(v.get("originalValue" if sh else "name"),secrets)
            display=label((v.get("translateValue") or original) if sh else original,secrets)
            options[vkey]={"id":vkey,"name":display,"original":original,
                            "parents":parent_rules(v.get("parentAttributeList",[])) if sh else ([] if not v.get("parentAttributeList") else None)}
        multiple=a.get("inputType") in ("MULTIPLE_SELECT","MULTIPLE_SELECT_COMBO_BOX") if sh else a.get("isMultipleSelected") is True
        rules=parent_rules(a.get("parentAttributeList",[])) if sh else []
        editable=(a.get("inputType") in ("DROP_DOWN","COMBO_BOX","MULTIPLE_SELECT","MULTIPLE_SELECT_COMBO_BOX") and rules is not None and not a.get("attributeUnit") if sh else a.get("attributeType")==3)
        attrs[key]={"id":key,"name":name,"required":a["isMandatory"],"multiple":multiple,"editable":editable,
                    "options":options,"parents":rules,"custom":custom_schema(a,secrets) if sh else None}
    return attrs,brandmap,config

def canonical_rows(rows,platform,detail=False):
    require(isinstance(rows,list))
    sh=platform=="shopee"
    result={}
    for row in rows:
        require(isinstance(row,dict))
        aid=ident(row.get("attributeId"))
        require(aid not in result)
        vals=row.get(("attributeValueList" if detail else "valueList") if sh else "attributeValues")
        require(isinstance(vals,list))
        items=[]
        for val in vals:
            require(isinstance(val,dict))
            vid=ident(val.get("valueId"))
            unit=val.get("valueUnit") or ""
            custom=(val.get("customValue") if detail else val.get("valueName")) if sh and vid=="0" else ""
            items.append([vid,unit,custom or ""])
        if items:result[aid]=sorted(items)
    return result

def brand_identity(brand,secrets):
    require(isinstance(brand,dict) and set(brand)=={"brandId","brandName"})
    return {"brandId":ident(brand["brandId"]),"brandName":label(brand["brandName"],secrets)}

def editor_options(broker,cookies,target,detail):
    site=site_for(detail)
    tree=categories(broker,cookies,target.platform,site)
    cid=ident(detail.get("categoryId"))
    chosen=target.category_lookup_id or cid
    require(chosen in tree)
    attrs,brands,config=schema(broker,cookies,target,chosen,site)
    current=canonical_rows(detail.get("attributeList" if target.platform=="shopee" else "productAttributes") or [],target.platform,True) if chosen==cid else {}
    out=[]
    for a in attrs.values():
        opts=[{"id":v["id"],"name":v["name"],"parents":v["parents"]} for v in a["options"].values() if v["parents"] is not None]
        out.append({k:a[k] for k in ("id","name","required","multiple","editable","custom","parents")}|{"options":opts,"current":current.get(a["id"],[])})
    term=target.brand_query.casefold().strip()
    choices=[{"id":key,"name":b["brandName"]} for key,b in brands.items() if term in b["brandName"].casefold() or term==key][:100]
    current_brand=detail.get("brand")
    if chosen==cid and isinstance(current_brand,dict):
        key=str(current_brand.get("brandId"))
        if key in brands and all(c["id"]!=key for c in choices):
            choices.insert(0,{"id":key,"name":brands[key]["brandName"]})
    return {"categories":[{"id":k,"name":v} for k,v in tree.items()],"selected":chosen,"current":cid,"attributes":out,"brands":choices,
            "brand_id":str(current_brand.get("brandId")) if chosen==cid and isinstance(current_brand,dict) else "",
            "size_chart_supported":bool(config and str(config.get("isSuppSizechart"))=="1")}

def plan(broker,cookies,target,detail,item,old):
    from seller.product_actions import digest
    platform=target.platform
    sh=platform=="shopee"
    require(sh or platform=="tiktok")
    secrets=[c["value"] for c in cookies]
    site=site_for(detail)
    cid=ident(old.get("cid"))
    chosen=target.category_id
    require(cid==ident(detail.get("categoryId")) and site==item.get("site") and (cid==chosen or target.confirm_category_change))
    tree=categories(broker,cookies,platform,site)
    require(chosen in tree)
    attrs,brands,config=schema(broker,cookies,target,chosen,site)
    attrkey="attributeList" if sh else "productAttributes"
    require(set(old)==({"cid","attributeList","brand"} if sh else {"cid","cidBreadcrumb","site","productAttributes","sizeChart","isSuppSizechart"}))
    if not sh:
        require(old["site"]==site and old["sizeChart"] in (None,"",{}) and str(old["isSuppSizechart"])=="0" and str(config.get("isSuppSizechart"))=="0" and target.brand_id is None)
    original=canonical_rows(old[attrkey],platform)
    # Only known batch fields may be retained, including deprecated selections.
    for row in old[attrkey]:
        require(set(row)<=({"attributeId","attributeName","valueList","isRequire","unit"} if sh else {"attributeId","attributeName","attributeValues","attributeNameAlias"}))
        require(all(safe_value(v,secrets)==v for k,v in row.items() if k not in ("valueList","attributeValues")))
        for v in row["valueList" if sh else "attributeValues"]:
            require(set(v)<=({"valueId","valueUnit","valueName","originalValueName"} if sh else {"valueId","valueName","valueNameAlias"}) and all(safe_value(x,secrets)==x for x in v.values()))
    require(original==canonical_rows(detail.get(attrkey),platform,True))
    selection=target.category_values
    require(isinstance(selection,dict) and set(selection)<=set(attrs))
    current_rows={ident(a["attributeId"]):a for a in old[attrkey]} if chosen==cid else {}
    custom=target.category_custom_values or {}
    require(not custom or (sh and chosen==cid and set(custom)<=set(attrs) and not set(custom)&set(selection)))
    selected={aid:[v[0] for v in vals] for aid,vals in original.items()} if chosen==cid else {}
    selected.update(selection)
    selected.update({aid:["0"] if change.value else [] for aid,change in custom.items()})
    newrows=[]
    for aid,a in attrs.items():
        values=selection.get(aid)
        rules=a["parents"]
        # Match the native OR semantics. Unsupported rules are never guessed.
        visible=active(rules,selected) and (not a["options"] or any(active(v["parents"],selected) for v in a["options"].values()))
        need=visible and mandatory(rules,selected,a["required"])
        if aid in custom:
            change=custom[aid]
            rowvalues=custom_row(a["custom"],change.value,change.unit,selected,secrets,a["required"])
        elif values is not None:
            require(a["editable"] and len(values)<=100 and len(set(values))==len(values) and (a["multiple"] or len(values)<=1))
            require(all(v in a["options"] and active(a["options"][v]["parents"],selected) for v in values))
            chosen_values=[a["options"][v] for v in values]
            rowvalues=[{"valueId":int(v["id"]),"valueName":v["name"],"valueUnit":"","originalValueName":v["original"]} if sh else {"valueId":v["id"],"valueName":v["original"]} for v in chosen_values]
        else:
            rowvalues=deepcopy(current_rows.get(aid,{}).get("valueList" if sh else "attributeValues",[]))
            if sh:
                rowvalues=[{**v,"originalValueName":v.get("valueName","")} for v in rowvalues]
        # Validate retained values too, even when only a parent was edited.
        # Legacy unknown choices are retained only if they are still visible.
        require(rules is not None or not (selection or custom))
        require(visible or not rowvalues)
        for v in rowvalues:
            option=a["options"].get(str(v["valueId"]))
            require(option is None or active(option["parents"],selected))
        require(not need or bool(rowvalues))
        if sh:
            newrows.append({"attributeId":int(aid),"attributeName":a["name"],"isRequire":need,"valueList":rowvalues,"unit":(rowvalues[0].get("valueUnit") or "") if rowvalues else ""})
        elif rowvalues:
            newrows.append({"attributeId":aid,"attributeName":a["name"],"attributeValues":rowvalues})
    # Keep legacy attributes not present in a refreshed schema when editing the
    # same category; do not silently clear them. A category migration is explicit.
    for aid,row in current_rows.items():
        if aid not in attrs:
            newrows.append(deepcopy(row))
    live_skus=detail.get("modelList" if sh else "skus")
    require(isinstance(live_skus,list) and bool(live_skus))
    fingerprint=digest(live_skus)
    before={"category_id":cid,"attributes":original,"variant_guard":fingerprint}
    after={"category_id":chosen,"attributes":canonical_rows(newrows,platform),"variant_guard":fingerprint}
    meta={"site":site,"cid":chosen,"shopName":label(item.get("shopName"),secrets),"failReason":""}
    new={"cid":chosen,attrkey:newrows}
    if sh:
        previous=brand_identity(old["brand"],secrets)
        require(previous==brand_identity(detail.get("brand"),secrets))
        brand_id=target.brand_id or (previous["brandId"] if chosen==cid else None)
        require(brand_id in brands)
        brand=brands[brand_id]
        new["brand"]=brand
        before["brand"]=previous
        after["brand"]=brand_identity(brand,secrets)
        meta.update(attributeList=newrows,brand=brand)
    else:
        meta.update(isSuppSizechart=False,isFail=False)
    return before,after,new,meta
