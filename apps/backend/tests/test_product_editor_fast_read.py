from types import SimpleNamespace
import pytest
from seller import product_actions as p

TARGET=SimpleNamespace(platform="lazada",status="onsale",store_id="S",product_id="I",title="Produk",keyword="")
ROW={"itemId":"I","shopId":"S","platformItemId":"P"}

def test_lazada_read_stops_at_exact_match_but_full_search_continues(monkeypatch):
    pages=[]
    def query(broker,cookies,key,args,stores=()):
        pages.append(args["page"])
        return {"products":[ROW] if args["page"]==1 else [],"complete":args["page"]==2}
    monkeypatch.setattr(p,"pause",lambda *_:None)
    monkeypatch.setattr(p,"xhr",query)
    assert p.search(None,[],TARGET,"Produk",stop_on_match=True)==ROW
    assert pages==[1]
    pages.clear()
    assert p.search(None,[],TARGET,"Produk")==ROW
    assert pages==[1,2]

def test_fast_lazada_detail_must_confirm_store(monkeypatch):
    def query(broker,cookies,key,args,stores=()):
        return {"complete":True,"stores":[{"shopId":"S"}]} if key=="stores" else {"products":[ROW],"complete":False}
    monkeypatch.setattr(p,"pause",lambda *_:None)
    monkeypatch.setattr(p,"xhr",query)
    monkeypatch.setattr(p,"require_tiktok_active",lambda *_:None)
    monkeypatch.setattr(p,"product_xhr",lambda *_:{})
    monkeypatch.setattr(p,"detail_view",lambda *_:{"shopId":"S"})
    assert p.read_product_core(None,[],TARGET,fast_read=True)[:3]==(ROW,"P",{"shopId":"S"})
    monkeypatch.setattr(p,"detail_view",lambda *_:{})
    monkeypatch.setattr(p,"search",lambda *a,**k:ROW)
    assert p.read_product_core(None,[],TARGET,fast_read=True)[0]==ROW
    monkeypatch.setattr(p,"search",lambda *a,**k:ROW if k.get("stop_on_match") else {**ROW,"platformItemId":"OTHER"})
    with pytest.raises(p.ProductDenied):
        p.read_product_core(None,[],TARGET,fast_read=True)
    monkeypatch.setattr(p,"search",lambda *a,**k:ROW)
    monkeypatch.setattr(p,"detail_view",lambda *_:{"shopId":"OTHER"})
    with pytest.raises(p.ProductDenied):
        p.read_product_core(None,[],TARGET,fast_read=True)

def test_fast_search_rejects_ambiguous_first_page(monkeypatch):
    monkeypatch.setattr(p,"pause",lambda *_:None)
    monkeypatch.setattr(p,"xhr",lambda *_:{"products":[ROW,ROW],"complete":False})
    with pytest.raises(p.ProductDenied):
        p.search(None,[],TARGET,"Produk",stop_on_match=True)

def test_dashboard_lazada_detail_uses_fast_read(monkeypatch):
    from contextlib import nullcontext
    target=SimpleNamespace(**vars(TARGET),account_id="A")
    db=SimpleNamespace(get=lambda *_:None,commit=lambda:None)
    box=SimpleNamespace(open=lambda *a,**k:[])
    broker=SimpleNamespace(_locked=lambda *_:nullcontext(),_box=box,_identity=lambda *_:None)
    monkeypatch.setattr(p,"access",lambda *_:("context","cipher"))
    monkeypatch.setattr(p,"audit",lambda *a,**k:None)
    def core(*args,**kwargs):
        assert kwargs=={"fast_read":True}
        raise p.ProductDenied("stop")
    monkeypatch.setattr(p,"read_product_core",core)
    with pytest.raises(p.ProductDenied,match="stop"):
        p._execute_product_once(db,broker,SimpleNamespace(id="U"),target,False,channel="dashboard")
