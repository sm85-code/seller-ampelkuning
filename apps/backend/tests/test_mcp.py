"""Offline Stage 1C protocol, OAuth and account-bound upstream regression."""
import asyncio
import base64
import os
import threading
import time
import re
from datetime import timedelta
from hashlib import sha256
from types import SimpleNamespace
from urllib.parse import parse_qs,urlsplit
import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session as DB
from seller.auth import configure,password_hash,token_digest
from seller.crypto import SecretBox
from seller.easyboss import IDENTITY,ORIGIN,ReadGuard,Denied,SessionExpired
from seller.models import User,EasyBossAccount,Session,MCPOAuthClient,MCPOAuthToken,MCPOAuthFlow,AuditLog,now
from seller.real_login import RealLoginBroker
from seller.mcp_main import app,TOOLS,WRITE_TOOLS,SYNC_TOOLS
from seller.mcp_oauth import ISSUER,RESOURCE,SCOPE
from seller.mcp_catalog import CATALOG
from test_foundation import db,cookies

PW="synthetic-only-password"
REDIRECT="https://chatgpt.com/connector/oauth/test"
V="v"*43
CH=base64.urlsafe_b64encode(sha256(V.encode()).digest()).decode().rstrip("=")

@pytest.fixture
def mcp_env(db,monkeypatch):
    for key in ("SUPER_ADMIN_EMAIL","SUPER_ADMIN_PASSWORD","SUPER_ADMIN_PASSWORD_HASH"):
        monkeypatch.delenv(key,raising=False)
    box=SecretBox(os.urandom(32))
    seen=[]
    mode={"error":None}
    relogins=[]
    class Form:
        def authenticate(self,email,password):
            assert email in ("a@example.invalid","b@example.invalid") and password==PW
            relogins.append(email)
            if mode["error"]=="expired":
                raise SessionExpired("mock persistent expiry")
            return cookies("fresh-"+email[0].upper())
    def handler(req):
        cookie=req.headers.get("cookie")
        assert cookie in ("sid=synthetic-A","sid=synthetic-B","sid=fresh-A","sid=fresh-B")
        a=cookie[-1]
        path=req.url.path
        seen.append((a,req.method,path,parse_qs(req.content.decode())))
        assert req.url.host=="www.easyboss.com" and "authorization" not in req.headers
        if (mode["error"]=="expiry-identity" and path==IDENTITY or
            mode["error"] in ("expiry-business","expiry-persistent","expiry-reason") and path!=IDENTITY):
            if "synthetic-" in cookie or mode["error"]=="expiry-persistent":
                body = {"result":"fail","reason":"账号登录失效，请重新登录"} if mode["error"]=="expiry-reason" else {"result":"fail","code":50001}
                return httpx.Response(200,json=body)
        if path==IDENTITY:
            if mode.get("fresh_mismatch") and "fresh-" in cookie:
                a="B" if a=="A" else "A"
            if mode["error"]=="identity":
                a="B" if a=="A" else "A"
            return httpx.Response(200,json={"result":"success","accountInfo":{"accountId":"up-"+a,"email":a.lower()+"@example.invalid"}})
        if mode["error"]=="redirect":
            return httpx.Response(302,headers={"location":"https://evil.invalid/"})
        if mode["error"]=="expired":
            return httpx.Response(401)
        if mode["error"]=="huge":
            return httpx.Response(200,content=b"x"*(2*1024*1024+1),headers={"content-type":"application/json"})
        if mode["error"]=="bad-rows":
            return httpx.Response(200,json={"result":True,"shopList":{}})
        if mode["error"]=="bad-row":
            return httpx.Response(200,json={"result":True,"shopList":[1]})
        if mode["error"]=="partial-shops":
            return httpx.Response(200,json={"result":True,"shopList":[{"shopId":a}],"total":2})
        if mode["error"]=="empty-shops":
            return httpx.Response(200,json={"result":True,"shopList":[],"total":0})
        if mode["error"]=="empty-fields":
            return httpx.Response(200,json={"result":True})
        if mode["error"]=="bad-json":
            return httpx.Response(200,content=b"not-json",headers={"content-type":"application/json"})
        if mode["error"]=="failed":
            return httpx.Response(200,json={"result":False,"password":"synthetic-A"})
        if path=="/api/platform/tiktok/item/item/searchBrandList":
            assert parse_qs(req.content.decode())=={"shopId":[a]}
            if mode.get("inactive_store"):
                from seller.store_operations import INACTIVE
                return httpx.Response(200,json={"result":"fail","reason":INACTIVE})
            return httpx.Response(200,json={"result":"success","brandList":[{"brandId":"0","brandName":"No Brand","authorizedStatus":"AUTHORIZED","brandStatus":"AVAILABLE"}]})
        if path==CATALOG["stores"].path:
            return httpx.Response(200,json={"result":"success","shopList":[{"shopId":a,"shopName":"Store "+a,"password":"hidden","accessToken":"hidden","status":"sid=synthetic-"+a}],"total":1})
        if path=="/api/order/package/saveOpOrderPackagesDeliveryOption" and mode.get("auto_ready"):
            assert parse_qs(req.content.decode())=={f"opOrderPackageIdAndDeliveryOptionMap[{a}]":["dropOff"],"isSetDeliverToAllWaitProcess":["0"]}
            return httpx.Response(200,json={"errorMap":{}})
        if path=="/api/order/package/shipPackages":
            assert mode.get("ready_state")=="packed"
            assert parse_qs(req.content.decode())=={"opOrderPackageIds[0]":[a],"isVirtualShipment":["0"]}
            failure=mode.get("ready_failure")
            if failure=="transport_error":
                return httpx.Response(503)
            if failure=="native_error":
                return httpx.Response(200,json={"result":"success","successCount":0,"failedCount":1,"errorMap":{a:"synthetic"}})
            if failure!="no_readback":
                mode["ready_state"]="ready_to_ship"
            return httpx.Response(200,json={"result":"success","successCount":1,"failedCount":0,"errorMap":{}})
        if path=="/api/order/package/arrangeOpOrderPackages":
            assert parse_qs(req.content.decode(),keep_blank_values=True)=={"opOrderPackageIds[0]":[a],"opOrderPackageIdAndExtInfoMap":[""]}
            if mode.get("write_gate"):
                mode["write_entered"].set()
                assert mode["write_gate"].wait(10)
            return httpx.Response(200,json={"result":"success","successOpOrderPackageIds": [] if mode.get("write_fail") else [a],"failedCount":0,"errorMap":{},"skipOpOrderPackageIdIds":[]})
        if path=="/api/order/waybill/getPackageIdAndWaybillPdfBase64Map":
            assert parse_qs(req.content.decode())=={"opOrderPackageIds[0]":[a],"type":["requestPrintWaybill"]}
            return httpx.Response(200,json={"result":"success","opPackageIdAndWaybillPdfDataBase64Map":{a:base64.b64encode(b"%PDF-1.4\n").decode()}})
        if path==CATALOG["order_counts"].path:
            return httpx.Response(200,json={"result":"success","shopAndCountMap":[
                {"shopId":a,"platform":"shopee","orderCount":4},
                {"shopId":"OTHER","platform":"shopee","orderCount":99}]})
        if path==CATALOG["tracking"].path:
            params=parse_qs(req.content.decode())
            status=params["status"][0]
            order="ORDER-"+a
            listing=[] if status=="pause" or params.get("platformOrderSns",[order])!=[order] else [{
                "opOrderPackageLogisticsTraceId":"TRACE-"+a,"opOrderPackageId":"PKG-"+a,
                "shopId":a,"logisticsNo":"RESI-"+a,"status":status,"logisticsStatus":"inTransit",
                "opOrder":{"shopId":a,"platform":"shopee","platformOrderSn":order,"buyerName":"hidden"},
                "package":{"shopId":a,"opOrderPackageId":"PKG-"+a,"logisticsCompany":"SPX"},
                "shop":{"shopId":a,"accessToken":"hidden"}}]
            return httpx.Response(200,json={"result":"success","list":listing,"total":len(listing)})
        if path=="/api/order/logistics_trace/getTraceInfo":
            assert parse_qs(req.content.decode())=={"opOrderPackageLogisticsTraceIds[0]":["TRACE-"+a]}
            return httpx.Response(200,json={"result":"success","errors":[],"traceInfoMap":{"TRACE-"+a:{
                "opOrderPackageLogisticsTraceId":"TRACE-"+a,"opOrderPackageId":"PKG-"+a,"shopId":a,
                "logisticsNo":"RESI-"+a,"traceInfo":None if mode.get("tracking_wait") else {"appTrackList":[
                    {"updateTime":1798020000,"description":"Paket dalam perjalanan","platformLogisticsStatus":"inTransit"},
                    {"updateTime":1798010000,"description":"Paket diterima kurir"}]}}}})
        if path==CATALOG["orders"].path:
            if mode.get("gate"):
                mode["entered"].set()
                assert mode["gate"].wait(15)
            orders=[{"opOrderPackageId":a,"shopId":a,"orderInfo":{"platformOrderSn":"ORDER-"+a,"orderAmount":123,"email":"private@example.invalid"},"cookie":"synthetic-"+a}]
            if "ready_state" in mode:
                orders[0].update(isSplit=0,appPackageOperateStatus="wait_ship",platformPackageStatus=mode["ready_state"],isShipped="0",logisticsNo="TEST-TRACK")
                orders[0]["orderInfo"].update(platform="lazada",shopId=a,platformOrderStatus=mode["ready_state"])
                orders[0].update(mode.get("ready_row",{}))
                orders[0]["orderInfo"].update(mode.get("ready_info",{}))
            if mode.get("stage2a"):
                orders[0].update(isSplit=0, logisticsName="JNE", packageCollectionMethod="dropoff", deliveryOption="dropOff", logisticsNo="TEST-TRACK")
                orders[0]["orderInfo"].update(platform="tiktok",shopId=a,platformOrderStatus="AWAITING_COLLECTION")
            if mode.get("auto_ready"):
                orders[0].update(isSplit=0,appPackageOperateStatus="wait_audit",platformPackageStatus="TO_FULFILL",isShipped="0",deliveryOption="pickUp",logisticsName="JNE")
                orders[0]["orderInfo"].update(platform="tiktok",shopId=a,platformOrderStatus="AWAITING_SHIPMENT")
            if mode.get("shopee_booked"):
                orders[0].update(isSplit=0,appPackageOperateStatus="wait_audit",platformPackageStatus="LOGISTICS_REQUEST_CREATED",logisticsNo="TEST-TRACK")
                orders[0]["orderInfo"].update(platform="shopee",shopId=a,platformOrderStatus="PROCESSED")
            params=parse_qs(req.content.decode())
            tab=params.get("appPackageTab",["all"])[0]
            if params.get("platform")==["shopee"] and tab in ("waitProcess","waitShip","submitPlatform"):
                if "active_queues" in mode:
                    orders=mode["active_queues"][tab]
                elif not mode.get("shopee_booked"):
                    if tab=="waitProcess":
                        orders[0]["orderInfo"].update(platform="shopee",platformOrderStatus="READY_TO_SHIP")
                    else:
                        orders=[]
                page=int(params["page"][0]);size=int(params["pageSize"][0])
                return httpx.Response(200,json={"result":"success","packageList":orders[(page-1)*size:page*size],"total":len(orders)})
            if mode["error"]=="bad-order":
                del orders[0]["shopId"]
            return httpx.Response(200,json={"result":"success","packageList":orders,"total":1})
        if path in [CATALOG[k].path for k in CATALOG if k.startswith("products_")]:
            assert parse_qs(req.content.decode())["shopId[0]"]==[a]
            items=[{"itemId":a,"title":"Product "+a,"password":"hidden","status":parse_qs(req.content.decode())["status"][0]}]
            if mode["error"]=="bad-product":
                del items[0]["itemId"]
            if mode["error"]=="duplicate-product":
                items=items+items
            return httpx.Response(200,json={"result":True,"itemList":items,"total":len(items)})
        if path==CATALOG["reports"].path:
            if mode.get("report_finance") is not None:
                return httpx.Response(200,json={"result":True,**mode["report_finance"][parse_qs(req.content.decode())["platform"][0]]})
            return httpx.Response(200,json={"result":True,"orderCount":3,"exchangedOrderAmount":100,"token":"hidden"})
        if path==CATALOG["collect_box_sources"].path:
            return httpx.Response(200,json={"result":True,"collectedSourceList":["shopee",{"sourceName":"TikTok","password":"hidden","cookie":"synthetic-A"}]})
        return httpx.Response(200,json={"result":True,"currentCnt":1,"maxLimit":10,"totalNum":10,"usedNum":1,"count":1,"unauthorizedCount":0})
    broker=RealLoginBroker(box,form_adapter=Form(),transport=httpx.MockTransport(handler))
    configure(app,db,box,broker)
    with DB(db) as d:
        d.add_all([User(id="super",email="super@example.invalid",role="super_admin",active=True,password_hash=password_hash(PW)),
                   User(id="admin",email="admin@example.invalid",role="account_admin",active=True,password_hash=password_hash(PW)),
                   User(id="staff",email="staff@example.invalid",role="staff",active=True,password_hash=password_hash(PW)),
                   User(id="inactive",email="inactive@example.invalid",role="super_admin",active=False,password_hash=password_hash(PW))])
        d.flush()
        for a in ("A","B"):
            enc=broker.seal_cookies(a,cookies("synthetic-"+a))
            d.add(EasyBossAccount(id=a,owner_id="admin",alias="Account "+a,login_email=a.lower()+"@example.invalid",upstream_id="up-"+a,
                credential_ciphertext=box.seal({"email":a.lower()+"@example.invalid","password":PW},purpose="credential",account_id=a),
                cookie_ciphertext=enc,state="active",write_enabled=True))
            d.flush()
            d.add(Session(account_id=a,cookie_ciphertext=enc))
        d.commit()
    c=TestClient(app,base_url=ISSUER)
    yield SimpleNamespace(db=db,client=c,seen=seen,mode=mode,box=box,broker=broker,relogins=relogins)
    for attr in ("engine","box","broker"):
        delattr(app.state,attr)

