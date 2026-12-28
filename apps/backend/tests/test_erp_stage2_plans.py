from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from fastapi.testclient import TestClient
from seller import erp_card_fields as cards, erp_read_contract as contract
from seller import erp_product_read as product, erp_read_service as service, mcp_read
from seller.easyboss import Denied
from seller.models import VerifiedStoreDirectory
from test_erp_read_service import setup, raw, HEADER


@pytest.mark.parametrize("platform,url,valid",[
    ("shopee","https://cf.shopee.co.id/file/a",True),
    ("tiktok","https://p16-oec-sg.ibyteimg.com/a?dr=1&from=2&idc=3&ps=4&shcp=5&shp=6&t=7",True),
    ("tiktok","https://p16-oec-sg.ibyteimg.com/a",True),
    ("lazada","https://id-live.slatic.net/a.jpg",True),
    ("shopee",None,False),
    ("shopee","https://cf.shopee.co.id/file/a b",False),
    ("shopee","http://cf.shopee.co.id/file/a",False),
    ("shopee","https://cf.shopee.co.id/other/a",False),
    ("shopee","https://cf.shopee.co.id/file/a?x=1",False),
    ("shopee","https://cf.shopee.co.id/file/a#x",False),
    ("shopee","https://cf.shopee.co.id/file/../x",False),
    ("shopee","https://cf.shopee.co.id.evil.invalid/file/a",False),
    ("tiktok","https://p16-oec-sg.ibyteimg.com/a?x=1",False),
    ("tiktok","https://p16-oec-sg.ibyteimg.com/a?dr=1&from=2&idc=3&ps=4&shcp=5&shp=6&t=%20",False),
    ("tiktok","https://p16-oec-sg.ibyteimg.com/a?bad",False),
    ("tiktok","https://[invalid",False),
])
def test_photo(platform,url,valid):
    assert cards.photo(url,platform)==(url if valid else None)


def line():
    return {"opOrderItemId":"X","platformItemId":"9999999999999999999","platformSkuId":"0",
            "title":"Rak","quantity":"2","itemQuantity":"2","skuSubName":"Putih","platformOuterSkuId":"SKU",
            "discountedPrice":"100","picUrl":"https://cf.shopee.co.id/file/a","private":"never"}


@pytest.mark.parametrize("mode",["ok","no_items","not_dict","duplicate","zero","mismatch","no_title","total","bad_id","optional"])
def test_card_projection(mode):
    row={"items":[line()],"itemQuantity":"2","platform":"shopee","shopId":"S",
         "platformOrderSn":"O","opOrderPackageId":"P","logisticsNo":"TRACK","gmtPrintWaybill":"2026-12-28 10:00:00"}
    item=row["items"][0]
    if mode=="no_items": row.pop("items")
    elif mode=="not_dict": row["items"]=[None]
    elif mode=="duplicate": row["items"]*=2
    elif mode=="zero": item["quantity"]="0"
    elif mode=="mismatch": item["itemQuantity"]="3"
    elif mode=="no_title": item["title"]=""
    elif mode=="total": row["itemQuantity"]="3"
    elif mode=="bad_id": item["platformItemId"]=None
    elif mode=="optional":
        item.pop("platformSkuId")
        item.pop("itemQuantity")
        row.pop("itemQuantity")
    data=contract.project_list(row,"shopee",setup()[1])
    if mode in ("ok","optional"):
        assert data["items"][0]["quantity"]==2 and data["items"][0]["item_id"]=="9999999999999999999"
        assert data["items"][0]["image_url"].endswith("/file/a") and "private" not in str(data)
        assert data["logisticsNo"]=="TRACK" and data["gmtPrintWaybill"]
    else:
        assert data["items"] is None


def test_product_and_order_detail_media():
    db,scope,slots,_=setup()
    p=slots["products:shopee:onsale"].snapshot[0]
    p["picUrl"]="https://cf.shopee.co.id/file/p"
    p["skus"][0]["picUrl"]="https://cf.shopee.co.id/file/s"
    result=contract.project_list(p,"shopee",scope,product=True)
    assert result["picUrl"]==p["picUrl"] and result["skus"][0]["picUrl"]==p["skus"][0]["picUrl"]
    r=raw(); r["packageList"][0]["items"]["X"]["picUrl"]=p["picUrl"]
    assert contract.detail_projection(r,scope.shops[0],"O")["items"][0]["image_url"]==p["picUrl"]


