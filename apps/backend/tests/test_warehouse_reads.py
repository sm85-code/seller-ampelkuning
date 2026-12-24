"""Native warehouse reads: strict contracts, no credential/contact leakage."""
import httpx
import pytest
from urllib.parse import parse_qs
from seller.easyboss import BrokerError
from seller.mcp_catalog import CATALOG,WarehouseGoods,Empty
from seller.mcp_read import output
from test_mcp import mcp_env,login,call
from test_foundation import db

BINDINGS=("warehouse_list","warehouse_shelf_lookup","warehouse_provider_list","warehouse_goods_single","warehouse_goods_counts")
PATHS={CATALOG[k].path:k for k in BINDINGS}

def test_warehouse_native_reads(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    seen=[]
    state={"goods_mode":"single"}
    def handler(req):
        if req.url.path not in PATHS:
            return original.handle_request(req)
        key=PATHS[req.url.path]
        account=req.headers["cookie"][-1]
        seen.append((account,key))
        assert req.method==CATALOG[key].method and req.url.host=="www.easyboss.com"
        if key.startswith("warehouse_goods"):
            form=parse_qs(req.content.decode(),keep_blank_values=True)
            expected={"platformOuterSkuIdRp":["ss"],"goodsMode":["single"],"sortField":["gmtCreate"],"sortType":["desc"]}
            if key=="warehouse_goods_single":
                assert form=={**expected,"goodsMode":[state["goods_mode"]],"page":["1"],"pageSize":["20"]}
                data={"goodsSkuList":[{"goodsSkuId":9007199254740993,"goodsName":"Goods "+account,"stockNum":2,"private":"hidden"}],"total":1}
            else:
                assert form==expected
                data={"goodsModeAndGoodsCountMap":{"single":1,"multi":0,"bundle":0,"all":1}}
        else:
            assert not req.content
            if key=="warehouse_list":
                data={"warehouseList":[{"warehouseId":"W"+account,"warehouseName":"Warehouse "+account,"contactPhone":"hidden","address":"hidden"}]}
            elif key=="warehouse_shelf_lookup":
                data={"warehouseShelfList":[{"warehouseShelfId":"S"+account,"shelfName":"Shelf "+account,"private":"hidden"}]}
            else:
                data={"list":[{"thirdWarehouseProviderId":"P"+account,"providerName":"Provider","providerCode":"code","clientSecret":"hidden","clientId":"hidden","contactPhone":"hidden"}]}
        return httpx.Response(200,json={"result":"success",**data})
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    for account in ("A","B"):
        args={"account_id":account}
        data=call(env.client,access,"easyboss_native_list_warehouses",args)["structuredContent"]
        assert data["warehouses"]==[{"warehouseId":"W"+account,"warehouseName":"Warehouse "+account}]
        data=call(env.client,access,"easyboss_native_list_warehouse_shelves",args)["structuredContent"]
        assert data["shelves"]==[{"warehouseShelfId":"S"+account,"shelfName":"Shelf "+account}]
        data=call(env.client,access,"easyboss_native_list_warehouse_providers",args)["structuredContent"]
        assert data["providers"]==[{"thirdWarehouseProviderId":"P"+account,"providerName":"Provider","providerCode":"code"}]
        data=call(env.client,access,"easyboss_native_list_warehouse_goods",args)["structuredContent"]
        assert data["goods"]==[{"goodsSkuId":"9007199254740993","goodsName":"Goods "+account,"stockNum":2}]
        assert data["total"]==1 and data["complete"]
        data=call(env.client,access,"easyboss_native_warehouse_goods_counts",args)["structuredContent"]
        assert data["counts"]=={"single":1,"multi":0,"bundle":0,"all":1}
    assert len(seen)==10
    for mode,wire in (("all",""),("bundle","bundle"),("multi","multi")):
        state["goods_mode"]=wire
        data=call(env.client,access,"easyboss_native_list_warehouse_goods",{"account_id":"A","goods_mode":mode})["structuredContent"]
        assert data["goods_mode"]==mode
    assert call(env.client,access,"easyboss_native_list_warehouse_goods",{"account_id":"A","goods_mode":"unknown"})["isError"]
    assert len(seen)==13

def test_warehouse_shape_and_pagination():
    assert output("warehouse_shelf_lookup",{"warehouseShelfList":[]},Empty(),[])=={"shelves":[]}
    a=WarehouseGoods()
    assert output("warehouse_goods_single",{"goodsSkuList":[],"total":0},a,[])["goods"]==[]
    for data in ({"goodsSkuList":[{}],"total":1},{"goodsSkuList":[{"goodsSkuId":"a"},{"goodsSkuId":"a"}],"total":2},{"goodsSkuList":[],"total":1},{"goodsSkuList":[],"total":False}):
        with pytest.raises(BrokerError):
            output("warehouse_goods_single",data,a,[])
    for value in ({},{"single":0,"multi":0,"bundle":0,"all":-1},{"single":0,"multi":0,"bundle":False,"all":0}):
        with pytest.raises(BrokerError):
            output("warehouse_goods_counts",{"goodsModeAndGoodsCountMap":value},Empty(),[])
