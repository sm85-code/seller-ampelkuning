"""Local opt-in order automation. No cancellation, dispatch, or native rule mutations."""
import re
import time
from datetime import timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import select
from sqlalchemy.orm.exc import ObjectDeletedError
from seller.easyboss import BrokerError,Denied,RateLimited
from seller.models import AutoOrderRule,EasyBossAccount,User,OrderWriteIntent,now
from seller.service import allowed
from seller.store_visibility import is_hidden, inactive
from seller.mcp_read import run_account,normalized_status
from seller.order_recovery import may_preview
from seller.auto_order_history import history, due, event, live_status, MAX_ATTEMPTS

INTERVAL=timedelta(minutes=3)
STORE_TTL=900
ORDER_PAUSE=0.5
READY={"shopee":"READY_TO_SHIP","tiktok":"AWAITING_SHIPMENT","lazada":"pending"}
# Package lifecycle is not the order lifecycle. The first two values below
# are observed in complete EasyBoss waitProcess payloads. Keep the existing
# empty/legacy package representations, but never accept an unknown state.
READY_PACKAGE={"shopee":(None,"","READY_TO_SHIP","LOGISTICS_READY"),
               "tiktok":(None,"","AWAITING_SHIPMENT","TO_FULFILL"),
               "lazada":(None,"","pending")}
# Lazada's native order state "pending" is distinct from isPendingStatus:
# the latter is a workflow block on any platform.
BLOCK_FLAGS=("logisticsNo","trackingNo","labelAvailable","isOnHoldOrder",
             "isPendingStatus","cancelOrder","returnOrder","gmtRefund")

def within_hours(rule):
    return rule.start_hour<=now().astimezone(ZoneInfo("Asia/Jakarta")).hour<rule.end_hour

def managing_actor(db,rule):
    actor=db.get(User,rule.actor_id,populate_existing=True)
    account=db.get(EasyBossAccount,rule.account_id,populate_existing=True)
    if (not actor or not actor.active or not account or account.state!="active"
            or not account.read_enabled or not account.write_enabled
            or not (actor.role=="super_admin" or (actor.role=="account_admin" and account.owner_id==actor.id))
            or not allowed(db,actor,account.owner_id,"orders")
            or not allowed(db,actor,account.owner_id,"automation")):
        raise Denied("Izin otomasi tidak aktif")
    return actor

def has_blocking_evidence(row):
    # EasyBoss sends isShipped as the string "0" for unshipped packages.
    # Do not use bool("0"); still reject unknown or affirmative values.
    return any(row.get(k) for k in BLOCK_FLAGS) or row.get("isShipped") not in (None,False,0,"0","")


def candidate(row,rule):
    return (row.get("platform")==rule.platform and str(row.get("shopId"))==rule.store_id
            and row.get("platformOrderStatus")==READY[rule.platform]
            and row.get("appPackageOperateStatus")=="wait_audit"
            and normalized_status(row,"waitProcess")=="to_process"
            and not has_blocking_evidence(row)
            and row.get("isSplit") in (None,0)
            and str(row.get("isIsolation") or "0")=="0"
            and str(row.get("appRefundStatus") or "0")=="0"
            and not row.get("opOrderReturns")
            and row.get("platformPackageStatus") in READY_PACKAGE[rule.platform]
            and (not rule.courier or (row.get("logisticsCompany") or row.get("logisticsName"))==rule.courier))

class CycleReads:
    """Worker-local cache; never share data across accounts or platforms."""
    def __init__(self):
        self.entries={}

    def read(self,key,ttl,load):
        entry=self.entries.get(key)
        if entry is None or time.monotonic()>=entry[0]:
            entry=(time.monotonic()+ttl,load())
            self.entries[key]=entry
        return entry[1]

    def clear(self):
        self.entries.clear()

def require_local_executor(rule):
    # ERP owns the automatic policy of its managed Shopee stores. Other Seller
    # customers and the TikTok/Lazada workers remain independent.
    from seller.erp_provider_fence import managed
    if rule.platform=="shopee" and managed(rule.account_id,rule.store_id) is not None:
        raise Denied("Proses Otomatis Toko Ini Dikelola ERP")


