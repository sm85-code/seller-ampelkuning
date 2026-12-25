"""Stage 2B: synthetic HTTP responses, no real marketplace mutation."""
from copy import deepcopy
import json
from urllib.parse import parse_qs
import httpx
import pytest
from sqlalchemy.orm import Session as DB
from sqlalchemy.exc import IntegrityError, OperationalError
from seller import product_actions as p
from seller.easyboss import BrokerError, Denied, SessionExpired
from seller.mcp_catalog import product_action_binding, Products
from seller.mcp_read import request_json, output
from seller.mcp_main import PRODUCT_DETAIL, PRODUCT_WRITE, directory
from seller.mcp_oauth import SCOPE, LEGACY_SCOPE
from seller.models import EasyBossAccount, ProductWriteIntent, StaffScope, Session, User
from seller.shipping_contract import form_fields
from test_dashboard import dashboard
from test_mcp import mcp_env, login, call
from test_foundation import db, cookies

TARGET={"account_id":"A","store_id":"A","product_id":"ITEM","title":"Exact title"}

@pytest.fixture
def product_mock(dashboard,monkeypatch):
    e,session=dashboard
    state={"price":100,"stock":8,"mode":"ok","saves":[],"calls":[],"variant":False,"title":"Exact title"}
    old_transport=e.broker._transport
    monkeypatch.setattr(p.time,"sleep",lambda seconds: None)
    def handler(req):
        path=req.url.path
        if "/item/" not in path or path.endswith("searchBrandList"):
            return old_transport.handle_request(req)
        assert req.method=="POST" and req.headers["X-Requested-With"]=="XMLHttpRequest"
        assert req.headers["content-type"]=="application/x-www-form-urlencoded"
        platform=path.split("/")[3]
        args=parse_qs(req.content.decode(),keep_blank_values=True)
        state["calls"].append((path,args))
        skus=[{"itemSkuId":"LOCAL","platformSkuId":"SKU","skuSubName":"One","outerSkuId":"CODE",
               "salePrice":state["price"] if platform=="shopee" else None,
               "originalPrice":state["price"],"stock":state["stock"],"secret":"do-not-project"}]
        if state["variant"]:
            skus.append({"itemSkuId":"LOCAL2","platformSkuId":"SKU2","skuSubName":"Two",
                         "salePrice":200,"originalPrice":200,"stock":3})
        if path.endswith("searchItemList"):
            if state.get("live_detail"):
                skus[0].update(salePrice=70,stock=99)
            assert args["shopId[0]"]==["A"]
            if state["mode"]=="readfail" and state["saves"]:
                raise httpx.ReadTimeout("synthetic")
            row={"itemId":"ITEM","platformItemId":"PLATFORM","shopId":"A","itemTitle":state["title"],"status":args["status"][0],"skuCount":str(len(skus)),
                 "skus":skus,"password":"never-return"}
            page=int(args["pageNo"][0])
            if state["mode"]=="pagination" and page==1:
                return httpx.Response(200,json={"result":"success","itemList":[{"itemId":"OTHER","shopId":"A","status":"onsale"}],"total":51})
            items=[row,row] if state["mode"]=="duplicate" else [row]
            total=51 if state["mode"]=="pagination" else len(items)
            return httpx.Response(200,json={"result":"success","itemList":items,"total":total})
        if path.endswith("getItemDetail"):
            if state["mode"]=="expiry-persistent" or (state["mode"]=="expiry-detail" and "synthetic-" in req.headers["cookie"]):
                return httpx.Response(200,json={"result":"fail","code":"50001"})
            assert args=={"platformItemId":["PLATFORM"],"shopId":["A"]}
            ident="productId" if platform=="tiktok" else "platformItemId"
            detail={ident:"PLATFORM","title":state["title"],"cookie":"never-return"}
            if state.get("live_detail"):
                detail["modelList"]=[{"modelId":s["platformSkuId"],"priceInfo":{"originalPrice":state["price"]},
                    "stockInfo":{"currentStock":state["stock"]}} for s in skus]
            return httpx.Response(200,json={"result":"success","itemDetail":detail})
        assert args["itemList[0][shopId]"]==["A"] and args["itemList[0][platformItemId]"]==["PLATFORM"]
        kind=args["batchType"][0]
        if kind=="title":
            old={"title":state["title"]}
            if platform=="lazada":
                old.update(platformSkuId="SKU",skuItemNum="CODE")
            if path.endswith("buildBatchItemList"):
                item={"shopId":"A","shopName":"Test shop","site":"ID","platformItemId":"PLATFORM","oldValue":old}
                return httpx.Response(200,json={"result":"success","itemList":[item]})
            assert path.endswith("saveBatchItemListNewValue")
            assert args["itemList[0][shopName]"]==["Test shop"] and args["itemList[0][site]"]==["ID"] and args["_notDialog"]==["true"]
            before=json.loads(args["itemList[0][oldValue]"][0]);after=json.loads(args["itemList[0][newValue]"][0])
            assert before==old and {k:v for k,v in after.items() if k!="title"}=={k:v for k,v in old.items() if k!="title"}
            state["saves"].append((kind,before,after))
            state["title"]=after["title"]
            return httpx.Response(200,json={"result":"success","successNum":1,"failNum":0,"errReasonMap":[]})
        field="originalPrice" if platform=="tiktok" and kind=="price" else kind
        key="skuList" if platform=="tiktok" else "skus"
        if path.endswith("buildBatchItemList"):
            entries=[]
            for sku in skus:
                val=sku["originalPrice"] if kind=="price" else sku["stock"]
                entry={"skuId":sku["platformSkuId"],field:str(val),"name":"variant","weight":15}
                if kind=="stock" and platform=="shopee":
                    entry["sellerStock"]=[{"locationId":"WH","stock":val,"ifSaleable":True}]
                if kind=="stock" and platform=="tiktok":
                    entry["stockInfos"]=[{"warehouseId":"WH","availableStock":val}]
                if kind=="stock" and platform=="lazada":
                    entry["multiWarehouseInventories"]=[{"warehouseCode":"WH","quantity":val}]
                entries.append(entry)
            if kind=="stock" and platform=="shopee":
                entries.insert(0,{"skuId":"PLATFORM","isItem":1,"stock":sum(s["stock"] for s in skus)})
            val={key:entries,"packageLength":25}
            if platform=="tiktok":
                if kind=="price":
                    val["itemOriginalPrice"]=str(state["price"])
                else:
                    stocks=[s["stock"] for s in skus]
                    val.update(itemStock=sum(stocks),minSkuStock=min(stocks),maxSkuStock=max(stocks))
            if state["mode"]=="null":
                val[key]=None
            return httpx.Response(200,json={"result":"success","itemList":[{"shopId":"A","platformItemId":"PLATFORM","oldValue":val}]})
        assert path.endswith("saveBatchItemListNewValue")
        assert set(args)=={"batchType","itemList[0][shopId]","itemList[0][platformItemId]","itemList[0][oldValue]","itemList[0][newValue]"}
        old=json.loads(args["itemList[0][oldValue]"][0]);new=json.loads(args["itemList[0][newValue]"][0])
        state["saves"].append((kind,old,new))
        assert old["packageLength"]==new["packageLength"]==25
        if state["mode"]=="reject":
            return httpx.Response(200,json={"result":"success","successNum":0,"failNum":1,"errReasonMap":{"A":{"PLATFORM":"seller is inactived"}}})
        if state["mode"]=="reject_after":
            state[kind]=int(next(s[field] for s in new[key] if s["skuId"]=="SKU"))
            return httpx.Response(200,json={"result":"success","successNum":0,"failNum":1,"errReasonMap":{"A":{"PLATFORM":"seller is inactived"}}})
        if state["mode"] not in ("nochange","timeout_before"):
            state[kind]=int(next(s[field] for s in new[key] if s["skuId"]=="SKU"))
        if state["mode"].startswith("timeout"):
            raise httpx.ReadTimeout("synthetic")
        if state["mode"]=="malformed":
            return httpx.Response(200,json={"result":"success"})
        return httpx.Response(200,json={"result":"success","successNum":1,"failNum":0,"errReasonMap":[]})
    monkeypatch.setattr(e.broker,"_transport",httpx.MockTransport(handler))
    return e,session,state