def register(c):
    r=c.post("/oauth/register",json={"redirect_uris":[REDIRECT],"token_endpoint_auth_method":"none"})
    assert r.status_code==201,r.text
    return r.json()["client_id"]

def authorize(c,cid,**changes):
    return c.get("/oauth/authorize",params={"client_id":cid,"redirect_uri":REDIRECT,"resource":RESOURCE,"response_type":"code",
             "scope":SCOPE,"code_challenge":CH,"code_challenge_method":"S256","state":"synthetic-state",**changes})

def consent(c,cid,email="super@example.invalid",pw=PW,**changes):
    r=authorize(c,cid)
    assert r.status_code==200,r.text
    flow=re.search('name="flow" value="([^"]+)"',r.text)[1]
    csrf=re.search('name="csrf" value="([^"]+)"',r.text)[1]
    return c.post("/oauth/authorize",data={"flow":flow,"csrf":csrf,"email":email,"password":pw,**changes},
                  headers={"Origin":ISSUER},follow_redirects=False)

def code(c,cid):
    r=consent(c,cid)
    assert r.status_code==303,r.text
    q=parse_qs(urlsplit(r.headers["location"]).query)
    assert q["state"]==["synthetic-state"] and q["iss"]==[ISSUER]
    return q["code"][0]

