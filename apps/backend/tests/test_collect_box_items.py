"""Collect Box exact captured form and projection; never writes upstream."""
import httpx
import pytest
from urllib.parse import parse_qs
from seller.easyboss import BrokerError
from seller.mcp_catalog import CollectBoxItems,CATALOG
from seller.mcp_read import output
from test_mcp import mcp_env,login,call
from test_foundation import db

PATH=CATALOG["collect_box_items"].path

def test_collect_box_native_read(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    requests=[]
    def handler(req):
        if req.url.path!=PATH:
            return original.handle_request(req)
        assert req.method=="POST" and req.url.host=="www.easyboss.com"
        form=parse_qs(req.content.decode())
        assert set(form)=={"pageNo","pageSize","filter[tabPaneName]","filter[sortType]"}
        assert form["pageSize"]==["20"] and form["filter[sortType]"]==["desc"]
        account=req.headers["cookie"][-1]
        requests.append((account,form["filter[tabPaneName]"][0],form["pageNo"][0]))
        page=int(form["pageNo"][0])
        values=[{"commonCollectBoxDetailId":9007199254740993,"sourceItemId":123,"title":"Item "+account,
                 "source":"shopee","price":12345,"currency":"IDR","stock":2,"status":"ok",
                 "remark":"hidden","ownerSubAccountAliasName":"hidden","titleExtra":"hidden"}] if page==1 else []
        return httpx.Response(200,json={"result":"success","detailList":values,"total":1})
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    for account in ("A","B"):
        for tab in ("all","noClaimed","claimed","collectFail"):
            result=call(env.client,access,"easyboss_list_collect_box_items",{"account_id":account,"tab":tab})["structuredContent"]
            assert result["items"]==[{"commonCollectBoxDetailId":"9007199254740993","sourceItemId":"123",
                "title":"Item "+account,"source":"shopee","price":12345,"currency":"IDR","stock":2,"status":"ok"}]
            assert result["total"]==1 and result["complete"] and result["next_page"] is None
    result=call(env.client,access,"easyboss_readonly_xhr_query",{"account_id":"A","endpoint_id":"collect_box_items","arguments":{"page":2,"tab":"all"}})["structuredContent"]
    assert result["items"]==[] and result["page"]==2
    assert len(requests)==9 and requests[-1]==("A","all","2")
    for args in ({"tab":"unknown"},{"page_size":50},{"page":0},{"url":"https://evil.invalid"}):
        assert call(env.client,access,"easyboss_list_collect_box_items",{"account_id":"A",**args})["isError"]
    assert len(requests)==9

def test_collect_box_projection():
    a=CollectBoxItems()
    valid={"commonCollectBoxDetailId":"x","title":"sid=private"}
    result=output("collect_box_items",{"detailList":[valid],"total":1},a,["private"])
    assert result["items"][0]["title"] is None
    assert output("collect_box_items",{"detailList":[],"total":0},a,[])["items"]==[]
    page=[{"commonCollectBoxDetailId":str(i)} for i in range(20)]
    result=output("collect_box_items",{"detailList":page,"total":21},a,[])
    assert result["next_page"]==2 and not result["complete"]
    for data in ({"detailList":{},"total":0},{"detailList":[{}],"total":1},
                 {"detailList":[{"commonCollectBoxDetailId":"bad!"}],"total":1},
                 {"detailList":[valid,valid],"total":2},{"detailList":[valid],"total":0},
                 {"detailList":[],"total":-1},{"detailList":[],"total":True},
                 {"detailList":[],"total":1}):
        with pytest.raises(BrokerError):
            output("collect_box_items",data,a,[])