def post(c,action="price-stock",**kw):
    return c.post("/api/dashboard/product-actions/"+action,json={**TARGET,**kw})

def preview(c,**kw):
    r=post(c,**kw)
    assert r.status_code==200,r.text
    data=r.json()
    assert data["dry_run"] and not data["applied"] and isinstance(data["intent_token"],str)
    return data

def real(c,data,**kw):
    r=post(c,**kw,dry_run=False,confirm=True,intent_token=data["intent_token"])
    assert r.status_code==200,r.text
    return r.json()

@pytest.mark.parametrize("platform",["shopee","tiktok","lazada"])
@pytest.mark.parametrize("kind,value",[("price",135),("stock",0)])
def test_real_contract(product_mock,platform,kind,value):
    e,session,state=product_mock
    c=session("admin")
    detail=post(c,"detail",platform=platform)
    assert detail.status_code==200 and detail.json()["product"]["skus"][0]["platformSkuId"]=="SKU"
    assert "never-return" not in detail.text and "do-not-project" not in detail.text
    args={"platform":platform,kind:value}
    dry=preview(c,**args)
    assert dry["changes"][0]["after"]=={"SKU":value} and not state["saves"]
    assert real(c,dry,**args)["applied"]
    assert state[kind]==value and len(state["saves"])==1
    old,new=state["saves"][0][1:]
    key="skuList" if platform=="tiktok" else "skus"
    before=next(s for s in old[key] if s["skuId"]=="SKU")
    after=next(s for s in new[key] if s["skuId"]=="SKU")
    assert before["weight"]==after["weight"]==15
    if kind=="stock" and platform=="shopee":
        assert new["skus"][0]["stock"]==value and after["sellerStock"][0]["stock"]==value
    if kind=="stock" and platform=="tiktok":
        assert after["stockInfos"][0]["availableStock"]==value and new["itemStock"]==value
    if kind=="price" and platform=="tiktok":
        assert new["itemOriginalPrice"]==str(value)
    if kind=="stock" and platform=="lazada":
        assert before["multiWarehouseInventories"]==after["multiWarehouseInventories"]
    with DB(e.db) as d:
        assert d.query(ProductWriteIntent).one().status=="applied"
    # A fresh preview of the same requested value never resends.
    assert real(c,preview(c,**args),**args)["outcomes"][0]["status"]=="applied"
    assert len(state["saves"])==1

@pytest.mark.parametrize("mode,status",[("reject","not_applied"),("reject_after","unknown"),("timeout_before","not_applied"),("timeout_after","applied"),("malformed","applied"),("nochange","not_applied"),("readfail","unknown")])
def test_reconcile(product_mock,mode,status):
    e,session,state=product_mock
    c=session("admin")
    args={"platform":"tiktok","stock":4}
    dry=preview(c,**args)
    state["mode"]=mode
    result=real(c,dry,**args)
    assert result["outcomes"][0]["status"]==status
    assert result["applied"]==(status=="applied")
    if mode in ("reject","reject_after"):
        assert "seller is inactived" in result["outcomes"][0]["message"]
    if mode in ("malformed","timeout_after"):
        assert result["outcomes"][0]["reconciled"] and not result["outcomes"][0]["upstream_confirmed"]
    with DB(e.db) as d:
        assert d.query(ProductWriteIntent).one().status==status
    assert len(state["saves"])==1

