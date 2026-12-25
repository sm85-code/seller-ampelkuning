"""Verified EasyBoss logistics trace projections; no refresh upstream or mutations."""
import csv
from io import StringIO
from seller.easyboss import BrokerError
from seller.mcp_read import project, request_json, rows, page_info, string_ids

LIST_PATH = "/api/order/logistics_trace/searchLogisticsTrace"
DETAIL_PATH = "/api/order/logistics_trace/getTraceInfo"
FIELDS = ("opOrderPackageLogisticsTraceId","opOrderPackageId","shopId","logisticsNo","status",
          "logisticsStatus","logisticsStatusName","lastTraceMessage","gmtLastTrace","gmtLastRsync","gmtDelivery")
IDS = ("opOrderPackageLogisticsTraceId","opOrderPackageId","shopId")
EXPORT_FIELDS=("platform","shopId","shopName","platformOrderSn","opOrderPackageId","opOrderPackageLogisticsTraceId",
               "appPackageNo","logisticsNo","logisticsCompany","status","logisticsStatus","logisticsStatusName",
               "gmtDelivery","gmtLastTrace","gmtLastRsync")


def tracking_rows(result,args,secrets):
    out=[]
    for raw in rows(result,"list"):
        if not isinstance(raw,dict):
            raise BrokerError("Skema pelacakan berubah")
        item=string_ids(project(raw,FIELDS,secrets),IDS)
        order=raw.get("opOrder")
        package=raw.get("package")
        shop=raw.get("shop")
        if not all(isinstance(x,dict) for x in (order,package,shop)):
            raise BrokerError("Skema pelacakan berubah")
        if (not all(item.get(k) for k in IDS)
                or any(str(x.get("shopId")) != str(item["shopId"]) for x in (order,package,shop))
                or str(package.get("opOrderPackageId")) != item["opOrderPackageId"]
                or item.get("status") != args.status):
            raise BrokerError("Identitas pelacakan tidak konsisten")
        item.update(string_ids(project(order,("platform","platformOrderSn"),secrets),("platformOrderSn",)))
        item.update(project(package,("logisticsCompany","appPackageNo"),secrets))
        item.update(project(shop,("shopName","platformShopName"),secrets))
        if not item.get("platformOrderSn") or (args.order_number and item["platformOrderSn"] != args.order_number):
            raise BrokerError("Pesanan pelacakan tidak sesuai")
        out.append(item)
    total=result.get("total")
    if type(total) is not int or total < 0:
        raise BrokerError("Total pelacakan tidak valid")
    if args.format=="csv":
        if len(out)!=min(args.page_size,max(0,total-(args.page-1)*args.page_size)) or len({r[IDS[0]] for r in out})!=len(out):
            raise BrokerError("Pagination ekspor pelacakan berubah")
        from seller.order_export import csv_cell
        stream=StringIO()
        writer=csv.writer(stream)
        writer.writerow(EXPORT_FIELDS)
        writer.writerows([csv_cell(row.get(k)) for k in EXPORT_FIELDS] for row in out)
        return {"csv":stream.getvalue(),"columns":list(EXPORT_FIELDS),"row_count":len(out),"total":total,
                "status":args.status,"order_number":args.order_number or None,
                "recipient_and_trace_text_omitted":True,**page_info(total,args)}
    return {"tracking":out,"total":total,**page_info(total,args)}


def trace_details(broker,cookies,args):
    # Exact order search under the already verified account session. Never accept
    # a trace ID from callers or return private shop/recipient/credential objects.
    from seller.mcp_read import xhr
    matches=[]
    for status in ("normal","pause"):
        data=xhr(broker,cookies,"tracking",{"status":status,"order_number":args.order_number,"page":1,"page_size":50})
        if not data["complete"]:
            raise BrokerError("Hasil pelacakan ambigu")
        matches.extend(x for x in data["tracking"] if x["shopId"]==args.store_id)
    if not matches:
        return {"tracking":[]}
    ids=[x["opOrderPackageLogisticsTraceId"] for x in matches]
    if len(set(ids))!=len(ids) or len(ids)>50:
        raise BrokerError("Hasil pelacakan ambigu")
    result=request_json(broker,cookies,"POST",DETAIL_PATH,{"opOrderPackageLogisticsTraceIds":ids})
    mapping=result.get("traceInfoMap")
    if result.get("result")!="success" or result.get("errors")!=[] or not isinstance(mapping,dict) or set(mapping)!=set(ids):
        raise BrokerError("Riwayat pelacakan belum terverifikasi")
    secrets=[c["value"] for c in cookies]
    for item in matches:
        raw=mapping[item["opOrderPackageLogisticsTraceId"]]
        if (not isinstance(raw,dict) or any(str(raw.get(k))!=str(item[k]) for k in IDS)
                or raw.get("logisticsNo")!=item.get("logisticsNo")):
            raise BrokerError("Identitas riwayat tidak sesuai")
        trace=raw.get("traceInfo")
        # Live EasyBoss returns an explicit null traceInfo with success and
        # matching IDs for packages waiting for carrier events. It is not a
        # transport failure. Missing keys/malformed non-null data still fail closed.
        if "traceInfo" in raw and trace is None:
            item["events"]=[]
            item["timeline_available"]=False
            continue
        if not isinstance(trace,dict):
            raise BrokerError("Riwayat pelacakan belum tersedia")
        events=[]
        for event in rows(trace,"appTrackList"):
            event=project(event,("title","description","updateTime","platformLogisticsStatus"),secrets)
            if type(event.get("updateTime")) is not int or not event.get("description"):
                raise BrokerError("Format riwayat pelacakan berubah")
            events.append(event)
        item["events"]=sorted(events,key=lambda x:x["updateTime"],reverse=True)
        item["timeline_available"]=bool(events)
    return {"tracking":matches}
