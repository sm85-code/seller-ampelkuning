from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from seller import erp_operations_read as ops
from seller.erp_read_contract import ContractError
from seller.shipping_contract import ShippingInputError
from test_erp_read_service import raw, scope, setup, HEADER
from seller import erp_read_service as service
from fastapi.testclient import TestClient


def test_target_and_capabilities(monkeypatch):
    b=scope().shops[0]
    result=raw()
    call=Mock(return_value=result)
    monkeypatch.setattr(ops,"xhr",call)
    r=ops.read_capabilities(None,[],b,"O")
    assert not r["arrange_plan_ready"] and not r["writes_enabled"]
    monkeypatch.setattr(ops,"candidate",lambda *a:True)
    planner=Mock(side_effect=lambda row,info,pid,target,read:read("options"))
    monkeypatch.setattr(ops,"shipping_plan",planner)
    r=ops.read_capabilities(None,[],b,"O")
    assert r["arrange_plan_ready"] and r["method"]=="dropOff"
    assert all(c.args[2] in ("search","options") for c in call.call_args_list)
    planner.side_effect=ShippingInputError("blocked")
    assert not ops.read_capabilities(None,[],b,"O")["arrange_plan_ready"]
    result["packageList"][0]["isSplit"]=1
    assert ops.read_capabilities(None,[],b,"O")["blocked"]


def test_changed_package_and_wrong_store(monkeypatch):
    result=raw()
    changed=deepcopy(result)
    changed["packageList"][0]["opOrderPackageId"]="P2"
    call=Mock(side_effect=[result,changed])
    monkeypatch.setattr(ops,"xhr",call)
    monkeypatch.setattr(ops,"candidate",lambda *a:True)
    assert not ops.read_capabilities(None,[],scope().shops[0],"O")["arrange_plan_ready"]
    result["packageList"][0]["platformShopId"]="99"
    call.side_effect=None
    call.return_value=result
    with pytest.raises(ContractError,match="operational_identity_mismatch"):
        ops.target_order(None,[],scope().shops[0],"O")


def test_lazada_manual_packed_is_not_automatic_dispatch(monkeypatch):
    b=scope().shops[2]
    row=raw()["packageList"][0]
    row.update(platform="lazada",shopId="L",platformShopId="30",platformPackageStatus="packed",appPackageOperateStatus="wait_ship",logisticsNo="T")
    row["orderInfo"].update(platform="lazada",shopId="L",platformOrderStatus="pending")
    monkeypatch.setattr(ops,"target_order",lambda *a:(row,row["orderInfo"],"P"))
    r=ops.read_capabilities(None,[],b,"O")
    assert r["lazada_manual_ready_ship_candidate"] and not r["arrange_plan_ready"]
    assert r["method"]=="platform_default"
    row["logisticsNo"]=None
    assert not ops.read_capabilities(None,[],b,"O")["lazada_manual_ready_ship_candidate"]


def test_tracking_scope(monkeypatch):
    b=scope().shops[0]
    monkeypatch.setattr(ops,"target_order",lambda *a:({},{},"P"))
    data={"tracking":[{"platform":"shopee","shopId":"S","platformOrderSn":"O","opOrderPackageId":"P","events":[]}]}
    monkeypatch.setattr(ops,"trace_details",lambda *a:data)
    assert ops.read_tracking(None,[],b,"O")["tracking"]==data["tracking"]
    data["tracking"][0]["opOrderPackageId"]="OTHER"
    with pytest.raises(ContractError,match="tracking_scope_mismatch"):
        ops.read_tracking(None,[],b,"O")


def test_http_read_only_operations_and_internal_dispatch(monkeypatch):
    from seller import mcp_read
    db,sc,_,_=setup()
    monkeypatch.setattr(service,"Session",lambda engine:db)
    db.__enter__.return_value=db
    call=Mock(return_value={"writes_enabled":False})
    monkeypatch.setattr(service,"run_account",call)
    client=TestClient(service.create_app(None,None,sc))
    for path,key in [("capabilities","_erp_order_capabilities"),("tracking","_erp_order_tracking")]:
        url="/v1/order-"+path+"?platform=shopee&store_id=S&order_number=O"
        assert client.get(url,headers=HEADER).status_code==200
        assert call.call_args.args[3]==key
        assert client.get(url).status_code==401
        assert client.post(url,headers=HEADER).status_code==405
        monkeypatch.setattr(ops,"read_capabilities" if path=="capabilities" else "read_tracking",call)
        assert mcp_read._read_verified(db,None,SimpleNamespace(id="A"),None,[],key,{
            "platform":"shopee","store_id":"S","marketplace_shop_id":"10","order_number":"O"})=={"writes_enabled":False}


def test_explicit_read_service_mount(monkeypatch, tmp_path):
    import json
    from seller import main
    from seller.erp_read_service import load_scope
    from dataclasses import asdict
    from fastapi import FastAPI
    path = tmp_path / "scope.json"
    path.write_text(json.dumps(asdict(scope())))
    assert load_scope(path) == scope()
    for invalid in ("[]", "{}", "x"*65537):
        path.write_text(invalid)
        with pytest.raises(RuntimeError, match="Invalid ERP read"):
            load_scope(path)
    with pytest.raises(RuntimeError, match="Invalid ERP read"):
        load_scope(tmp_path/"missing")
    path.write_text(json.dumps(asdict(scope())))
    monkeypatch.setenv("SELLER_ERP_READ_SCOPE_FILE", str(path))
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("SECRET_ENCRYPTION_KEY", raising=False)
    app=FastAPI(lifespan=main.lifespan)
    with pytest.raises(RuntimeError,match="requires configured"):
        with TestClient(app):
            pass
    app.state.engine=None
    app.state.broker=None
    db,sc,_,_=setup()
    monkeypatch.setattr(service,"Session",lambda engine:db)
    db.__enter__.return_value=db
    with TestClient(app) as c:
        assert c.get("/api/internal/erp/v1/snapshot").status_code==401
        assert c.get("/api/internal/erp/v1/snapshot",headers=HEADER).status_code==200
        assert c.post("/api/internal/erp/v1/order-detail",headers=HEADER).status_code==405
    with TestClient(app) as c:
        assert c.get("/api/internal/erp/v1/snapshot",headers=HEADER).status_code==200
    monkeypatch.delenv("SELLER_ERP_READ_SCOPE_FILE")
    with TestClient(app) as c:
        assert c.get("/api/internal/erp/v1/snapshot",headers=HEADER).status_code==404