def test_pagination_variant_and_policies(product_mock):
    e,session,state=product_mock
    c=session("admin");staff=session("staff");other=session("other");admin=session("super")
    state.update(mode="pagination",variant=True)
    assert post(c,"detail").status_code==200
    assert any(a.get("pageNo")==["2"] and a.get("keywordContent")==["Exact title"] for _,a in state["calls"])
    state["mode"]="ok"
    assert post(c,price=150).status_code==403
    assert post(c,price=150,item_sku_id="LOCAL",confirm=False,dry_run=False).status_code==403
    assert post(c,price=150,item_sku_id="LOCAL",confirm=True,dry_run=False).status_code==403
    args={"price":150,"stock":0,"item_sku_id":"LOCAL"}
    dry=preview(c,**args)
    assert dry["changes"][0]["after"]=={"SKU":150,"SKU2":200}
    assert post(c,**{**args,"price":151},confirm=True,dry_run=False,intent_token=dry["intent_token"]).status_code==403
    assert real(c,dry,**args)["applied"]
    assert len(state["saves"])==2
    assert post(c).status_code==403
    assert post(c,status="offline",price=2).status_code==403
    assert post(c,account_id="missing",price=2).status_code==403
    assert post(other,price=2).status_code==403
    assert post(staff,price=2).status_code==403
    assert post(staff,"detail").status_code==200
    with DB(e.db) as d:
        d.get(StaffScope,("staff","A")).menus={"products":["read","write"]};d.commit()
    assert post(staff,price=2,item_sku_id="LOCAL").status_code==200
    assert post(staff,store_id="B",price=2).status_code==403
    assert post(c,store_id="B",price=2).status_code==403
    assert admin.patch("/api/admin/accounts/A",json={"write_enabled":False}).status_code==200
    assert post(c,price=2).status_code==403
    assert post(c,"detail").status_code==200
    state["mode"]="duplicate"
    assert post(c,"detail").status_code==403
    assert len(state["saves"])==2

def test_null_lazada_and_mcp(product_mock):
    e,session,state=product_mock
    state["mode"]="null"
    assert post(session("admin"),platform="lazada",price=5).status_code==403
    assert not state["saves"]
    state["mode"]="ok"
    listing={x["name"]:x for x in directory(SCOPE)}
    assert listing[PRODUCT_WRITE]["annotations"]["readOnlyHint"] is False
    assert listing[PRODUCT_DETAIL]["annotations"]["readOnlyHint"] is True
    assert PRODUCT_WRITE not in {x["name"] for x in directory(LEGACY_SCOPE)}
    _,tokens=login(e.client)
    token=tokens["access_token"]
    assert call(e.client,token,PRODUCT_DETAIL,TARGET)["structuredContent"]["sku_available"]
    assert call(e.client,token,PRODUCT_WRITE,{**TARGET,"price":4})["structuredContent"]["dry_run"]
    assert call(e.client,token,PRODUCT_WRITE,{**TARGET,"price":4,"dry_run":False})["isError"]
    assert "itemId" in call(e.client,token,PRODUCT_WRITE,{**TARGET,"product_id":1,"price":4})["content"][0]["text"]
    assert call(e.client,token,"easyboss_readonly_xhr_query",{"account_id":"A","endpoint_id":"saveBatchItemListNewValue","arguments":{}})["isError"]
    assert not state["saves"]
    dry=call(e.client,token,PRODUCT_WRITE,{**TARGET,"price":4})["structuredContent"]
    state["mode"]="reject"
    result=call(e.client,token,PRODUCT_WRITE,{**TARGET,"price":4,"dry_run":False,"confirm":True,"intent_token":dry["intent_token"]})
    assert result["isError"] and result["structuredContent"]["outcomes"][0]["status"]=="not_applied"

def test_bad_values_and_binding():
    assert form_fields({"itemList":[{"shopId":1,"active":True}],"shopId":[5],"dry":False})=={"itemList[0][shopId]":"1","itemList[0][active]":"true","shopId[0]":"5","dry":"false"}
    with pytest.raises(Denied):product_action_binding("evil","save")
    for x in (None,True,"bad","NaN",-1,1.5,10**13):
        with pytest.raises(p.ProductDenied):p.number(x)
    for x in (None,[],[1],[{}]*1001):
        with pytest.raises(p.ProductDenied):p.object_rows(x)
    for row in ({"skuCount":"2","skus":[{}]},{"skuCount":"1","skus":[{}]},
                {"skuCount":"2","skus":[{"platformSkuId":"S","itemSkuId":"L","originalPrice":1,"stock":0}]*2}):
        with pytest.raises(p.ProductDenied):p.sku_snapshot(row)
    for result in ({},{"result":"success","successNum":True,"failNum":0,"errReasonMap":[]},
                   {"result":"success","successNum":1,"failNum":0,"errReasonMap":{"err":"x"}}):
        assert not p.strict_success(result)
    with pytest.raises(p.ProductDenied):p.detail_view({"result":"success","itemDetail":{"platformItemId":"wrong"}},"shopee","P",[])
    assert "tidak mengonfirmasi" in p.upstream_error({"errReasonMap":[]})

def test_identity_and_session_failure(product_mock,monkeypatch):
    e,session,state=product_mock
    c=session("admin")
    e.mode["error"]="redirect"
    assert post(c,"detail").status_code==503
    e.mode["error"]="partial-shops"
    assert post(c,"detail").status_code==403
    e.mode["error"]=None
    original=p.access
    count=0
    def changed(*args,**kwargs):
        nonlocal count
        count+=1
        ctx,cipher=original(*args,**kwargs)
        return ctx,"changed" if count==3 else cipher
    monkeypatch.setattr(p,"access",changed)
    assert post(c,"detail").status_code==403
    monkeypatch.setattr(p,"access",original)
    e.mode["error"]="identity"
    assert post(c,"detail").status_code==403
    with DB(e.db) as d:
        assert d.get(EasyBossAccount,"A").state=="quarantined"
        assert d.get(Session,"A") is None
    def busy(*args,**kwargs):
        raise OperationalError("query",{},RuntimeError("synthetic"))
    monkeypatch.setattr(p,"access",busy)
    assert post(c,"detail").status_code==503


