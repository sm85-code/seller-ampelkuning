"""Dashboard-only, complete filtered package set before pagination.
No approximation of native workflow tabs from an all-orders snapshot.
"""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import re
from seller.easyboss import BrokerError, Denied
from seller.order_period import native_page
from seller.operational_orders import ACTIVE_TABS, active_status, collect_shopee_active, active_counts
from seller.sync_engine import fresh_slot, MAX_PAGES, PAGE_SIZE, PLATFORMS
from seller.mcp_catalog import resolve
from seller.order_lifecycle import shopee_booked

def validate(query, order_number):
    resolve("orders", query)
    if not isinstance(order_number,str) or not re.fullmatch(r"[A-Za-z0-9_-]{0,100}",order_number):
        raise Denied("Nomor pesanan tidak valid")


def amount(rows):
    total=Decimal(0)
    missing=0
    for row in rows:
        value=row.get("orderAmount")
        if row.get("currency") not in (None,"","IDR") or type(value) not in (int,float,str) or not re.fullmatch(r"-?[0-9]{1,20}(?:\.[0-9]{1,8})?",str(value)):
            missing+=1
        else:
            total+=Decimal(str(value))
    return {"total_order_amount":None if missing else format(total,"f"),"amount_missing_count":missing}


def collect(read, query):
    first=read({**query,"page":1,"page_size":PAGE_SIZE})
    total=first["total"]
    pages=max(1,(total+PAGE_SIZE-1)//PAGE_SIZE)
    if pages>MAX_PAGES:
        raise BrokerError("Pesanan melampaui batas agregasi; pilih periode yang lebih pendek")
    batches=[first]
    # A bounded number of independent reads reduces latency without
    # changing the account's existing session verification or write lock.
    with ThreadPoolExecutor(max_workers=4) as pool:
        batches.extend(pool.map(lambda page:read({**query,"page":page,"page_size":PAGE_SIZE}),range(2,pages+1)))
    rows=[];seen=set()
    for i,batch in enumerate(batches,1):
        if batch["total"]!=total or len(batch["orders"])!=min(PAGE_SIZE,max(0,total-(i-1)*PAGE_SIZE)):
            raise BrokerError("Daftar pesanan berubah selama agregasi")
        for row in batch["orders"]:
            key=(str(row.get("shopId")),str(row.get("opOrderPackageId")))
            if not row.get("opOrderPackageId") or key in seen:
                raise BrokerError("Identitas paket pesanan belum terverifikasi")
            seen.add(key);rows.append(row)
    return rows


def read_totals(db,broker,cookies,account_id,args):
    query=args["query"]
    bounds=args["range"]
    allowed=args["shop_ids"]
    number=args["order_number"]
    validate(query,number)
    platforms=(query["platform"],) if query["platform"] else PLATFORMS
    start,end=bounds or (None,None)
    combined_active=not query["platform"] and query["tab"] in ACTIVE_TABS
    rows=[];display=[];sources=[];stamps=[];counts=None
    page,size=query["page"],query["page_size"]
    for platform in platforms:
        q={**query,"platform":platform}
        # The all-tab snapshot is fully collected by the sync worker. It is
        # safe to filter it by store/number, but not by an inferred native tab.
        slot=fresh_slot(db,account_id,"orders:"+platform) if args["prefer_snapshot"] and not bounds and q["tab"]=="all" else None
        if slot is not None and isinstance(slot.snapshot,list) and len(slot.snapshot)==slot.row_count and not any(shopee_booked(r) and r.get("order_status")=="to_process" for r in slot.snapshot):
            part=[row for row in slot.snapshot if (allowed is None or str(row["shopId"]) in allowed) and (not number or row.get("platformOrderSn")==number)]
            sources.append("snapshot");stamps.append(slot.synced_at)
        else:
            def read(q):
                return native_page(broker,cookies,q,start,end,allowed,number)
            if platform=="shopee" and q["tab"] in ACTIVE_TABS:
                active=collect_shopee_active(read)
                counts=active_counts(active)
                part=[row for row in active if active_status(row)==ACTIVE_TABS[q["tab"]]]
                if q["tab"]=="waitShip":
                    part.sort(key=lambda row:(not bool(row.get("gmtLastDelivery")),str(row.get("gmtLastDelivery") or ""),str(row.get("gmtOrderStart") or ""),str(row["opOrderPackageId"])))
            else:
                part=collect(read,q)
            sources.append("period_live" if bounds else "live")
        rows.extend(part)
        if combined_active:
            display.extend(part[(page-1)*size:page*size])
    total=len(rows)
    if combined_active:
        complete=all(page*size>=sum(row["platform"]==p for row in rows) for p in platforms)
    else:
        if len(platforms)>1:
            rows.sort(key=lambda row:(str(row.get("gmtOrderStart") or ""),str(row.get("opOrderPackageId") or "")),reverse=True)
        display=rows[(page-1)*size:page*size]
        complete=page*size>=total
    return {"orders":display,"total":total,**amount(rows),"page":page,"page_size":size,
            "complete":complete,"next_page":None if complete or page>=1000 else page+1,
            "per_marketplace_page":combined_active,"scoped_total":allowed is not None,
            "source":sources[0] if len(set(sources))==1 else "mixed",
            **({"synced_at":min(stamps)} if len(stamps)==len(platforms) else {}),
            **({"status_counts":counts} if counts is not None and len(platforms)==1 else {}),
            **({"date_from":start.isoformat(),"date_to":end.isoformat()} if bounds else {})}