@pytest.mark.parametrize("kind,value,model_id,ok",[
    ("price","50","0",True),("stock","0","0",True),("title","Rak",None,True),
    ("title","Rak","0",False),("title","",None,False),("price","0",None,False),
    ("stock","1000000001",None,False),("stock","-1",None,False),("other","1",None,False),
    ("stock","1","a"*101,False),("price","1000000000001",None,False),
])
def test_edit_plan(monkeypatch,kind,value,model_id,ok):
    db,sc,slots,_=setup()
    row=slots["products:shopee:onsale"].snapshot[0]
    row["itemId"]="LOCAL"
    read=Mock(return_value=(row,"IS",{},[]))
    monkeypatch.setattr(product,"read_product_core",read)
    monkeypatch.setattr(product,"current_snapshot",Mock(return_value={"0":{"stock":1,"price":1}}))
    sku="title" if kind=="title" else "0"
    plan=Mock(return_value=(sku,[{"kind":kind,"before":{sku:"old" if kind=="title" else 1},
                                "after":{sku:value if kind=="title" else int(value) if value.isdigit() else 0},
                                "old":{"internal":1},"new":{"internal":2}}]))
    monkeypatch.setattr(product,"build_edit_plans",plan)
    if not ok:
        with pytest.raises(contract.ContractError):
            product.read_edit_plan(db,None,[],"A",sc.shops[0],"IS",kind,value,model_id)
        read.assert_not_called()
        return
    result=product.read_edit_plan(db,None,[],"A",sc.shops[0],"IS",kind,value,model_id)
    assert result["kind"]==kind and result["applied"] is False and result["writes_enabled"] is False
    assert "internal" not in str(result)
    assert read.call_args.kwargs=={"expected_native_id":"IS"}
    assert plan.call_args.args[2].dry_run is True


def test_edit_inactive_and_service(monkeypatch):
    db,sc,slots,objects=setup()
    row=slots["products:shopee:onsale"].snapshot[0]
    row.update(itemId="LOCAL",status="forsale")
    slots["products:shopee:onsale"].snapshot=[]; slots["products:shopee:onsale"].row_count=0
    slots["products:shopee:offline"].snapshot=[row]; slots["products:shopee:offline"].row_count=1
    with pytest.raises(contract.ContractError,match="product_not_active"):
        product.read_edit_plan(db,None,[],"A",sc.shops[0],"IS","stock","0")
    monkeypatch.setattr(service,"Session",lambda engine:db)
    db.__enter__.return_value=db
    run=Mock(return_value={"writes_enabled":False})
    monkeypatch.setattr(service,"run_account",run)
    c=TestClient(service.create_app(None,None,sc))
    path="/v1/product-edit-plan?platform=shopee&store_id=S&item_id=IS&kind=stock&value=0&model_id=0"
    assert c.get(path).status_code==401
    assert c.post(path,headers=HEADER).status_code==405
    assert c.get(path.replace("store_id=S","store_id=X"),headers=HEADER).status_code==403
    assert c.get(path,headers=HEADER).status_code==200
    args=run.call_args.args[4]
    assert run.call_args.args[3]=="_erp_product_edit_plan" and args["model_id"]=="0"
    objects[(VerifiedStoreDirectory,("A","shopee"))]=None
    assert c.get(path,headers=HEADER).status_code==403
    objects[(VerifiedStoreDirectory,("A","shopee"))]=SimpleNamespace(store_ids=["S"])
    run.side_effect=contract.ContractError("unavailable")
    assert c.get(path,headers=HEADER).status_code==503
    from seller import store_directory
    monkeypatch.setattr(store_directory,"policy",lambda *a:SimpleNamespace(missing=lambda *a:False))
    read=Mock(return_value={"writes_enabled":False})
    monkeypatch.setattr(product,"read_edit_plan",read)
    assert mcp_read._read_verified(db,None,SimpleNamespace(id="A"),None,[],"_erp_product_edit_plan",args)=={"writes_enabled":False}
    with pytest.raises(Denied):
        mcp_read.run_account(db,None,"A","_erp_product_edit_plan",{})
    class Stop(Exception): pass
    with pytest.raises(Stop):
        mcp_read.run_account(db,SimpleNamespace(_locked=Mock(side_effect=Stop)),"A","_erp_product_edit_plan",args)