def test_search_and_schema_guards(monkeypatch):
    t=p.ProductTarget(**TARGET)
    def row(**kw):
        return {"itemId":"ITEM","shopId":"A","platformItemId":"PLATFORM",**kw}
    monkeypatch.setattr(p,"xhr",lambda *a,**kw:{"products":[],"complete":True})
    with pytest.raises(p.ProductDenied,match="tidak ditemukan"):
        p.search(None,[],t,"")
    monkeypatch.setattr(p,"xhr",lambda *a,**kw:{"products":[{"itemId":"ITEM","shopId":"A"}],"complete":True})
    with pytest.raises(p.ProductDenied,match="tidak ditemukan"):
        p.search(None,[],t,"")
    monkeypatch.setattr(p,"xhr",lambda *a,**kw:{"products":[],"complete":False})
    with pytest.raises(p.ProductDenied,match="belum lengkap"):
        p.search(None,[],t,"")
    snap={"SKU":{"item_sku_id":"LOCAL","price":100,"stock":8}}
    def batch(old,**kw):
        return {"result":"success","itemList":[{"shopId":"A","platformItemId":"PLATFORM","oldValue":old,**kw}]}
    def prepare(result,kind="price",platform="shopee",snapshot=snap):
        return p.batch_values(result,p.PriceStock(**TARGET,platform=platform,price=135),"PLATFORM",kind,"SKU",snapshot,135)
    valid={"skus":[{"skuId":"SKU","price":100}]}
    for result in ({"result":"error"},batch(valid,shopId="B"),batch(None),batch({"skus":None}),
                   batch({"skus":[{"skuId":"SKU","price":100},{"skuId":"SKU2","price":100}]}),
                   batch({"skus":[{"skuId":"OTHER","price":100}]}),batch({"skus":[{"skuId":"SKU","price":99}]}),
                   batch({"skus":[{"skuId":"SKU","price":100}],"invalid":float("nan")})):
        with pytest.raises(p.ProductDenied):
            prepare(result)
    with pytest.raises(p.ProductDenied):
        prepare(batch({"skus":[{"skuId":"SKU","stock":8,"sellerStock":[{"stock":4},{"stock":4}]}]}),"stock")
    with pytest.raises(p.ProductDenied):
        prepare(batch({"skuList":[{"skuId":"SKU","stock":8}],"itemStock":8,"minSkuStock":8,"maxSkuStock":8}),"stock","tiktok")
    with pytest.raises(p.ProductDenied):
        prepare(batch({"skuList":[{"skuId":"SKU","stock":8,"stockInfos":[{"warehouseId":"W"}]}],
                       "itemStock":8,"minSkuStock":8,"maxSkuStock":8}),"stock","tiktok")
    old,new=prepare(batch({"skus":[{"skuId":"PLATFORM","isItem":1,"stock":8}]}),"stock")
    assert old["skus"][0]["stock"]==8 and new["skus"][0]["stock"]==135
    monkeypatch.setattr(p,"search",lambda *a:{"platformItemId":"OTHER"})
    assert p.observed(None,[],t,"","PLATFORM","price",{"SKU":100},{"SKU":135})=="unknown"
    monkeypatch.setattr(p,"search",lambda *a:{"platformItemId":"PLATFORM","skuCount":"1","skus":[{"itemSkuId":"LOCAL","platformSkuId":"SKU","originalPrice":222,"stock":8}]})
    monkeypatch.setattr(p,"product_xhr",lambda *a,**kw:{"result":"success","itemDetail":{"platformItemId":"PLATFORM"}})
    assert p.observed(None,[],t,"","PLATFORM","price",{"SKU":100},{"SKU":135})=="unknown"

def test_noop_and_unique_reservation(product_mock):
    e,session,state=product_mock;c=session("admin")
    assert real(c,preview(c,price=100),price=100)["outcomes"][0]["status"]=="unchanged"
    assert not state["saves"]
    def seed(value,status):
        with DB(e.db) as d:
            d.add(ProductWriteIntent(account_id="A",store_id="A",product_id="PLATFORM",kind="price",
                value_hash=p.digest(["SKU",value]),status=status,before_value={"SKU":100},after_value={"SKU":value}))
            d.commit()
    seed(110,"pending")
    assert real(c,preview(c,price=110),price=110)["outcomes"][0]["status"]=="unknown"
    # A different value cannot acquire a simultaneous or unresolved reservation.
    dry=preview(c,stock=4)
    assert post(c,stock=4,dry_run=False,confirm=True,intent_token=dry["intent_token"]).status_code==403
    assert not state["saves"]
    with DB(e.db) as d:
        assert d.query(ProductWriteIntent).count()==1
        d.add(ProductWriteIntent(account_id="A",store_id="A",product_id="PLATFORM",kind="price",
            value_hash=p.digest(["SKU",110]),status="applied",before_value={"SKU":100},after_value={"SKU":110}))
        with pytest.raises(IntegrityError):d.commit()
        d.rollback()
    # If an old terminal intent becomes uncertain while another is pending,
    # the partial unique index rejects the status update rather than opening a new write.
    seed(120,"applied")
    state["price"]=130
    result=real(c,preview(c,price=120),price=120)
    assert result["outcomes"][0]["status"]=="unknown" and not state["saves"]

