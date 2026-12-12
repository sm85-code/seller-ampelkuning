import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session as DB
from sqlalchemy.exc import OperationalError
from seller.models import AuditLog, EasyBossAccount, StaffScope, Session
from seller.mcp_main import PRODUCT_DETAIL, PRODUCT_WRITE, directory
from seller.mcp_oauth import SCOPE, LEGACY_SCOPE
from seller import product_actions
from test_dashboard import dashboard
from test_mcp import mcp_env, login, call
from test_foundation import db

TARGET = {"account_id":"A","store_id":"A","product_id":"A"}
def test_product_rest(dashboard, monkeypatch):
    e, session = dashboard
    e.mode["stage2b"] = True
    a, staff, other, admin = map(session, ("admin","staff","other","super"))
    def post(c, action="price-stock", **kw):
        return c.post("/api/dashboard/product-actions/"+action,json={**TARGET,**kw})
    assert post(a,"detail").json()["product"]["price"] == 100
    assert post(a,price=200,stock=0).json()["proposed"] == {"price":200,"stock":0}
    assert post(a).status_code==403
    assert "confirm=true" in post(a,price=2,dry_run=False).json()["detail"]
    before=len(e.seen)
    assert "belum terverifikasi" in post(a,stock=3,dry_run=False,confirm=True).json()["detail"]
    assert len(e.seen)==before
    assert post(a,product_id=1,price=2).status_code==422
    assert "itemId" in post(a,product_id=1,price=2).json()["detail"]
    assert post(a,account_id="missing",price=2).status_code==403
    assert post(other,price=2).status_code==403
    assert post(staff,price=2).status_code==403
    assert post(staff,"detail").status_code==200
    with DB(e.db) as d:
        d.get(StaffScope,("staff","A")).menus={"products":["read","write"]}
        d.commit()
    assert post(staff,price=2).status_code==200
    assert post(staff,store_id="B",price=2).status_code==403
    assert "shopId" in post(a,store_id="B",price=2).json()["detail"]
    assert "itemId" in post(a,product_id="B",price=2).json()["detail"]
    assert admin.patch("/api/admin/accounts/A",json={"write_enabled":False}).status_code==200
    assert post(a,price=2).status_code==403
    assert post(a,"detail").status_code==200
    with DB(e.db) as d:
        logs=d.scalars(select(AuditLog).where(AuditLog.operation=="product_price_stock")).all()
        assert {"started","ok","denied"} <= {l.outcome for l in logs}
        d.delete(d.get(Session,"A")); d.commit()
    assert post(a,"detail").status_code==503
    def busy(*args,**kwargs):
        raise OperationalError("query",{},RuntimeError("synthetic"))
    monkeypatch.setattr(product_actions,"access",busy)
    assert post(a,"detail").status_code==503

def test_product_mcp(mcp_env):
    e=mcp_env
    e.mode["stage2b"]=True
    _,tokens=login(e.client)
    token=tokens["access_token"]
    listing={x["name"]:x for x in directory(SCOPE)}
    assert listing[PRODUCT_WRITE]["annotations"]["readOnlyHint"] is False
    assert listing[PRODUCT_DETAIL]["annotations"]["readOnlyHint"] is True
    assert PRODUCT_WRITE not in {x["name"] for x in directory(LEGACY_SCOPE)}
    for key,field in (("account_id","easyboss_list_accounts"),("store_id","shopId"),("product_id","itemId")):
        spec=listing[PRODUCT_WRITE]["inputSchema"]["properties"][key]
        assert spec["type"]=="string" and field in spec["description"]
    assert call(e.client,token,PRODUCT_DETAIL,TARGET)["structuredContent"]["sku_available"] is False
    assert call(e.client,token,PRODUCT_WRITE,{**TARGET,"price":5})["structuredContent"]["applied"] is False
    assert "easyboss_list_products" in call(e.client,token,PRODUCT_WRITE,{**TARGET,"product_id":4})["content"][0]["text"]
    assert "belum terverifikasi" in call(e.client,token,PRODUCT_WRITE,{**TARGET,"stock":2,"dry_run":False,"confirm":True})["content"][0]["text"]
    assert e.client.get("/health").status_code==200

def test_product_upstream_failures(dashboard, monkeypatch):
    e,session=dashboard
    c=session("admin")
    def detail():
        return c.post("/api/dashboard/product-actions/detail",json=TARGET)
    e.mode["stage2b"]=True
    e.mode["error"]="redirect"
    assert detail().status_code==503
    e.mode["error"]="partial-shops"
    assert detail().status_code==403
    e.mode["error"]="duplicate-product"
    assert detail().status_code==403
    e.mode["error"]=None
    original=product_actions.access
    count=0
    def changed(*args,**kwargs):
        nonlocal count
        count+=1
        ctx, cipher=original(*args,**kwargs)
        return ctx, "changed" if count==3 else cipher
    monkeypatch.setattr(product_actions,"access",changed)
    assert detail().status_code==403
    monkeypatch.setattr(product_actions,"access",original)
    e.mode["error"]="identity"
    assert detail().status_code==403
    with DB(e.db) as d:
        assert d.get(EasyBossAccount,"A").state=="quarantined"
        assert d.get(Session,"A") is None
