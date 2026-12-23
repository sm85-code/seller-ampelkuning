import httpx
from urllib.parse import parse_qs
from seller.mcp_catalog import CATALOG,DRAFT_STATUSES
from test_mcp import mcp_env,login,call
from test_foundation import db

def test_native_platform_drafts(mcp_env,monkeypatch):
    env=mcp_env
    _,auth=login(env.client)
    access=auth["access_token"]
    original=env.broker._transport
    paths={v.path:k for k,v in CATALOG.items() if k.startswith(("drafts_","draft_counts_"))}
    state={"mode":"ok"}
    def handler(req):
        if req.url.path not in paths:
            return original.handle_request(req)
        key=paths[req.url.path];platform=key.split("_")[-1];account=req.headers["cookie"][-1]
        form=parse_qs(req.content.decode(),keep_blank_values=True)
        expected={"shopIds[0]":[account],"sortField":[""],"sortType":[""],"keywordType":["title"],"keywordContentRp":["ss"],"status":form["status"]}
        assert form["status"][0] in DRAFT_STATUSES and req.method=="POST"
        if key.startswith("draft_counts_"):
            assert form==expected
            counts={k:0 for k in DRAFT_STATUSES};counts["publishSuccess"]="1"
            if state["mode"]=="missing":del counts["unpublished"]
            if state["mode"]=="bad":counts["unpublished"]=-1
            data={"statusAndCntMap":counts}
        else:
            assert form=={**expected,"pageNo":["1"],"pageSize":["20"]}
            row={"collectBoxDetailId":"D","shopId":account,"platform":platform,"title":"draft","private":"hidden"}
            if state["mode"]=="wrongshop":row["shopId"]="other"
            if state["mode"]=="wrongplatform":row["platform"]="other"
            if state["mode"]=="duplicate":data={"detailList":[row,row],"total":2}
            elif state["mode"]=="badpage":data={"detailList":[row],"total":2}
            else:data={"detailList":[row],"total":1}
        return httpx.Response(200,json={"result":"success",**data})
    monkeypatch.setattr(env.broker,"_transport",httpx.MockTransport(handler))
    for platform in ("shopee","tiktok","lazada"):
        args={"account_id":"A","platform":platform}
        assert call(env.client,access,"easyboss_native_draft_counts",args)["structuredContent"]["counts"]["publishSuccess"]==1
        for status in DRAFT_STATUSES:
            data=call(env.client,access,"easyboss_native_list_drafts",{**args,"status":status})["structuredContent"]
            assert data["drafts"]==[{"collectBoxDetailId":"D","shopId":"A","platform":platform,"title":"draft"}]
    args={"account_id":"B","platform":"shopee"}
    assert call(env.client,access,"easyboss_native_list_drafts",args)["structuredContent"]["drafts"][0]["shopId"]=="B"
    for mode in ("missing","bad"):
        state["mode"]=mode
        assert call(env.client,access,"easyboss_native_draft_counts",args)["isError"]
    for mode in ("wrongshop","wrongplatform","duplicate","badpage"):
        state["mode"]=mode
        assert call(env.client,access,"easyboss_native_list_drafts",args)["isError"]
    assert call(env.client,access,"easyboss_readonly_xhr_query",{"account_id":"A","endpoint_id":"drafts_shopee","arguments":{"platform":"tiktok"}})["isError"]
    env.mode["error"]="partial-shops"
    assert call(env.client,access,"easyboss_native_list_drafts",args)["isError"]
    env.mode["error"]="empty-shops"
    assert call(env.client,access,"easyboss_native_list_drafts",args)["isError"]
