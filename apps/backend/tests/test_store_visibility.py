from types import SimpleNamespace
from datetime import timedelta
import pytest
from sqlalchemy.orm import Session
from seller import store_visibility as vis, auto_orders as auto, marketplace_pull as mp, sync_engine as eng
from seller.models import StoreVisibility, SyncDataset, AutoOrderRule, now
from seller.easyboss import Denied
from seller.order_actions import ArrangeOrder
from test_dashboard import dashboard, get
from test_mcp import mcp_env
from test_foundation import db

def test_visibility_api_and_account_isolation(dashboard):
    env, session = dashboard
    a = session("admin")
    path = "/api/dashboard/stores/visibility"
    body = dict(account_id="A", platform="tiktok", store_id="A", hidden=True)
    env.mode["inactive_store"] = True
    assert get(a,"stores",platform="tiktok").json()["stores"] == []
    row = get(a,"stores",platform="tiktok",include_hidden=True).json()["stores"][0]
    assert row["hidden_reason"] == "inactive" and row["visibility_override"] is None
    assert session("staff").post(path,json=body).status_code == 403
    assert session("other").post(path,json=body).status_code == 403
    assert a.post(path,json={**body,"store_id":"not-a-store"}).status_code == 404
    assert a.post(path,json=body).json() == {"hidden":True}
    env.mode["inactive_store"] = False
    assert get(a,"stores",platform="tiktok").json()["stores"] == []
    row = get(a,"stores",platform="tiktok",include_hidden=True).json()["stores"][0]
    assert row["hidden_reason"] == "manual" and row["visibility_override"] is True
    assert get(a,"stores",platform="shopee").json()["stores"][0]["shopId"] == "A"
    assert get(session("other"),"stores","B",platform="tiktok").json()["stores"]
    assert a.post(path,json={**body,"hidden":False}).json() == {"hidden":False}
    env.mode["inactive_store"] = True
    shown = get(a,"stores",platform="tiktok").json()["stores"][0]
    assert shown["hidden"] is False and shown["operational_status"] == "inactive"
    with Session(env.db) as d:
        assert d.get(StoreVisibility,("A","tiktok","A")).hidden is False
        assert d.get(StoreVisibility,("A","shopee","A")) is None

def test_policy_and_reactivation(dashboard):
    env,_=dashboard
    with Session(env.db) as d:
        rows=[{"shopId":"A","status":"normal","operational_status":"inactive"},
              {"shopId":"B","status":"disabled"},{"shopId":"C","operational_status":"unknown"},
              {"shopId":"D","status":"normal"}]
        d.add(SyncDataset(account_id="A",dataset="stores:tiktok",status="success",synced_at=now(),snapshot=rows,row_count=4))
        d.add(StoreVisibility(account_id="A",platform="tiktok",store_id="D",hidden=True))
        d.add(StoreVisibility(account_id="A",platform="tiktok",store_id="B",hidden=False))
        d.commit()
        assert vis.hidden_ids(d,"A","tiktok")=={"A","D"}
        assert vis.hidden_ids(d,"B","tiktok")==set()
        assert vis.hidden_ids(d,"A","shopee")==set()
        assert [r["shopId"] for r in vis.visible_rows(d,"A","tiktok",rows)]==["B","C"]
        assert vis.filter_records(d,"A","tiktok",rows)==[rows[1],rows[2]]
        slot=d.get(SyncDataset,("A","stores:tiktok"))
        slot.snapshot=[{**rows[0],"operational_status":"active"},*rows[1:]]
        d.commit()
        assert not vis.is_hidden(d,"A","tiktok","A")
        assert vis.is_hidden(d,"A","tiktok","D")

def test_hidden_auto_rule_skips_upstream_and_guard(dashboard,monkeypatch):
    env,session=dashboard
    with Session(env.db) as d:
        d.add(AutoOrderRule(account_id="A",store_id="A",platform="tiktok",actor_id="admin",enabled=True,next_due_at=now()-timedelta(seconds=1)))
        d.add(StoreVisibility(account_id="A",platform="tiktok",store_id="A",hidden=True))
        d.commit()
        rule=d.get(AutoOrderRule,("A","A"))
        monkeypatch.setattr(auto,"within_hours",lambda _:True)
        monkeypatch.setattr(auto,"run_account",lambda *a,**kw:pytest.fail("hidden rule contacted EasyBoss"))
        with pytest.raises(Denied):
            auto.verify_store(d,env.broker,rule)
        with pytest.raises(Denied):
            auto.guard(d,ArrangeOrder(account_id="A",store_id="A",order_id="ORDER-A"),"admin",rule.generation,{}, {})
        assert auto.run_one(d,env.broker)
        assert d.get(AutoOrderRule,("A","A")).last_result["blocked_reason"]=="store_verification"
    assert session("admin").get("/api/dashboard/order-automation",params={"account_id":"A"}).json()=={"rules":[]}

def test_hidden_store_skipped_by_native_product_pull(dashboard,monkeypatch):
    env,_=dashboard
    monkeypatch.setattr(mp,"xhr",lambda *a:{"complete":True,"total":1,"stores":[{"shopId":"A","status":"normal"}]})
    monkeypatch.setattr(mp,"request_json",lambda *a:pytest.fail("hidden shop contacted"))
    with Session(env.db) as d:
        d.add(StoreVisibility(account_id="A",platform="shopee",store_id="A",hidden=True))
        d.commit()
        eng.enqueue(d,"A","products:shopee:onsale")
        aid,key,token=eng.claim(d)
        slot=d.get(SyncDataset,(aid,key))
        assert mp.step(d,env.broker,aid,key,token,eng.MANUAL,slot.requested_at)[0]=="success"

def test_legacy_lists_and_summary_hide_manual_store(dashboard):
    env,session=dashboard
    c=session("admin")
    with Session(env.db) as d:
        d.add(StoreVisibility(account_id="A",platform="shopee",store_id="A",hidden=True))
        d.commit()
    assert get(c,"stores").json()["stores"]==[]
    assert get(c,"summary").json()["store_count"]==0
    assert get(c,"orders",platform="shopee").json()["orders"]==[]
    assert get(c,"products").json()["products"]==[]
    assert get(c,"orders/ORDER-A").status_code==404

def test_native_pull_rechecks_visibility_before_next_store(dashboard,monkeypatch):
    env,_=dashboard
    monkeypatch.setattr(mp,"xhr",lambda *a:{"complete":True,"total":1,"stores":[{"shopId":"A","status":"normal"}]})
    monkeypatch.setattr(mp,"request_json",lambda *a:pytest.fail("hidden shop contacted"))
    with Session(env.db) as d:
        eng.enqueue(d,"A","products:shopee:onsale")
        aid,key,token=eng.claim(d)
        requested=d.get(SyncDataset,(aid,key)).requested_at
        assert mp.step(d,env.broker,aid,key,token,eng.MANUAL,requested)[0]=="pending"
        d.add(StoreVisibility(account_id="A",platform="shopee",store_id="A",hidden=True))
        d.commit()
        assert mp.step(d,env.broker,aid,key,token,eng.MANUAL,requested)[0]=="success"