def verify_store(db,broker,rule,cache=None):
    require_local_executor(rule)
    if is_hidden(db,rule.account_id,rule.platform,rule.store_id):
        raise Denied("Toko disembunyikan")
    load=lambda:run_account(db,broker,rule.account_id,"stores",{"platform":rule.platform})
    data=load() if cache is None else cache.read(("stores",rule.account_id,rule.platform),STORE_TTL,load)
    matches=[r for r in data["stores"] if str(r.get("shopId"))==rule.store_id]
    if not data["complete"] or len(matches)!=1 or matches[0].get("status")!="normal" or inactive(matches[0]) or (
            rule.platform=="tiktok" and matches[0].get("operational_status")!="active"):
        raise Denied("Toko belum terverifikasi aktif")
    return matches[0]

def native_conflict(db,broker,rule,cache=None):
    load=lambda:run_account(db,broker,rule.account_id,"order_auto_pack_rules",{})
    data=load() if cache is None else cache.read(("native",rule.account_id),INTERVAL.total_seconds(),load)
    if not data["complete"]:
        return True
    for row in data["rows"]:
        if row.get("isEnabled") in (False,0,"0"):
            continue
        if row.get("isApplyAllShop") not in (False,0,"0") or not isinstance(row.get("shopIds"),list) or rule.store_id in map(str,row["shopIds"]):
            return True
    return False

def queue_rows(db,broker,rule,heartbeat):
    rows=[];total=None;page=1
    while True:
        heartbeat()
        data=run_account(db,broker,rule.account_id,"_automation_orders",{"platform":rule.platform,"tab":"waitProcess","page":page,"page_size":50})
        if type(data["total"]) is not int or data["total"]<0:
            raise BrokerError("Jumlah antrean tidak valid")
        if total is None:
            total=data["total"]
        if data["total"]!=total:
            raise BrokerError("Antrean berubah selama pemeriksaan")
        if (len(data["orders"])!=min(50,max(0,total-(page-1)*50))
                or data["complete"]!=(page*50>=total)):
            raise BrokerError("Halaman antrean tidak lengkap")
        rows.extend(data["orders"])
        if data["complete"]:
            return rows
        page+=1

def scan(db,broker,rule,cache=None,heartbeat=lambda:None,excluded=()):
    load=lambda:queue_rows(db,broker,rule,heartbeat)
    rows=load() if cache is None else cache.read(("queue",rule.account_id,rule.platform),INTERVAL.total_seconds(),load)
    found=[];seen=set()
    for row in rows:
        if not candidate(row,rule):
            continue
        order=row.get("platformOrderSn")
        if not isinstance(order,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}",order) or order in seen:
            raise BrokerError("Identitas pesanan ambigu")
        seen.add(order)
        if order in excluded:
            continue
        intent=db.get(OrderWriteIntent,(rule.account_id,rule.store_id,order))
        if intent is None or may_preview(db,intent):
            found.append(order)
    return found,True

def guard(db,target,actor_id,generation,row,info):
    from seller.order_actions import blocked
    rule=db.get(AutoOrderRule,(target.account_id,target.store_id),populate_existing=True)
    if not rule or not rule.enabled or rule.generation!=generation or rule.actor_id!=actor_id or not within_hours(rule):
        raise Denied("Aturan otomasi berubah atau di luar jam operasi")
    require_local_executor(rule)
    managing_actor(db,rule)
    if is_hidden(db,rule.account_id,rule.platform,rule.store_id):
        raise Denied("Toko disembunyikan")
    # A blank package field must not overwrite tracking/hold evidence in
    # orderInfo (or vice versa). Recheck the raw package at both write gates.
    if blocked(row,info) or any(has_blocking_evidence(source) for source in (row,info)) or not candidate({**info,**row},rule):
        raise Denied("Pesanan tidak memenuhi syarat otomasi")
    db.rollback()

def view(rule):
    return {"account_id":rule.account_id,"store_id":rule.store_id,"platform":rule.platform,"enabled":rule.enabled,
            "start_hour":rule.start_hour,"end_hour":rule.end_hour,"courier":rule.courier,
            "next_due_at":rule.next_due_at,"last_run_at":rule.last_run_at,"last_result":rule.last_result}

