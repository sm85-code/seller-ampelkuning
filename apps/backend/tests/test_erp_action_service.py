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