def exchange(c,cid,code_value,**changes):
    return c.post("/oauth/token",data={"grant_type":"authorization_code","client_id":cid,"code":code_value,
                  "redirect_uri":REDIRECT,"code_verifier":V,"resource":RESOURCE,**changes})

def refresh(c,cid,value,**changes):
    return c.post("/oauth/token",data={"grant_type":"refresh_token","client_id":cid,"refresh_token":value,"resource":RESOURCE,**changes})

def login(c):
    cid=register(c)
    r=exchange(c,cid,code(c,cid))
    assert r.status_code==200,r.text
    return cid,r.json()

def rpc(c,token,method,params=None,**changes):
    return c.post("/mcp",headers={"Authorization":"Bearer "+token},json={"jsonrpc":"2.0","id":1,"method":method,"params":params or {},**changes})

def call(c,token,name,args):
    return rpc(c,token,"tools/call",{"name":name,"arguments":args}).json()["result"]

def test_oauth_lifecycle(mcp_env):
    c=mcp_env.client
    for path in ("/.well-known/oauth-protected-resource","/.well-known/oauth-protected-resource/mcp"):
        assert c.get(path).json()["resource"]==RESOURCE
    assert c.get("/.well-known/oauth-authorization-server").json()["code_challenge_methods_supported"]==["S256"]
    assert c.get("/health").json()=={"status":"ok"}
    assert c.get("/api/auth/me").status_code==404
    for verb in ("get","post","delete"):
        r=getattr(c,verb)("/mcp")
        assert r.status_code==401 and "resource_metadata" in r.headers["www-authenticate"]
    assert rpc(c,"wrong","tools/list").status_code==401
    cid=register(c)
    for changes in ({"resource":"https://other.invalid"},{"code_challenge_method":"plain"},{"redirect_uri":"https://evil.invalid"},{"state":""},{"client_id":"unknown"}):
        assert authorize(c,cid,**changes).status_code==400
    for role in ("admin","staff","inactive","missing"):
        assert consent(c,cid,role+"@example.invalid").status_code==403
    assert consent(c,cid,pw="wrong").status_code==403
    assert consent(c,cid,csrf="wrong").status_code==403
    assert c.post("/oauth/authorize",data={}).status_code==403
    co=code(c,cid)
    for changes in ({"code_verifier":"x"*43},{"code_verifier":"short"},{"redirect_uri":"https://evil.invalid"},{"client_id":"other"},{"resource":"bad"}):
        assert exchange(c,cid,co,**changes).status_code==400
    r=exchange(c,cid,co)
    assert r.status_code==200
    value=r.json()
    assert exchange(c,cid,co).status_code==400
    access=value["access_token"]
    assert rpc(c,access,"initialize",{"protocolVersion":"2025-03-26"}).json()["result"]["protocolVersion"]=="2025-03-26"
    assert c.get("/mcp",headers={"Authorization":"Bearer "+access}).status_code==405
    assert c.delete("/mcp",headers={"Authorization":"Bearer "+access}).status_code==405
    r=refresh(c,cid,value["refresh_token"])
    assert r.status_code==200
    updated=r.json()
    assert rpc(c,access,"tools/list").status_code==401
    assert rpc(c,updated["access_token"],"ping").status_code==200
    assert refresh(c,cid,value["refresh_token"]).status_code==400
    assert rpc(c,updated["access_token"],"ping").status_code==401
    cid,value=login(c)
    with DB(mcp_env.db) as d:
        all_rows=d.scalars(select(MCPOAuthToken)).all()
        assert all(len(row.token_hash)==64 and row.token_hash not in value.values() for row in all_rows)
        assert d.get(MCPOAuthClient,cid).owner_id=="super"
    assert c.post("/oauth/revoke",data={"client_id":cid,"token":value["refresh_token"]}).status_code==200
    assert rpc(c,value["access_token"],"ping").status_code==401

