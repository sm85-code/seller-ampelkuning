"""Fast dashboard summary of the same complete, scoped order snapshots."""
from decimal import Decimal
from seller.store_visibility import visible_rows, filter_records
from seller.models import EasyBossAccount, StaffScope, now
from seller.mcp_read import account_status
from seller.order_period import period_range
from seller.order_totals import snapshot_data, filter_rows, lifecycle_tab, amount
from seller.operational_orders import active_status
from seller.sync_engine import PLATFORMS
from seller.service import allowed as service_allowed

COUNT_FIELDS=("store_count","active_store_count","orders_to_process","orders_to_ship","orders_shipping","orders_today")
VALUE_FIELD="turnover_today"

def permissions(db,user,account):
    grant=db.get(StaffScope,(user.id,account.id)) if user.role=="staff" else None
    def can(menu,action):
        return service_allowed(db,user,account.owner_id,menu) and (grant is None or action in grant.menus.get(menu,[]))
    return (can("stores","read"),can("orders","read"),
            account.write_enabled and can("orders","read") and can("orders","write"),
            account.write_enabled and can("products","read") and can("products","write"))

def active_store_count(rows,platform):
    if platform=="tiktok":
        if all(r.get("operational_status") in ("active","inactive") for r in rows):
            return sum(r["operational_status"]=="active" for r in rows)
    elif all(r.get("status") is not None for r in rows):
        return sum(str(r["status"]).lower() in ("normal","active","enabled","true","1") for r in rows)
    return None

def read_home(db,user,aid,scope,permitted,force=False):
    account=db.get(EasyBossAccount,aid)
    stores_allowed,orders_allowed,orders_write,products_write=permitted
    bounds=period_range("today",None,None)
    platforms=[];stamps=[];stale=False;pending=False
    for platform in PLATFORMS:
        item={"platform":platform,**dict.fromkeys((*COUNT_FIELDS,VALUE_FIELD)), "error":None}
        if stores_allowed:
            rows,stamp,old,queued=snapshot_data(db,aid,"stores:"+platform,force)
            stale|=old;pending|=queued
            if rows is not None and all(isinstance(r,dict) and r.get("shopId") and r.get("platform")==platform for r in rows):
                scoped=[r for r in visible_rows(db,aid,platform,rows) if scope is None or str(r["shopId"]) in scope]
                item["store_count"]=len(scoped)
                item["active_store_count"]=active_store_count(scoped,platform)
                stamps.append(stamp)
            else:
                item["error"]="Snapshot toko belum tersedia."
        if orders_allowed:
            rows,stamp,old,queued=snapshot_data(db,aid,"orders:"+platform,force)
            stale|=old;pending|=queued
            all_rows=filter_rows(filter_records(db,aid,platform,rows),platform,scope,"",None) if rows is not None else None
            today=filter_rows(all_rows,platform,scope,"",bounds) if all_rows is not None else None
            if all_rows is not None:
                stamps.append(stamp)
                for key,tab in (("orders_to_process","waitProcess"),("orders_to_ship","waitShip"),("orders_shipping","waitReceiverConfirm")):
                    item[key]=sum(lifecycle_tab(r)==tab for r in all_rows)
            if today is not None:
                item["orders_today"]=len(today)
                # Gross order value, not payout/profit. Unpaid, cancelled and
                # returned orders are not recognized as turnover.
                item[VALUE_FIELD]=amount([r for r in today if active_status(r) not in ("unpaid","cancelled","return")])["total_order_amount"]
            else:
                item["error"]="Snapshot pesanan belum tersedia."
        platforms.append(item)
    totals={key:sum(p[key] for p in platforms) if all(p[key] is not None for p in platforms) else None for key in COUNT_FIELDS}
    totals[VALUE_FIELD]=format(sum(Decimal(p[VALUE_FIELD]) for p in platforms),"f") if all(p[VALUE_FIELD] is not None for p in platforms) else None
    status=account_status(db,account)
    connected=status["session_status"]=="available"
    return {"account":{"id":aid,"label":account.alias,"session_status":status["session_status"],
                       "connection":"terhubung" if connected else "bermasalah",
                       "connection_label":"Terhubung" if connected else "Bermasalah",
                       "connection_source":"stored_session"},
            "platforms":platforms,"totals":totals,
            "write_mode":{"account_write_enabled":account.write_enabled,"user_can_write_orders":orders_write,"user_can_write_products":products_write},
            "scope_filtered":scope is not None,"generated_at":now(),"today_date":bounds[0].isoformat(),
            "source":"snapshot","synced_at":min(stamps) if stamps else None,"stale":stale,"refresh_pending":pending}
