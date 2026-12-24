"""Seller lifecycle view of Shopee's native active queues.

Native EasyBoss tabs are workflow queues, not marketplace lifecycle states.
This is a dashboard-only read; native MCP tools and automation remain unchanged.
"""
from seller.easyboss import BrokerError
from concurrent.futures import ThreadPoolExecutor

ACTIVE_TABS={"waitProcess":"to_process","waitShip":"to_ship"}
NATIVE_TABS=("waitProcess","waitShip","submitPlatform")
PAGE_SIZE=50
MAX_PAGES=20

def active_status(row):
    return "hold" if row.get("order_phase")=="hold" else row.get("order_status")

def collect_shopee_active(read):
    def collect_tab(tab):
        seen=set()
        rows=[]
        expected=None
        for page in range(1,MAX_PAGES+1):
            result=read({"platform":"shopee","tab":tab,"page":page,"page_size":PAGE_SIZE})
            batch=result.get("orders")
            total=result.get("total")
            if not isinstance(batch,list) or type(total) is not int or total<0 or len(batch)>PAGE_SIZE:
                raise BrokerError("Antrean pesanan belum lengkap")
            if expected is None:
                expected=total
            if expected!=total:
                raise BrokerError("Antrean pesanan berubah")
            for row in batch:
                if not isinstance(row,dict) or row.get("platform")!="shopee" or not row.get("shopId") or not row.get("opOrderPackageId"):
                    raise BrokerError("Identitas paket pesanan tidak valid")
                key=(str(row["shopId"]),str(row["opOrderPackageId"]))
                if key in seen:
                    raise BrokerError("Paket duplikat dalam antrean")
                seen.add(key)
                rows.append((key,row))
            if result.get("complete") is True:
                if len(seen)!=expected:
                    raise BrokerError("Antrean pesanan belum lengkap")
                break
            if not batch or result.get("next_page")!=page+1:
                raise BrokerError("Antrean pesanan belum lengkap")
        else:
            raise BrokerError("Antrean pesanan melampaui batas pemeriksaan")
        return rows
    merged={}
    # The independent native queues use the same verified account and no writes.
    # Concurrent reads avoid holding the account lock for three serial round trips.
    with ThreadPoolExecutor(max_workers=3) as pool:
        for rows in pool.map(collect_tab,NATIVE_TABS):
            for key,row in rows:
                old=merged.get(key)
                if old is not None and (active_status(old)!=active_status(row) or
                    old.get("platformOrderSn")!=row.get("platformOrderSn") or old.get("logisticsNo")!=row.get("logisticsNo")):
                    raise BrokerError("Status paket berubah selama pemeriksaan")
                merged[key]=row
    return sorted(merged.values(),key=lambda row:(str(row.get("gmtOrderStart") or ""),str(row["opOrderPackageId"])),reverse=True)

def scoped_rows(rows,allowed):
    return rows if allowed is None else [row for row in rows if str(row["shopId"]) in allowed]

def active_counts(rows):
    return {status:sum(active_status(row)==status for row in rows) for status in ACTIVE_TABS.values()}

def active_page(rows,tab,page,page_size):
    matching=[row for row in rows if active_status(row)==ACTIVE_TABS[tab]]
    if tab=="waitShip":
        # EasyBoss returns UTC+8 ISO wall-clock deadlines. Earliest known deadline
        # first, including overdue packages; absent deadlines come last.
        matching.sort(key=lambda row:(not bool(row.get("gmtLastDelivery")),str(row.get("gmtLastDelivery") or ""),str(row.get("gmtOrderStart") or ""),str(row["opOrderPackageId"])))
    total=len(matching)
    complete=page*page_size>=total
    return {"orders":matching[(page-1)*page_size:page*page_size],"total":total,
            "page":page,"page_size":page_size,"complete":complete,
            "next_page":None if complete or page>=1000 else page+1,
            "status_counts":active_counts(rows),"source":"reconciled_live"}
