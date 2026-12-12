"""Stage 2B: synthetic HTTP responses, no real marketplace mutation."""
from copy import deepcopy
import json
from urllib.parse import parse_qs
import httpx
import pytest
from sqlalchemy.orm import Session as DB
from sqlalchemy.exc import IntegrityError, OperationalError
from seller import product_actions as p
from seller.easyboss import BrokerError, Denied
from seller.mcp_catalog import product_action_binding
from seller.mcp_main import PRODUCT_DETAIL, PRODUCT_WRITE, directory
from seller.mcp_oauth import SCOPE, LEGACY_SCOPE
from seller.models import EasyBossAccount, ProductWriteIntent, StaffScope, Session
from seller.shipping_contract import form_fields
from test_dashboard import dashboard
from test_mcp import mcp_env, login, call
from test_foundation import db

TARGET={"account_id":"A","store_id":"A","product_id":"ITEM","title":"Exact title"}

@pytest.fixture
def product_mock(dashboard,monkeypatch):
    e,session=dashboard
    state={"price":100,"stock":8,"mode":"ok","saves":[],"calls":[],"variant":False}
    old_transport=e.broker._transport
    monkeypatch.setattr(p.time,"sleep",lambda seconds: None)
    def handler(req):
        path=req.url.path
        if "/item/" not in path:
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
            assert args["shopId[0]"]==["A"]
            if state["mode"]=="readfail" and state["saves"]:
                raise httpx.ReadTimeout("synthetic")
            row={"itemId":"ITEM","platformItemId":"PLATFORM","shopId":"A","itemTitle":"Exact title","skuCount":str(len(skus)),
                 "skus":skus,"password":"never-return"}
            page=int(args["pageNo"][0])
            if state["mode"]=="pagination" and page==1:
                return httpx.Response(200,json={"result":"success","itemList":[{"itemId":"OTHER","shopId":"A"}],"total":51})
            items=[row,row] if state["mode"]=="duplicate" else [row]
            total=51 if state["mode"]=="pagination" else len(items)
            return httpx.Response(200,json={"result":"success","itemList":items,"total":total})
        if path.endswith("getItemDetail"):
            assert args=={"platformItemId":["PLATFORM"],"shopId":["A"]}
            ident="productId" if platform=="tiktok" else "platformItemId"
            return httpx.Response(200,json={"result":"success","itemDetail":{ident:"PLATFORM","title":"Exact title","cookie":"never-return"}})
        assert args["itemList[0][shopId]"]==["A"] and args["itemList[0][platformItemId]"]==["PLATFORM"]
        kind=args["batchType"][0]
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
        if state["mode"] not in ("nochange","timeout_before"):
            state[kind]=int(next(s[field] for s in new[key] if s["skuId"]=="SKU"))
        if state["mode"].startswith("timeout"):
            raise httpx.ReadTimeout("synthetic")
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

@pytest.mark.parametrize("mode,status",[("reject","not_applied"),("timeout_before","not_applied"),("timeout_after","applied"),("nochange","not_applied"),("readfail","unknown")])
def test_reconcile(product_mock,mode,status):
    e,session,state=product_mock
    c=session("admin")
    args={"platform":"tiktok","stock":4}
    dry=preview(c,**args)
    state["mode"]=mode
    result=real(c,dry,**args)
    assert result["outcomes"][0]["status"]==status
    assert result["applied"]==(status=="applied")
    if mode=="reject":
        assert "seller is inactived" in result["outcomes"][0]["message"]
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
    assert call(e.client,token,"easyboss_readonly_xhr_query",{"account_id":"A","endpoint_id":"saveBatchItemListNewValue","arguments":{}})["isError"]
    assert not state["saves"]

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
