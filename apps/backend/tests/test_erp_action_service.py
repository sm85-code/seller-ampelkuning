from types import SimpleNamespace
from unittest.mock import Mock, MagicMock
from fastapi import FastAPI
from fastapi.testclient import TestClient
from seller import erp_action_service as api
from seller.models import User, EasyBossAccount
from test_erp_read_service import setup, HEADER


def test_action_scope_and_fresh_intent(monkeypatch):
    db,scope,_,objects=setup()
    objects[EasyBossAccount,"A"].owner_id="U"
    objects[EasyBossAccount,"A"].write_enabled=True
    objects[User,"U"]=SimpleNamespace(id="U",role="account_admin",active=True)
    monkeypatch.setattr(api,"Session",lambda engine:db)
    db.__enter__.return_value=db
    monkeypatch.setattr(api,"managed",lambda *a:True)
    planner=Mock(return_value={"order_number":"O","marketplace_shop_id":"10","package_id":"P"})
    execute=Mock(side_effect=[{"intent_token":"T"},{"arranged":True,"package_id":"P","method":"dropOff"}])
    monkeypatch.setattr(api,"run_account",planner)
    monkeypatch.setattr(api,"execute",execute)
    app=FastAPI()
    api.install(app,None,MagicMock(),scope)
    body={"store_id":"S","marketplace_shop_id":"10","order_number":"O","method":"dropOff"}
    with TestClient(app) as c:
        assert c.post("/v1/execute-arrange",json=body).status_code==401
        assert c.post("/v1/execute-arrange",json={**body,"marketplace_shop_id":"99"},headers=HEADER).status_code==409
        assert c.post("/v1/execute-arrange",json={**body,"store_id":"T"},headers=HEADER).status_code==409
        assert not execute.called and not planner.called
        assert c.post("/v1/execute-arrange",json=body,headers=HEADER).json()["arranged"]
        assert execute.call_count==2
        target=execute.call_args.args[4]
        assert target.confirm and not target.dry_run and target.intent_token=="T"


def test_erp_automatic_dispatch_blocks_external_rule_and_wrong_source(monkeypatch):
    db,scope,_,objects=setup()
    objects[EasyBossAccount,"A"].owner_id="U"
    objects[EasyBossAccount,"A"].write_enabled=True
    objects[User,"U"]=SimpleNamespace(id="U",role="account_admin",active=True)
    monkeypatch.setattr(api,"Session",lambda engine:db)
    db.__enter__.return_value=db
    monkeypatch.setattr(api,"managed",lambda *a:True)
    source=Mock(return_value="shopee_open_api")
    conflict=Mock(return_value=True)
    monkeypatch.setattr(api,"active_source",source)
    ownership=Mock(return_value="erp")
    monkeypatch.setattr(api,"automatic_owner",ownership)
    monkeypatch.setattr(api,"native_conflict",conflict)
    planner=Mock(return_value={"order_number":"O","marketplace_shop_id":"10","package_id":"P"})
    execute=Mock(side_effect=[{"intent_token":"T"},{"arranged":True,"package_id":"P","method":"dropOff"}])
    monkeypatch.setattr(api,"run_account",planner)
    monkeypatch.setattr(api,"execute",execute)
    app=FastAPI()
    api.install(app,None,MagicMock(),scope)
    body={"store_id":"S","marketplace_shop_id":"10","order_number":"O","method":"dropOff","automatic":True}
    with TestClient(app) as c:
        for changes in ({"method":"pickUp"},{"address_id":"1"},{"pickup_time_id":"1"},{"tracking_no":"1"},{}):
            assert c.post("/v1/execute-arrange",json={**body,**changes},headers=HEADER).status_code==409
        assert not conflict.called and not execute.called
        source.return_value="easyboss"
        assert c.post("/v1/execute-arrange",json=body,headers=HEADER).status_code==409
        assert conflict.called and not execute.called
        conflict.return_value=False
        assert c.post("/v1/execute-arrange",json=body,headers=HEADER).json()["arranged"] is True
        assert execute.call_count==2
        ownership.return_value="seller"
        assert c.post("/v1/execute-arrange",json=body,headers=HEADER).status_code==409
        assert execute.call_count==2

