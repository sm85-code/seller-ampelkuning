"""Isolated Ready Ship contract, exact scope and irreversible-send guards."""
import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session as DB

from seller import lazada_ready_ship as ready
from seller.easyboss import BrokerError, Denied
from seller.models import AuditLog, EasyBossAccount, NativeDispatch, OrderWriteIntent, Session, StoreVisibility, SyncDataset, now
from seller.order_actions import binding
from seller.shipping_contract import ShippingInputError, ShippingResultError
from test_dashboard import dashboard
from test_mcp import mcp_env
from test_foundation import db

PATH = "/api/dashboard/order-actions/ready-ship"
SHIP = "/api/order/package/shipPackages"
TARGET = {"account_id": "A", "store_id": "A", "order_id": "ORDER-A", "package_id": "A"}


def post(client, **changes):
    return client.post(PATH, json={**TARGET, **changes})


def confirm(client, preview, **changes):
    return post(client, dry_run=False, confirm=True, intent_token=preview["intent_token"], **changes)


def writes(env):
    return [x for x in env.seen if x[2] == SHIP]


def slot(d):
    stamp = now()
    rows = [
        {"platform": "lazada", "shopId": "A", "opOrderPackageId": "A", "platformOrderSn": "ORDER-A", "order_phase": "packed", "order_status": "to_ship", "platformPackageStatus": "packed", "orderAmount": "123"},
        {"platform": "lazada", "shopId": "A", "opOrderPackageId": "B", "platformOrderSn": "ORDER-B", "order_phase": "packed"},
    ]
    d.add(SyncDataset(account_id="A", dataset="orders:lazada", status="running", snapshot=rows,
                      row_count=2, synced_at=stamp, lease_token="synthetic-lease", lease_until=stamp,
                      requested_at=stamp, due_at=stamp, updated_at=stamp, interval_minutes=15))
    d.commit()
    return stamp


def test_ready_ship_manual_only_and_readback(dashboard):
    env, session = dashboard
    env.mode["ready_state"] = "packed"
    c = session("admin")
    assert post(session("other")).status_code == 403
    assert post(session("staff")).status_code == 403
    assert post(c, account_id="missing").status_code == 403
    assert post(c, package_id="wrong").status_code == 403
    assert post(c, store_id="wrong").status_code == 403
    assert post(c, dry_run=False).status_code == 403
    assert post(c, dry_run=False, confirm=True).status_code == 403
    assert post(c, confirm=True, platform="lazada").status_code == 422
    with DB(env.db) as d:
        stamp = slot(d)
    preview = post(c).json()
    assert preview["dry_run"] is True and preview["package_id"] == "A"
    assert not writes(env)
    # Exact actor/order/package/plan token; a new state is denied before sending.
    env.mode["ready_row"] = {"logisticsNo": "CHANGED"}
    assert confirm(c, preview).status_code == 403
    env.mode.pop("ready_row")
    assert confirm(c, preview).json() == {"dry_run": False, "ready_to_ship": True, "order_phase": "ready_to_ship"}
    assert len(writes(env)) == 1
    assert writes(env)[0][3] == {"opOrderPackageIds[0]": ["A"], "isVirtualShipment": ["0"]}
    assert env.mode["ready_state"] == "ready_to_ship"
    # Already-ready native state and a lagging packed projection are both safe.
    assert post(c).status_code == 403
    env.mode["ready_state"] = "packed"
    assert post(c).status_code == 409
    assert confirm(c, preview).status_code == 409
    assert len(writes(env)) == 1
    with DB(env.db) as d:
        dispatch = d.get(NativeDispatch, ready.reservation_key(ready.ReadyShipOrder(**TARGET)))
        assert dispatch.status == "accepted" and dispatch.action == ready.ACTION
        assert d.get(OrderWriteIntent, ("A", "A", "ORDER-A")) is None
        saved = d.get(SyncDataset, ("A", "orders:lazada"))
        assert saved.snapshot[0]["order_phase"] == "ready_to_ship"
        assert saved.snapshot[0]["orderAmount"] == "123"
        assert saved.snapshot[1]["order_phase"] == "packed"
        assert saved.synced_at.replace(tzinfo=stamp.tzinfo) == stamp
        assert saved.row_count == 2 and saved.lease_token is None
        assert saved.status in ("queued", "failed")
        assert {r.outcome for r in d.scalars(select(AuditLog).where(AuditLog.operation=="order_ready_ship"))} >= {"ok", "started", "denied"}
    from seller.activity import labels
    assert labels("order_ready_ship") == ("Konfirmasi Siap Kirim Lazada", "tulis")
    assert labels("order_ready_ship_dry_run")[1] == "pratinjau"


@pytest.mark.parametrize("state,extra", [
    ("pending", {}), ("ready_to_ship", {}), ("shipped", {}), ("packed", {"platformPackageStatus":"ready_to_ship"}),
    ("packed", {"appPackageOperateStatus":"wait_audit"}), ("packed", {"isShipped":"1"}),
    ("packed", {"logisticsNo":""}), ("packed", {"isOnHoldOrder":True}), ("packed", {"isSplit":1}),
])
def test_guard_denies_wrong_state(dashboard, state, extra):
    env, session = dashboard
    env.mode.update(ready_state=state, ready_row=extra)
    assert post(session("admin")).status_code == 403
    assert not writes(env)


