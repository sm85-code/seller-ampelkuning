from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from fastapi.testclient import TestClient
from seller import erp_product_read as product, erp_read_service as service, mcp_read, product_actions
from seller.erp_read_contract import ContractError
from seller.easyboss import Denied
from seller.models import VerifiedStoreDirectory
from test_erp_read_service import setup, HEADER


@pytest.mark.parametrize("mode",["ok","offline","missing","duplicate","wrong_platform","wrong_status","bad_title","long_id"])
def test_product_target_and_shared_read(monkeypatch,mode):
    db,sc,slots,_=setup()
    row=slots["products:shopee:onsale"].snapshot[0]
    row["itemId"]="LOCAL"
    if mode=="offline":
        row["status"]="forsale"
        slots["products:shopee:onsale"].snapshot=[]
        slots["products:shopee:onsale"].row_count=0
        slots["products:shopee:offline"].snapshot=[row]
        slots["products:shopee:offline"].row_count=1
    elif mode=="missing": row["platformItemId"]="OTHER"
    elif mode=="duplicate":
        slots["products:shopee:onsale"].snapshot.append(dict(row))
        slots["products:shopee:onsale"].row_count=2
    elif mode=="wrong_platform": row["platform"]="tiktok"
    elif mode=="wrong_status": row["status"]="forsale"
    elif mode=="bad_title": row["title"]={}
    elif mode=="long_id": row["itemId"]="a"*101
    detail={"itemName":"Product"}
    read=Mock(return_value=(row,"IS",detail,[]))
    current=Mock(return_value={"0":{"price":100,"stock":0}})
    monkeypatch.setattr(product,"read_product_core",read)
    monkeypatch.setattr(product,"current_snapshot",current)
    if mode not in ("ok","offline"):
        if mode=="bad_title": row["title"]={"invalid":True}
        with pytest.raises(ContractError):
            product.read_capabilities(db,None,[],"A",sc.shops[0],"IS")
        read.assert_not_called()
        return
    result=product.read_capabilities(db,None,[],"A",sc.shops[0],"IS")
    target=read.call_args.args[2]
    assert target.product_id=="LOCAL" and target.status==("offline" if mode=="offline" else "onsale")
    assert read.call_args.kwargs=={"expected_native_id":"IS"}
    assert result=={"contract":"seller-erp-product-capabilities-v1","platform":"shopee","shop_id":"S",
                    "marketplace_shop_id":"10","item_id":"IS","title_verified":True,"variant_count":1,
                    "price_stock_verified":True,"writes_enabled":False}


def test_shared_core_refuses_changed_identity_before_detail(monkeypatch):
    target=product_actions.ProductTarget(account_id="A",platform="shopee",store_id="S",product_id="LOCAL")
    monkeypatch.setattr(product_actions,"xhr",Mock(return_value={"complete":True,"stores":[{"shopId":"S"}]}))
    monkeypatch.setattr(product_actions,"search",Mock(return_value={"platformItemId":"OTHER"}))
    detail=Mock()
    monkeypatch.setattr(product_actions,"product_xhr",detail)
    with pytest.raises(Denied):
        product_actions.read_product_core(None,[],target,expected_native_id="IS")
    detail.assert_not_called()


def test_service_and_internal_dispatch(monkeypatch):
    db,sc,_,objects=setup()
    monkeypatch.setattr(service,"Session",lambda engine:db)
    db.__enter__.return_value=db
    run=Mock(return_value={"writes_enabled":False})
    monkeypatch.setattr(service,"run_account",run)
    c=TestClient(service.create_app(None,None,sc))
    path="/v1/product-capabilities?platform=shopee&store_id=S&item_id=IS"
    assert c.get(path).status_code==401
    assert c.post(path,headers=HEADER).status_code==405
    assert c.get(path.replace("store_id=S","store_id=X"),headers=HEADER).status_code==403
    assert c.get(path,headers=HEADER).status_code==200
    args=run.call_args.args[4]
    assert run.call_args.args[3]=="_erp_product_capabilities"
    assert args=={"platform":"shopee","store_id":"S","marketplace_shop_id":"10","item_id":"IS"}
    objects[(VerifiedStoreDirectory,("A","shopee"))]=None
    assert c.get(path,headers=HEADER).status_code==403
    objects[(VerifiedStoreDirectory,("A","shopee"))]=SimpleNamespace(store_ids=["S"])
    run.side_effect=ContractError("unavailable")
    assert c.get(path,headers=HEADER).status_code==503
    read=Mock(return_value={"writes_enabled":False})
    monkeypatch.setattr(product,"read_capabilities",read)
    from seller import store_directory
    monkeypatch.setattr(store_directory,"policy",lambda *a:SimpleNamespace(missing=lambda *a:False))
    assert mcp_read._read_verified(db,None,SimpleNamespace(id="A"),None,[],"_erp_product_capabilities",args)=={"writes_enabled":False}
    monkeypatch.setattr(store_directory,"policy",lambda *a:SimpleNamespace(missing=lambda *a:True))
    with pytest.raises(Denied):
        mcp_read._read_verified(db,None,SimpleNamespace(id="A"),None,[],"_erp_product_capabilities",args)
    with pytest.raises(Denied):
        mcp_read.run_account(db,None,"A","_erp_product_capabilities",{})
    # Valid arguments reach the normal account lock before any upstream request.
    class Stop(Exception): pass
    broker=SimpleNamespace(_locked=Mock(side_effect=Stop))
    with pytest.raises(Stop):
        mcp_read.run_account(db,broker,"A","_erp_product_capabilities",args)
