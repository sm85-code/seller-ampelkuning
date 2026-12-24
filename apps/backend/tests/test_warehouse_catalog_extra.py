import httpx
import pytest
from urllib.parse import parse_qs
from seller.easyboss import BrokerError
from seller.mcp_catalog import CATALOG,WarehouseGoods,Empty
from seller.mcp_read import output
from seller.warehouse_catalog_extra import LISTS,READS,ROOT
from test_mcp import mcp_env,login,call
from test_foundation import db

def fixture_for(key,account="A"):
    if key in LISTS:
        _,_,field,_,_,identity,_,_=LISTS[key]
        return {field:[{identity:"ID-"+account,"private":"hidden","clientSecret":"hidden"}],"total":1}
    _,_,_,group,fields,mode,_=READS[key]
    if mode=="providers":
        return {group:[{"thirdWarehouseUserId":"ID-"+account,"providerName":"Provider","providerCode":"test","name":"Test","clientSecret":"hidden","warehouseList":[{"thirdWarehouseId":"WH","warehouseName":"Warehouse","address":"hidden"}]}]}
    values={field:False if mode=="bool" else 0 if mode in ("counts","metrics") else "0" for field in fields}
    data={group:values} if group else values
    if key=="purchase_order_counts":
        data["inDraftTabAndOrderCountMap"]={k:0 for k in ("all","mergeAble","inDraft","auditFail")}
    return data

def test_native_purchase_and_warehouse_reads(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    seen=[]
    state={"warehouse":"WH","slot":"WH","mode":"ok","pending":False}
    paths={CATALOG[k].path:k for k in LISTS|READS}
    def handler(req):
        account=req.headers["cookie"][-1]
        if req.url.path==CATALOG["warehouse_list"].path:
            return httpx.Response(200,json={"result":"success","warehouseList":[{"warehouseId":state["warehouse"],"warehouseName":"Warehouse"}]})
        if req.url.path==ROOT+"setting/searchWarehouseShelfCellList":
            assert req.method=="POST"
            assert parse_qs(req.content.decode(),keep_blank_values=True)=={"warehouseShelfCellCodeRp":["ss"],"goodsSkuOuterIdsRp":["ss"],"page":["1"],"pageSize":["20"],"tab":["all"],"warehouseIds[0]":["WH"]}
            data={"warehouseShelfCellList":[{"warehouseShelfCellId":"C","warehouseId":state["slot"],"stockNum":"2","private":"hidden"}],"total":2 if state["mode"]=="page" else 1}
        elif req.url.path==ROOT+"setting/getTabAndWarehouseShelfCellCountMap":
            assert req.method=="GET" and dict(req.url.params)=={"warehouseShelfCellCodeRp":"ss","goodsSkuOuterIdsRp":"ss","warehouseIds[]":"WH"}
            data={"tabAndWarehouseShelfCellCountMap":{k:0 for k in ("all","normal","used","stock_empty")}}
        elif req.url.path in paths:
            key=paths[req.url.path];seen.append((account,key))
            assert req.method==CATALOG[key].method and req.url.host=="www.easyboss.com"
            if key in LISTS:
                spec=LISTS[key];params={spec[-2]:1,"pageSize":20,**spec[3]}
                if key=="purchase_orders" and state["pending"]:params["tab"]="hasSend"
            else:
                params=READS[key][2] or {}
            actual=parse_qs(req.url.query.decode() if req.method=="GET" else req.content.decode(),keep_blank_values=True)
            assert actual=={k:[str(v)] for k,v in params.items()},key
            data=fixture_for(key,account)
        else:return original.handle_request(req)
        return httpx.Response(200,json={"result":"fail" if state["mode"]=="fail" else "success",**data})
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    for account in ("A","B"):
        for key in LISTS|READS:
            data=call(env.client,access,"easyboss_native_"+key,{"account_id":account})["structuredContent"]
            assert data["operation"]==key and "hidden" not in str(data)
            if key in LISTS:assert data["rows"]==[{LISTS[key][5]:"ID-"+account}]
    assert len(seen)==38
    state["pending"]=True
    args={"account_id":"A","tab":"hasSend"}
    assert call(env.client,access,"easyboss_native_purchase_orders",args)["structuredContent"]["operation"]=="purchase_orders"
    assert call(env.client,access,"easyboss_native_purchase_orders",{**args,"tab":"unknown"})["isError"]
    assert len(seen)==39
    state["pending"]=False
    args={"account_id":"A","warehouse_id":"WH"}
    slot="easyboss_native_warehouse_slots";counts="easyboss_native_warehouse_slot_counts"
    assert call(env.client,access,slot,args)["structuredContent"]["rows"]==[{"warehouseShelfCellId":"C","warehouseId":"WH","stockNum":"2"}]
    assert len(call(env.client,access,counts,args)["structuredContent"]["counts"])==4
    state["slot"]="OTHER";assert call(env.client,access,slot,args)["isError"]
    state["slot"]="WH";state["mode"]="page";assert call(env.client,access,slot,args)["isError"]
    state["mode"]="fail";assert call(env.client,access,slot,args)["isError"]
    state["mode"]="ok";state["warehouse"]="OTHER";assert call(env.client,access,counts,args)["isError"]

@pytest.mark.parametrize("key",list(LISTS))
def test_list_shapes(key):
    spec=LISTS[key];field=spec[2];identity=spec[5];args=WarehouseGoods()
    assert output(key,{field:[],"total":0},args,[])["rows"]==[]
    for data in ({field:[{}],"total":1},{field:[],"total":False},{field:[{identity:"X"}],"total":0},{field:[{identity:str(i)} for i in range(21)],"total":21}):
        with pytest.raises(BrokerError):output(key,data,args,[])

@pytest.mark.parametrize("key",list(READS))
def test_read_shapes(key):
    _,_,_,group,fields,mode,_=READS[key]
    args=Empty()
    assert output(key,fixture_for(key),args,[])["operation"]==key
    if mode=="providers":
        data={group:[{"warehouseList":[]}]}
    elif mode=="counts":
        data=fixture_for(key);data[group][fields[0]]=-1
    elif mode=="bool":
        data={"isRunning":1}
    elif group:
        data={group:{}}
    else:
        data={}
    with pytest.raises(BrokerError):output(key,data,args,[])
