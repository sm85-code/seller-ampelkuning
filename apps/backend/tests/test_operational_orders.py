import pytest
from seller import operational_orders as op
from seller.easyboss import BrokerError
from test_dashboard import dashboard,get
from test_mcp import mcp_env
from test_foundation import db

def package(i,shop="A",status="READY_TO_SHIP",booked=False,hold=False):
    item={"shopId":shop,"opOrderPackageId":str(i),"isSplit":0,"appPackageOperateStatus":"wait_audit",
          "orderInfo":{"platform":"shopee","platformOrderSn":f"ORDER-{i}","platformOrderStatus":status,"gmtOrderStart":f"2026-12-{i%24+1:02d} 08:00:00"}}
    if booked:
        item.update(platformPackageStatus="LOGISTICS_REQUEST_CREATED",logisticsNo=f"RESI-{i}")
    if hold:
        item["isOnHoldOrder"]=True
    return item

def test_displaced_shopee_orders(dashboard):
    env,session=dashboard
    moved=[package(i,"A" if i<=3 else "OTHER","PROCESSED",True) for i in range(1,7)]
    arranged=package(7,"A","PROCESSED",True)
    arranged["appPackageOperateStatus"]="wait_ship"
    moved[0]["gmtLastDelivery"]="2026-12-24 09:00:00"
    moved[1]["gmtLastDelivery"]="2026-12-25 09:00:00"
    env.mode["active_queues"]={"waitProcess":moved,"waitShip":[arranged],"submitPlatform":[arranged]}
    c=session("admin")
    query=dict(platform="shopee",prefer_snapshot=True)
    pending=get(c,"orders",tab="waitProcess",**query).json()
    assert pending["orders"]==[] and pending["total"]==0 and pending["complete"]
    ready=get(c,"orders",tab="waitShip",page_size=3,**query).json()
    assert ready["total"]==7 and ready["status_counts"]=={"to_process":0,"to_ship":7}
    assert ready["next_page"]==2 and not ready["complete"]
    assert [r["platformOrderSn"] for r in ready["orders"][:2]]==["ORDER-7","ORDER-6"]
    pages=[ready]+[get(c,"orders",tab="waitShip",page_size=3,page=i,**query).json() for i in (2,3)]
    items=[row for page in pages for row in page["orders"]]
    assert {row["platformOrderSn"] for row in items}=={f"ORDER-{i}" for i in range(1,8)}
    assert items==sorted(items,key=op.newest_order_key,reverse=True)
    assert len(items)==7 and all(row["order_phase"]=="awaiting_collection" and row["labelAvailable"] for row in items)
    assert pages[-1]["complete"] and pages[-1]["next_page"] is None
    assert get(c,"order-counts",platform="shopee",tab="waitProcess").json()["count"]==0
    assert get(c,"order-counts",platform="shopee",tab="waitShip").json()["count"]==7
    assert get(c,"order-counts",platform="shopee",tab="waitShip",store_id="A").json()["count"]==4
    assert get(session("staff"),"orders",platform="shopee",tab="waitShip").json()["total"]==4
    assert get(session("staff"),"order-counts",platform="shopee",tab="waitShip").json()["count"]==4
    assert get(session("staff"),"orders",platform="shopee",tab="waitShip",store_id="OTHER").status_code==403
    assert get(c,"orders",platform="shopee",tab="waitShip",page=0).status_code==403
    assert get(c,"overview").json()["platforms"][0]["orders_to_process"]==0
    # Real pending rows beyond the first source page must not vanish when moving booked rows.
    env.mode["active_queues"]["waitProcess"]+= [package(i) for i in range(10,61)]
    env.mode["active_queues"]["waitShip"]+=[package(100,hold=True),package(101,status="CANCELLED"),package(102)]
    pending=get(c,"orders",platform="shopee",tab="waitProcess",page_size=20,page=3).json()
    assert pending["total"]==52 and len(pending["orders"])==12 and pending["complete"]
    assert all(x["order_status"]=="to_process" and x["order_phase"]!="hold" for x in pending["orders"])
    assert pending["status_counts"]=={"to_process":52,"to_ship":7}
    assert not any("arrangeOpOrderPackages" in path for _,_,path,_ in env.seen)
    env.mode["error"]="redirect"
    assert get(c,"orders",platform="shopee",tab="waitProcess").status_code==503
    env.mode["error"]="identity"
    assert get(c,"order-counts",platform="shopee",tab="waitShip").status_code==403