def test_refresh_uses_original_audience_when_resource_omitted(mcp_env):
    c=mcp_env.client
    cid,value=login(c)
    data={"grant_type":"refresh_token","client_id":cid,"refresh_token":value["refresh_token"]}
    for resource in ("", "https://other.invalid"):
        assert c.post("/oauth/token",data={**data,"resource":resource}).json()=={"error":"invalid_target"}
    assert c.post("/oauth/token",data={**data,"client_id":"other"}).json()=={"error":"invalid_grant"}
    r=c.post("/oauth/token",data=data)
    assert r.status_code==200
    assert rpc(c,r.json()["access_token"],"ping").status_code==200
    # New authorization code exchange still requires explicit resource.
    co=code(c,cid)
    assert c.post("/oauth/token",data={"grant_type":"authorization_code","client_id":cid,"code":co,"redirect_uri":REDIRECT,"code_verifier":V}).json()=={"error":"invalid_target"}


def test_authorize_diagnostics_do_not_log_query_values(mcp_env, caplog):
    c=mcp_env.client
    cid=register(c)
    assert authorize(c,cid,resource="https://private.invalid/secret",state="private-state").status_code==400
    assert "authorize rejected: resource" in caplog.text
    assert "private.invalid" not in caplog.text and "private-state" not in caplog.text and cid not in caplog.text


def test_authorize_csp_allows_chatgpt_redirect(mcp_env):
    # Chrome applies form-action to the 303 target after the consent POST, which is chatgpt.com.
    c=mcp_env.client
    cid=register(c)
    page=authorize(c,cid)
    assert page.status_code==200
    r=consent(c,cid)
    assert r.status_code==303 and urlsplit(r.headers["location"]).netloc=="chatgpt.com"
    for res in (page,r):
        csp=res.headers["content-security-policy"]
        directive=[d.strip() for d in csp.split(";") if d.strip().startswith("form-action")]
        assert directive==["form-action 'self' https://chatgpt.com"],csp

def test_forbidden_roles_and_expiry(mcp_env):
    c=mcp_env.client
    cid,value=login(c)
    token=value["access_token"]
    for role in ("account_admin","staff"):
        with DB(mcp_env.db) as d:
            d.get(User,"super").role=role
            d.commit()
        assert rpc(c,token,"tools/list").status_code==403
        assert refresh(c,cid,value["refresh_token"]).status_code==400
    with DB(mcp_env.db) as d:
        u=d.get(User,"super")
        u.role="super_admin"
        row=d.scalar(select(MCPOAuthToken).where(MCPOAuthToken.token_hash==token_digest(token)))
        row.expires_at=now()-timedelta(seconds=1)
        d.commit()
    assert rpc(c,token,"tools/list").status_code==401
    cid,value=login(c)
    with DB(mcp_env.db) as d:
        d.get(User,"super").active=False
        d.commit()
    assert rpc(c,value["access_token"],"tools/list").status_code==401

def test_tools_and_isolation(mcp_env):
    c=mcp_env.client
    _,value=login(c)
    token=value["access_token"]
    items=rpc(c,token,"tools/list").json()["result"]["tools"]
    assert {x["name"] for x in items}==set(TOOLS) and all(x["annotations"]["readOnlyHint"] == (x["name"] not in WRITE_TOOLS | SYNC_TOOLS) for x in items)
    data=call(c,token,"easyboss_list_accounts",{})["structuredContent"]
    assert [a["id"] for a in data["accounts"]]==["A","B"] and all(a["write_enabled"] for a in data["accounts"])
    from seller.product_marketing_reads import PRODUCT_READS
    expected_products=set(PRODUCT_READS)|{
        "watermark_groups","shopee_ad_campaigns","shopee_ad_counts","shopee_ad_daily","shopee_flash_sales","shopee_flash_counts","shopee_flash_extension","picture_space_quota",
        "products_shopee","products_tiktok","products_lazada","report_product_status","report_product_sales",
        "drafts_shopee","drafts_tiktok","drafts_lazada","draft_counts_shopee","draft_counts_tiktok","draft_counts_lazada",
    }
    found=call(c,token,"easyboss_catalog_search",{"query":"product","limit":50})["structuredContent"]
    tail=call(c,token,"easyboss_catalog_search",{"query":"product","offset":50,"limit":50})["structuredContent"]
    assert found["total"]==tail["total"]==53 and {x["endpoint_id"] for x in found["matches"]+tail["matches"]}==expected_products
    first=call(c,token,"easyboss_catalog_search",{"query":"product"})["structuredContent"]
    second=call(c,token,"easyboss_catalog_search",{"query":"product","offset":20,"limit":50})["structuredContent"]
    assert first["total"]==second["total"]==53 and len(first["matches"])==20 and len(second["matches"])==33
    assert first["matches"]+second["matches"]==found["matches"]+tail["matches"]
    assert call(c,token,"easyboss_catalog_get",{"endpoint_id":"stores"})["structuredContent"]["method"]=="POST"
    assert call(c,token,"easyboss_catalog_get",{"endpoint_id":"tracking"})["structuredContent"]["evidence"]=="live_verified_2026_12_23"
    for a in ("A","B"):
        result=call(c,token,"easyboss_account_status",{"account_id":a})
        assert result["structuredContent"]["session_status"]=="verified"
        result=call(c,token,"easyboss_list_stores",{"account_id":a})
        assert result["structuredContent"]["stores"][0]["shopId"]==a and "synthetic-" not in str(result) and "hidden" not in str(result)
        result=call(c,token,"easyboss_list_orders",{"account_id":a})
        assert result["structuredContent"]["orders"][0]["platformOrderSn"]=="ORDER-"+a and "private@" not in str(result)
        result=call(c,token,"easyboss_get_order_detail",{"account_id":a,"order_number":"ORDER-"+a})
        assert result["structuredContent"]["orders"][0]["shopId"]==a
        for platform in ("shopee","tiktok","lazada"):
            result=call(c,token,"easyboss_list_products",{"account_id":a,"platform":platform})
            assert result["structuredContent"]["products"][0]["itemId"]==a
            detail=call(c,token,"easyboss_get_product_detail",{"account_id":a,"platform":platform,"item_id":a})["structuredContent"]
            assert detail["found"] and detail["product"]["itemId"]==a and detail["detail_level"]=="list_projection"
        sources=call(c,token,"easyboss_list_collect_box",{"account_id":a})["structuredContent"]
        assert sources["source_count"]==2 and sources["item_listing_available"] and "hidden" not in str(sources)
        result=call(c,token,"easyboss_get_reports",{"account_id":a,"date_from":"2026-12-01","date_to":"2026-12-02"})
        assert result["structuredContent"]["orderCount"]==3
        for key in ("collect_box_quota","collect_box_month","lazada_choice_count","warehouse_unauthorized_count"):
            assert not call(c,token,"easyboss_readonly_xhr_query",{"account_id":a,"endpoint_id":key}).get("isError")
    before=len(mcp_env.seen)
    for key in ("https://evil.invalid","/api/order/package/shipPackages","status","not-in-catalog","_automation_orders"):
        assert call(c,token,"easyboss_readonly_xhr_query",{"account_id":"A","endpoint_id":key})["isError"]
    assert call(c,token,"easyboss_list_orders",{"account_id":"A","page_size":100})["isError"]
    assert call(c,token,"easyboss_list_orders",{})["isError"]
    assert call(c,token,"easyboss_readonly_xhr_query",{"account_id":"A","endpoint_id":"products_tiktok","arguments":{"platform":"shopee"}})["isError"]
    assert call(c,token,"easyboss_readonly_xhr_query",{"account_id":"A","endpoint_id":"stores","arguments":{"url":"https://evil.invalid"}})["isError"]
    assert call(c,token,"easyboss_unknown",{"account_id":"A"})["isError"]
    assert len(mcp_env.seen)==before
    for method,path in (("POST","https://evil.invalid"),("GET",CATALOG["stores"].path),("POST","/api/order/package/shipPackages")):
        with pytest.raises(Denied):
            ReadGuard.check_mcp("stores",method,path,{})
    with DB(mcp_env.db) as d:
        logs=d.scalars(select(AuditLog)).all()
        assert len(logs)>20
        assert all("synthetic" not in str((r.operation,r.outcome,r.account_id)) for r in logs)
        assert {r.account_id for r in logs}>={"A","B"}