def test_session_change_and_prewrite_drift(product_mock,monkeypatch):
    e,session,state=product_mock;c=session("admin")
    original=p.access
    dry=preview(c,price=135)
    def changed(*args,**kwargs):
        nonlocal count
        count+=1
        ctx,cipher=original(*args,**kwargs)
        return ctx,"changed" if count==trigger else cipher
    for trigger in (3,4,5):
        count=0
        monkeypatch.setattr(p,"access",changed)
        r=post(c,price=135,dry_run=False,confirm=True,intent_token=dry["intent_token"])
        assert r.status_code==403
        assert not state["saves"]
        with DB(e.db) as d:assert d.query(ProductWriteIntent).count()==0
    monkeypatch.setattr(p,"access",original)
    original_search=p.search
    def drift(*args,**kwargs):
        nonlocal count
        count+=1
        row=original_search(*args,**kwargs)
        if count==trigger:
            row["skus"][0]["salePrice"]=111
        return row
    for trigger in (2,3):
        count=0
        monkeypatch.setattr(p,"search",drift)
        r=post(c,price=135,dry_run=False,confirm=True,intent_token=dry["intent_token"])
        if trigger==2:
            assert r.status_code==200 and r.json()["outcomes"][0]["status"]=="unknown"
        else:
            assert r.status_code==403
        assert not state["saves"]
        with DB(e.db) as d:assert d.query(ProductWriteIntent).count()==0
    monkeypatch.setattr(p,"search",original_search)
    with DB(e.db) as d:
        d.delete(d.get(Session,"A"));d.commit()
    assert post(c,"detail").status_code==200
    assert e.relogins==["a@example.invalid"]
    with DB(e.db) as d:
        assert d.get(EasyBossAccount,"A").state=="active"
        assert d.get(Session,"A") is not None

def test_product_detail_persistent_expiry_stops_relogin(product_mock):
    e,session,state=product_mock
    state["mode"]="expiry-persistent"
    c=session("admin")
    assert post(c,"detail").status_code==503
    assert post(c,"detail").status_code==403
    assert e.relogins==["a@example.invalid"]
    assert state["saves"]==[]

def test_confirmed_product_write_expiry_never_relogs_or_replays(product_mock):
    e,session,state=product_mock
    c=session("admin")
    dry=preview(c,price=135)
    state["mode"]="expiry-detail"
    result=post(c,price=135,dry_run=False,confirm=True,intent_token=dry["intent_token"])
    assert result.status_code==503
    assert e.relogins==[]
    assert state["saves"]==[] and state["price"]==100
    with DB(e.db) as d:
        account=d.get(EasyBossAccount,"A")
        assert account.state=="expired" and account.cookie_ciphertext is None
        assert d.get(Session,"A") is None
        assert d.query(ProductWriteIntent).count()==0

def test_product_detail_relogin_mid_request(product_mock):
    e,session,state=product_mock
    state["mode"]="expiry-detail"
    assert post(session("admin"),"detail").status_code==200
    assert e.relogins==["a@example.invalid"]
    assert state["saves"]==[]

def test_rest_generic_denial_and_non_object_response(product_mock,monkeypatch):
    e,session,state=product_mock;c=session("admin")
    assert post(c,product_id=1,price=5).status_code==422
    import seller.dashboard as dashboard_module
    def denied(*args,**kwargs):
        raise Denied("synthetic")
    monkeypatch.setattr(dashboard_module,"execute_product",denied)
    assert post(c,"detail").status_code==403
    monkeypatch.setattr(e.broker,"_transport",httpx.MockTransport(lambda req:httpx.Response(200,json=[])))
    # The shared transport rejects a non-object JSON response, without exposing its contents.
    with pytest.raises(BrokerError,match="EasyBoss menolak query"):
        request_json(e.broker,cookies("synthetic-A"),"POST","/api/auth/shop/getShopList",{"platform":"shopee"})

def test_exact_numeric_ids_and_null_skus():
    large=1731404968159577438
    item={"status":"onsale","itemId":large,"platformItemId":large+1,"shopId":large+2,"skuCount":"1",
          "skus":[{"itemSkuId":large+3,"platformSkuId":large+4,"outerSkuId":17,
                   "salePrice":None,"originalPrice":100,"stock":8}]}
    result=output("products_tiktok",{"itemList":[item,{"itemId":1,"status":"onsale","skus":None}],"total":2},Products(platform="tiktok"),[])
    for platform in ("shopee","tiktok","lazada"):
        from seller.mcp_catalog import resolve,payload
        key="products_"+platform
        _,args=resolve(key,{"platform":platform,"status":"offline"})
        assert payload(key,args,["S"])["status"]=="forsale"
        assert output(key,{"itemList":[{"itemId":"P","status":"forsale"}],"total":1},args,[])["total"]==1
        with pytest.raises(BrokerError,match="Status produk native"):
            output(key,{"itemList":[{"itemId":"P","status":"onsale"}],"total":1},args,[])
    a,b=result["products"]
    assert (a["itemId"],a["platformItemId"],a["shopId"])==(str(large),str(large+1),str(large+2))
    assert a["skus"][0]["platformSkuId"]==str(large+4) and a["skus"][0]["outerSkuId"]=="17"
    assert p.sku_snapshot(a)[str(large+4)]=={"item_sku_id":str(large+3),"price":100,"stock":8}
    assert b["skus"] is None
    assert p.detail_view({"result":"success","itemDetail":{"productId":large+1}},"tiktok",str(large+1),[])["productId"]==str(large+1)


def test_stage3_staff_product_context(product_mock):
    from seller.models import AuditLog
    e, session, state = product_mock
    staff, admin = session("staff"), session("super")
    args = {"platform":"shopee","price":135}
    assert post(staff,**args).status_code == 403
    with DB(e.db) as d:
        assert d.query(ProductWriteIntent).count() == 0
        d.get(StaffScope,("staff","A")).menus={"products":["read","write"]}
        d.commit()
    assert admin.patch("/api/admin/accounts/A",json={"write_enabled":False}).status_code == 200
    assert post(staff,**args).status_code == 403
    assert admin.patch("/api/admin/accounts/A",json={"write_enabled":True}).status_code == 200
    assert post(staff,**args,store_id="B").status_code == 403
    dry=preview(staff,**args)
    assert post(staff,**args,dry_run=False,confirm=True).status_code == 403
    assert not state["saves"]
    assert real(staff,dry,**args)["applied"]
    assert len(state["saves"]) == 1
    history=staff.get("/api/activity/changes").json()
    assert history["total"] == 1
    assert history["items"][0]["before"] == {"SKU":100}
    assert history["items"][0]["after"] == {"SKU":135}
    with DB(e.db) as d:
        rows=d.query(AuditLog).filter_by(operation="product_price",outcome="started").all()
        assert len(rows)==1 and rows[0].channel=="dashboard" and rows[0].target_id=="PLATFORM"
        assert dry["intent_token"] not in str(rows[0].detail)


