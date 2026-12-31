import hashlib
from types import SimpleNamespace
from unittest.mock import Mock, MagicMock

import pytest
from fastapi.testclient import TestClient
from seller import erp_read_contract as contract, erp_read_service as service
from seller.easyboss import Denied, RateLimited, BrokerError
from seller.models import EasyBossAccount, SyncDataset, VerifiedStoreDirectory, now
from seller.mcp_read import output

CREDENTIAL = "a"*64
HEADER = {"Authorization":"Bearer "+CREDENTIAL}

def scope():
    return contract.Scope("A",hashlib.sha256(CREDENTIAL.encode()).hexdigest(),(
        contract.Binding("shopee","S","10"),contract.Binding("tiktok","T","20"),
        contract.Binding("lazada","L","30")))

def store(p,s,n):
    return {"platform":p,"shopId":s,"platformShopId":n,"site":"ID","status":"normal",
            "authStatus":"valid","platformStatus":"normal","operational_status":"active"}

def cache(rows, **kw):
    return SimpleNamespace(snapshot=rows,row_count=len(rows),synced_at=now(),marketplace_synced_at=now(),
                           status="success",error_code=None,marketplace_error=None,**kw)

def setup():
    sc=scope()
    slots={}
    db=MagicMock()
    objects={(EasyBossAccount,"A"):SimpleNamespace(state="active",read_enabled=True,upstream_id="up")}
    for b in sc.shops:
        p,s,n=b.platform,b.easyboss_id,b.marketplace_id
        objects[VerifiedStoreDirectory,("A",p)]=SimpleNamespace(store_ids=[s])
        slots["stores:"+p]=cache([store(p,s,n)])
        slots["orders:"+p]=cache([{"platform":p,"shopId":s,"platformOrderSn":"O"+s,"opOrderPackageId":"P"+s,
                                   "order_status":"to_process","recipient":{"phone":"private"},"buyerMessage":"private"}])
        slots["products:"+p+":onsale"]=cache([{"platform":p,"shopId":s,"platformItemId":"I"+s,
            "title":"Product","status":"onsale","stock":0,"stock_source":"EasyBoss stock batch",
            "skus":[{"platformSkuId":"0","stock":0,"private":"x"}]}])
        slots["products:"+p+":offline"]=cache([])
    for k,v in slots.items():objects[SyncDataset,("A",k)]=v
    db.get.side_effect=lambda cls,key,**kw:objects.get((cls,key))
    db.scalars.return_value=[]
    return db,sc,slots,objects

def raw():
    info={"platform":"shopee","platformOrderSn":"O","shopId":"S","opOrderId":"E","currency":"IDR",
          "itemQuantity":"2","isCod":"0","platformOrderStatus":"READY_TO_SHIP",
          "gmtOrderStart":"2026-12-27 10:00:00","orderAmount":"200","payAmount":"180",
          "productAmount":"200","buyerUsername":"private"}
    item={"platform":"shopee","shopId":"S","opOrderId":"E","opOrderPackageId":"P","opOrderItemId":"X",
          "platformItemId":"9999999999999999999","platformSkuId":"0","quantity":"2","itemQuantity":"2",
          "discountedPrice":"100","discountedAmount":200,"title":"Product"}
    row={"platform":"shopee","platformOrderSn":"O","platformShopId":"10","shopId":"S","opOrderId":"E",
         "opOrderPackageId":"P","isSplit":0,"itemQuantity":"2","items":{"X":item},"orderInfo":info,
         "consigneeInfo":{"phone":"private"}}
    return {"result":"success","total":1,"packageList":[row]}

def test_contract_primitive_validation():
    assert contract.identity(123)=="123"
    assert contract.qty("0")==0
    assert contract.timestamp("2026-12-27 10:00:00")=="2026-12-27T02:00:00+00:00"
    assert contract.timestamp("bad") is None and contract.timestamp(None) is None
    for v in (None,True,"","a b","x"*129):
        with pytest.raises(contract.ContractError):contract.identity(v)
    for v in (None,True,"NaN","Infinity",-1,"x",10**19):
        assert contract.amount(v) is None
    for v in (None,-1,"0.5",1000001):
        with pytest.raises(contract.ContractError):contract.qty(v)
    with pytest.raises(contract.ContractError):contract.Binding("unknown","S","10")
    with pytest.raises(contract.ContractError):contract.Binding("shopee",1,"10")
    with pytest.raises(contract.ContractError):contract.Scope("A","bad",scope().shops)
    with pytest.raises(contract.ContractError):contract.Scope("A","a"*64,(scope().shops[0],)*2)
    with pytest.raises(contract.ContractError):contract.Scope("A","a"*64,())
    scope().authenticate(HEADER["Authorization"])
    for v in (None,"Bearer invalid","Bearer "+"b"*64):
        with pytest.raises(Denied):scope().authenticate(v)
    with pytest.raises(Denied):scope().binding("shopee","foreign")