def test_upstream_fail_closed(mcp_env):
    c=mcp_env.client
    _,value=login(c)
    token=value["access_token"]
    for mode in ("redirect","bad-json","failed"):
        mcp_env.mode["error"]=mode
        assert call(c,token,"easyboss_list_stores",{"account_id":"A"})["isError"]
    mcp_env.mode["error"]="expired"
    assert call(c,token,"easyboss_list_stores",{"account_id":"A"})["isError"]
    mcp_env.mode["error"]="identity"
    assert call(c,token,"easyboss_account_status",{"account_id":"B"})["isError"]
    with DB(mcp_env.db) as d:
        assert d.get(EasyBossAccount,"A").state=="expired"
        assert d.get(EasyBossAccount,"B").state=="quarantined"
        assert d.get(Session,"A") is None and d.get(Session,"B") is None
    before=len(mcp_env.seen)
    assert call(c,token,"easyboss_list_stores",{"account_id":"A"})["isError"]
    assert len(mcp_env.seen)==before

@pytest.mark.parametrize("mode",["expiry-identity","expiry-business","expiry-reason"])
def test_session_auto_relogin_mcp(mcp_env,mode):
    c=mcp_env.client
    _,value=login(c)
    token=value["access_token"]
    mcp_env.mode["error"]=mode
    with DB(mcp_env.db) as d:
        old=d.get(Session,"A").cookie_ciphertext
        other=d.get(Session,"B").cookie_ciphertext
    for _ in range(2):
        result=call(c,token,"easyboss_list_stores",{"account_id":"A"})
        assert not result.get("isError")
        assert result["structuredContent"]["stores"][0]["shopId"]=="A"
    assert mcp_env.relogins==["a@example.invalid"]
    with DB(mcp_env.db) as d:
        account=d.get(EasyBossAccount,"A")
        session=d.get(Session,"A")
        assert account.state=="active" and session.cookie_ciphertext!=old
        assert account.cookie_ciphertext==session.cookie_ciphertext
        assert session.verified_at and session.expires_at is None
        assert d.get(Session,"B").cookie_ciphertext==other

@pytest.mark.parametrize("mismatch",[False,True])
def test_session_relogin_fail_closed(mcp_env,mismatch):
    c=mcp_env.client
    _,value=login(c)
    token=value["access_token"]
    mcp_env.mode.update(error="expiry-persistent",fresh_mismatch=mismatch)
    for _ in range(2):
        assert call(c,token,"easyboss_list_stores",{"account_id":"A"})["isError"]
    assert mcp_env.relogins==["a@example.invalid"]
    with DB(mcp_env.db) as d:
        assert d.get(EasyBossAccount,"A").state==("quarantined" if mismatch else "expired")
        assert d.get(Session,"A") is None

def test_missing_session_recovered(mcp_env):
    c=mcp_env.client
    _,value=login(c)
    with DB(mcp_env.db) as d:
        d.delete(d.get(Session,"A"))
        d.commit()
    result=call(c,value["access_token"],"easyboss_account_status",{"account_id":"A"})
    assert result["structuredContent"]["session_status"]=="verified"
    assert mcp_env.relogins==["a@example.invalid"]
    with DB(mcp_env.db) as d:
        assert d.get(Session,"A").cookie_ciphertext==d.get(EasyBossAccount,"A").cookie_ciphertext

def test_relogin_does_not_overwrite_revoked_account(mcp_env,monkeypatch):
    c=mcp_env.client
    _,value=login(c)
    original=mcp_env.broker._verify_easyboss_login_locked
    def changed(*args,**kwargs):
        result=original(*args,**kwargs)
        with DB(mcp_env.db) as d:
            d.get(EasyBossAccount,"A").state="revoked"
            d.commit()
        return result
    monkeypatch.setattr(mcp_env.broker,"_verify_easyboss_login_locked",changed)
    mcp_env.mode["error"]="expiry-identity"
    assert call(c,value["access_token"],"easyboss_account_status",{"account_id":"A"})["isError"]
    with DB(mcp_env.db) as d:
        assert d.get(EasyBossAccount,"A").state=="revoked"

