"""Verified product shipping option contracts. No arbitrary payloads."""
from decimal import Decimal, InvalidOperation
from seller.mcp_read import request_json, safe_value
from seller.easyboss import Denied
from seller.display_data import media_url

SHOPEE_OPTIONS="/api/platform/shopee/move/collect_box/getShopLogisticOptionsList"
TIKTOK_OPTIONS="/api/platform/tiktok/move/collect_box/getShopWarehouseDeliveryOptionsMap"

def require(condition):
    if not condition:
        raise Denied("Data pilihan logistik tidak lengkap, berbeda, atau tidak sesuai paket. Muat ulang produk.")

def options(broker,cookies,target,detail):
    platform=target.platform
    sid=target.store_id
    secrets=[c["value"] for c in cookies]
    if platform=="shopee":
        result=request_json(broker,cookies,"POST",SHOPEE_OPTIONS,{"shopIds":[sid]})
        rows=result.get("shopLogisticOptionsList")
        require(result.get("result")=="success" and isinstance(rows,list) and len(rows)==1 and str(rows[0].get("shopId"))==sid)
        data=rows[0].get("logisticOptions")
        require(isinstance(data,list) and bool(data))
        output=[]
        for row in data:
            require(isinstance(row,dict))
            ident,label=row.get("value"),safe_value(row.get("label"),secrets)
            require(isinstance(ident,str) and ident.isdigit() and isinstance(label,str) and bool(label))
            require(row.get("feeType")=="SIZE_INPUT" and row.get("isEnableEditShippingFee") is False)
            output.append({"id":ident,"name":label})
        require(len({v["id"] for v in output})==len(output))
        return output
    require(platform=="tiktok")
    warehouse=str(detail.get("warehouseId") or "")
    require(warehouse.isdigit())
    result=request_json(broker,cookies,"POST",TIKTOK_OPTIONS,{"shopIds":[sid],"isRsync":False})
    mapping=result.get("shopIdToWarehouseIdAndWarehouseDeliveryOptionsMap")
    require(result.get("result")=="success" and isinstance(mapping,dict) and set(mapping)=={sid} and isinstance(mapping[sid],dict))
    data=mapping[sid].get(warehouse)
    require(isinstance(data,list) and bool(data))
    output=[]
    for row in data:
        require(isinstance(row,dict) and str(row.get("shopId"))==sid and str(row.get("warehouseId"))==warehouse)
        ident,label=row.get("deliveryOptionId"),safe_value(row.get("name"),secrets)
        w,d=row.get("weightLimit"),row.get("dimensionLimit")
        require(isinstance(ident,str) and ident.isdigit() and isinstance(label,str) and bool(label))
        require(isinstance(w,dict) and w.get("unit")=="GRAM" and isinstance(d,dict) and d.get("unit")=="CM")
        limits=[w.get("minWeight"),w.get("maxWeight"),d.get("maxLength"),d.get("maxWidth"),d.get("maxHeight")]
        require(all(type(x) in (int,float) and 0<=x<=10**9 for x in limits))
        require(detail.get("packageWeightUnit")=="KILOGRAM" and detail.get("packageDimensionUnit")=="metric")
        try:
            actual=[Decimal(str(detail[k])) for k in ("packageWeight","packageLength","packageWidth","packageHeight")]
        except (KeyError,InvalidOperation):
            raise Denied("Dimensi atau berat paket TikTok belum terverifikasi.") from None
        require(all(x.is_finite() and x>0 for x in actual))
        grams=actual[0]*1000
        eligible=limits[0]<=grams<=limits[1] and all(not cap or val<=cap for val,cap in zip(actual[1:],limits[2:]))
        output.append({"id":ident,"name":label,"eligible":eligible,"min_weight_g":limits[0],"max_weight_g":limits[1]})
    require(len({v["id"] for v in output})==len(output))
    return output