def test_store_projection_preserves_native_id_strings():
    r=output("stores",{"total":1,"shopList":[store("shopee",123,9999999999999999999)]},None,[])
    assert r["stores"][0]["shopId"]=="123"
    assert r["stores"][0]["platformShopId"]=="9999999999999999999"

def test_export_no_raw_payloads_and_retains_freshness():
    db,sc,slots,_=setup()
    slots["orders:lazada"].status="failed"
    slots["orders:lazada"].marketplace_error="marketplace_unverified"
    slots["products:shopee:onsale"].snapshot[0]["stock_source"]="unverified"
    slots["products:shopee:onsale"].marketplace_error="marketplace_stock_unverified"
    slots["stores:tiktok"].snapshot[0]["operational_status"]="inactive"
    r=contract.export_snapshot(db,sc,Mock(side_effect=AssertionError))
    assert r["writes_enabled"] is False and len(r["seller_orders"])==3 and len(r["seller_products"])==3
    assert r["datasets"]["orders:lazada"]["marketplace_verified"] is False
    assert r["datasets"]["orders:shopee"]["marketplace_verified"] is True
    assert r["datasets"]["products:shopee:onsale"]["marketplace_verified"] is True
    assert "private" not in str(r)
    assert r["seller_orders"][0]["paymentMethod"] is None
    row = slots["orders:shopee"].snapshot[0]
    row.update(paymentMethod="Bank Transfer", city="Bandung", fullAddress="private", phone="private")
    projected = contract.project_list(row, "shopee", sc)
    assert projected["paymentMethod"] == "Bank Transfer" and projected["city"] == "Bandung"
    assert "private" not in str(projected)
    row.update(paymentMethod="x"*129, city={"address": "private"})
    projected = contract.project_list(row, "shopee", sc)
    assert projected["paymentMethod"] is None and projected["city"] is None
    assert r["seller_products"][0]["stock"] is None and r["seller_products"][0]["skus"][0]["stock"] is None
    assert [x["active"] for x in r["easyboss_shops"]]==[True,False,True]
    assert r["seller_catalog_shops"]==["lazada:L","shopee:S"]
    assert contract.iso(None) is None

@pytest.mark.parametrize("buyer,expected", [
    ("o***","o***"), ("buyer-private","b***"), (None,None),
    ("",None), ("***",None), ({"name":"private"},None),
])
def test_erp_contract_buyer_display_is_masked_for_all_platforms(buyer, expected):
    db, sc, slots, _ = setup()
    for p in contract.PLATFORMS:
        slots["orders:"+p].snapshot[0].update(buyerDisplay=buyer, buyerUsername="raw-private",
                                              trackingNo="TRACK", seller_printed_at="untrusted")
    data = contract.export_snapshot(db, sc, Mock())
    assert all(r["buyerDisplay"] == expected and r["trackingNo"] == "TRACK"
               and r["seller_printed_at"] is None for r in data["seller_orders"])
    assert "raw-private" not in str(data) and "buyer-private" not in str(data) and "untrusted" not in str(data)


def test_erp_snapshot_exports_authoritative_print_receipts_for_all_platforms_and_queue():
    from datetime import datetime, timezone
    db, sc, slots, objects = setup()
    stamp = datetime(2026, 12, 28, 9, tzinfo=timezone.utc)
    db.execute.return_value = [(s, "O"+s, "P"+s, stamp) for s in ("S","T","L")]
    for p in contract.PLATFORMS:
        row = slots["orders:"+p].snapshot[0]
        row.update(buyerDisplay="c***", gmtPrintWaybill="2026-12-28 16:00:00")
        objects[SyncDataset, ("A", f"orders:{p}:submitPlatform")] = cache([row])
    data = contract.export_snapshot(db, sc, Mock())
    rows = data["seller_orders"] + [r for p in contract.PLATFORMS for r in data["submit_platform_queues"][p]]
    assert len(rows) == 6
    assert all(r["seller_printed_at"] == stamp.isoformat() and r["label_printed_at"] == stamp.isoformat()
               and r["buyerDisplay"] == "c***" for r in rows)