def test_wrong_platform_hidden_and_readonly(dashboard):
    env, session = dashboard
    env.mode.update(ready_state="packed", ready_info={"platform":"tiktok"})
    c = session("admin")
    assert post(c).status_code == 403
    env.mode.pop("ready_info")
    with DB(env.db) as d:
        d.add(StoreVisibility(account_id="A",platform="lazada",store_id="A",hidden=True));d.commit()
    assert post(c).status_code == 403
    with DB(env.db) as d:
        d.delete(d.get(StoreVisibility,("A","lazada","A")))
        d.get(EasyBossAccount,"A").write_enabled=False;d.commit()
    assert post(c).status_code == 403
    assert not writes(env)


@pytest.mark.parametrize("failure", ["no_readback", "native_error", "transport_error"])
def test_uncertain_send_never_replays(dashboard, monkeypatch, failure):
    env, session = dashboard
    env.mode.update(ready_state="packed",ready_failure=failure)
    c = session("admin")
    monkeypatch.setattr(ready.time,"sleep",lambda _:None)
    with DB(env.db) as d:
        slot(d)
    preview = post(c).json()
    assert confirm(c, preview).status_code == 503
    assert len(writes(env)) == 1
    assert post(c).status_code == 409
    assert confirm(c, preview).status_code == 409
    assert len(writes(env)) == 1
    with DB(env.db) as d:
        assert d.get(NativeDispatch,ready.reservation_key(ready.ReadyShipOrder(**TARGET))).status == "unknown"
        s = d.get(SyncDataset,("A","orders:lazada"))
        assert s.snapshot[0]["order_phase"] == "packed" and s.error_code == "order_changed"
        assert s.lease_token is None


def test_success_without_existing_snapshot(dashboard):
    env, session = dashboard
    env.mode["ready_state"]="packed"
    c=session("admin")
    assert confirm(c,post(c).json()).status_code==200
    assert len(writes(env))==1


@pytest.mark.parametrize("when", ["session_before", "package_before", "session_after", "reservation_race", "database_error"])
def test_rechecks_release_only_unsent(dashboard, monkeypatch, when):
    env, session = dashboard
    env.mode["ready_state"]="packed"
    c=session("admin")
    preview=post(c).json()
    if when.startswith("session"):
        original=ready.access
        calls=0
        def access(*args):
            nonlocal calls
            calls+=1
            ctx,cipher=original(*args)
            return (ctx,cipher+"changed") if calls==(3 if when=="session_before" else 4) else (ctx,cipher)
        monkeypatch.setattr(ready,"access",access)
    if when=="package_before":
        original=ready.packed_plan
        calls=0
        def changed(*args):
            nonlocal calls
            calls+=1
            result=original(*args)
            return result+["changed"] if calls==2 else result
        monkeypatch.setattr(ready,"packed_plan",changed)
    if when=="reservation_race":
        original=DB.commit
        def raced(self):
            if any(isinstance(x,NativeDispatch) for x in self.new):
                raise IntegrityError("synthetic collision",{},Exception())
            return original(self)
        monkeypatch.setattr(DB,"commit",raced)
    if when=="database_error":
        def error(*args,**kwargs):
            raise OperationalError("synthetic",{},Exception())
        monkeypatch.setattr(ready,"packed_plan",error)
    response=confirm(c,preview)
    assert response.status_code=={"reservation_race":409,"database_error":503}.get(when,403)
    sent=when=="session_after"
    assert len(writes(env))==int(sent)
    with DB(env.db) as d:
        claim=d.get(NativeDispatch,ready.reservation_key(ready.ReadyShipOrder(**TARGET)))
        if sent: assert claim.status=="unknown"
        else: assert claim is None


def test_identity_and_presend_transport(dashboard):
    env, session = dashboard
    env.mode.update(ready_state="packed",error="redirect")
    c=session("admin")
    assert post(c).status_code==503
    env.mode["error"]="identity"
    assert post(c).status_code==403
    with DB(env.db) as d:
        assert d.get(EasyBossAccount,"A").state=="quarantined"
        assert d.get(Session,"A") is None
    assert not writes(env)


def test_exact_form_and_response():
    assert binding("ready_ship","ORDER-A","123")== (SHIP,{"opOrderPackageIds[0]":"123","isVirtualShipment":"0"})
    ready.verify_response({"successCount":1,"failedCount":0,"successOpOrderPackageIds":[123]},"123")
    ready.verify_response({"successCount":"1","failedCount":"0","successOpOrderPackageIds":["A"]},"A")
    for result in ({"successCount":0,"failedCount":0},{"successCount":1,"failedCount":1},
                   {"successCount":1,"failedCount":0,"errorMap":{"A":"bad"}},
                   {"successCount":1,"failedCount":0,"successOpOrderPackageIds":["B"]}):
        with pytest.raises(ShippingResultError):
            ready.verify_response(result,"A")