def test_relogin_reuses_other_process_refresh(mcp_env,monkeypatch):
    from seller import mcp_read
    c=mcp_env.client
    _,value=login(c)
    original=mcp_read._refresh_guard
    def concurrent(db,aid):
        encrypted=mcp_env.broker.seal_cookies(aid,cookies("fresh-A"))
        with DB(mcp_env.db) as d:
            d.get(Session,aid).cookie_ciphertext=encrypted
            d.get(EasyBossAccount,aid).cookie_ciphertext=encrypted
            d.commit()
        original(db,aid)
    monkeypatch.setattr(mcp_read,"_refresh_guard",concurrent)
    mcp_env.mode["error"]="expiry-business"
    result=call(c,value["access_token"],"easyboss_list_stores",{"account_id":"A"})
    assert not result.get("isError")
    assert not mcp_env.relogins

def test_postgres_relogin_guard_is_nonblocking(mcp_env):
    from seller.mcp_read import _refresh_guard
    from seller.easyboss import BrokerError
    if mcp_env.db.dialect.name!="postgresql":
        pytest.skip("PostgreSQL advisory lock")
    with DB(mcp_env.db) as first, DB(mcp_env.db) as second:
        _refresh_guard(first,"A")
        _refresh_guard(second,"B")
        with pytest.raises(BrokerError):
            _refresh_guard(second,"A")
        first.commit()
        _refresh_guard(second,"A")

def test_boundary_and_protocol(mcp_env):
    c=mcp_env.client
    _,value=login(c)
    token=value["access_token"]
    for redirects in ([],["https://evil.invalid"],[REDIRECT,"https://evil.invalid"]):
        assert c.post("/oauth/register",json={"redirect_uris":redirects}).status_code==400
    assert c.post("/oauth/register",content=b"{").status_code==400
    assert c.post("/oauth/register",json={}).status_code==400
    assert c.post("/oauth/token",data={"grant_type":"unsupported"}).status_code==400
    assert c.post("/oauth/token",json={}).status_code==415
    assert c.post("/oauth/token",content="x=1&x=2",headers={"content-type":"application/x-www-form-urlencoded"}).status_code==400
    assert c.post("/oauth/token",content="x="+"a"*17000,headers={"content-type":"application/x-www-form-urlencoded"}).status_code==413
    assert c.get("/health",headers={"host":"evil.invalid"}).status_code==403
    assert c.get("/health",headers={"origin":"https://evil.invalid"}).status_code==403
    assert c.options("/mcp",headers={"origin":"https://chatgpt.com"}).status_code==204
    headers={"Authorization":"Bearer "+token}
    assert c.post("/mcp",headers=headers,content="{}").status_code==415
    assert c.post("/mcp",headers={**headers,"mcp-protocol-version":"unknown"},json={}).status_code==400
    assert c.post("/mcp",headers={**headers,"content-type":"application/json"},content="{").status_code==400
    assert c.post("/mcp",headers=headers,json=[]).status_code==400
    assert c.post("/mcp",headers=headers,json={"jsonrpc":"2.0","method":"notifications/initialized"}).status_code==202
    assert rpc(c,token,"ping",id=None).status_code==400
    assert rpc(c,token,"ping",params="invalid").json()["error"]["code"]==-32602
    assert rpc(c,token,"unknown").json()["error"]["code"]==-32601
    assert rpc(c,token,"initialize",{"protocolVersion":"unknown"}).json()["result"]["protocolVersion"]=="2025-11-25"
    assert call(c,token,"easyboss_catalog_get",{"endpoint_id":"unknown"})["isError"]
    assert rpc(c,token,"tools/call",{"name":1}).json()["result"]["isError"]

def test_more_negative_paths(mcp_env):
    c=mcp_env.client
    _,value=login(c)
    token=value["access_token"]
    for mode in ("huge","bad-rows","bad-row"):
        mcp_env.mode["error"]=mode
        assert call(c,token,"easyboss_list_stores",{"account_id":"A"})["isError"]
    mcp_env.mode["error"]="empty-fields"
    assert call(c,token,"easyboss_readonly_xhr_query",{"account_id":"A","endpoint_id":"collect_box_quota"})["isError"]
    mcp_env.mode["error"]="bad-order"
    assert call(c,token,"easyboss_list_orders",{"account_id":"A"})["isError"]
    mcp_env.mode["error"]="bad-product"
    assert call(c,token,"easyboss_list_products",{"account_id":"A"})["isError"]
    mcp_env.mode["error"]="partial-shops"
    assert call(c,token,"easyboss_list_products",{"account_id":"A"})["isError"]
    mcp_env.mode["error"]="duplicate-product"
    assert call(c,token,"easyboss_get_product_detail",{"account_id":"A","item_id":"A"})["isError"]
    mcp_env.mode["error"]="empty-shops"
    assert call(c,token,"easyboss_list_products",{"account_id":"A"})["structuredContent"]["total"]==0
    mcp_env.mode["error"]=None
    assert call(c,token,"easyboss_get_order_detail",{"account_id":"A","order_number":"ORDER-B"})["isError"]
    assert not call(c,token,"easyboss_get_product_detail",{"account_id":"A","item_id":"B"})["structuredContent"]["found"]
    assert call(c,token,"easyboss_get_reports",{"account_id":"A","date_from":"2026-01-01","date_to":"2026-03-01"})["isError"]
    with DB(mcp_env.db) as d:
        d.get(Session,"A").expires_at=now()-timedelta(seconds=1)
        d.commit()
    assert call(c,token,"easyboss_account_status",{"account_id":"A"})["structuredContent"]["session_status"]=="verified"
    assert mcp_env.relogins==["a@example.invalid"]
    assert c.get("/mcp?bad=1").status_code==403

def test_lifespan(monkeypatch):
    import seller.mcp_main as main
    called=[]
    monkeypatch.setenv("DATABASE_URL","sqlite:///synthetic-only")
    monkeypatch.setattr(main,"configure",lambda app:called.append(app))
    with TestClient(main.app,base_url=ISSUER) as c:
        assert c.get("/health").status_code==200
    assert called==[main.app]