def test_stage3_mcp_product_channel(product_mock):
    from seller.models import AuditLog
    e, session, state = product_mock
    _,tokens=login(e.client)
    tok=tokens["access_token"]
    args={**TARGET,"platform":"shopee","price":135}
    dry=call(e.client,tok,PRODUCT_WRITE,args)["structuredContent"]
    result=call(e.client,tok,PRODUCT_WRITE,{**args,"dry_run":False,"confirm":True,"intent_token":dry["intent_token"]})
    assert result["structuredContent"]["applied"]
    with DB(e.db) as d:
        rows=d.query(AuditLog).filter(AuditLog.operation.in_([PRODUCT_WRITE,"product_price"])).all()
        assert {r.operation for r in rows}=={PRODUCT_WRITE,"product_price"}
        assert all(r.channel=="mcp" and dry["intent_token"] not in str(r.detail) for r in rows)


def test_stage3_exact_mcp_directory():
    from seller.remaining_reads import REMAINING_READS
    from seller.product_marketing_reads import PRODUCT_READS
    from seller.order_system_reads import CONFIG_READS
    from seller.warehouse_catalog_extra import LISTS as EXTRA_LISTS, READS as EXTRA_READS
    from seller.warehouse_operations import LISTS,COUNTS
    assert {t["name"] for t in directory(SCOPE)} == {
        *(f"easyboss_native_{key}" for key in REMAINING_READS | PRODUCT_READS | CONFIG_READS | EXTRA_LISTS | EXTRA_READS | LISTS | COUNTS),
        "easyboss_native_order_work_statistics","easyboss_native_outbound_business_options",
        "easyboss_native_warehouse_slots","easyboss_native_warehouse_slot_counts",
        "easyboss_product_get_detail","easyboss_product_update_price_stock","easyboss_product_update_title","easyboss_product_update_attribute",
        "easyboss_order_get_shipping_options","easyboss_order_arrange_shipment","easyboss_order_get_shipping_label",
        "easyboss_list_accounts","easyboss_account_status","easyboss_catalog_search","easyboss_catalog_get",
        "easyboss_list_stores","easyboss_list_orders","easyboss_get_order_detail","easyboss_list_products",
        "easyboss_get_product_detail","easyboss_list_collect_box","easyboss_list_collect_box_items","easyboss_get_reports","easyboss_readonly_xhr_query",
        "easyboss_native_realtime_orders","easyboss_native_hourly_sales","easyboss_native_platform_ranking",
        "easyboss_native_list_warehouses","easyboss_native_list_warehouse_shelves","easyboss_native_list_warehouse_providers",
        "easyboss_native_list_warehouse_goods","easyboss_native_warehouse_goods_counts",
        "easyboss_native_product_report","easyboss_native_sales_distribution","easyboss_native_product_sales","easyboss_native_store_report",
        "easyboss_native_list_drafts","easyboss_native_draft_counts",
        "easyboss_native_create_supplier","easyboss_native_rename_supplier","easyboss_native_delete_supplier",
        "easyboss_native_promotion_extension_settings","easyboss_native_update_promotion_extension","easyboss_native_price_warning_calculate","easyboss_native_price_warning_initialize","easyboss_native_price_warning_update","easyboss_native_move_goods_options","easyboss_native_move_goods_import",
        "easyboss_native_calculate_shopee_price_template","easyboss_native_create_shopee_price_template","easyboss_native_update_shopee_price_template",
        "easyboss_native_shopee_voucher_limits","easyboss_native_shopee_voucher_detail","easyboss_native_shopee_voucher_analysis","easyboss_native_create_shopee_voucher","easyboss_native_create_shopee_percentage_voucher","easyboss_native_edit_shopee_voucher","easyboss_native_change_shopee_voucher",
        "easyboss_native_shelf_inventory","easyboss_native_shelf_move_task","easyboss_native_move_shelf_stock","easyboss_native_create_retail_order_multi",
        "easyboss_native_aftersales_list","easyboss_native_return_receipt_records","easyboss_native_update_return_note","easyboss_native_update_return_tracking",
        "easyboss_native_marketing_campaigns","easyboss_native_change_marketing_campaign","easyboss_native_shopee_discount_detail","easyboss_native_shopee_flash_sale_detail","easyboss_native_shopee_ad_campaign_detail","easyboss_native_shopee_top_picks_detail","easyboss_native_create_shopee_top_picks","easyboss_native_edit_shopee_top_picks",
        "easyboss_native_product_draft_detail","easyboss_native_edit_shopee_product_draft","easyboss_native_other_draft_options","easyboss_native_create_other_product_draft","easyboss_native_edit_other_product_draft","easyboss_native_publish_other_product_draft","easyboss_native_shopee_draft_editor_options","easyboss_native_create_shopee_product_draft","easyboss_native_publish_shopee_product_draft","easyboss_native_publish_product_drafts_batch","easyboss_native_import_purchase_orders","easyboss_native_copy_shopee_draft","easyboss_native_copy_product_cross_platform","easyboss_native_copy_products_cross_platform_batch","easyboss_native_product_copy_tasks",
        "easyboss_native_create_purchase_draft_multi","easyboss_native_receive_purchase_order_multi","easyboss_native_edit_purchase_draft","easyboss_native_purchase_order_detail","easyboss_native_purchase_cancel_reasons","easyboss_native_cancel_purchase_order","easyboss_native_update_purchase_note",
        "easyboss_native_tiktok_promotion_detail","easyboss_native_tiktok_promotion_items","easyboss_native_stop_tiktok_promotion","easyboss_native_set_shopee_shop_boost",
        "easyboss_native_create_purchase_draft","easyboss_native_review_purchase_order","easyboss_native_receive_purchase_order","easyboss_native_change_auto_pack_rule","easyboss_native_delete_price_template","easyboss_native_toggle_shopee_boost",
        "easyboss_native_lifecycle_products","easyboss_native_change_product_lifecycle","easyboss_native_change_products_lifecycle_batch",
        "easyboss_native_export_orders","easyboss_native_finance_detail","easyboss_native_sku_sales_ranking",
        "easyboss_native_logistics_rule_list","easyboss_native_logistics_rule_detail","easyboss_native_change_logistics_rule","easyboss_native_sort_logistics_rules",
        "easyboss_native_create_shelf_slot","easyboss_native_rename_shelf_slot","easyboss_native_delete_shelf_slot","easyboss_native_recycle_shelf_slot","easyboss_native_create_stocktake","easyboss_native_stocktake_items","easyboss_native_save_stocktake_count","easyboss_native_submit_stocktake","easyboss_native_complete_stocktake","easyboss_native_shelf_list","easyboss_native_retail_goods","easyboss_native_add_shelf","easyboss_native_expand_shelf","easyboss_native_rename_shelf","easyboss_native_delete_shelf","easyboss_native_set_retail_prices","easyboss_native_set_retail_prices_batch","easyboss_native_reconfigure_empty_shelf",
        "easyboss_native_sku_match_list","easyboss_native_match_sku","easyboss_native_unmatch_sku","easyboss_native_scan_package","easyboss_native_return_detail","easyboss_native_receive_return","easyboss_native_offline_order_options","easyboss_native_create_manual_order","easyboss_native_create_retail_order","easyboss_native_stock_movement_types","easyboss_native_create_stock_in_draft","easyboss_native_create_stock_out_draft","easyboss_native_create_transfer_draft","easyboss_native_receive_transfer","easyboss_native_warehouse_transaction_detail","easyboss_native_delete_transfer","easyboss_native_transfer_stock_out","easyboss_native_delete_stock_in","easyboss_native_execute_stock_in","easyboss_native_delete_stock_out","easyboss_native_execute_stock_out",
        "easyboss_native_packaging_log","easyboss_native_batch_log","easyboss_native_stocktake_detail","easyboss_native_adjust_batch_stock","easyboss_native_start_stocktake","easyboss_native_delete_stocktake",
        "easyboss_native_add_packaging","easyboss_native_edit_packaging","easyboss_native_set_packaging_stock","easyboss_native_delete_packaging",
        "easyboss_native_collect_item_detail","easyboss_native_delete_collect_item","easyboss_native_claim_collect_item",
        "easyboss_sync_orders","easyboss_sync_products","easyboss_sync_status","easyboss_list_tracking","easyboss_get_tracking","easyboss_search_product_catalog",
        "easyboss_sync_stores","easyboss_sync_tracking","easyboss_capability_inventory","easyboss_ui_information",
        "easyboss_native_sync_orders","easyboss_native_sync_order_numbers","easyboss_native_sync_products","easyboss_native_retry_tracking","easyboss_native_reactivate_tracking","easyboss_native_order_sync_status","easyboss_native_product_sync_status",
    }
    legacy={t["name"] for t in directory(LEGACY_SCOPE)}
    assert len(legacy) == 200
    assert "easyboss_native_system_tax_settings" in legacy
    assert "easyboss_native_delete_supplier" not in legacy
    assert {"easyboss_sync_status","easyboss_list_tracking","easyboss_get_tracking"}.issubset(legacy)
    assert not {"easyboss_sync_orders","easyboss_sync_products","easyboss_sync_stores","easyboss_sync_tracking"}.intersection(legacy)

