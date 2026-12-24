"""Mock upstream only: single-store lifecycle controls."""
from types import SimpleNamespace
from seller import marketing_operations as m
from seller.easyboss import Denied,BrokerError
from pytest import raises

def test_marketing_operations(monkeypatch):
    monkeypatch.setattr(m,"shop",lambda *a:{"site":"ID"})
    state={"shopId":"S"}
    calls=[]
    def request(b,c,method,path,params):
        calls.append((method,path,params))
        _,_,_,group,idkey,totalkey,*_=m.SPECS[a.kind]
        return {"result":"success",group:[{idkey:"R",**state}],totalkey:1}
    monkeypatch.setattr(m,"request_json",request)
    a=SimpleNamespace(kind="shopee_discount",store_id="S",page=1,page_size=20,record_id="R",operation="stop",acknowledge_promotion=True)
    for kind,spec in m.SPECS.items():
        a.kind=kind
        state[spec[9]]={"lazada_voucher":"ONGOING","shopee_top_picks":"1"}.get(kind,"ongoing")
        a.operation="stop"
        assert m.listing(None,[],a)["total"]==1
        path,fields,target=m.plan(None,[],"marketing_campaign_change",a)
        assert path.endswith(spec[12]) and target["operation"]=="stop"
        a.operation="delete"
        state[spec[9]]=spec[10]
        if kind=="lazada_voucher":
            with raises(Denied):m.plan(None,[],"marketing_campaign_change",a)
        else:
            assert m.plan(None,[],"marketing_campaign_change",a)[0].endswith(spec[13])
        state[spec[9]]="bad"
        with raises(Denied):m.plan(None,[],"marketing_campaign_change",a)
    a.acknowledge_promotion=False
    with raises(Denied):m.plan(None,[],"marketing_campaign_change",a)
    state["shopId"]="X"
    with raises(BrokerError):m.listing(None,[],a)
    state["shopId"]="S";a.page=2
    with raises(BrokerError):m.listing(None,[],a)
    monkeypatch.setattr(m,"shop",lambda *a:{"site":"SG"})
    with raises(Denied):m.listing(None,[],a)
    m.check_response({"successCount":1})
    with raises(BrokerError):m.check_response({"failCount":1})