def test_oauth_limits(mcp_env,monkeypatch):
    import seller.mcp_oauth as oauth
    c=mcp_env.client
    cid=register(c)
    monkeypatch.setattr(oauth,"MAX_CLIENTS",0)
    assert c.post("/oauth/register",json={"redirect_uris":[REDIRECT]}).status_code==503
    monkeypatch.setattr(oauth,"MAX_FLOWS",0)
    assert authorize(c,cid).status_code==503
    monkeypatch.setattr(oauth,"MAX_FLOWS",256)
    monkeypatch.setattr(oauth,"MAX_ATTEMPTS",0)
    assert consent(c,cid).status_code==429

@pytest.mark.parametrize("target",["flow","client","code","refresh"])
def test_atomic_conflict(mcp_env,monkeypatch,target):
    # Simulate a losing conditional UPDATE (concurrent consumption/revocation).
    from sqlalchemy.sql.dml import Update
    c=mcp_env.client
    cid=register(c)
    if target=="code":
        co=code(c,cid)
    if target=="refresh":
        value=exchange(c,cid,code(c,cid)).json()
    original=DB.execute
    expected={"flow":"mcp_oauth_flows","client":"mcp_oauth_clients","code":"mcp_oauth_tokens","refresh":"mcp_oauth_tokens"}[target]
    def execute(self,statement,*args,**kwargs):
        if isinstance(statement,Update) and statement.table.name==expected and (target!="refresh" or "mcp_oauth_tokens.id =" in str(statement)):
            return SimpleNamespace(rowcount=0)
        return original(self,statement,*args,**kwargs)
    monkeypatch.setattr(DB,"execute",execute)
    if target in ("flow","client"):
        assert consent(c,cid).status_code==403
    elif target=="code":
        assert exchange(c,cid,co).status_code==400
    else:
        assert refresh(c,cid,value["refresh_token"]).status_code==400
        assert rpc(c,value["access_token"],"ping").status_code==401

def test_role_change_before_output(mcp_env,monkeypatch):
    from seller import mcp_main
    c=mcp_env.client
    _,value=login(c)
    def changed(db):
        db.get(User,"super").active=False
        db.flush()
        return []
    monkeypatch.setattr(mcp_main,"list_accounts",changed)
    assert call(c,value["access_token"],"easyboss_list_accounts",{})["isError"]

def test_ciphertext_cannot_cross_accounts(mcp_env):
    c=mcp_env.client
    _,value=login(c)
    before=len(mcp_env.seen)
    with DB(mcp_env.db) as d:
        d.get(Session,"B").cookie_ciphertext=d.get(Session,"A").cookie_ciphertext
        d.commit()
    assert call(c,value["access_token"],"easyboss_list_stores",{"account_id":"B"})["isError"]
    assert len(mcp_env.seen)==before
    with DB(mcp_env.db) as d:
        assert d.get(EasyBossAccount,"B").state=="quarantined"
        assert d.get(Session,"A") is not None
    assert call(c,value["access_token"],"easyboss_list_stores",{"account_id":"A"})["structuredContent"]["stores"][0]["shopId"]=="A"
    assert call(c,value["access_token"],"easyboss_list_stores",{"account_id":["A","B"]})["isError"]


# --- Regression: seller-mcp froze (even /health) after one slow easyboss_list_orders call -------------
# Root cause: the bearer check ran synchronously on the event loop with SELECT ... FOR UPDATE on the access
# token row, and that row lock stayed held until the request finished. A second request with the same token
# blocked the whole event loop waiting for that lock, so the first request could never resume to finish.

def test_bearer_check_runs_off_event_loop_and_without_row_lock(mcp_env,monkeypatch):
    import seller.mcp_main as main
    c=mcp_env.client
    _,value=login(c)
    on_loop=[]
    real=main.principal
    def spy(request,db):
        try:
            asyncio.get_running_loop()
            on_loop.append(True)
        except RuntimeError:
            on_loop.append(False)
        return real(request,db)
    monkeypatch.setattr(main,"principal",spy)
    statements=[]
    from sqlalchemy import event
    def grab(conn,cursor,statement,*rest):
        statements.append(statement)
    event.listen(mcp_env.db,"before_cursor_execute",grab)
    try:
        assert rpc(c,value["access_token"],"tools/list").status_code==200
    finally:
        event.remove(mcp_env.db,"before_cursor_execute",grab)
    assert on_loop==[False]
    token_selects=[s for s in statements if "FROM mcp_oauth_tokens" in s and s.lstrip().startswith("SELECT")]
    assert token_selects and not any("FOR UPDATE" in s for s in token_selects)

def test_database_lock_error_returns_busy_not_500(mcp_env,monkeypatch):
    import seller.mcp_main as main
    c=mcp_env.client
    _,value=login(c)
    def boom(*a,**k):
        raise OperationalError("select 1",{},Exception("lock timeout"))
    monkeypatch.setattr(main,"run_account",boom)
    r=call(c,value["access_token"],"easyboss_list_orders",{"account_id":"A"})
    assert r["isError"] and "sibuk" in r["content"][0]["text"]
    with DB(mcp_env.db) as d:
        assert d.scalars(select(AuditLog).where(AuditLog.operation=="easyboss_list_orders").order_by(AuditLog.created_at)).all()[-1].outcome=="failed"

def test_slow_upstream_hits_deadline(mcp_env,monkeypatch):
    import seller.mcp_read as read
    c=mcp_env.client
    _,value=login(c)
    monkeypatch.setattr(read,"DEADLINE",-1.0)
    r=call(c,value["access_token"],"easyboss_list_stores",{"account_id":"A"})
    assert r["isError"]

def test_account_lock_wait_is_bounded(mcp_env,monkeypatch):
    import seller.easyboss as easyboss
    from seller.easyboss import BrokerError
    monkeypatch.setattr(easyboss,"LOCK_TIMEOUT",0.05)
    broker=mcp_env.broker
    with broker._locked("A"):
        with pytest.raises(BrokerError):
            with broker._locked("A"):
                pytest.fail("lock must not be re-entered")
    with broker._locked("A"):
        pass

