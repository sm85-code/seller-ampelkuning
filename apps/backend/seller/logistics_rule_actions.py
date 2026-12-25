"""Scoped native order logistics-rule reads and status changes, no order dispatch."""
import re
from urllib.parse import urlencode
from seller.easyboss import BrokerError,Denied
from seller.mcp_read import request_json, rows, project
from seller.retail_shelf_actions import fingerprint, one

ROOT="/api/order/logistics_match_rule/"
LIST="easyboss_native_logistics_rule_list"
DETAIL="easyboss_native_logistics_rule_detail"
TOOL="easyboss_native_change_logistics_rule"
ACTION="logistics_rule_change"
SORT_TOOL="easyboss_native_sort_logistics_rules"
SORT_ACTION="logistics_rule_sort"
FILTERS={"all":"","enabled":"1","disabled":"0"}
FIELDS=("logisticsMatchRuleId","ruleName","isEnabled","logisticsType","sort","distributionMethod",
        "distributionLogisticsConfigIds","actionStep")
CONDITIONS={"shopIds","platformItemIds","itemQuantity","orderMatchGoodsSkuOuterIds","platformOuterSkuIds",
            "buyerSelectLogistics","logisticsAgentProductIds","goodsSkuSize","goodsSkuWeight","fulfillmentType",
            "regions","consigneeState","consigneeZipcode","consigneeAddressKeyword","consigneeName",
            "warehouseList","distributorAccountIds","specifiedLogisticType","emptyField"}


def get(b,c,endpoint,params):
    result=request_json(b,c,"GET",ROOT+endpoint+"?"+urlencode(params),None)
    if result.get("result") not in ("success",True) or result.get("errors"):
        raise BrokerError("Respons aturan logistik belum terverifikasi")
    return result


def summary(row,c):
    item=project(row,FIELDS,[x["value"] for x in c])
    if (not isinstance(item.get("logisticsMatchRuleId"),(str,int))
        or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}",str(item["logisticsMatchRuleId"]))
        or not isinstance(item.get("ruleName"),str) or not item["ruleName"].strip()
        or str(item.get("isEnabled")) not in ("0","1") or item.get("logisticsType") not in ("self","third")):
        raise BrokerError("Identitas aturan logistik berubah")
    item["logisticsMatchRuleId"]=str(item["logisticsMatchRuleId"])
    item["isEnabled"]=str(item["isEnabled"])
    return item


def list_rules(b,c,filter_status="all",name_query=""):
    result=get(b,c,"searchLogisticsMatchRuleList",{"isEnabled":FILTERS[filter_status],"ruleName":name_query})
    data=rows(result,"logisticsMatchRuleList")
    items=[summary(row,c) for row in data]
    if (type(result.get("total")) is not int or result["total"]!=len(items)
        or len({r["logisticsMatchRuleId"] for r in items})!=len(items)
        or any(FILTERS[filter_status] and r["isEnabled"]!=FILTERS[filter_status] for r in items)):
        raise BrokerError("Daftar aturan logistik tidak lengkap atau filter berubah")
    return items


def listing(b,c,a):
    items=list_rules(b,c,a.filter_status,a.name_query)
    return {"rules":items,"total":len(items),"complete":True,"filter_status":a.filter_status,
            "snapshot_sha256":fingerprint(items)}


def sort_snapshot(items):
    values=[r.get("sort") for r in items]
    if (not 2<=len(items)<=20 or any(r["logisticsType"]!="self" for r in items)
        or any(type(v) not in (str,int) or not re.fullmatch(r"[0-9]{1,10}",str(v)) for v in values)
        or len({int(v) for v in values})!=len(values)):
        raise Denied("Urutan hanya tersedia untuk 2–20 aturan internal dengan prioritas unik")
    return values


