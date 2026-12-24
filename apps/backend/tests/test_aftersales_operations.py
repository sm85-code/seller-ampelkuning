from types import SimpleNamespace
from seller import aftersales_operations as m
from seller.easyboss import Denied,BrokerError
from pytest import raises

def test_aftersales_operations(monkeypatch):
    a=SimpleNamespace(platform="lazada",tab="wait_process",page=1,page_size=20,record_id="R",note="Checked",logistics_company="Courier",logistics_no="TEST123",acknowledge_return_update=True)
    row={"opOrderId":"O","shopId":"S","platform":"lazada","buyerUsername":"private"}
    r={"warehouseReturnOrderId":"R","status":"waitIn","note":"Checked","logisticsCompany":"Courier","logisticsNo":"TEST123"}
    monkeypatch.setattr(m,"return_row",lambda *a:r)
    def request(b,c,method,path,params):
        if "getWarehouseReturnOrderInStorageRecordList" in path:
            return {"result":"success","list":[{"quantity":1}]}
        return {"result":"success","returnList":[row],"total":1}
    monkeypatch.setattr(m,"request_json",request)
    assert "buyerUsername" not in m.listing(None,[],a)["rows"][0]
    a.tab="refunding"
    with raises(Denied):m.listing(None,[],a)
    a.platform="shopee";row["platform"]="shopee"
    assert m.listing(None,[],a)["total"]==1
    row["platform"]="bad"
    with raises(BrokerError):m.listing(None,[],a)
    row["platform"]="shopee";a.page=2
    with raises(BrokerError):m.listing(None,[],a)
    assert m.records(None,[],a)["record_count"]==1
    assert m.plan(None,[],"return_note",a)[1]["note"]=="Checked"
    assert m.plan(None,[],"return_tracking",a)[1]["logisticsNo"]=="TEST123"
    m.verify(None,[],"return_note",a);m.verify(None,[],"return_tracking",a)
    r["note"]="old"
    with raises(BrokerError):m.verify(None,[],"return_note",a)
    r["status"]="finished"
    with raises(Denied):m.plan(None,[],"return_tracking",a)
    a.acknowledge_return_update=False
    with raises(Denied):m.plan(None,[],"return_note",a)