def test_shopee_live_detail_overrides_stale_listing(product_mock):
    _,session,state=product_mock
    state["live_detail"]=True
    c=session("admin")
    result=post(c,"detail",platform="shopee").json()
    assert result["product"]["stock"]==8
    assert result["product"]["skus"][0]["stock"]==8
    assert result["product"]["skus"][0]["salePrice"]==70
    assert result["product"]["skus"][0]["originalPrice"]==100
    dry=preview(c,platform="shopee",price=125,stock=6)
    assert [change["before"] for change in dry["changes"]]==[{"SKU":100},{"SKU":8}]
    assert real(c,dry,platform="shopee",price=125,stock=6)["applied"]
    assert state["price"]==125 and state["stock"]==6
    assert len(state["saves"])==2

def test_shopee_live_model_identity_guards():
    row={"skuCount":"2","skus":[{"platformSkuId":"A","itemSkuId":"L1","originalPrice":100,"stock":8},
         {"platformSkuId":"B","itemSkuId":"L2","originalPrice":200,"stock":9}]}
    a={"modelId":"A","priceInfo":{"originalPrice":150},"stockInfo":{"currentStock":7}}
    b={"modelId":"B","priceInfo":{"originalPrice":250},"stockInfo":{"currentStock":6}}
    assert p.verified_snapshot(row,"shopee",{"modelList":[a,b]})["A"]=={"item_sku_id":"L1","price":150,"stock":7}
    for models in ([a], [a,a], [a,{**b,"modelId":"C"}], [a,{**b,"priceInfo":None}], [a,{**b,"stockInfo":None}]):
        with pytest.raises(p.ProductDenied):
            p.verified_snapshot(row,"shopee",{"modelList":models})

