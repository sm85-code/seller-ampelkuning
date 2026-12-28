import json
from unittest.mock import Mock
import pytest

from seller import erp_provider_fence as fence
from seller.easyboss import Denied, BrokerError


def configure(tmp_path, monkeypatch):
    p = tmp_path / "fence.json"
    p.write_text(json.dumps({"origin":"https://erp.example/api/marketplace-erp/marketplace-unified/internal-fence",
                             "credential":"a"*64,"account_id":"A","stores":["S"]}))
    monkeypatch.setenv(fence.ENV, str(p))


def test_cross_system_fence_calls_only_after_access(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    ident = "f"*36
    call = Mock(side_effect=[{"lease_id":ident,"source":"easyboss"},{"outcome":"released"}])
    monkeypatch.setattr(fence, "call", call)
    auth = Mock()
    dispatch = Mock(return_value={"arranged":True})
    result = fence.fenced_call("A","S","arrange",auth,dispatch,lambda r:r["arranged"])
    assert result["arranged"]
    auth.assert_called_once()
    dispatch.assert_called_once()
    assert [x.args[1] for x in call.call_args_list] == ["acquire","finish"]
    assert call.call_args_list[1].args[2]["outcome"] == "released"


def test_denial_never_dispatches_and_other_account_is_unchanged(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    call = Mock(side_effect=Denied("other source active"))
    monkeypatch.setattr(fence,"call",call)
    dispatch=Mock(return_value={"ok":True})
    with pytest.raises(Denied):
        fence.fenced_call("A","S","arrange",Mock(),dispatch,lambda r:True)
    dispatch.assert_not_called()
    assert fence.fenced_call("B","S","arrange",Mock(),dispatch,lambda r:True)["ok"]
    assert call.call_count == 1


def test_uncertain_send_retains_fence(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    call = Mock(side_effect=[{"lease_id":"f"*36,"source":"easyboss"},{"outcome":"unknown"}])
    monkeypatch.setattr(fence,"call",call)
    with pytest.raises(BrokerError):
        fence.fenced_call("A","S","arrange",Mock(),Mock(side_effect=BrokerError("timeout")),lambda r:True)
    assert call.call_args_list[-1].args[2]["outcome"] == "unknown"