def test_concurrent_calls_never_freeze_service(mcp_env):
    """A slow list_orders must not stop /health, other tool calls or a second call on the same token."""
    if mcp_env.db.dialect.name!="postgres" and mcp_env.db.dialect.name!="postgresql":
        pytest.skip("row-lock behaviour needs postgres")
    c=mcp_env.client
    _,value=login(c)
    token=value["access_token"]
    gate,entered=threading.Event(),threading.Event()
    mcp_env.mode.update(gate=gate,entered=entered)
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url=ISSUER) as ac:
            hdr={"Authorization":"Bearer "+token}
            def body(method,params=None):
                return {"jsonrpc":"2.0","id":1,"method":method,"params":params or {}}
            slow=asyncio.create_task(ac.post("/mcp",headers=hdr,json=body("tools/call",{"name":"easyboss_list_orders","arguments":{"account_id":"A"}})))
            assert await asyncio.to_thread(entered.wait,10)
            t0=time.monotonic()
            health=await asyncio.wait_for(ac.get("/health"),3)
            listing=await asyncio.wait_for(ac.post("/mcp",headers=hdr,json=body("tools/list")),3)
            stores=await asyncio.wait_for(ac.post("/mcp",headers=hdr,json=body("tools/call",{"name":"easyboss_list_stores","arguments":{"account_id":"B"}})),3)
            assert health.status_code==200 and listing.status_code==200 and "result" in stores.json()
            assert not stores.json()["result"].get("isError")
            assert time.monotonic()-t0<3
            gate.set()
            done=await asyncio.wait_for(slow,10)
            assert done.json()["result"]["structuredContent"]["orders"]
    asyncio.run(scenario())
    mcp_env.mode.pop("gate")

def test_same_account_second_call_fails_fast_when_busy(mcp_env,monkeypatch):
    import seller.easyboss as easyboss
    monkeypatch.setattr(easyboss,"LOCK_TIMEOUT",0.5)
    c=mcp_env.client
    _,value=login(c)
    token=value["access_token"]
    gate,entered=threading.Event(),threading.Event()
    mcp_env.mode.update(gate=gate,entered=entered)
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url=ISSUER) as ac:
            hdr={"Authorization":"Bearer "+token}
            def req(name):
                return ac.post("/mcp",headers=hdr,json={"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":name,"arguments":{"account_id":"A"}}})
            slow=asyncio.create_task(req("easyboss_list_orders"))
            assert await asyncio.to_thread(entered.wait,10)
            t0=time.monotonic()
            second=await asyncio.wait_for(req("easyboss_list_stores"),15)
            health=await asyncio.wait_for(ac.get("/health"),3)
            assert time.monotonic()-t0<5
            assert health.status_code==200
            assert second.status_code==200 and second.json()["result"]["isError"]
            gate.set()
            assert not (await asyncio.wait_for(slow,10)).json()["result"].get("isError")
    asyncio.run(scenario())
    mcp_env.mode.pop("gate")
    with DB(mcp_env.db) as d:
        assert "failed" in [r.outcome for r in d.scalars(select(AuditLog).where(AuditLog.operation=="easyboss_list_stores"))]


def test_integration_scope_is_opt_in_and_account_bound(mcp_env, monkeypatch):
    from seller.mcp_oauth import INTEGRATION_SCOPE
    from seller.mcp_main import INTEGRATION_TOOLS

    c = mcp_env.client
    cid = register(c)
    r = authorize(c, cid, scope=INTEGRATION_SCOPE)
    assert r.status_code == 200 and "Izinkan akses integrasi marketplace" in r.text
    flow = re.search('name="flow" value="([^"]+)"', r.text)[1]
    csrf = re.search('name="csrf" value="([^"]+)"', r.text)[1]
    r = c.post("/oauth/authorize", data={"flow": flow, "csrf": csrf, "email": "super@example.invalid", "password": PW},
               headers={"Origin": ISSUER}, follow_redirects=False)
    assert r.status_code == 303
    value = exchange(c, cid, parse_qs(urlsplit(r.headers["location"]).query)["code"][0], scope=INTEGRATION_SCOPE).json()
    assert value["scope"] == INTEGRATION_SCOPE
    assert INTEGRATION_SCOPE in c.get("/.well-known/oauth-protected-resource").json()["scopes_supported"]
    access = value["access_token"]
    names = {x["name"] for x in rpc(c, access, "tools/list").json()["result"]["tools"]}
    assert names == INTEGRATION_TOOLS and names < set(TOOLS)
    assert not names.intersection({"easyboss_readonly_xhr_query", "easyboss_native_create_stocktake"})
    monkeypatch.delenv("SELLER_ERP_MCP_ACCOUNT_ID", raising=False)
    assert call(c, access, "easyboss_list_accounts", {})["isError"]
    monkeypatch.setenv("SELLER_ERP_MCP_ACCOUNT_ID", "unknown")
    assert call(c, access, "easyboss_list_accounts", {})["isError"]
    monkeypatch.setenv("SELLER_ERP_MCP_ACCOUNT_ID", "A")
    assert [a["id"] for a in call(c, access, "easyboss_list_accounts", {})["structuredContent"]["accounts"]] == ["A"]
    before = len(mcp_env.seen)
    assert call(c, access, "easyboss_list_orders", {"account_id": "B"})["isError"]
    assert call(c, access, "easyboss_readonly_xhr_query", {"account_id": "A", "endpoint_id": "stores"})["isError"]
    assert len(mcp_env.seen) == before
    assert call(c, access, "easyboss_list_stores", {"account_id": "A"})["structuredContent"]["stores"][0]["shopId"] == "A"
    assert refresh(c, cid, value["refresh_token"], scope=SCOPE).status_code == 400
    rotated = refresh(c, cid, value["refresh_token"], scope=INTEGRATION_SCOPE).json()
    assert rotated["scope"] == INTEGRATION_SCOPE
    _, full = login(c)
    assert [a["id"] for a in call(c, full["access_token"], "easyboss_list_accounts", {})["structuredContent"]["accounts"]] == ["A", "B"]
    with DB(mcp_env.db) as d:
        d.get(EasyBossAccount, "A").read_enabled = False
        d.commit()
    assert call(c, rotated["access_token"], "easyboss_list_accounts", {})["isError"]
    with DB(mcp_env.db) as d:
        account = d.get(EasyBossAccount, "A")
        account.read_enabled = True
        account.state = "revoked"
        d.commit()
    assert call(c, rotated["access_token"], "easyboss_list_accounts", {})["isError"]