def projected(i,**kw):
    return dict(dict(platform="shopee",shopId="A",opOrderPackageId=str(i),platformOrderSn=str(i),order_status="to_process"),**kw)
def response(rows,total=None,complete=True,next_page=None):
    return {"orders":rows,"total":len(rows) if total is None else total,"complete":complete,"next_page":next_page}
@pytest.mark.parametrize("bad",[
    {"orders":None,"total":0},response([],total=-1),response([projected(i) for i in range(51)]),
    response([projected(1,platform="tiktok")]),response([projected(1,shopId=None)]),response([projected(1,opOrderPackageId=None)]),
    response([None]),response([projected(1),projected(1)]),response([],total=1),
    response([],total=1,complete=False,next_page=2),
    response([projected(1)],total=2,complete=False,next_page=3),
])
def test_invalid_source(bad):
    with pytest.raises(BrokerError):
        op.collect_shopee_active(lambda _:bad)

def test_source_changes_and_limit(monkeypatch):
    with pytest.raises(BrokerError,match="berubah"):
        op.collect_shopee_active(lambda q:response([projected(q["page"])],total=q["page"]+1,complete=False,next_page=q["page"]+1))
    with pytest.raises(BrokerError,match="Status paket"):
        op.collect_shopee_active(lambda q:response([projected(1,order_status="to_process" if q["tab"]=="waitProcess" else "to_ship")]))
    monkeypatch.setattr(op,"MAX_PAGES",1)
    with pytest.raises(BrokerError,match="batas"):
        op.collect_shopee_active(lambda q:response([projected(1)],total=2,complete=False,next_page=2))

def test_order_period_filter(dashboard, monkeypatch):
    from datetime import date, datetime, timedelta
    from seller import order_period as period, dashboard as view
    from seller.easyboss import Denied
    _, session = dashboard
    c = session("admin")
    today = datetime.now(period.WIB).date()
    assert period.period_range("all", None, None) is None
    for key, start in (("today",today),("last7",today-timedelta(days=6)),("last30",today-timedelta(days=29)),("month",today.replace(day=1))):
        assert period.period_range(key,None,None,today=today)==(start,today)
    dates = dict(date_from="2026-12-24",date_to="2026-12-24")
    examples = [package(i,shop, "PROCESSED",True) for i,shop in ((1,"A"),(2,"A"),(3,"A"),(4,"A"),(5,"OTHER"),(6,"A"))]
    for row,stamp in zip(examples,("2026-12-24 00:59:59","2026-12-24 01:00:00","2026-12-25 00:59:59","2026-12-25 01:00:00","2026-12-24 12:00:00","2026-12-24 11:00:00")):
        row["orderInfo"]["gmtOrderStart"]=stamp
    examples[-1]["orderInfo"]["platform"]="tiktok"
    state={"bad":None}
    seen=[]
    def upstream(broker,cookies,method,path,fields):
        assert method=="POST" and path=="/api/order/package/searchOrderPackageList"
        seen.append(fields)
        if state["bad"]=="result":return {"result":"fail"}
        if fields["appPackageTab"] in ("waitShip","submitPlatform"): rows=[]
        else:
            rows=[r for r in examples if (not fields["platform"] or r["orderInfo"]["platform"]==fields["platform"])
                  and ("shopIds" not in fields or r["shopId"] in fields["shopIds"])
                  and fields["gmtOrderStartFrom"]<=r["orderInfo"]["gmtOrderStart"]<=fields["gmtOrderStartTo"]]
        rows=sorted(rows,key=lambda r:r["orderInfo"]["gmtOrderStart"],reverse=True)
        total=len(rows)
        page,size=fields["page"],fields["pageSize"]
        batch=rows[(page-1)*size:page*size]
        if state["bad"]=="pagination":total+=30
        if state["bad"]=="scope" and batch:batch=[{**r,"shopId":"OUTSIDE"} for r in batch]
        if state["bad"] in ("date","range"):
            batch=[{**rows[0],"orderInfo":{**rows[0]["orderInfo"],"gmtOrderStart":None if state["bad"]=="date" else "2026-12-26 01:00:00"}}]
            total=1
        return {"result":"success","packageList":batch,"total":total}
    monkeypatch.setattr(period,"request_json",upstream)
    q=dict(platform="shopee",**dates)
    r=get(c,"orders",page_size=1,**q)
    assert r.status_code==200
    assert r.json()["total"]==3 and r.json()["next_page"]==2 and r.json()["source"]=="period_live"
    assert r.json()["orders"][0]["platformOrderSn"]=="ORDER-3"
    assert seen[-1]["gmtOrderStartFrom"]=="2026-12-24 01:00:00" and seen[-1]["gmtOrderStartTo"]=="2026-12-25 00:59:59"
    assert get(c,"orders",page=2,page_size=1,**q).json()["orders"][0]["platformOrderSn"]=="ORDER-5"
    assert get(c,"orders",platform="",**dates).json()["total"]==4
    assert get(c,"orders",platform="tiktok",**dates).json()["total"]==1
    assert get(c,"orders",platform="lazada",**dates).json()["total"]==0
    assert get(c,"orders",tab="finished",**q).json()["total"]==3
    assert get(c,"order-counts",platform="shopee",tab="finished",**dates).json()["count"]==3
    assert get(c,"order-counts",platform="shopee",tab="waitShip",**dates).json()["status_counts"]=={"to_process":0,"to_ship":3}
    assert get(c,"orders",tab="waitProcess",**q).json()["total"]==0
    scoped=get(session("staff"),"orders",**q).json()
    assert scoped["total"]==2 and scoped["scoped_total"] and seen[-1]["shopIds"]==["A"]
    assert get(session("staff"),"orders",store_id="OTHER",**q).status_code==403
    assert get(c,"orders",period="last7",**q).status_code==422
    assert get(c,"orders",period="custom",date_from="2026-12-25",date_to="2026-12-24").status_code==422
    assert get(c,"orders",date_from="2026-12-25").status_code==422
    assert get(c,"orders",date_from="9999-12-31",date_to="9999-12-31").status_code==422
    assert get(c,"orders",page=0,**q).status_code==403
    assert get(c,"orders",period="today").json()["date_to"]==today.isoformat()
    for problem in ("result","pagination","date","range"):
        state["bad"]=problem
        assert get(c,"orders",**q).status_code==503
    state["bad"]="scope"
    assert get(c,"orders",store_id="A",**q).status_code==503
    state["bad"]=None
    original_scope=view.scope_for
    calls=[]
    def changed_scope(*args,**kwargs):
        value=original_scope(*args,**kwargs)
        calls.append(value)
        return value if len(calls)==1 else ["A"]
    with monkeypatch.context() as m:
        m.setattr(view,"scope_for",changed_scope)
        assert get(c,"orders",**q).status_code==403