def test_live_directory_fallback():
    db,sc,slots,_=setup()
    del slots["stores:shopee"].snapshot[0]["platformShopId"]
    read=Mock(return_value={"complete":True,"total":1,"stores":[store("shopee","S","10")]})
    assert contract.export_snapshot(db,sc,read)["easyboss_shops"][0]["marketplace_id"]=="10"
    read.assert_called_once_with("shopee")
    read.return_value["complete"]=False
    with pytest.raises(contract.ContractError,match="incomplete_store_directory"):
        contract.export_snapshot(db,sc,read)

@pytest.mark.parametrize("case,exc,reason",[
    ("account",Denied,"service_account_unavailable"),
    ("slot",contract.ContractError,"snapshot_unavailable"),
    ("row",contract.ContractError,"invalid_snapshot"),
    ("directory",contract.ContractError,"directory_scope_changed"),
    ("store_ids",contract.ContractError,"directory_scope_changed"),
    ("native_id",contract.ContractError,"store_identity_mismatch"),
    ("wrong_platform",contract.ContractError,"snapshot_identity_mismatch"),
    ("outside_scope",Denied,"store_outside_service_scope"),
    ("status",contract.ContractError,"invalid_product_status"),
    ("sku",contract.ContractError,"invalid_product_skus"),
    ("tab",contract.ContractError,"product_tab_mismatch"),
    ("package",contract.ContractError,"duplicate_package"),
    ("product",contract.ContractError,"duplicate_product"),
    ("size",contract.ContractError,"snapshot_export_limit"),
])
def test_export_fail_closed(case,exc,reason,monkeypatch):
    db,sc,slots,obj=setup()
    if case=="account":obj[EasyBossAccount,"A"].read_enabled=False
    elif case=="slot":slots["orders:shopee"].row_count=2
    elif case=="row":slots["orders:shopee"].snapshot[0]=None
    elif case=="directory":obj.pop((VerifiedStoreDirectory,("A","shopee")))
    elif case=="store_ids":slots["stores:shopee"].snapshot[0]["shopId"]="foreign"
    elif case=="native_id":slots["stores:shopee"].snapshot[0]["platformShopId"]="99"
    elif case=="wrong_platform":slots["orders:shopee"].snapshot[0]["platform"]="lazada"
    elif case=="outside_scope":slots["orders:shopee"].snapshot[0]["shopId"]="foreign"
    elif case=="status":slots["products:shopee:onsale"].snapshot[0]["status"]="bad"
    elif case=="sku":slots["products:shopee:onsale"].snapshot[0]["skus"]=[None]
    elif case=="tab":slots["products:shopee:onsale"].snapshot[0]["status"]="forsale"
    elif case=="package":
        sl=slots["orders:shopee"];sl.snapshot*=2;sl.row_count=2
    elif case=="product":
        sl=slots["products:shopee:onsale"];sl.snapshot*=2;sl.row_count=2
    elif case=="size":monkeypatch.setattr(contract,"MAX_EXPORT",1)
    with pytest.raises(exc,match=reason):contract.export_snapshot(db,sc,Mock())

def test_detail_preserves_exact_line_ids_and_no_private_data(monkeypatch):
    result=raw()
    call=Mock(return_value=result)
    monkeypatch.setattr(contract,"xhr",call)
    r=contract.read_detail(None,[],scope().shops[0],"O")
    assert r["complete_single_package"] and not r["importable"] and r["review_required"]
    assert r["items"][0]["item_id"]=="9999999999999999999" and r["items"][0]["quantity"]==2
    assert r["items"][0]["discounted_line_amount"]=="200" and r["provider_pay_amount"]=="180"
    assert r["ordered_at"]=="2026-12-27T02:00:00+00:00" and "private" not in str(r)
    call.assert_called_once_with(None,[],"search","O")

