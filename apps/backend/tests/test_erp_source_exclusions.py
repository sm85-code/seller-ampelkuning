import json
from types import SimpleNamespace
from unittest.mock import MagicMock
import pytest

from seller import erp_source_exclusions as guard
from seller.easyboss import BrokerError, Denied
from seller.models import VerifiedStoreDirectory
from test_erp_read_service import raw


def configure(tmp_path, monkeypatch):
    path = tmp_path / "scope.json"
    path.write_text(json.dumps({"A": ["S"]}))
    monkeypatch.setenv(guard.ENV, str(path))
    return path


def test_exclusion_exact_account_scope(tmp_path, monkeypatch):
    monkeypatch.delenv(guard.ENV, raising=False)
    assert guard.excluded("A") == frozenset()
    path = configure(tmp_path, monkeypatch)
    assert guard.excluded("A") == {"S"}
    assert not guard.excluded("B")
    guard.require_store("B", "S")
    guard.require_store("A", "OTHER")
    guard.require_account_order_pull("B")
    with pytest.raises(Denied):
        guard.require_store("A", "S")
    with pytest.raises(Denied):
        guard.require_account_order_pull("A")
    path.write_text('{"A":["S","S"]}')
    with pytest.raises(Denied):
        guard.excluded("A")


def test_verified_remaining_stores(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    db = MagicMock()
    db.get.return_value = SimpleNamespace(store_ids=["S", "X"])
    assert guard.allowed_shopee_ids(db, "A") == ["X"]
    db.get.assert_called_once_with(VerifiedStoreDirectory, ("A", "shopee"), populate_existing=True)
    db.get.return_value.store_ids = ["X"]
    with pytest.raises(BrokerError):
        guard.allowed_shopee_ids(db, "A")


def test_scoped_order_filter_fails_closed(monkeypatch):
    from seller import mcp_read
    calls = []
    def request(broker, cookies, method, path, fields):
        calls.append(fields)
        return raw()
    monkeypatch.setattr(mcp_read, "request_json", request)
    query = {"platform": "shopee", "tab": "all", "page": 1, "page_size": 20}
    assert guard.scoped_order_page(None, [], query, ["S"])["total"] == 1
    assert calls[-1]["shopIds"] == ["S"]
    with pytest.raises(BrokerError):
        guard.scoped_order_page(None, [], query, ["X"])
    assert calls[-1]["shopIds"] == ["X"]
    assert guard.scoped_order_page(None, [], query, [])["total"] == 0
    assert len(calls) == 2


def test_mixed_account_range_worker_does_not_contact_provider(tmp_path, monkeypatch):
    from seller import marketplace_pull
    configure(tmp_path, monkeypatch)
    broker = MagicMock()
    db = MagicMock()
    assert marketplace_pull.step(db, broker, "A", "orders:tiktok", "lease", 0, None) == (
        "failed", None, [], "erp_mixed_source_range_sync_unavailable")
    assert not broker.mock_calls and not db.mock_calls