def sort_plan(b,c,a):
    items=list_rules(b,c)
    values=sort_snapshot(items)
    ids=[r["logisticsMatchRuleId"] for r in items]
    if (not a.acknowledge_rule_change or a.expected_snapshot_sha256!=fingerprint(items)
        or len(a.rule_ids)!=len(ids) or set(a.rule_ids)!=set(ids) or a.rule_ids==ids):
        raise Denied("Konfirmasi, snapshot daftar lengkap, dan permutasi baru semua ID wajib")
    by_id={r["logisticsMatchRuleId"]:r for r in items}
    expected=[{**by_id[i],"sort":v} for i,v in zip(a.rule_ids,values)]
    return ROOT+"updateLogisticsMatchRuleSort",{"logisticsMatchRuleIdAndSortMap":dict(zip(a.rule_ids,values))},{
        "rule_ids":a.rule_ids,"before":ids,"expected_sha256":fingerprint(expected),"refresh_orders":False}


def sort_verify(b,c,target):
    items=list_rules(b,c)
    if fingerprint(items)!=target["expected_sha256"]:
        raise BrokerError("Readback prioritas aturan tidak sesuai; periksa native sebelum mengulang")
    return {"completion_verified":True,"rule_ids":target["rule_ids"],"refresh_orders":False}


def exact_detail(b,c,record_id):
    listed=one(list_rules(b,c),"logisticsMatchRuleId",record_id)
    raw=get(b,c,"getOpOrderPackageLogisticsMatchRuleInfo",{"logisticsMatchRuleId":record_id}).get("opOrderPackageAuditRuleInfo")
    item=summary(raw,c)
    if any(item[k]!=listed[k] for k in ("logisticsMatchRuleId","ruleName","isEnabled","logisticsType")):
        raise BrokerError("Detail aturan berbeda dari daftar")
    content=raw.get("ruleContent")
    if not isinstance(content,dict) or len(content)>100:
        raise BrokerError("Skema kondisi aturan berubah")
    item["condition_fields"]=sorted(set(content)&CONDITIONS)
    item["other_condition_count"]=len(set(content)-CONDITIONS)
    item["condition_values_omitted"]=True
    item["snapshot_sha256"]=fingerprint(raw)
    return item,raw


def detail(b,c,a):
    return exact_detail(b,c,a.record_id)[0]


def stable_fields(raw):
    return {k:raw.get(k) for k in ("logisticsMatchRuleId","ruleName","logisticsType","distributionMethod",
                                 "distributionLogisticsConfigIds","ruleContent")}


def plan(b,c,a):
    target,raw=exact_detail(b,c,a.record_id)
    if (not a.acknowledge_rule_change or target["snapshot_sha256"]!=a.expected_snapshot_sha256
        or target["logisticsType"]!="self"):
        raise Denied("Konfirmasi, snapshot persis, dan aturan logistik internal wajib")
    expected="1" if a.operation=="disable" else "0"
    if target["isEnabled"]!=expected:
        raise Denied("Status awal aturan tidak sesuai")
    if a.operation=="enable" and (not raw["ruleContent"] or target["other_condition_count"]
                                   or not isinstance(raw.get("distributionLogisticsConfigIds"),str)
                                   or not raw["distributionLogisticsConfigIds"].strip()):
        raise Denied("Kondisi atau pilihan logistik belum terverifikasi; gunakan UI native")
    fields={"logisticsMatchRuleId":a.record_id}
    if a.operation=="delete":
        path=ROOT+"deleteLogisticsMatchRuleRule"
    else:
        path=ROOT+"setLogisticsMatchRuleIsEnabled"
        fields["isEnabled"]="1" if a.operation=="enable" else "0"
    return path,fields,{**target,"preserved_sha256":fingerprint(stable_fields(raw)),"operation":a.operation,
                        "refresh_orders":False}


def verify(b,c,a,target):
    if a.operation=="delete":
        if any(row["logisticsMatchRuleId"]==a.record_id for row in list_rules(b,c)):
            raise BrokerError("Aturan masih ada setelah penghapusan")
    else:
        item,raw=exact_detail(b,c,a.record_id)
        if item["isEnabled"]!=("1" if a.operation=="enable" else "0") or fingerprint(stable_fields(raw))!=target["preserved_sha256"]:
            raise BrokerError("Readback aturan tidak sesuai; periksa native sebelum mengulang")
    return {"completion_verified":True,"refresh_orders":False}
