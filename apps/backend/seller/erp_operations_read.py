"""Read-only ERP operation checks reusing Seller's shipping and trace contracts."""
from types import SimpleNamespace

from seller.erp_read_contract import ContractError, identity
from seller.order_actions import blocked, exact_order, label_allowed, xhr
from seller.order_lifecycle import raw_shopee_booked
from seller.shipping_contract import shipping_plan, ShippingInputError
from seller.tracking import trace_details
from seller.mcp_catalog import TrackingDetail
from seller.auto_orders import candidate
from seller.lazada_ready_ship import packed_plan


def target_order(broker, cookies, binding, order_number, tab="all"):
    target = SimpleNamespace(order_id=identity(order_number), store_id=binding.easyboss_id)
    row, info, package = exact_order(xhr(broker, cookies, "search", order_number, tab=tab), target)
    if (row.get("platform") != binding.platform or info.get("platform") != binding.platform
            or identity(row.get("platformShopId")) != binding.marketplace_id):
        raise ContractError("operational_identity_mismatch")
    return row, info, package


def read_capabilities(broker, cookies, binding, order_number):
    row, info, package = target_order(broker, cookies, binding, order_number)
    p = binding.platform
    guard = bool(blocked(row, info) or raw_shopee_booked(row, info))
    method = "platform_default" if p == "lazada" else "dropOff"
    ready = False
    if not guard and candidate({**info, **row}, SimpleNamespace(
            platform=p, store_id=binding.easyboss_id, courier=None)):
        try:
            pending, pending_info, pid = target_order(broker, cookies, binding, order_number, "waitProcess")
            if pid != package or blocked(pending, pending_info) or raw_shopee_booked(pending, pending_info):
                raise ShippingInputError("package_changed")
            selection = SimpleNamespace(method=method, pickup_time_id=None, address_id=None, slug=None,
                                        branch_id=None, tracking_no=None)
            # This planner only reads parameters; discard save/arrange payloads.
            shipping_plan(pending, pending_info, pid, selection, lambda key, params=None: xhr(
                broker, cookies, key, order_number, pid, params=params))
            ready = True
        except ShippingInputError:
            ready = False
    packed = False
    if p == "lazada":
        try:
            # The original planner validates all manual dispatch conditions.
            # Its digest is discarded: this is NOT a real execution token.
            packed_plan(row, info, "read_only_probe")
            packed = True
        except ShippingInputError:
            pass
    return {"contract": "seller-erp-capabilities-v1", "platform": p, "shop_id": binding.easyboss_id,
            "marketplace_shop_id": binding.marketplace_id, "order_number": order_number, "package_id": package,
            "arrange_plan_ready": ready, "method": method, "label_available": label_allowed(row, info),
            "lazada_manual_ready_ship_candidate": packed, "blocked": guard, "writes_enabled": False}


def read_tracking(broker, cookies, binding, order_number):
    _, _, package = target_order(broker, cookies, binding, order_number)
    data = trace_details(broker, cookies, TrackingDetail(order_number=order_number, store_id=binding.easyboss_id))
    for row in data["tracking"]:
        if (row["platform"] != binding.platform or row["shopId"] != binding.easyboss_id
                or row["platformOrderSn"] != order_number or row["opOrderPackageId"] != package):
            raise ContractError("tracking_scope_mismatch")
    return {"contract": "seller-erp-tracking-v1", "platform": binding.platform,
            "shop_id": binding.easyboss_id, "marketplace_shop_id": binding.marketplace_id,
            "order_number": order_number, "tracking": data["tracking"], "writes_enabled": False}