def test_total_value_before_pagination(dashboard,monkeypatch):
    from datetime import timedelta
    from decimal import Decimal
    from sqlalchemy.orm import Session as DB
    from seller.models import SyncDataset, now
    from seller import order_totals as totals
    from seller import dashboard as dash
    env,session=dashboard
    c=session("admin")
    def no_live(db,broker,aid,key,args):
        assert key=="_dashboard_order_number" and args["order_number"]=="NOT-FOUND"
        return {"all":[],"submitPlatform":[]}
    monkeypatch.setattr(dash,"run_account",no_live)
    q={"include_total_value":True,"page_size":20}
    cold=get(c,"orders",**q).json()
    assert cold["total"] is None and cold["total_order_amount"] is None and cold["refresh_pending"]
    with DB(env.db) as d:
        for platform,n in (("shopee",55),("tiktok",3),("lazada",2)):
            slot=d.get(SyncDataset,("A","orders:"+platform))
            assert slot.status=="queued"
            rows=[]
            for i in range(n):
                row={"platform":platform,"shopId":"A" if i%2==0 else "OTHER",
                     "opOrderPackageId":str(i+1),"platformOrderSn":f"ORDER-{i+1}","orderAmount":str(1000+i),"currency":"IDR",
                     "gmtOrderStart":"2026-12-24 12:00:00","order_status":"to_ship","order_phase":"awaiting_collection",
                     "appPackageOperateStatus":"wait_ship"}
                if platform=="shopee":
                    row.update(order_status="to_process",platformOrderStatus="PROCESSED",
                               platformPackageStatus="LOGISTICS_REQUEST_CREATED",logisticsNo="RESI")
                rows.append(row)
            slot.snapshot=rows
            slot.row_count=n
            slot.status="success"
            slot.synced_at=now()-timedelta(minutes=20)
            slot.requested_at=slot.synced_at
            slot.due_at=now()+timedelta(minutes=10)
        d.commit()
    first=get(c,"orders",**q).json()
    second=get(c,"orders",page=2,**q).json()
    assert first["total"]==60 and len(first["orders"])==20
    assert first["stale"] and first["refresh_pending"] and first["source"]=="snapshot"
    assert first["status_counts"]=={"to_process":0,"to_ship":60,"shipping":0,"submit_platform":None}
    assert first["total_order_amount"]==second["total_order_amount"]==str(sum(1000+i for n in (55,3,2) for i in range(n)))
    parts=[get(c,"orders",platform=p,**q).json() for p in ("shopee","tiktok","lazada")]
    assert sum(Decimal(x["total_order_amount"]) for x in parts)==Decimal(first["total_order_amount"])
    dates={"period":"custom","date_from":"2026-12-24","date_to":"2026-12-24"}
    search=get(c,"orders",order_number="ORDER-1",store_id="A",**dates,**q).json()
    assert search["total"]==3 and search["total_order_amount"]=="3000"
    assert get(c,"order-counts",platform="shopee",order_number="ORDER-1",store_id="A",**dates).json()["count"]==1
    scoped=get(session("staff"),"orders",**q).json()
    assert scoped["scoped_total"] and scoped["total"]==31 and all(row["shopId"]=="A" for row in scoped["orders"])
    # Deliberately interleave source rows and conflicting deadlines, then
    # verify both pages globally rather than a page per marketplace.
    with DB(env.db) as d:
        for platform,stamp in (("shopee","2026-12-21 12:00:00"),("tiktok","2026-12-25 12:00:00"),("lazada","2026-12-23 12:00:00")):
            slot=d.get(SyncDataset,("A","orders:"+platform))
            records=[dict(row) for row in slot.snapshot]
            records[0]["gmtOrderStart"]=stamp
            records[0]["gmtLastDelivery"]="2026-12-20 10:00:00"
            slot.snapshot=list(reversed(records))
        d.commit()
    combined=get(c,"orders",tab="waitShip",**q).json()
    assert combined["per_marketplace_page"] is False and len(combined["orders"])==20
    assert combined["orders"][0]["platform"]=="tiktok"
    pages=[combined]+[get(c,"orders",tab="waitShip",page=i,**q).json() for i in (2,3)]
    ordered=[row for p in pages for row in p["orders"]]
    assert len(ordered)==60 and ordered[-1]["gmtOrderStart"]=="2026-12-21 12:00:00"
    assert ordered==sorted(ordered,key=op.newest_order_key,reverse=True)
    for platform in ("shopee","tiktok","lazada",""):
        for tab in ("all","waitProcess","waitShip","waitReceiverConfirm","finished","closed"):
            result=get(c,"orders",platform=platform,tab=tab,**q).json()
            assert result["orders"]==sorted(result["orders"],key=op.newest_order_key,reverse=True)
    active=get(c,"orders",platform="shopee",tab="waitShip",**q).json()
    assert active["total"]==55 and active["status_counts"]=={"to_process":0,"to_ship":55,"shipping":0,"submit_platform":None}
    assert get(c,"orders",platform="shopee",tab="waitProcess",**q).json()["total_order_amount"]=="0"
    assert get(c,"orders",platform="shopee",order_number="not found",**q).status_code==403
    assert get(c,"orders",platform="shopee",order_number="NOT-FOUND",**q).json()["total_order_amount"]=="0"
    assert totals.amount([{"orderAmount":None},{"orderAmount":"12","currency":"USD"},{"orderAmount":"12.50","currency":"IDR"}])=={"total_order_amount":None,"amount_missing_count":2}
    assert get(c,"orders",platform="shopee",tab="submitPlatform",**q).json()["total"] is None
    with DB(env.db) as d:
        slot=d.get(SyncDataset,("A","orders:shopee:submitPlatform"))
        slot.snapshot=[];slot.row_count=0;slot.synced_at=now();slot.status="success"
        source=d.get(SyncDataset,("A","orders:shopee"))
        source.status="success";source.synced_at=now();source.requested_at=now()-timedelta(minutes=1)
        d.commit()
    assert get(c,"orders",platform="shopee",tab="submitPlatform",**q).json()["total"]==0
    with DB(env.db) as d:
        source=d.get(SyncDataset,("A","orders:shopee"))
        slot=d.get(SyncDataset,("A","orders:shopee:waitProcess"))
        slot.snapshot=[{**source.snapshot[0],"opOrderPackageId":"NEW","platformOrderSn":"NEW","gmtOrderStart":"2026-12-25 14:00:00"}]
        slot.row_count=1;slot.synced_at=source.synced_at+timedelta(seconds=1);slot.status="success"
        d.commit()
    merged=get(c,"orders",platform="shopee",**q).json()
    assert merged["total"]==56 and merged["orders"][0]["platformOrderSn"]=="NEW"
    # Print history filtering must operate before global pagination and respect
    # the same account/store/package identity as the print badge.
    from seller.models import OrderLabelPrint
    with DB(env.db) as d:
        source=d.get(SyncDataset,("A","orders:shopee"))
        records=[dict(row) for row in source.snapshot]
        for row in records:
            if row["platformOrderSn"]=="ORDER-1":
                row["gmtPrintWaybill"]="2026-12-24 13:00:00"
        source.snapshot=records
        d.add(OrderLabelPrint(account_id="A",store_id="OTHER",order_id="ORDER-2",
                              package_id="2",printed_at=now()))
        d.commit()
    printed=get(c,"orders",platform="shopee",print_status="printed",**q).json()
    assert printed["total"]==2 and {row["platformOrderSn"] for row in printed["orders"]}=={"ORDER-1","ORDER-2"}
    assert all(row["label_printed_at"] for row in printed["orders"])
    unprinted=[get(c,"orders",platform="shopee",print_status="unprinted",page=i,**q).json() for i in (1,2,3)]
    assert all(result["total"]==54 for result in unprinted)
    assert sum(len(result["orders"]) for result in unprinted)==54
    assert all(row["label_printed_at"] is None for result in unprinted for row in result["orders"])
    assert unprinted[0]["status_counts"]["to_ship"]==54
    scoped_prints=get(session("staff"),"orders",platform="shopee",print_status="printed",**q).json()
    assert scoped_prints["total"]==1 and scoped_prints["orders"][0]["platformOrderSn"]=="ORDER-1"
    assert get(c,"order-counts",platform="shopee",tab="waitShip",print_status="printed").json()["count"]==2
    assert get(c,"orders",platform="shopee",tab="submitPlatform",print_status="unprinted",**q).json()["total"]==0
    assert get(c,"orders",print_status="invalid",**q).status_code==422
    assert get(c,"orders",platform="shopee",refresh_snapshot=True,**q).json()["refresh_pending"]
    assert get(c,"stores",platform="shopee",for_menu="orders",snapshot_only=True).json()["total"] is None
    with DB(env.db) as d:
        slot=d.get(SyncDataset,("A","stores:shopee"))
        slot.snapshot=[{"platform":"shopee","shopId":"A","shopName":"A"},{"platform":"shopee","shopId":"OTHER","shopName":"Other"}]
        slot.row_count=2;slot.synced_at=now();slot.status="success"
        source=d.get(SyncDataset,("A","orders:shopee"))
        rows=[dict(row) for row in source.snapshot]
        rows[0]["gmtOrderStart"]=None
        source.snapshot=list(rows);source.synced_at=now();source.status="success"
        d.commit()
    assert get(session("staff"),"stores",platform="shopee",for_menu="orders",snapshot_only=True).json()["total"]==1
    assert get(c,"orders",platform="shopee",**dates,**q).json()["total"] is None
    assert totals.filter_rows([{}],"shopee",None,"",None) is None
    duplicate={"platform":"shopee","shopId":"A","opOrderPackageId":"1","platformOrderSn":"O"}
    assert totals.filter_rows([duplicate,duplicate],"shopee",None,"",None) is None
    assert totals.filter_rows([{**duplicate,"gmtOrderStart":"2026-12-23 12:00:00"}],"shopee",None,"",(__import__("datetime").date(2026,12,24),__import__("datetime").date(2026,12,24)))==[]
    assert totals.lifecycle_tab({"platform":"lazada","order_status":"completed","order_phase":"delivered"})=="waitReceiverConfirm"
    assert totals.lifecycle_tab({"platform":"shopee","order_status":"completed"})=="finished"
    assert totals.lifecycle_tab({"platform":"tiktok","order_status":"cancelled"})=="closed"
    assert totals.lifecycle_tab({"platform":"tiktok","order_status":"unpaid"}) is None
    # Refresh cannot block on an in-flight worker or override a disabled schedule.
    from types import SimpleNamespace
    def slot(**kw):
        return SimpleNamespace(**dict(dict(status="success",interval_minutes=30,due_at=now()-timedelta(minutes=1),requested_at=now()-timedelta(minutes=1)),**kw))
    with monkeypatch.context() as m:
        m.setattr(totals,"eligible",lambda *_:False)
        assert not totals.request_refresh(None,"A","orders:shopee",None)
        m.setattr(totals,"eligible",lambda *_:True)
        assert not totals.request_refresh(None,"A","orders:shopee",slot(interval_minutes=None))
        assert not totals.request_refresh(None,"A","orders:shopee",slot(status="failed",due_at=now()+timedelta(minutes=5)))
        from unittest.mock import Mock
        lock=Mock();lock.scalar.side_effect=[None]
        assert totals.request_refresh(lock,"A","orders:shopee",slot())
        lock.scalar.side_effect=["A",None]
        assert totals.request_refresh(lock,"A","orders:shopee",slot())
        lock.scalar.side_effect=["A",slot(interval_minutes=None)]
        assert not totals.request_refresh(lock,"A","orders:shopee",slot())
        lock.scalar.side_effect=["A",slot(requested_at=now())]
        assert not totals.request_refresh(lock,"A","orders:shopee",slot(),True)
    # Check final scope before returning the local store directory.
    original=dash.scope_for
    calls=[]
    def changed(*args,**kw):
        value=original(*args,**kw)
        calls.append(value)
        return value if len(calls)==1 else ["A"]
    with monkeypatch.context() as m:
        m.setattr(dash,"scope_for",changed)
        assert get(c,"stores",platform="shopee",for_menu="orders",snapshot_only=True).status_code==403


