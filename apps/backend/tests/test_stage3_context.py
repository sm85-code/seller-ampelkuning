"""Synthetic Stage 3 audit, schema and grant regression tests."""
from pathlib import Path
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, select
from sqlalchemy.orm import Session as DB
from seller.auth import clean_detail
from seller.models import AuditLog
from test_foundation import db
from test_auth import env, admin, client, approved, login, PW


def test_context_migration(db):
    cfg = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    assert "channel" in {c["name"] for c in inspect(db).get_columns("audit_logs")}
    command.downgrade(cfg, "0006_product_write_intents")
    assert "channel" not in {c["name"] for c in inspect(db).get_columns("audit_logs")}
    assert "last_login_at" not in {c["name"] for c in inspect(db).get_columns("users")}
    command.upgrade(cfg, "head")
    assert "last_login_at" in {c["name"] for c in inspect(db).get_columns("users")}
    assert {i["name"] for i in inspect(db).get_indexes("audit_logs")} >= {
        "ix_audit_logs_created_at", "ix_audit_logs_actor_id", "ix_audit_logs_account_id"}


def test_safe_detail():
    assert clean_detail({"token":"x","PASSWORD":"x","nested":[{"cookie":"x","safe":"a"*300}, True, 2, 1.2, object(), float("nan")]}) == {
        "nested":[{"safe":"a"*200}, True, 2, 1.2, None, None]}
    assert clean_detail([[[[[[["deep"]]]]]]]) == [[[[[[None]]]]]]
    assert clean_detail(["x"*200]*30) == {"truncated": True}


def test_grants_and_password(env):
    s, owner = admin(), client()
    aid = approved(owner, s)
    assert s.get("/api/admin/requests").json()[0]["requester_name"] == "Test User"
    extra = owner.post("/api/accounts/requests", json={"account_label":"Second","easyboss_email":"extra@example.invalid","easyboss_password":PW})
    other = s.post("/api/admin/requests/"+extra.json()["id"]+"/approve").json()["account_id"]
    grants = [{"easyboss_account_id":aid,"permissions":{"orders":["read","write"]}},
              {"easyboss_account_id":other,"store_ids":["shop"],"permissions":{"products":["read"]}}]
    payload = {"full_name":"Staff","email":"stage3@example.invalid","password":PW,"per_account":grants}
    for bad in ({"easyboss_account_ids":[aid]}, {"per_account":[grants[0],grants[0]]},
                {"per_account":[{"easyboss_account_id":aid,"permissions":{"orders":["write"]}}]},
                {"per_account":[{"easyboss_account_id":aid,"permissions":{"home":["read","write"]}}]},
                {"per_account":None}):
        assert owner.post("/api/staff",json={**payload,**bad}).status_code == 422
    response = owner.post("/api/staff",json=payload)
    assert response.status_code == 201, response.text
    row = response.json()
    assert row["access_summary"] == "Baca & Tulis"
    assert {g["easyboss_account_id"]:g["permissions"] for g in row["grants"]} == {
        aid:grants[0]["permissions"],other:grants[1]["permissions"]}
    st, second = client(), client()
    assert login(st,payload["email"]).status_code == 200
    assert login(second,payload["email"]).status_code == 200
    assert owner.get("/api/staff/"+row["id"]).json()["last_login_at"]
    path = "/api/auth/change-password"
    body = {"current_password":PW,"new_password":PW+"-new"}
    assert owner.post(path,json=body).status_code == 409
    assert st.post(path,json={**body,"current_password":"wrong"}).status_code == 403
    assert st.post(path,json={**body,"new_password":"short"}).status_code == 422
    assert st.post(path,json=body).status_code == 200
    assert second.get("/api/auth/me").status_code == 401
    assert st.get("/api/auth/me").status_code == 200
    assert login(client(),payload["email"],PW+"-new").status_code == 200
    with DB(env.db) as d:
        logs = list(d.scalars(select(AuditLog).where(AuditLog.operation == "staff_change_password")))
        assert len(logs) == 1 and logs[0].channel == "dashboard"
        assert logs[0].target_id == row["id"]
