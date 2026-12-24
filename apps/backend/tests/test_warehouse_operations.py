"""Exact verified warehouse reads, synthetic populated rows and fail-closed shapes."""
import httpx
import pytest
from urllib.parse import parse_qs
from seller.easyboss import BrokerError
from seller.mcp_catalog import CATALOG,WarehouseGoods,Empty
from seller.mcp_read import output
from seller.warehouse_operations import LISTS,COUNTS
from test_mcp import mcp_env,login,call
from test_foundation import db

def test_native_warehouse_operation_reads(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    original=env.broker._transport
    seen=[]
    state={"stocktake_status":"wait"}
    paths={CATALOG[k].path:k for k in LISTS|COUNTS}
    def handler(req):
        if req.url.path not in paths:
            return original.handle_request(req)
        key=paths[req.url.path]
        account=req.headers["cookie"][-1]
        seen.append((account,key))
        assert req.method==CATALOG[key].method and req.url.host=="www.easyboss.com"
        if key in LISTS:
            _,_,field,filters,fields,identity=LISTS[key]
            expected={k:[str(v)] for k,v in {"page":1,"pageSize":20,**filters}.items()}
            if key=="warehouse_stocktakes":expected["status"]=[state["stocktake_status"]]
            actual=parse_qs(req.url.query.decode() if req.method=="GET" else req.content.decode(),keep_blank_values=True)
            assert actual==expected
            data={field:[{identity:"ID-"+account,"private":"hidden","clientSecret":"hidden"}],"total":1}
        else:
            _,field,keys=COUNTS[key]
            assert not req.content and not req.url.query
            data={field:{k:0 for k in keys}}
        return httpx.Response(200,json={"result":"success",**data})
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    for account in ("A","B"):
        for key in LISTS|COUNTS:
            data=call(env.client,auth["access_token"],"easyboss_native_"+key,{"account_id":account})["structuredContent"]
            assert data["operation"]==key
            if key in LISTS:
                assert data["rows"]==[{LISTS[key][-1]:"ID-"+account}] and data["complete"]
            else:
                assert data["counts"]=={k:0 for k in COUNTS[key][-1]}
    assert len(seen)==22
    assert call(env.client,auth["access_token"],"easyboss_native_warehouse_stock_in",{"account_id":"A","page_size":100})["isError"]
    assert len(seen)==22
    for status in ("taking","wait_confirm","complete","cancel"):
        state["stocktake_status"]=status
        assert call(env.client,auth["access_token"],"easyboss_native_warehouse_stocktakes",{"account_id":"A","status":status})["structuredContent"]["operation"]=="warehouse_stocktakes"

@pytest.mark.parametrize("key",list(LISTS))
def test_list_shape(key):
    _,_,field,_,_,identity=LISTS[key]
    args=WarehouseGoods()
    assert output(key,{field:[],"total":0},args,[])["rows"]==[]
    for data in ({field:None,"total":0},{field:[{}],"total":1},{field:[{identity:True}],"total":1},
                 {field:[],"total":False},{field:[{identity:"X"}],"total":0},{field:[{identity:str(i)} for i in range(21)],"total":21}):
        with pytest.raises(BrokerError):
            output(key,data,args,[])

@pytest.mark.parametrize("key",list(COUNTS))
def test_counts_shape(key):
    _,field,keys=COUNTS[key]
    valid={k:0 for k in keys}
    for data in ({field:{}},{field:{**valid,keys[0]:-1}},{field:{**valid,keys[0]:False}}):
        with pytest.raises(BrokerError):
            output(key,data,Empty(),[])