@pytest.mark.parametrize("case,reason",[
    ("split","order_identity_or_split"),("store","order_identity_or_split"),
    ("empty","incomplete_order_lines"),("bad_line","invalid_order_line"),
    ("quantity","order_line_identity_or_quantity"),("foreign_line","order_line_identity_or_quantity"),
    ("amount","incomplete_order_line_amount"),("count","incomplete_order_quantity"),
    ("cod","unknown_cod"),("time","unknown_order_timestamp"),
])
def test_detail_fail_closed(case,reason):
    r=raw();row=r["packageList"][0];info=row["orderInfo"];line=row["items"]["X"]
    if case=="split":row["isSplit"]=1
    elif case=="store":row["platformShopId"]="99"
    elif case=="empty":row["items"]={}
    elif case=="bad_line":row["items"]["X"]=None
    elif case=="quantity":line["itemQuantity"]="1"
    elif case=="foreign_line":line["shopId"]="foreign"
    elif case=="amount":line["discountedAmount"]=None
    elif case=="count":row["itemQuantity"]="3"
    elif case=="cod":info["isCod"]="unknown"
    elif case=="time":info["gmtOrderStart"]="bad"
    with pytest.raises(contract.ContractError,match=reason):contract.detail_projection(r,scope().shops[0],"O")

def test_http_auth_scope_and_errors(monkeypatch):
    db,sc,slots,obj=setup()
    monkeypatch.setattr(service,"Session",lambda engine:db)
    db.__enter__.return_value=db
    client=TestClient(service.create_app(None,None,sc))
    assert client.get("/v1/snapshot").status_code==401
    assert client.post("/v1/snapshot",headers=HEADER).status_code==405
    res=client.get("/v1/snapshot",headers=HEADER)
    assert res.status_code==200 and res.headers["cache-control"]=="no-store"
    query="/v1/order-detail?platform=shopee&store_id=S&order_number=O"
    assert client.get(query).status_code==401
    assert client.get(query.replace("store_id=S","store_id=foreign"),headers=HEADER).status_code==403
    run=Mock(return_value={"contract":"seller-erp-order-detail-v1"})
    monkeypatch.setattr(service,"run_account",run)
    assert client.get(query,headers=HEADER).status_code==200
    run.assert_called_once_with(db,None,"A","_erp_order_detail",{"platform":"shopee","store_id":"S","marketplace_shop_id":"10","order_number":"O"})
    run.side_effect=RateLimited(120)
    assert client.get(query,headers=HEADER).status_code==429
    run.side_effect=BrokerError("private upstream")
    assert client.get(query,headers=HEADER).json()=={"detail":"source_unavailable_or_unverified"}
    obj[VerifiedStoreDirectory,("A","shopee")].store_ids=[]
    assert client.get(query,headers=HEADER).status_code==403
    obj[VerifiedStoreDirectory,("A","shopee")].store_ids=["S"]
    slots["orders:shopee"].row_count=-1
    assert client.get("/v1/snapshot",headers=HEADER).status_code==503

def test_internal_read_dispatch(monkeypatch):
    from seller import mcp_read
    db,sc,_,_=setup()
    target={"platform":"shopee","store_id":"S","marketplace_shop_id":"10","order_number":"O"}
    stub=Mock(return_value={"ok":True})
    monkeypatch.setattr(contract,"read_detail",stub)
    assert mcp_read._read_verified(db,None,SimpleNamespace(id="A"),None,[],"_erp_order_detail",target)=={"ok":True}
    from seller import store_directory
    monkeypatch.setattr(store_directory,"policy",lambda *a:SimpleNamespace(missing=lambda *a:True))
    with pytest.raises(Denied):mcp_read._read_verified(db,None,SimpleNamespace(id="A"),None,[],"_erp_order_detail",target)
    with pytest.raises(Denied):mcp_read.run_account(db,None,"A","_erp_order_detail",{})
    with pytest.raises(AttributeError):mcp_read.run_account(db,None,"A","_erp_order_detail",target)


