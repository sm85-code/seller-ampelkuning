"""Verified finance scope: live directory, operational status and local visibility."""
from datetime import date
import pytest
from sqlalchemy.orm import Session as DB
from seller.models import SyncDataset, StoreVisibility, VerifiedStoreDirectory, now
from seller.sales_report import native_finance, report_summary, FINANCE_FIELDS
from seller.easyboss import BrokerError
from test_dashboard import dashboard
from test_foundation import db
from test_mcp import mcp_env

def test_native_finance_uses_only_verified_active_ids(dashboard,monkeypatch):
    env,_=dashboard
    from seller import mcp_read
    from seller import store_operations
    calls=[]
    directory={
        "shopee":[{"shopId":"S","platform":"shopee","status":"normal"},
                  {"shopId":"I","platform":"shopee","status":"inactive"},
                  {"shopId":"M","platform":"shopee","status":"normal"}],
        "tiktok":[{"shopId":"T","platform":"tiktok","status":"normal"},
                  {"shopId":"U","platform":"tiktok","status":"normal"}],
        "lazada":[],
    }
    values={"orderCount":2,**{key:(i+1)*100 for i,key in enumerate(FINANCE_FIELDS)}}
    def xhr(broker,cookies,key,args,ids=()):
        p=args["platform"]
        if key=="stores":
            return {"stores":directory[p],"total":len(directory[p]),"complete":True}
        assert key=="reports"
        calls.append((p,list(ids),args["basis"]))
        return values
    monkeypatch.setattr(mcp_read,"xhr",xhr)
    def unexpected(*args):
        pytest.fail("Fresh operational snapshot should be reused")
    monkeypatch.setattr(store_operations,"enrich_tiktok_stores",unexpected)
    args={"platform":"","date_from":"2026-12-19","date_to":"2026-12-25","basis":"settlement"}
    with DB(env.db) as d:
        d.add_all([
            StoreVisibility(account_id="A",platform="shopee",store_id="M",hidden=True),
            StoreVisibility(account_id="A",platform="tiktok",store_id="U",hidden=False),
            StoreVisibility(account_id="B",platform="shopee",store_id="S",hidden=True),
            VerifiedStoreDirectory(account_id="A",platform="shopee",store_ids=["S","I","M"],removed_ids=["OLD"],verified_at=now()),
            SyncDataset(account_id="A",dataset="stores:tiktok",status="success",synced_at=now(),row_count=2,
                snapshot=[{"shopId":"T","operational_status":"active"},{"shopId":"U","operational_status":"inactive"}])
        ])
        d.commit()
        result=native_finance(d,"A",env.broker,[],args)
        assert calls==[("shopee",["S"],"settlement"),("tiktok",["T"],"settlement")]
        assert result=={"shopee":values,"tiktok":values,"lazada":{"no_stores":True}}
        report=report_summary(d,"A",result,(date(2026,12,19),date(2026,12,25)),"settlement")
        assert all(report[key]==str(values[key]*2) for key in FINANCE_FIELDS)
        d.get(StoreVisibility,("A","shopee","M")).hidden=False
        d.add(StoreVisibility(account_id="A",platform="shopee",store_id="S",hidden=True))
        d.commit()
        calls.clear()
        assert native_finance(d,"A",env.broker,[],{**args,"platform":"shopee"})["shopee"]==values
        assert calls==[("shopee",["M"],"settlement")]
        d.get(StoreVisibility,("A","shopee","M")).hidden=True
        d.commit()
        calls.clear()
        assert native_finance(d,"A",env.broker,[],{**args,"platform":"shopee"})=={"shopee":{"orderCount":0}}
        assert calls==[]
        # A newly connected TikTok shop has no cached operational evidence.
        directory["tiktok"].append({"shopId":"N","platform":"tiktok","status":"normal"})
        def enrich(b,c,data):
            return {**data,"stores":[{**r,"operational_status":"active" if r["shopId"]=="N" else "inactive"} for r in data["stores"]]}
        monkeypatch.setattr(store_operations,"enrich_tiktok_stores",enrich)
        assert native_finance(d,"A",env.broker,[],{**args,"platform":"tiktok"})["tiktok"]==values
        assert calls==[("tiktok",["N"],"settlement")]
        monkeypatch.setattr(store_operations,"enrich_tiktok_stores",lambda b,c,data:{**data,"stores":[{**r,"operational_status":"unknown"} for r in data["stores"]]})
        with pytest.raises(BrokerError):
            native_finance(d,"A",env.broker,[],{**args,"platform":"tiktok"})
        assert calls==[("tiktok",["N"],"settlement")]
        monkeypatch.setattr(mcp_read,"xhr",lambda *a:{"stores":[],"total":1,"complete":False})
        with pytest.raises(BrokerError):
            native_finance(d,"A",env.broker,[],{**args,"platform":"shopee"})