def test_mcp_order_export(mcp_env,monkeypatch):
    from seller import order_export as e
    from test_mcp import login,call
    env=mcp_env
    _,auth=login(env.client)
    stores={"complete":True,"stores":[{"shopId":"S","platform":"shopee"},{"shopId":"T","platform":"shopee"}]}
    monkeypatch.setattr(e,"xhr",lambda *a:stores)
    seen=[]
    def read(b,c,args):
        seen.append(args)
        return {"orders":[{"platform":"shopee","shopId":"S","platformOrderSn":123,"opOrderPackageId":"P",
                           "gmtOrderStart":"2026-12-25 01:10:00","orderAmount":-10,"logisticsCompany":"=BAD()",
                           "consigneeName":"private","buyerMessage":"private"}],
                "total":2,"page":1,"page_size":1,"complete":False,"next_page":2,"date_from":"2026-12-25","date_to":"2026-12-25"}
    monkeypatch.setattr(e,"read_period",read)
    def run(**kw):
        return call(env.client,auth["access_token"],e.TOOL,{"account_id":"A","platform":"shopee","date_from":"2026-12-25","date_to":"2026-12-25","page_size":1,**kw})
    data=run()["structuredContent"]
    assert data["rows"][0]["platformOrderSn"]=="123" and data["rows"][0]["gmtOrderStart"]=="2026-12-25 00:10:00"
    assert "private" not in str(data) and data["next_page"]==2 and seen[-1]["shop_ids"]==["S","T"]
    data=run(store_id="S",format="csv")["structuredContent"]
    assert "'=BAD()" in data["csv"] and "-10" in data["csv"] and "private" not in data["csv"] and seen[-1]["shop_ids"]==["S"]
    assert run(store_id="X")["isError"]
    assert run(date_from="2026-01-01")["isError"]
    assert run(date_from="2026-02-30")["isError"]
    stores["complete"]=False
    assert run()["isError"]