def test_submit_platform_queue_and_verified_income_projection():
    db, sc, slots, objects = setup()
    row = slots["orders:shopee"].snapshot[0]
    row.update(shopeeNetIncome="25000", shopeeIncomeSettled=False)
    key = (SyncDataset, ("A", "orders:shopee:submitPlatform"))
    objects[key] = cache([row])
    data = contract.export_snapshot(db, sc, Mock())
    assert data["seller_orders"][0]["shopeeNetIncome"] == "25000"
    assert data["seller_orders"][0]["shopeeIncomeSettled"] is False
    assert data["submit_platform_queues"]["shopee"][0]["platformOrderSn"] == "OS"
    assert data["submit_platform_queues"]["tiktok"] is None
    for changes in ({"status":"failed"}, {"error_code":"rate_limited"}, {"marketplace_error":"unverified"}):
        objects[key] = cache([row])
        for name, value in changes.items():
            setattr(objects[key], name, value)
        # Seller retains the last complete snapshot during refresh/backoff.
        assert len(contract.export_snapshot(db, sc, Mock())["submit_platform_queues"]["shopee"]) == 1
    objects[key] = cache([row, row])
    assert contract.export_snapshot(db, sc, Mock())["submit_platform_queues"]["shopee"] is None
    objects[key] = cache([{**row, "opOrderPackageId": "invalid id"}])
    assert contract.export_snapshot(db, sc, Mock())["submit_platform_queues"]["shopee"] is None
    objects[key] = cache([])
    assert contract.export_snapshot(db, sc, Mock())["submit_platform_queues"]["shopee"] == []


def test_active_badges_follow_seller_lifecycle_and_newer_queue():
    from datetime import timedelta
    db, sc, slots, objects = setup()
    old = slots["orders:shopee"]
    old.snapshot[0].update(order_status="to_process", gmtOrderStart="2026-11-01 10:00:00")
    newer = {**old.snapshot[0], "order_status": "to_ship", "gmtPrintWaybill": "2026-12-30 12:00:00"}
    wait = cache([newer])
    wait.synced_at = old.synced_at + timedelta(minutes=1)
    objects[SyncDataset, ("A", "orders:shopee:waitProcess")] = wait
    objects[SyncDataset, ("A", "orders:shopee:submitPlatform")] = cache([])
    slots["orders:lazada"].snapshot[0].update(order_status="shipping", order_phase="delivered")
    data = contract.export_snapshot(db, sc, Mock())
    badges = data["seller_active_badges"]
    assert badges["shopee"]["lifecycle"][0]["status"] == "to_ship"
    assert badges["shopee"]["submit"] == []
    assert badges["tiktok"]["submit"] is None
    assert badges["lazada"]["lifecycle"][0]["status"] == "shipping"
    assert "private" not in str(badges)
    row = next(r for r in data["seller_orders"] if r["platform"] == "shopee")
    assert row["label_printed_at"] == "2026-12-30T04:00:00+00:00"


def test_active_badges_verified_empty_marketplace(monkeypatch):
    from seller import sync_engine
    db, sc, slots, _ = setup()
    sc = contract.Scope(sc.account_id, sc.token_sha256, (sc.shops[0],))
    stamp = now()
    monkeypatch.setattr(sync_engine, "empty_store_stamp", lambda *_: stamp)
    badge, submit, merged = contract.seller_order_badges(db, sc, "tiktok", None)
    assert badge == {"lifecycle": [], "submit": []}
    assert submit == merged == []



def test_visual_parity_only_exports_verified_store_name_and_existing_tiktok_mask():
    db, sc, slots, _ = setup()
    slots["stores:tiktok"].snapshot[0].update(shopDisplay="   Official  Store ", shopName="Fallback")
    slots["stores:shopee"].snapshot[0].update(shopDisplay="bad@example.invalid", platformShopName="Shopee Store")
    row = slots["orders:tiktok"].snapshot[0]
    row.update(buyerDisplay="a***na***b", buyerUsername="raw-private")
    data = contract.export_snapshot(db, sc, Mock())
    assert data["seller_shop_names"] == {"tiktok:T":"Official Store", "shopee:S":"Shopee Store"}
    assert next(r for r in data["seller_orders"] if r["platform"]=="tiktok")["buyerDisplay"]=="a***na***b"
    assert "raw-private" not in str(data)
    for value in ("a***123456", "a***@example.invalid", "aRawName"):
        row["buyerDisplay"] = value
        assert contract.project_list(row,"tiktok",sc)["buyerDisplay"]=="a***"
