"""Seller sales totals use order snapshots; financial amounts stay native."""
from datetime import datetime
from decimal import Decimal
from seller.easyboss import Denied, BrokerError
from seller.mcp_catalog import resolve
from seller.order_period import native_bounds
from seller.order_totals import snapshot_data, filter_rows, amount
from seller.sync_engine import PLATFORMS, fresh_slot
from seller.store_visibility import filter_records, inactive, overrides
from seller.store_directory import store_ids

FINANCE_FIELDS=("exchangedEscrowAmount","exchangedOrderAlreadySettledAmountTotal",
                "exchangedOrderUnSettledAmountTotal","exchangedCostAmount","exchangedRefundAmount")
AMOUNT_FIELDS=("exchangedOrderAmount",*FINANCE_FIELDS)
COUNT_FIELDS=("orderCount","cancelledCount")


def report_queries(arguments):
    platform=arguments["platform"]
    if platform not in ("",*PLATFORMS):
        raise Denied("Marketplace tidak valid")
    queries=[{**arguments,"platform":p} for p in ((platform,) if platform else PLATFORMS)]
    for query in queries:
        resolve("reports",query)
    return queries


def native_finance(db,aid,broker,cookies,arguments):
    # One verified account session, at most one aggregate per marketplace.
    # The native profit-detail UI sends shopIds to getOrderTotalBillStat.
    # Live partition comparisons verified that the parameter filters totals.
    from seller.mcp_read import xhr
    # The upstream serializes concurrent requests on the same session.
    # Measured sequential calls are faster than parallel calls in production.
    result={}
    for q in report_queries(arguments):
        platform=q["platform"]
        stores=xhr(broker,cookies,"stores",{"platform":platform})
        rows=stores["stores"]
        if not stores["complete"] or stores["total"]!=len(rows):
            raise BrokerError("Daftar toko laporan belum lengkap")
        store_ids(rows,platform)
        if not rows:
            result[platform]={"no_stores":True}
            continue
        settings=overrides(db,aid,platform)
        rows=[r for r in rows if not inactive(r) and not settings.get(str(r["shopId"]),False)]
        # TikTok may report status=normal for an inactive seller. Reuse recent
        # operational evidence, otherwise use the existing read-only probe.
        if platform=="tiktok" and rows:
            slot=fresh_slot(db,aid,"stores:tiktok")
            states={str(r["shopId"]):r.get("operational_status") for r in slot.snapshot or []} if slot else {}
            if all(states.get(str(r["shopId"])) in ("active","inactive") for r in rows):
                rows=[{**r,"operational_status":states[str(r["shopId"])]} for r in rows]
            else:
                from seller.store_operations import enrich_tiktok_stores
                rows=enrich_tiktok_stores(broker,cookies,{**stores,"stores":rows})["stores"]
            if any(r.get("operational_status") not in ("active","inactive") for r in rows):
                raise BrokerError("Status toko TikTok laporan belum terverifikasi")
        ids=sorted(str(r["shopId"]) for r in rows if not inactive(r))
        # An empty shopIds array serializes to no filter; never send it.
        result[platform]=xhr(broker,cookies,"reports",q,ids) if ids else {"orderCount":0}
    return result


def period_rows(rows,platform,bounds,basis):
    rows=filter_rows(rows,platform,None,"",bounds if basis=="start" else None)
    if rows is None or basis=="start":
        return rows
    lower,upper=native_bounds(*bounds)
    selected=[]
    for row in rows:
        value=row.get("gmtSettlement")
        if value is None or value=="":
            continue
        try:
            stamp=datetime.strptime(value,"%Y-%m-%d %H:%M:%S")
        except (TypeError,ValueError):
            return None
        if lower<=stamp<upper:
            selected.append(row)
    return selected


def sales_values(rows):
    if rows is None or any(r.get("order_status") in (None,"unknown") for r in rows):
        return dict.fromkeys(("orderCount","cancelledCount","exchangedOrderAmount"))
    # One order may contain several packages. orderInfo.orderAmount is order
    # level; count an identical amount once, never guess at conflicting amounts.
    groups={}
    for row in rows:
        groups.setdefault((row["shopId"],row["platformOrderSn"]),[]).append(row)
    cancelled=0
    count=0
    total=Decimal(0)
    known=True
    for group in groups.values():
        retained=[r for r in group if r["order_status"]!="cancelled"]
        if not retained:
            cancelled+=1
            continue
        count+=1
        values={Decimal(v) if v is not None else None for r in retained
                for v in (amount([r])["total_order_amount"],)}
        if len(values)!=1 or None in values:
            known=False
        else:
            total+=next(iter(values))
    return {"orderCount":count,"cancelledCount":cancelled,
            "exchangedOrderAmount":format(total,"f") if known else None}


def report_summary(db,aid,native,bounds,basis):
    parts=[]
    stamps=[]
    stale=False
    pending=False
    missing=[]
    empty_marketplaces=[]
    for platform,finance in native.items():
        if finance.get("no_stores") is True:
            empty_marketplaces.append(platform)
            parts.append({**dict.fromkeys(COUNT_FIELDS,0),**dict.fromkeys(AMOUNT_FIELDS,"0")})
            continue
        rows,stamp,old,queued=snapshot_data(db,aid,"orders:"+platform)
        stale|=old
        pending|=queued
        sales=sales_values(period_rows(filter_records(db,aid,platform,rows),platform,bounds,basis) if rows is not None else None)
        if stamp is not None:
            stamps.append(stamp)
        if sales["orderCount"] is None:
            missing.append(platform)
        # Explicit native zero is sufficient evidence to fill absent financial
        # amounts. Missing data from a nonempty report must remain unknown.
        empty=finance.get("orderCount") in (0,"0")
        amounts={key:amount([{"orderAmount":finance[key]}])["total_order_amount"]
                 if finance.get(key) is not None else ("0" if empty else None) for key in FINANCE_FIELDS}
        parts.append({**sales,**amounts})
    result={}
    for key in COUNT_FIELDS:
        result[key]=sum(p[key] for p in parts) if all(p[key] is not None for p in parts) else None
    for key in AMOUNT_FIELDS:
        result[key]=format(sum((Decimal(p[key]) for p in parts),Decimal(0)),"f") if all(p[key] is not None for p in parts) else None
    return {**result,"source":"snapshot_and_easyboss","synced_at":min(stamps) if stamps else None,
            "stale":stale or bool(missing),"refresh_pending":pending,"missing_platforms":missing,"empty_marketplaces":empty_marketplaces}