def test_exact_order_number_all_periods_and_live_fallback(dashboard, monkeypatch):
    from sqlalchemy.orm import Session as DB
    from seller.models import SyncDataset, now
    from seller import order_period, order_totals, dashboard as view
    env, session=dashboard
    admin=session('admin'); staff=session('staff')
    number='SYN-OLD-ORDER'
    match=package(1,'A','PROCESSED',True)
    match['orderInfo'].update(platformOrderSn=number,gmtOrderStart='2020-12-18 10:28:53',orderAmount=123,currency='IDR')
    other=package(2,'OTHER','PROCESSED',True)
    other['orderInfo'].update(platformOrderSn=number,orderAmount=999)
    wrong=package(3,'A','PROCESSED',True)
    other_platform=package(4,'A','PROCESSED',True)
    other_platform['orderInfo'].update(platform='tiktok',platformOrderSn=number,orderAmount=888)
    seen=[]; state={'rows':[match,other,wrong,other_platform], 'error':None}
    def upstream(broker,cookies,method,path,fields):
        assert method=='POST' and path=='/api/order/package/searchOrderPackageList'
        assert fields['platformOrderSns']==number
        assert 'gmtOrderStartFrom' not in fields and 'gmtOrderStartTo' not in fields
        seen.append(fields)
        rows=state['rows']
        page=fields['page']; size=fields['pageSize']
        batch=rows[(page-1)*size:page*size]
        total=len(rows)
        if state['error']=='denied': return {'result':'fail'}
        if state['error']=='incomplete': total+=1
        if state['error']=='changing' and page>1: total-=1;batch=[]
        return {'result':'success','packageList':batch,'total':total}
    monkeypatch.setattr(order_period,'request_json',upstream)
    q=dict(platform='shopee',order_number=number,tab='waitShip',period='last7')
    # Cold snapshot: native exact search, with scope applied before count/amount.
    result=get(staff,'orders',**q).json()
    assert result['source']=='order_number_live' and result['total']==1 and result['total_order_amount']=='123'
    assert result['status_counts']=={'to_process':0,'to_ship':1,'shipping':0,'submit_platform':None}
    assert result['orders'][0]['platformOrderSn']==number and result['orders'][0]['shopId']=='A'
    assert result['orders'][0]['gmtOrderStart']=='2020-12-18 10:28:53' and result['orders'][0]['order_status']=='to_ship'
    assert result['scoped_total'] and 'date_from' not in result and seen[-1]['shopIds']==['A']
    assert get(staff,'order-counts',**q).json()['count']==1
    assert get(staff,'orders',store_id='OTHER',**q).status_code==403
    assert get(session('other'),'orders',**q).status_code==403
    combined=get(admin,'orders',**{**q,'platform':'','tab':'all'}).json()
    assert combined['total']==3 and all(r['platformOrderSn']==number for r in combined['orders'])
    assert get(admin,'orders',**{**q,'tab':'submitPlatform'}).json()['total']==2
    assert seen[-1]['appPackageTab']=='submitPlatform'
    assert get(admin,'orders',**{**q,'tab':'waitProcess'}).json()['total']==0
    assert get(staff,'orders',print_status='printed',**q).json()['total']==0
    assert get(staff,'orders',**{**q,'period':'custom','date_from':'2026-12-25','date_to':'2026-12-26'}).json()['total']==1
    # A complete snapshot containing the old match bypasses the live lookup.
    with DB(env.db) as d:
        slot=d.get(SyncDataset,('A','orders:shopee'))
        row=result['orders'][0]
        slot.snapshot=[row];slot.row_count=1;slot.synced_at=now();slot.status='success'
        d.commit()
    before=len(seen)
    assert get(staff,'orders',**q).json()['source']=='snapshot'
    assert get(staff,'order-counts',**{**q,'period':'today'}).json()['count']==1
    assert len(seen)==before
    assert get(staff,'orders',platform='shopee',tab='waitShip',period='today',include_total_value=True).json()['total']==0
    # Clear only the isolated fixture snapshot; never mutate real data.
    with DB(env.db) as d:
        slot=d.get(SyncDataset,('A','orders:shopee'));slot.snapshot=[];slot.row_count=0;d.commit()
    state['rows']=[]
    assert get(staff,'orders',**q).json()['total']==0
    # Multiple exact packages, local page size, and fully scoped counts.
    state['rows']=[{**match,'opOrderPackageId':str(i)} for i in range(51)]
    result=get(staff,'orders',page_size=20,**q).json()
    assert result['total']==51 and result['next_page']==2 and len(result['orders'])==20
    assert [x['page'] for x in seen[-2:]]==[1,2]
    for error in ('denied','incomplete','changing'):
        state['error']=error
        assert get(staff,'orders',**q).status_code==503
    state['error']=None
    state['rows']=[match,match]
    assert get(staff,'orders',**q).status_code==503
    state['rows']=[{**match,'opOrderPackageId':None}]
    assert get(staff,'orders',**q).status_code==503
    state['rows']=[match]
    # Defence in depth if the internal read returns a nonmatching/out-of-scope row.
    original=view.run_account
    monkeypatch.setattr(view,'run_account',lambda *a,**k:{'all':[row,{**row,'shopId':'OTHER'},{**row,'platformOrderSn':'WRONG'},{**row,'platform':'tiktok'}],'submitPlatform':[]})
    assert get(staff,'orders',**q).json()['total']==1
    monkeypatch.setattr(view,'run_account',original)
    original_scope=view.scope_for; calls=[]
    def changed_scope(*args,**kwargs):
        scope=original_scope(*args,**kwargs); calls.append(scope)
        return scope if len(calls)==1 else ['OTHER']
    monkeypatch.setattr(view,'scope_for',changed_scope)
    assert get(staff,'orders',**q).status_code==403