def test_erp_scoped_automation_reuses_existing_rule_and_worker(monkeypatch):
    from seller.models import AutoOrderRule
    from seller.easyboss import Denied
    db,scope,_,objects=setup()
    objects[EasyBossAccount,"A"].owner_id="U"
    objects[EasyBossAccount,"A"].write_enabled=True
    objects[User,"U"]=SimpleNamespace(id="U",role="account_admin",active=True)
    monkeypatch.setattr(api,"Session",lambda engine:db)
    db.__enter__.return_value=db
    monkeypatch.setattr(api.auto_order_api,"access",Mock())
    hidden=Mock(return_value=False)
    monkeypatch.setattr(api,"is_hidden",hidden)
    read=Mock(return_value={"enabled":True})
    preview=Mock(return_value={"eligible":2,"writes":0})
    save=Mock(return_value={"enabled":True})
    monkeypatch.setattr(api,"rule_view",read)
    monkeypatch.setattr(api.auto_order_api,"public_orders",Mock(return_value=[{"order_id":"O","state":"waiting_tracking"}]))
    monkeypatch.setattr(api,"managed",lambda *a:True)
    monkeypatch.setattr(api.auto_order_api,"preview_rule",preview)
    monkeypatch.setattr(api.auto_order_api,"save_rule",save)
    app=FastAPI()
    api.install(app,None,MagicMock(),scope)
    url="/v1/automation-rule"
    body={"platform":"tiktok","store_id":"T","marketplace_shop_id":"20","operation":"read"}
    with TestClient(app) as c:
        assert c.post(url,json=body).status_code==401
        for changes in ({"store_id":"X"},{"marketplace_shop_id":"21"}):
            assert c.post(url,json={**body,**changes},headers=HEADER).status_code==409
        assert c.post(url,json={**body,"platform":"shopee"},headers=HEADER).status_code==409
        shopee={**body,"platform":"shopee","store_id":"S","marketplace_shop_id":"10"}
        assert c.post(url,json=shopee,headers=HEADER).json()["result"] is None
        hidden.return_value=True
        assert c.post(url,json=body,headers=HEADER).status_code==409
        hidden.return_value=False
        assert c.post(url,json=body,headers=HEADER).json()["result"] is None
        row=SimpleNamespace(platform="lazada")
        objects[AutoOrderRule,("A","T")]=row
        assert c.post(url,json=body,headers=HEADER).status_code==409
        row.platform="tiktok"
        assert c.post(url,json=body,headers=HEADER).json()["result"]=={"enabled":True,"orders":[{"order_id":"O","state":"waiting_tracking"}]}
        assert c.post(url,json={**body,"operation":"preview"},headers=HEADER).json()["result"]["writes"]==0
        assert c.post(url,json={**body,"operation":"save","enabled":True,"confirm":True},headers=HEADER).status_code==200
        payload=save.call_args.args[0]
        assert (payload.account_id,payload.store_id,payload.platform,payload.confirm)==("A","T","tiktok",True)
        save.side_effect=Denied("test")
        assert c.post(url,json={**body,"operation":"save"},headers=HEADER).status_code==409


def test_erp_catalog_sync_uses_account_queue_and_rejects_wrong_scope(monkeypatch):
    from seller import sync_api
    from seller.models import VerifiedStoreDirectory
    db,scope,_,objects=setup()
    objects[EasyBossAccount,"A"].owner_id="U"
    objects[User,"U"]=SimpleNamespace(id="U",role="account_admin",active=True)
    monkeypatch.setattr(api,"Session",lambda engine:db)
    db.__enter__.return_value=db
    monkeypatch.setattr(api,"is_hidden",lambda *a:False)
    queue=Mock(return_value={"status":"queued"})
    monkeypatch.setattr(sync_api,"queue",queue)
    app=FastAPI()
    api.install(app,None,MagicMock(),scope)
    body={"platform":"shopee","store_id":"S","marketplace_shop_id":"10","status":"onsale"}
    with TestClient(app) as c:
        url="/v1/catalog-sync"
        assert c.post(url,json=body).status_code==401
        assert c.post(url,json={**body,"marketplace_shop_id":"99"},headers=HEADER).status_code==409
        assert c.post(url,json={**body,"status":"orders"},headers=HEADER).status_code==422
        assert not queue.called
        result=c.post(url,json=body,headers=HEADER)
        assert result.status_code==200 and result.json()["dataset"]=="products:shopee:onsale"
        payload=queue.call_args.args[0]
        assert payload.account_id=="A" and payload.dataset=="products:shopee:onsale"
        assert "interval_minutes" not in payload.model_fields_set
        objects[VerifiedStoreDirectory,("A","shopee")].store_ids=["S","other"]
        assert c.post(url,json=body,headers=HEADER).status_code==409
        assert queue.call_count==1
        # Restore the verified directory, then exercise both fail-closed guards.
        objects[VerifiedStoreDirectory,("A","shopee")].store_ids=["S"]
        actor=objects[User,"U"]
        actor.active=False
        assert c.post(url,json=body,headers=HEADER).status_code==409
        actor.active=True
        actor.role="staff"
        assert c.post(url,json=body,headers=HEADER).status_code==409
        actor.role="account_admin"
        monkeypatch.setattr(api,"is_hidden",lambda *a:True)
        assert c.post(url,json=body,headers=HEADER).status_code==409
        assert queue.call_count==1