@pytest.mark.parametrize("platform",["shopee","tiktok","lazada"])
def test_title_edit_preview_confirm_rollback(product_mock,platform):
    e,session,state=product_mock;c=session("admin")
    args={"platform":platform,"new_title":"New verified title"}
    dry=post(c,"title",**args).json()
    assert dry["dry_run"] and dry["changes"]==[{"kind":"title","before":{"title":"Exact title"},"after":{"title":"New verified title"}}]
    assert state["saves"]==[]
    assert post(c,"title",**args,dry_run=False,confirm=True).status_code==403
    assert post(c,"title",**{**args,"new_title":"Different"},dry_run=False,confirm=True,intent_token=dry["intent_token"]).status_code==403
    assert post(c,"title",**args,dry_run=False,confirm=True,intent_token=dry["intent_token"]).json()["applied"]
    assert state["title"]=="New verified title" and len(state["saves"])==1
    restore={"platform":platform,"title":"New verified title","new_title":"Exact title"}
    rollback=post(c,"title",**restore).json()
    assert post(c,"title",**restore,dry_run=False,confirm=True,intent_token=rollback["intent_token"]).json()["applied"]
    assert state["title"]=="Exact title" and len(state["saves"])==2
    assert post(session("staff"),"title",**args).status_code==403
    assert post(c,"title",**{**args,"new_title":"   "}).status_code==403
    assert post(c,"title",**{**args,"new_title":"bad\nname"}).status_code==403
    with DB(e.db) as d:
        assert {x.status for x in d.query(ProductWriteIntent)}=={"applied"}

def test_title_plan_contract_guards(monkeypatch):
    t=p.TitleChange(**TARGET,new_title="New")
    def response(item=None,result="success"):
        monkeypatch.setattr(p,"product_xhr",lambda *a,**kw:{"result":result,"itemList":[item]})
    base={"shopId":"A","platformItemId":"PLATFORM","shopName":"Toko","site":"ID","oldValue":{"title":"Exact title"}}
    for item in ({**base,"shopId":"B"},{**base,"oldValue":{"title":"Other"}},{**base,"site":None},{**base,"oldValue":None}):
        response(item)
        with pytest.raises(p.ProductDenied):p.title_plan(None,[],t,"PLATFORM",{"title":"Exact title"})
    response(base,result="fail")
    with pytest.raises(p.ProductDenied):p.title_plan(None,[],t,"PLATFORM",{"title":"Exact title"})
    lazada=t.model_copy(update={"platform":"lazada"})
    response({**base,"oldValue":{"title":"Exact title","platformSkuId":None,"skuItemNum":"A"}})
    with pytest.raises(p.ProductDenied):p.title_plan(None,[],lazada,"PLATFORM",{"title":"Exact title"})
    with pytest.raises(p.ProductDenied):p.title_plan(None,[],t,"PLATFORM",{})

def test_title_mcp_access(product_mock):
    e,_,state=product_mock
    from seller.mcp_main import PRODUCT_TITLE
    assert PRODUCT_TITLE not in {t["name"] for t in directory(LEGACY_SCOPE)}
    assert any(t["name"]==PRODUCT_TITLE and not t["annotations"]["readOnlyHint"] for t in directory(SCOPE))
    _,tokens=login(e.client)
    result=call(e.client,tokens["access_token"],PRODUCT_TITLE,{**TARGET,"new_title":"New title"})
    assert result["structuredContent"]["dry_run"] and not state["saves"]


def test_title_payload_metadata_only_for_title():
    t=p.TitleChange(**TARGET,new_title="New")
    with pytest.raises(p.ProductDenied):
        p.product_xhr(None,[],t,"build","PLATFORM","title",metadata={"shopName":"Toko","site":"ID"})

def test_title_confirm_rejects_target_and_batch_drift(product_mock,monkeypatch):
    e,session,state=product_mock;c=session("admin")
    args={"new_title":"New title"}
    dry=post(c,"title",**args).json()
    original=p.search
    calls=0
    def changed_target(*a,**kw):
        nonlocal calls
        calls+=1
        row=original(*a,**kw)
        if calls==3:
            row["platformItemId"]="OTHER"
        return row
    monkeypatch.setattr(p,"search",changed_target)
    assert post(c,"title",**args,dry_run=False,confirm=True,intent_token=dry["intent_token"]).status_code==403
    assert not state["saves"]
    monkeypatch.setattr(p,"search",original)
    original_plan=p.title_plan
    calls=0
    def changed_plan(*a,**kw):
        nonlocal calls
        calls+=1
        plan=original_plan(*a,**kw)
        if calls==2:
            plan["metadata"]={"shopName":"Different","site":"ID"}
        return plan
    monkeypatch.setattr(p,"title_plan",changed_plan)
    assert post(c,"title",**args,dry_run=False,confirm=True,intent_token=dry["intent_token"]).status_code==403
    assert not state["saves"]
    with DB(e.db) as d:
        assert d.query(ProductWriteIntent).count()==0


@pytest.mark.parametrize("mode",["ok","timeout_before"])
def test_confirmed_product_attempt_invalidates_catalog(product_mock,mode):
    from seller.models import SyncDataset,now
    e,session,state=product_mock
    c=session("admin")
    key=("A","products:shopee:onsale")
    with DB(e.db) as d:
        d.add(SyncDataset(account_id=key[0],dataset=key[1],status="success",snapshot=[{"itemId":"ITEM","shopId":"A","price":100}],row_count=1,synced_at=now(),interval_minutes=60))
        d.commit()
    dry=preview(c,platform="shopee",price=135)
    with DB(e.db) as d:
        assert d.get(SyncDataset,key).error_code is None
    state["mode"]=mode
    result=real(c,dry,platform="shopee",price=135)
    assert result["applied"]==(mode=="ok")
    with DB(e.db) as d:
        slot=d.get(SyncDataset,key)
        assert slot.status=="queued" and slot.error_code=="product_changed" and slot.snapshot[0]["price"]==100
    assert len(state["saves"])==1