def run_one(db,broker,cache=None,heartbeat=lambda:None):
    from seller.order_actions import ArrangeOrder,execute
    from seller.real_login import LoginProblem
    from seller.shipping_contract import ShippingPendingError, ShippingRejectedError
    cache=cache if cache is not None else CycleReads()
    rule=db.scalar(select(AutoOrderRule).where(AutoOrderRule.enabled==True,AutoOrderRule.next_due_at<=now())
                   .order_by(AutoOrderRule.next_due_at).limit(1).with_for_update(skip_locked=True))
    if rule is None:
        db.rollback()
        return False
    key=(rule.account_id,rule.store_id);generation=rule.generation
    rule.next_due_at=now()+INTERVAL
    db.commit()
    result={"processed":0,"skipped":0,"uncertain":0,"state":"ok"}
    stage="account_access"
    try:
        actor=managing_actor(db,rule)
        if not within_hours(rule):
            result["state"]="outside_hours"
        else:
            stage="store_verification"
            verify_store(db,broker,rule,cache)
            stage="native_rule_check"
            if native_conflict(db,broker,rule,cache):
                result["state"]="native_rule_conflict"
            else:
                stage="order_scan"
                ledger=history(db,*key)
                excluded=set(ledger)
                ready_for_retry=set()
                for order,item in ledger.items():
                    if not due(item):
                        continue
                    heartbeat()
                    try:
                        state,reason=live_status(db,broker,rule,order,run_account)
                    except RateLimited:
                        raise
                    except (Denied,BrokerError):
                        event(db,rule,order,item["state"],"status_unavailable")
                        continue
                    if state=="ready":
                        if item["attempts"]>=MAX_ATTEMPTS or item["state"]=="review":
                            event(db,rule,order,"review","attempt_limit" if item["attempts"]>=MAX_ATTEMPTS else item["reason"])
                        elif item["state"]=="waiting_tracking":
                            event(db,rule,order,"review","tracking_unconfirmed")
                        else:
                            excluded.discard(order)
                            ready_for_retry.add(order)
                    else:
                        event(db,rule,order,state,reason)
                orders,complete=scan(db,broker,rule,cache,heartbeat,excluded)
                # A stale queue or busy intent must not trigger a fresh read every cycle.
                for order in ready_for_retry.difference(orders):
                    event(db,rule,order,"failed","queue_unavailable")
                result.update(eligible=len(orders),scan_complete=complete)
                for index,order in enumerate(orders):
                    heartbeat()
                    if index:
                        time.sleep(ORDER_PAUSE)
                    if native_conflict(db,broker,rule,cache):
                        result["state"]="native_rule_conflict"
                        break
                    target=ArrangeOrder(account_id=key[0],store_id=key[1],order_id=order,method="platform_default")
                    event(db,rule,order,"started")
                    try:
                        dry=execute(db,broker,actor,"arrange",target,channel="system",auto_generation=generation)
                        confirmed=target.model_copy(update={"dry_run":False,"confirm":True,"intent_token":dry["intent_token"]})
                        execute(db,broker,actor,"arrange",confirmed,channel="system",auto_generation=generation)
                        event(db,rule,order,"verified","confirmed")
                        result["processed"]+=1
                    except (RateLimited,LoginProblem) as exc:
                        event(db,rule,order,"failed","upstream_unavailable")
                        if isinstance(exc,LoginProblem) and exc.code!="rate_limited":
                            if db.get(OrderWriteIntent,(*key,order)):
                                result["uncertain"]+=1
                                break
                            result["skipped"]+=1
                            continue
                        if db.get(OrderWriteIntent,(*key,order)):
                            result["uncertain"]+=1
                        raise
                    except (Denied,BrokerError) as exc:
                        if isinstance(exc,ShippingPendingError):
                            event(db,rule,order,"waiting_tracking","tracking_pending")
                        else:
                            reason="rejected" if isinstance(exc,ShippingRejectedError) else "not_ready" if isinstance(exc,Denied) else "unconfirmed"
                            event(db,rule,order,"failed",reason)
                        if db.get(OrderWriteIntent,(*key,order)):
                            result["uncertain"]+=1
                            break
                        result["skipped"]+=1
    except (RateLimited,LoginProblem) as exc:
        if isinstance(exc,LoginProblem) and exc.code!="rate_limited":
            result.update(state="blocked",blocked_reason="upstream_unavailable")
        else:
            result.update(state="rate_limited",retry_after_seconds=exc.retry_after if isinstance(exc,RateLimited) else 3600)
            cache.clear()
    except ObjectDeletedError:
        db.rollback()
        return True
    except (Denied,BrokerError) as exc:
        result["state"]="blocked"
        result["blocked_reason"]=stage if isinstance(exc,Denied) else "upstream_unavailable"
    current=db.get(AutoOrderRule,key,populate_existing=True)
    if current and current.generation==generation:
        current.last_result=result
        current.last_run_at=now()
    db.commit()
    if result["state"]=="rate_limited":
        raise RateLimited(result["retry_after_seconds"])
    return True