def test_contextual_sync_bridge(monkeypatch):
    from seller import contextual_sync as cs, sync_api, tracking_monitor, auth
    from seller.models import VerifiedStoreDirectory
    from seller.easyboss import Denied
    db,scope,_,objects=setup()
    a=objects[EasyBossAccount,"A"]
    a.owner_id="U";a.write_enabled=True
    actor=SimpleNamespace(id="U",role="account_admin",active=True)
    objects[User,"U"]=actor
    monkeypatch.setattr(api,"Session",lambda engine:db)
    db.__enter__.return_value=db
    monkeypatch.setattr(api,"managed",lambda *a:True)
    monkeypatch.setattr(sync_api,"sync_access",lambda *args:a)
    monkeypatch.setattr(auth,"authorize",Mock())
    items=[{"kind":"orders","platform":None,"store_id":None,"order_numbers":[]},
           {"kind":"order_numbers","platform":"shopee","store_id":"S","order_numbers":["O"]},
           {"kind":"products","platform":"shopee","store_id":"S","order_numbers":[]},
           {"kind":"order_numbers","platform":"shopee","store_id":"outside","order_numbers":["X"]}]
    monkeypatch.setattr(cs,"status",lambda *args:items)
    queue=Mock(side_effect=lambda db,user,aid,targets:[targets[0].model_dump()])
    monkeypatch.setattr(cs,"queue",queue)
    monkeypatch.setattr(sync_api,"store_keys",Mock(return_value=["stores:shopee"]))
    status={"synced":True,"pending":False,"synced_at":None,"reason":None}
    monkeypatch.setattr(sync_api,"store_sync_view",Mock(return_value=status))
    monkeypatch.setattr(sync_api,"queue_store_sync",Mock(return_value=status))
    monkeypatch.setattr(tracking_monitor,"refresh",Mock())
    monkeypatch.setattr(tracking_monitor,"monitor",Mock(return_value={"sync":status}))
    app=FastAPI();api.install(app,None,MagicMock(),scope)
    body={"store_id":"S","marketplace_shop_id":"10","kind":"orders","operation":"status"}
    with TestClient(app) as c:
        url="/v1/contextual-sync"
        def post(**changes):return c.post(url,json={**body,**changes},headers=HEADER)
        assert c.post(url,json=body).status_code==401
        assert post(marketplace_shop_id="wrong").status_code==409
        assert post().json()["items"]==items[:2]
        assert post(kind="products").json()["items"]==[items[2]]
        assert post(kind="order_numbers").json()["items"]==[items[1]]
        assert post(operation="queue").json()["items"][0]["kind"]=="orders"
        assert post(kind="order_numbers",operation="queue",order_numbers=["O"]).json()["items"][0]["order_numbers"]==["O"]
        assert post(kind="products",operation="queue").json()["items"][0]["store_id"]=="S"
        assert post(kind="order_numbers",operation="queue",order_numbers=["bad space"]).status_code==422
        assert post(order_numbers=["O"]).status_code==409
        for kind in ("stores","tracking"):
            for op in ("status","queue"):
                assert post(kind=kind,operation=op).json()["sync"]==status
        assert tracking_monitor.refresh.call_count==1
        objects[VerifiedStoreDirectory,("A","lazada")].store_ids.append("outside")
        assert post().status_code==409
        queue.side_effect=Denied("blocked")
        assert post(kind="products",operation="queue").status_code==409
