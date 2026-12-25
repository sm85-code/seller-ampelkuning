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
    assert [r["platformOrderSn"] for r in ready["orders"][:2]]==["ORDER-1","ORDER-2"]
    pages=[ready]+[get(c,"orders",tab="waitShip",page_size=3,page=i,**query).json() for i in (2,3)]
    items=[row for page in pages for row in page["orders"]]
    assert {row["platformOrderSn"] for row in items}=={f"ORDER-{i}" for i in range(1,8)}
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
    from types import SimpleNamespace
    from decimal import Decimal
    from seller import order_period as period, order_totals as totals
    env,session=dashboard
    c=session("admin")
    examples=[]
    for platform,n in (("shopee",55),("tiktok",3),("lazada",2)):
        for i in range(n):
            row=package(i+1,"A" if i%2==0 else "OTHER","PROCESSED",True)
            row["orderInfo"].update(platform=platform,orderAmount=str(1000+i),currency="IDR",gmtOrderStart="2026-12-24 12:00:00")
            examples.append(row)
    state={"bad":None}
    def upstream(broker,cookies,method,path,fields):
        rows=[r for r in examples if fields["platform"]==r["orderInfo"]["platform"] and ("shopIds" not in fields or r["shopId"] in fields["shopIds"]) and ("platformOrderSns" not in fields or r["orderInfo"]["platformOrderSn"]==fields["platformOrderSns"]) and ("gmtOrderStartFrom" not in fields or fields["gmtOrderStartFrom"]<=r["orderInfo"]["gmtOrderStart"]<=fields["gmtOrderStartTo"])]
        if fields["appPackageTab"] in ("waitShip","submitPlatform") and fields["platform"]=="shopee":rows=[]
        page,size=fields["page"],fields["pageSize"]
        batch=rows[(page-1)*size:page*size]
        if state["bad"]=="duplicate" and batch:batch=[rows[0]]*len(batch)
        if state["bad"]=="changed" and page>1:return {"result":"success","packageList":batch+[rows[0]],"total":len(rows)+1}
        if state["bad"]=="scope" and batch:batch=[{**row,"shopId":"OUTSIDE"} for row in batch]
        return {"result":"success","packageList":batch,"total":len(rows)}
    monkeypatch.setattr(period,"request_json",upstream)
    q={"include_total_value":True,"page_size":20}
    first=get(c,"orders",**q).json()
    second=get(c,"orders",page=2,**q).json()
    assert first["total"]==60 and len(first["orders"])==20
    assert first["total_order_amount"]==second["total_order_amount"]==str(sum(1000+i for n in (55,3,2) for i in range(n)))
    platform_totals=[get(c,"orders",platform=p,**q).json() for p in ("shopee","tiktok","lazada")]
    assert sum(Decimal(x["total_order_amount"]) for x in platform_totals)==Decimal(first["total_order_amount"])
    dates={"period":"custom","date_from":"2026-12-24","date_to":"2026-12-24"}
    search=get(c,"orders",order_number="ORDER-1",store_id="A",**dates,**q).json()
    assert search["total"]==3 and search["total_order_amount"]=="3000"
    assert get(c,"order-counts",platform="shopee",order_number="ORDER-1",store_id="A",**dates).json()["count"]==1
    scoped=get(session("staff"),"orders",**q).json()
    assert scoped["scoped_total"] and scoped["total"]==31 and all(row["shopId"]=="A" for row in scoped["orders"])
    assert get(c,"orders",tab="waitShip",**q).json()["per_marketplace_page"] is True
    active=get(c,"orders",platform="shopee",tab="waitShip",**q).json()
    assert active["total"]==55 and active["status_counts"]=={"to_process":0,"to_ship":55}
    assert get(c,"orders",platform="shopee",tab="waitProcess",**q).json()["total_order_amount"]=="0"
    assert get(c,"orders",platform="shopee",order_number="not found",**q).status_code==403
    assert get(c,"orders",platform="shopee",order_number="NOT-FOUND",**q).json()["total_order_amount"]=="0"
    assert totals.amount([{"orderAmount":None},{"orderAmount":"12","currency":"USD"},{"orderAmount":"12.50","currency":"IDR"}])=={"total_order_amount":None,"amount_missing_count":2}
    monkeypatch.setattr(totals,"fresh_slot",lambda *args:SimpleNamespace(snapshot=[{"platform":"shopee","shopId":"A","opOrderPackageId":"P","platformOrderSn":"SN","orderAmount":"123"}],row_count=1,synced_at="2026-12-24T12:00:00Z"))
    cached=get(c,"orders",platform="shopee",prefer_snapshot=True,**q).json()
    assert cached["source"]=="snapshot" and cached["total_order_amount"]=="123"
    for bad in ("duplicate","changed"):
        state["bad"]=bad
        assert get(c,"orders",platform="shopee",**q).status_code==503
    state["bad"]="scope"
    assert get(c,"orders",platform="shopee",store_id="A",**q).status_code==503
    state["bad"]=None
    monkeypatch.setattr(totals,"MAX_PAGES",1)
    assert get(c,"orders",platform="shopee",**q).status_code==503