def plan(broker,cookies,target,detail,item,old):
    available={o["id"]:o for o in options(broker,cookies,target,detail)}
    selected=target.service_ids
    require(isinstance(selected,list) and len(selected)==len(set(selected)) and set(selected)<=set(available))
    secrets=[c["value"] for c in cookies]
    if target.platform=="shopee":
        require(bool(selected) and set(old)=={"logistics"} and isinstance(old["logistics"],dict))
        entries=old["logistics"]
        raw=detail.get("logisticList")
        require(isinstance(raw,list) and all(isinstance(x,dict) for x in raw))
        live={str(x.get("logisticId")):x for x in raw}
        require(len(live)==len(raw) and set(entries)==set(live)==set(available))
        fields=("logisticId","logisticName","enabled","isFree","sizeId")
        before={}
        new={}
        for ident,o in entries.items():
            require(isinstance(o,dict) and set(o) in (set(fields),set(fields)|{"estimatedShippingFee"}))
            require(str(o["logisticId"])==ident and str(live[ident].get("logisticId"))==ident and o["sizeId"]==0)
            require(type(o["enabled"]) is bool and type(o["isFree"]) is bool and all(o[k]==live[ident].get(k) for k in ("enabled","isFree")) and str(o["sizeId"])==str(live[ident].get("sizeId")))
            before[ident]={"enabled":o["enabled"],"free_shipping":o["isFree"]}
            enabled=ident in selected
            n={"logisticId":ident,"logisticName":available[ident]["name"],"enabled":enabled,"isFree":o["isFree"] if enabled else False,"sizeId":0}
            if enabled:n["estimatedShippingFee"]=""
            new[ident]=n
        after={ident:{"enabled":v["enabled"],"free_shipping":v["isFree"]} for ident,v in new.items()}
        meta={k:safe_value(item.get(k),secrets) for k in ("title","site","weight","cid","shopName","isCb","salePropType")}
        require(all(isinstance(v,str) and bool(v) for v in meta.values()) and meta["title"]==detail.get("itemName"))
        require(meta["cid"]==str(detail.get("categoryId")) and meta["isCb"] in ("0","1") and meta["salePropType"] in ("singleItem","multiple"))
        try:
            require(Decimal(meta["weight"])==Decimal(str(detail.get("weight"))))
        except InvalidOperation:
            raise Denied("Berat paket Shopee tidak terverifikasi.") from None
        meta["picUrl"]=media_url(item.get("picUrl"),secrets)
        require(bool(meta["picUrl"]))
        meta["newTitle"]=meta["title"]
        return before,after,old,{"logistics":new},meta
    keys={"deliveryServices","warehouseId","packageWeight","packageLength","packageWidth","packageHeight","warehouseName"}
    require(set(old) in (keys,keys|{"deliveryOptionIds"}))
    require(str(old["warehouseId"])==str(detail.get("warehouseId")) and isinstance(old["warehouseName"],str) and bool(old["warehouseName"]))
    require(all(str(old[k])==str(detail.get(k)) for k in ("packageWeight","packageLength","packageWidth","packageHeight")))
    def ids(services):
        require(isinstance(services,list) and all(isinstance(s,dict) for s in services))
        result=[str(s.get("deliveryServiceId")) for s in services]
        require(len(result)==len(set(result)) and set(result)<=set(available))
        return result
    before=sorted(ids(old["deliveryServices"]))
    require(before==sorted(ids(detail.get("deliveryServices"))))
    if "deliveryOptionIds" in old:require(sorted(old["deliveryOptionIds"])==before)
    require(all(available[i]["eligible"] for i in selected))
    original={**old,"deliveryOptionIds":ids(old["deliveryServices"])}
    new={**original,"deliveryServices":[{"deliveryServiceId":i,"deliveryOptionName":available[i]["name"]} for i in selected],"deliveryOptionIds":selected}
    meta={k:safe_value(item.get(k),secrets) for k in ("shopName","site")}
    require(all(isinstance(v,str) and bool(v) for v in meta.values()))
    return before,sorted(selected),original,new,meta
