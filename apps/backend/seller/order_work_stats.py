"""Read-only order-work and outbound option contracts observed in official UI."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from seller.easyboss import BrokerError, Denied
from seller.mcp_read import request_json, xhr, rows, project, page_info

CONFIG="/api/stat/order_work/getWorkSearchFormConfig"
WORK="/api/stat/order_work/searchWorkStatList"
OUTBOUND="/api/warehouse/goods/getAllOutInBizCodeOptions"
METRICS=tuple("""arrangeCount printWaybillCount printPickingListCount shipCount wavePickPackageCount wavePickSkuItemPackageCount wavePickSkuItemsPackageCount wavePickSkusItemsPackageCount wavePdaPickSkuCount wavePackPackageCount wavePackSkuItemPackageCount wavePackSkuItemsPackageCount wavePackSkusItemsPackageCount wavePackSkuCount waveCreateCount waveFinishCount""".split())

def checked(broker,cookies,method,path,data):
    result=request_json(broker,cookies,method,path,data)
    if result.get("result") not in ("success",True):
        raise BrokerError("Query statistik ditolak")
    return result

def identifiers(items,key):
    ids=[r.get(key) if isinstance(r,dict) else None for r in items]
    if any(type(v) not in (str,int) or not str(v) for v in ids):
        raise BrokerError("Identitas scope tidak valid")
    values=[str(v) for v in ids]
    if len(values)!=len(set(values)):
        raise BrokerError("Identitas scope duplikat")
    return values

def metrics(raw,secrets):
    values=project(raw,METRICS,secrets)
    if set(values)!=set(METRICS):
        raise BrokerError("Metrik statistik tidak lengkap")
    for key,value in values.items():
        if isinstance(value,str) and value.isascii() and value.isdecimal() and len(value)<=20:
            value=int(value)
        if type(value) is not int or value<0:
            raise BrokerError("Metrik statistik tidak valid")
        values[key]=value
    return values

def work_query(broker,cookies,args):
    warehouses=xhr(broker,cookies,"warehouse_list",{})["warehouses"]
    if identifiers(warehouses,"warehouseId").count(args.warehouse_id)!=1:
        raise Denied("Gudang tidak terverifikasi")
    listings=[xhr(broker,cookies,"all_marketplace_status",{})]
    listings.extend(xhr(broker,cookies,"offline_order_shops",{"platform":p}) for p in ("manual","retail"))
    if not all(x["complete"] for x in listings):
        raise BrokerError("Daftar toko belum lengkap")
    shop_ids=identifiers([r for x in listings for r in x["rows"]],"shopId")
    config=checked(broker,cookies,"POST",CONFIG,{})
    config_shops=rows(config,"shopList")
    if set(identifiers(config_shops,"shopId"))!=set(identifiers(listings[0]["rows"],"shopId")):
        raise BrokerError("Scope toko statistik berubah")
    operators=identifiers(rows(config,"operatorOptionList"),"subAppAccountId")
    sites=sorted({str(r.get("site") or "") for r in config_shops})
    if not operators or not shop_ids or not sites or any(not s or not s.isascii() or not s.isalnum() for s in sites):
        raise BrokerError("Scope statistik belum lengkap")
    sites.extend(p for p,x in zip(("manual","retail"),listings[1:]) if x["rows"])
    today=datetime.now(ZoneInfo("Asia/Jakarta")).date()
    start=str(today-timedelta(days=7))
    end=str(today-timedelta(days=1))
    result=checked(broker,cookies,"POST",WORK,{"gmtFrom":start,"gmtTo":end,
        "warehouseList":["self_"+args.warehouse_id],"subAppAccountIds":operators,
        "siteList":sites,"shopFilterType":"shopId","shopIds":shop_ids,"pageNo":args.page,"pageSize":20})
    secrets=[c["value"] for c in cookies]
    items=[]
    for raw in rows(result,"list"):
        row=project(raw,("dt","subAppAccountId"),secrets)
        if row.get("subAppAccountId") not in operators or not isinstance(row.get("dt"),str) or not start<=row["dt"]<=end:
            raise BrokerError("Scope baris statistik berubah")
        items.append({**row,**metrics(raw,secrets)})
    total=result.get("total")
    if type(total) is not int or total<0 or len(items)!=min(20,max(0,total-(args.page-1)*20)):
        raise BrokerError("Pagination statistik berubah")
    return {"warehouse_id":args.warehouse_id,"date_from":start,"date_to":end,"rows":items,
            "total":total,"summary":metrics(result.get("sumData"),secrets),**page_info(total,args)}

def outbound_options(broker,cookies):
    result=checked(broker,cookies,"GET",OUTBOUND,None)
    secrets=[c["value"] for c in cookies]
    items=[]
    for raw in rows(result,"outInBizCodeOptions"):
        row=project(raw,("value","label"),secrets)
        if any(not isinstance(row.get(k),str) or not row[k] for k in ("value","label")):
            raise BrokerError("Opsi transaksi berubah")
        items.append({**row,"option_count":len(rows(raw,"options"))})
    return {"groups":items,"total":len(items),"detail_verified":False}
