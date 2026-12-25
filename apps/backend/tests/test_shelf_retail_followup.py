from types import SimpleNamespace
from seller import shelf_retail_followup as m
from seller.easyboss import Denied,BrokerError
from pytest import raises

def test_shelf_retail_followup(monkeypatch):
    slots=[{"warehouseShelfCellId":"S","cellType":"1"},{"warehouseShelfCellId":"T","cellType":"1"}]
    row={"goodsSkuWarehouseId":"W","stockNum":3,"lockedStockNum":0,"goodsSkuInfo":{"goodsSkuId":"G"}}
    info={"status":"success"}
    wh={"goodsSkuId":"G","warehouseId":"H","availableStockNum":5}
    state={"goodsSkuId":"G","goodsSkuOuterId":"SKU","goodsName":"Goods","goodsMode":"single","goodsStatus":"normal"}
    shop={"shopId":"P","platform":"retail","status":"normal","authStatus":"valid","platformStatus":"normal"}
    tier={"min":1,"max":"","price":100}
    monkeypatch.setattr(m,"all_slots",lambda *a:slots)
    monkeypatch.setattr(m,"no_active_stocktake",lambda *a:{})
    monkeypatch.setattr(m,"warehouse",lambda *a:{"warehouseId":"H"})
    monkeypatch.setattr(m,"options",lambda *a:{"shops":[shop]})
    monkeypatch.setattr(m,"xhr",lambda *a:{"goods":[state]})
    monkeypatch.setattr(m,"retail_list",lambda *a:{"rows":[{"goodsSkuId":"G","quantitySectionPriceList":[tier]}]})
    def request(b,c,method,path,params):
        if "getChangeWarehouseShelfCellTaskInfo" in path:return {"result":"success","info":info}
        if "searchGoodsSkuWarehouseList" in path:return {"result":"success","goodsSkuWarehouseList":[wh]}
        return {"result":"success","goodsSkuList":[row],"total":1}
    monkeypatch.setattr(m,"request_json",request)
    a=SimpleNamespace(warehouse_id="H",slot_id="S",target_slot_id="T",goods_warehouse_ids=["W"],acknowledge_stock_move=True,page=1,page_size=20,task_id="Q")
    assert m.inventory(None,[],a)["total"]==1
    assert m.task(None,[],a)["completion_verified"]
    assert m.plan(None,[],"shelf_move_stock",a)[1]["toWarehouseShelfCellId"]=="T"
    info["status"]="bad"
    with raises(BrokerError):m.task(None,[],a)
    a.acknowledge_stock_move=False
    with raises(Denied):m.shelf_plan(None,[],a)
    a.acknowledge_stock_move=True;slots[1]["cellType"]="2"
    with raises(Denied):m.shelf_plan(None,[],a)
    slots[1]["cellType"]="1";row["lockedStockNum"]=1
    with raises(Denied):m.shelf_plan(None,[],a)
    row["goodsSkuInfo"]={}
    with raises(BrokerError):m.inventory(None,[],a)
    row["goodsSkuInfo"]={"goodsSkuId":"G"};a.page=2
    with raises(BrokerError):m.inventory(None,[],a)
    r=SimpleNamespace(warehouse_id="H",store_id="P",acknowledge_order=True,items=[SimpleNamespace(goods_sku_id="G",quantity=2,unit_price=100,sku_page=1,retail_page=1)],discount=0,pay_amount=200,payment_method="cash")
    assert m.plan(None,[],"retail_order_multi",r)[2]["order_total"]==200
    r.acknowledge_order=False
    with raises(Denied):m.retail_plan(None,[],r)
    r.acknowledge_order=True;shop["status"]="bad"
    with raises(Denied):m.retail_plan(None,[],r)
    shop["status"]="normal";state["goodsStatus"]="bad"
    with raises(Denied):m.retail_plan(None,[],r)
    state["goodsStatus"]="normal";wh["availableStockNum"]=1
    with raises(Denied):m.retail_plan(None,[],r)
    wh["availableStockNum"]=5;tier["price"]=50
    with raises(Denied):m.retail_plan(None,[],r)
    tier["price"]=100;r.pay_amount=1
    with raises(Denied):m.retail_plan(None,[],r)
    assert m.check_response("shelf_move_stock",{"taskId":"Q"})["task_id"]=="Q"
    with raises(BrokerError):m.check_response("shelf_move_stock",{})
    with raises(BrokerError):m.check_response("retail_order_multi",{"errorReason":"bad"})
    assert not m.check_response("retail_order_multi",{})["auto_finish"]
    # Real upstream empty shape; keep non-empty or ambiguous cases fail-closed.
    slots[0].update(stockNum=0,stuffCount="0")
    empty={"result":"success","goodsSkuList":None,"total":None}
    warehouse_empty={"result":"success","goodsSkuWarehouseList":[],"total":0}
    monkeypatch.setattr(m,"request_json",lambda b,c,method,path,params:warehouse_empty if "searchGoodsSkuWarehouseList" in path else empty)
    a.page=1
    result=m.inventory(None,[],a)
    assert result["total"]==0 and result["complete"] and result["rows"]==[]
    slots[0]["stockNum"]=1
    with raises(BrokerError):m.inventory(None,[],a)
    slots[0]["stockNum"]=0
    warehouse_empty["total"]=1
    with raises(BrokerError):m.inventory(None,[],a)