def test_active_badges_all_time_without_changing_list_scope(dashboard, monkeypatch):
    from datetime import timedelta
    from sqlalchemy.orm import Session as DB
    from seller.models import SyncDataset, now
    from seller import order_totals as totals, dashboard as view
    env,session=dashboard
    admin=session("admin");staff=session("staff")
    q={"include_total_value":True,"badge_all_time":True,"platform":"shopee"}
    dates={"period":"custom","date_from":"2026-12-24","date_to":"2026-12-24"}
    # Cold snapshots are unknown, never fake zero. Only local reads are allowed.
    monkeypatch.setattr(view,"run_account",lambda *a,**kw:pytest.fail("unexpected live read"))
    cold=get(admin,"orders",**q,**dates).json()
    assert cold["status_counts"]==dict.fromkeys(("to_process","to_ship","shipping","submit_platform"))
    def row(i,status,day,shop="A",platform="shopee"):
        return {"platform":platform,"shopId":shop,"opOrderPackageId":str(i),"platformOrderSn":f"ORDER-{i}",
                "gmtOrderStart":f"2026-12-{day:02d} 12:00:00","orderAmount":str(i*100),"currency":"IDR",
                "order_status":status,"appPackageOperateStatus":"wait_ship" if status=="to_ship" else "wait_audit",
                "labelAvailable":True}
    with DB(env.db) as d:
        baseline=[row(1,"to_ship",18),row(2,"to_ship",24),row(3,"shipping",18),row(4,"shipping",24),
                  row(5,"to_process",18),row(6,"completed",24),row(7,"cancelled",24),row(8,"to_ship",18,"OTHER")]
        stamp=now()-timedelta(seconds=1)
        for platform in ("shopee","tiktok","lazada"):
            for stage in ("","waitProcess","submitPlatform"):
                name="orders:"+platform+(":"+stage if stage else "")
                slot=d.get(SyncDataset,("A",name))
                if slot is None:
                    slot=SyncDataset(account_id="A",dataset=name,interval_minutes=15)
                    d.add(slot)
                records=(baseline if not stage else [row(9,"to_process",18),row(10,"to_process",24,"OTHER")] if stage=="submitPlatform" else []) if platform=="shopee" else ([row(11,"to_ship",24,platform=platform)] if platform=="tiktok" and not stage else [])
                slot.snapshot=records;slot.row_count=len(records);slot.synced_at=stamp;slot.status="success";slot.requested_at=stamp;slot.due_at=now()+timedelta(minutes=15)
        d.commit()
    calls=[]
    original=totals.snapshot_data
    def counted(*args,**kwargs):
        calls.append(args[2])
        return original(*args,**kwargs)
    monkeypatch.setattr(totals,"snapshot_data",counted)
    expected={"to_process":1,"to_ship":3,"shipping":2,"submit_platform":2}
    for tab in ("all","waitProcess","waitShip","waitReceiverConfirm","submitPlatform","finished","closed"):
        calls.clear()
        z=get(admin,"orders",tab=tab,**q,**(dates if tab in ("all","finished","closed") else {})).json()
        assert z["status_counts"]==expected and z["status_counts_period"]=="all"
        assert len(calls)==3 and len(set(calls))==3
        if tab=="all":
            assert z["total"]==4 and z["total_order_amount"]=="1900"
        elif tab=="waitShip":
            assert z["total"]==3 and any(r["platformOrderSn"]=="ORDER-1" for r in z["orders"])
        elif tab=="submitPlatform":
            assert z["total"]==2
    manual=get(admin,"orders",**{**q,"badge_all_time":False},**dates).json()
    assert manual["status_counts"]=={"to_process":0,"to_ship":1,"shipping":1,"submit_platform":1}
    assert manual["status_counts_period"]=="filtered" and manual["total"]==4
    scoped=get(staff,"orders",**q,**dates).json()
    assert scoped["status_counts"]=={"to_process":1,"to_ship":2,"shipping":2,"submit_platform":1}
    combined=get(admin,"orders",**{**q,"platform":""},**dates).json()
    assert combined["status_counts"]=={**expected,"to_ship":4}
    search=get(admin,"orders",order_number="ORDER-1",**q,**dates).json()
    assert search["total"]==1 and search["status_counts"]=={"to_process":0,"to_ship":1,"shipping":0,"submit_platform":0}
    # Unavailable native queue must not hide verified counts of other queues.
    with DB(env.db) as d:
        slot=d.get(SyncDataset,("A","orders:shopee:submitPlatform"))
        slot.snapshot=None;slot.row_count=0;slot.synced_at=None
        d.commit()
    missing=get(admin,"orders",**q,**dates).json()
    assert missing["status_counts"]=={**expected,"submit_platform":None} and missing["total"]==4
