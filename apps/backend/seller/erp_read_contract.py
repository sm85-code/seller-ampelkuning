"""Internal, read-only ERP contract. No SaaS user, public MCP endpoint, or write action.

The service caller must pin the account and store identities. The existing Seller
read executor supplies authenticated native reads and validated cached datasets.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from hmac import compare_digest
import json
import re

from seller.easyboss import BrokerError, Denied
from seller.mcp_read import safe_value, normalized_status
from seller.models import EasyBossAccount, SyncDataset, VerifiedStoreDirectory
from seller.order_actions import exact_order, xhr
from seller.store_visibility import visible_rows
from seller.product_stock_read import VERIFIED_STOCK_SOURCES
from seller.erp_card_fields import photo, card_lines

PLATFORMS = ("shopee", "tiktok", "lazada")
ORDER_FIELDS = ("platformOrderSn", "opOrderPackageId", "platformOrderStatus", "order_status", "order_phase",
                "orderAmount", "payAmount", "productAmount", "currency", "gmtOrderStart", "gmtLastDelivery",
                "gmtDelivery", "gmtOrderModified", "platformPackageStatus", "appPackageOperateStatus",
                "labelAvailable", "isCod", "isPendingStatus", "cancelOrder", "returnOrder", "logisticsCompany",
                "logisticsNo", "trackingNo", "gmtPay", "gmtPrintWaybill", "itemQuantity", "shopeeNetIncome", "shopeeIncomeSettled")
PRODUCT_FIELDS = ("platformItemId", "itemId", "title", "itemTitle", "status", "platformStatus", "stock",
                  "stock_source", "skuCount", "salePrice", "originalPrice", "maxSkuSalePrice",
                  "maxSkuOriginalPrice", "currency", "price")
SKU_FIELDS = ("platformSkuId", "itemSkuId", "skuSubName", "outerSkuId", "salePrice", "originalPrice", "stock")
DATASETS = tuple(k for p in PLATFORMS for k in
                 (f"stores:{p}", f"orders:{p}", f"products:{p}:onsale", f"products:{p}:offline"))
ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
MAX_ROWS = 25000
MAX_EXPORT = 24_000_000


class ContractError(BrokerError):
    """Fixed diagnostic codes, never provider raw messages or credentials."""


def identity(value):
    if type(value) is int:
        value = str(value)
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise ContractError("invalid_identity")
    return value


def scalar(row, key, secrets=(), limit=512):
    return safe_value(row.get(key), secrets, limit)


def amount(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        value = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return str(value) if value.is_finite() and 0 <= value <= Decimal("999999999999999999") else None


def qty(value):
    n = amount(value)
    if n is None:
        raise ContractError("invalid_quantity")
    n = Decimal(n)
    if n != n.to_integral_value() or not 0 <= n <= 1000000:
        raise ContractError("invalid_quantity")
    return int(n)


def timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=timezone(timedelta(hours=8))).astimezone(timezone.utc).isoformat()
    except ValueError:
        return None


def iso(value):
    return value.isoformat() if value is not None else None


@dataclass(frozen=True)
class Binding:
    platform: str
    easyboss_id: str
    marketplace_id: str

    def __post_init__(self):
        if self.platform not in PLATFORMS:
            raise ContractError("invalid_platform")
        if identity(self.easyboss_id) != self.easyboss_id or identity(self.marketplace_id) != self.marketplace_id:
            raise ContractError("invalid_identity")


@dataclass(frozen=True)
class Scope:
    account_id: str
    token_sha256: str
    shops: tuple[Binding, ...]

    def __post_init__(self):
        if identity(self.account_id) != self.account_id or not re.fullmatch(r"[0-9a-f]{64}", self.token_sha256):
            raise ContractError("invalid_service_scope")
        keys = {(r.platform, r.easyboss_id) for r in self.shops}
        native = {(r.platform, r.marketplace_id) for r in self.shops}
        if not self.shops or len(keys) != len(self.shops) or len(native) != len(self.shops):
            raise ContractError("ambiguous_service_scope")

    def authenticate(self, authorization):
        if not isinstance(authorization, str) or not re.fullmatch(r"Bearer [0-9a-f]{64}", authorization):
            raise Denied("service_unauthorized")
        if not compare_digest(sha256(authorization[7:].encode()).hexdigest(), self.token_sha256):
            raise Denied("service_unauthorized")

    def binding(self, platform, store_id):
        matches = [r for r in self.shops if (r.platform, r.easyboss_id) == (platform, store_id)]
        if len(matches) != 1:
            raise Denied("store_outside_service_scope")
        return matches[0]


def account(db, scope):
    a = db.get(EasyBossAccount, scope.account_id, populate_existing=True)
    if not a or a.state != "active" or not a.read_enabled or not a.upstream_id:
        raise Denied("service_account_unavailable")
    return a


def slot_rows(slot):
    if (slot is None or slot.synced_at is None or not isinstance(slot.snapshot, list)
            or slot.row_count != len(slot.snapshot) or len(slot.snapshot) > MAX_ROWS):
        raise ContractError("snapshot_unavailable")
    if any(not isinstance(r, dict) for r in slot.snapshot):
        raise ContractError("invalid_snapshot")
    return slot.snapshot


def slot_metadata(slot):
    return {"status": slot.status, "row_count": slot.row_count, "synced_at": iso(slot.synced_at),
            "marketplace_synced_at": iso(slot.marketplace_synced_at),
            "error_code": slot.error_code, "marketplace_error": slot.marketplace_error,
            "marketplace_verified": bool(slot.status == "success" and slot.marketplace_synced_at
                                         and slot.marketplace_error in (None, "marketplace_stock_unverified") and not slot.error_code)}


def directory(db, scope, slots, read_stores):
    """Validate native IDs independently of names and against the verified directory.

    Old snapshots predate the native-ID projection. Read the existing Seller
    store executor only for those missing IDs; never invent a mapping.
    """
    result = []
    names = {}
    for p in PLATFORMS:
        expected = {r.easyboss_id: r for r in scope.shops if r.platform == p}
        known = db.get(VerifiedStoreDirectory, (scope.account_id, p), populate_existing=True)
        if not known or set(known.store_ids) != set(expected):
            raise ContractError("directory_scope_changed")
        rows = slot_rows(slots[f"stores:{p}"])
        if any(not r.get("platformShopId") or not r.get("authStatus") or not r.get("platformStatus")
               for r in rows):
            live = read_stores(p)
            if not live.get("complete") or live.get("total") != len(live.get("stores", [])):
                raise ContractError("incomplete_store_directory")
            rows = live["stores"]
        ids = [identity(r.get("shopId")) for r in rows]
        if len(ids) != len(set(ids)) or set(ids) != set(expected):
            raise ContractError("directory_scope_changed")
        visible = {identity(r["shopId"]) for r in visible_rows(db, scope.account_id, p, rows)}
        for row in rows:
            sid = identity(row["shopId"])
            binding = expected[sid]
            if (row.get("platform") != p or row.get("site") != "ID"
                    or identity(row.get("platformShopId")) != binding.marketplace_id):
                raise ContractError("store_identity_mismatch")
            active = (sid in visible and row.get("status") == "normal" and row.get("authStatus") == "valid"
                      and row.get("platformStatus") == "normal"
                      and (p != "tiktok" or row.get("operational_status") == "active"))
            result.append({"platform": p, "easyboss_id": sid, "marketplace_id": binding.marketplace_id,
                           "active": active})
            # Seller's directory display name is not an identity or routing key.
            for field in ("shopDisplay", "platformShopName", "shopName", "shopNick"):
                name = scalar(row, field, limit=128)
                if isinstance(name, str) and name.strip() and "@" not in name and not any(ord(c) < 32 for c in name):
                    names[f"{p}:{sid}"] = " ".join(name.split())
                    break
    return result, names


def project_list(row, platform, scope, *, product=False):
    sid = identity(row.get("shopId"))
    scope.binding(platform, sid)
    if row.get("platform") != platform:
        raise ContractError("snapshot_identity_mismatch")
    result = {k: scalar(row, k) for k in (PRODUCT_FIELDS if product else ORDER_FIELDS)}
    result.update(platform=platform, shopId=sid)
    if product:
        result["platformItemId"] = identity(row.get("platformItemId"))
        result["picUrl"] = photo(row.get("picUrl"), platform)
        if result["status"] not in ("onsale", "forsale"):
            raise ContractError("invalid_product_status")
        skus = row.get("skus")
        if not isinstance(skus, list) or len(skus) > 1000 or any(not isinstance(x, dict) for x in skus):
            raise ContractError("invalid_product_skus")
        result["skus"] = [{k: scalar(s, k) for k in SKU_FIELDS} for s in skus]
        for projected, original in zip(result["skus"], skus):
            projected["picUrl"] = photo(original.get("picUrl"), platform)
        if result["stock_source"] not in VERIFIED_STOCK_SOURCES:
            result["stock"] = None
            for s in result["skus"]:
                s["stock"] = None
    else:
        for k in ("platformOrderSn", "opOrderPackageId"):
            result[k] = identity(row.get(k))
        result["items"] = card_lines(row, platform)
        # TikTok supplies an already-masked display string. Retain that
        # mask only; never forward unmasked usernames, contacts or recipient data.
        buyer = scalar(row, "buyerDisplay", limit=128)
        result["buyerDisplay"] = buyer[0] + "***" if isinstance(buyer, str) and buyer and buyer[0].isalnum() else None
        if (platform == "tiktok" and result["buyerDisplay"] and buyer.count("*") >= 2
                and re.fullmatch(r"[\w* .'-]+", buyer) and not re.search(r"\d{5,}", buyer)):
            result["buyerDisplay"] = buyer
        # Already allowlisted Seller display fields. No recipient object, name,
        # phone, district, street address or payment credentials cross this boundary.
        for key in ("paymentMethod", "city"):
            value = scalar(row, key, limit=128)
            result[key] = value.strip() if isinstance(value, str) and value.strip() and not any(ord(c) < 32 for c in value) else None
    return result


def seller_order_badges(db, scope, p, baseline_slot):
    """Same complete cached rows, overlay and lifecycle mapping as Seller's badges.
    Read only: never schedule a refresh from the ERP service.
    """
    from seller.order_totals import filter_rows, merged_rows, lifecycle_tab
    from seller.store_visibility import filter_records
    from seller.sync_engine import empty_store_stamp

    allowed = {b.easyboss_id for b in scope.shops if b.platform == p}
    def cached(slot):
        try:
            rows = slot_rows(slot)
            stamp = slot.synced_at
        except ContractError:
            # A verified nonempty service directory cannot be an empty marketplace.
            stamp = empty_store_stamp(db, scope.account_id, p) if not allowed else None
            rows = [] if stamp is not None else None
        if rows is not None:
            rows = filter_rows(filter_records(db, scope.account_id, p, rows), p, allowed, "", None)
        if rows is not None:
            try:
                for row in rows:
                    for key in ("shopId", "platformOrderSn", "opOrderPackageId"):
                        identity(row[key])
            except ContractError:
                return None, None
        return rows, stamp

    baseline, stamp = cached(baseline_slot)
    active = {}
    for stage in ("waitProcess", "submitPlatform"):
        slot = db.get(SyncDataset, (scope.account_id, f"orders:{p}:{stage}"), populate_existing=True)
        part, qstamp = cached(slot)
        active[stage] = (part, qstamp, False, False)
    merged = merged_rows(db, scope.account_id, baseline, stamp, active, "all")
    submit = active["submitPlatform"][0]
    states = {"waitProcess": "to_process", "waitShip": "to_ship", "waitReceiverConfirm": "shipping"}

    def badge(row, status):
        return {"shopId": identity(row["shopId"]), "platformOrderSn": identity(row["platformOrderSn"]),
                "opOrderPackageId": identity(row["opOrderPackageId"]), "status": status,
                "gmtOrderStart": scalar(row, "gmtOrderStart"), "logisticsCompany": scalar(row, "logisticsCompany"),
                "logisticsNo": scalar(row, "logisticsNo"), "trackingNo": scalar(row, "trackingNo")}

    lifecycle = None if merged is None else [
        badge(row, states[stage]) for row in merged if (stage := lifecycle_tab(row)) in states]
    confirmation = None if submit is None else [badge(row, "submit_platform") for row in submit]
    return {"lifecycle": lifecycle, "submit": confirmation}, submit, merged


def export_snapshot(db, scope, read_stores):
    account(db, scope)
    slots = {key: db.get(SyncDataset, (scope.account_id, key), populate_existing=True) for key in DATASETS}
    shops, shop_names = directory(db, scope, slots, read_stores)
    # Same directory and manual/automatic visibility policy as the Seller catalog.
    # Export a separate read-only membership set; retain raw rows and counts for history.
    from seller.store_visibility import filter_records
    catalog_shops = sorted(f'{p}:{r["shopId"]}' for p in PLATFORMS for r in
        filter_records(db, scope.account_id, p, [{"platform": p, "shopId": s["easyboss_id"]}
            for s in shops if s["platform"] == p]))
    orders, products = [], []
    seen_orders, seen_products = set(), set()
    for p in PLATFORMS:
        for row in slot_rows(slots[f"orders:{p}"]):
            item = project_list(row, p, scope)
            key = (p, item["shopId"], item["opOrderPackageId"])
            if key in seen_orders:
                raise ContractError("duplicate_package")
            seen_orders.add(key)
            orders.append(item)
        for tab in ("onsale", "offline"):
            for row in slot_rows(slots[f"products:{p}:{tab}"]):
                item = project_list(row, p, scope, product=True)
                if item["status"] != ("onsale" if tab == "onsale" else "forsale"):
                    raise ContractError("product_tab_mismatch")
                key = (p, item["shopId"], item["platformItemId"])
                if key in seen_products:
                    raise ContractError("duplicate_product")
                seen_products.add(key)
                products.append(item)
    from seller.order_label_history import attach_prints
    # Authoritative account/store/order/package-scoped local print receipts.
    # The overlay exports both seller_printed_at and the latest native/Seller
    # label_printed_at; never trust a cached client-supplied Seller receipt.
    # submitPlatform is a separate EasyBoss queue, not a lifecycle status.
    # Reuse its already-scheduled complete snapshots; missing data is unknown.
    submit_queues = {}
    seller_active_badges = {}
    native_prints = {}
    for p in PLATFORMS:
        seller_active_badges[p], submit, merged = seller_order_badges(db, scope, p, slots[f"orders:{p}"])
        for row in merged or []:
            key = (p, identity(row["shopId"]), identity(row["platformOrderSn"]), identity(row["opOrderPackageId"]))
            native_prints[key] = scalar(row, "gmtPrintWaybill")
        if submit is None:
            submit_queues[p] = None
            continue
        # Identities and duplicates were validated by the shared cache reader.
        queue = [project_list(row, p, scope) for row in submit]
        submit_queues[p] = attach_prints(db, scope.account_id, {"orders":queue})["orders"]
    # Use the same newer queue overlay as Seller for native print timestamps,
    # without changing order identities, business data, or write ownership.
    for row in orders:
        key = (row["platform"], row["shopId"], row["platformOrderSn"], row["opOrderPackageId"])
        if key in native_prints:
            row["gmtPrintWaybill"] = native_prints[key]
    orders = attach_prints(db, scope.account_id, {"orders":orders})["orders"]
    data = {"contract": "seller-erp-snapshot-v1", "account_id": scope.account_id,
            "submit_platform_queues": submit_queues,
            "seller_active_badges": seller_active_badges,
            "complete_platforms": list(PLATFORMS), "easyboss_shops": shops, "seller_shop_names": shop_names,
            "seller_catalog_shops": catalog_shops,
            "datasets": {k: slot_metadata(v) for k, v in slots.items()},
            "seller_orders": orders, "seller_products": products, "writes_enabled": False}
    if len(json.dumps(data, ensure_ascii=False).encode()) > MAX_EXPORT:
        raise ContractError("snapshot_export_limit")
    return data


def detail_projection(result, binding, order_number, secrets=()):
    """Exact single, unsplit package; reject incomplete or conflicting line identity."""
    from types import SimpleNamespace
    row, info, package_id = exact_order(result, SimpleNamespace(order_id=order_number, store_id=binding.easyboss_id))
    order_id = identity(info.get("opOrderId"))
    if (row.get("isSplit") != 0 or row.get("platform") != binding.platform or info.get("platform") != binding.platform
            or identity(row.get("platformShopId")) != binding.marketplace_id
            or identity(row.get("opOrderId")) != order_id or identity(info.get("shopId")) != binding.easyboss_id
            or identity(row.get("platformOrderSn")) != order_number or info.get("currency") != "IDR"):
        raise ContractError("order_identity_or_split")
    lines = row.get("items")
    if not isinstance(lines, dict) or not 1 <= len(lines) <= 100:
        raise ContractError("incomplete_order_lines")
    items, seen = [], set()
    for line in lines.values():
        if not isinstance(line, dict):
            raise ContractError("invalid_order_line")
        line_id = identity(line.get("opOrderItemId"))
        count = qty(line.get("quantity"))
        if (line_id in seen or identity(line.get("opOrderId")) != order_id
                or identity(line.get("opOrderPackageId")) != package_id
                or identity(line.get("shopId")) != binding.easyboss_id or line.get("platform") != binding.platform
                or count == 0 or qty(line.get("itemQuantity")) != count):
            raise ContractError("order_line_identity_or_quantity")
        title = scalar(line, "title", secrets)
        unit, total = amount(line.get("discountedPrice")), amount(line.get("discountedAmount"))
        if not title or unit is None or total is None:
            raise ContractError("incomplete_order_line_amount")
        seen.add(line_id)
        items.append({"line_id": line_id, "item_id": identity(line.get("platformItemId")),
                      "model_id": identity(line.get("platformSkuId")) if line.get("platformSkuId") not in (None, "") else None,
                      "title": title, "variant": scalar(line, "skuSubName", secrets),
                      "sku": scalar(line, "platformOuterSkuId", secrets),
                      "quantity": count, "discounted_unit_price": unit, "discounted_line_amount": total,
                      "image_url": photo(line.get("picUrl") or line.get("picUrlThumb"), binding.platform, secrets)})
    if sum(x["quantity"] for x in items) != qty(row.get("itemQuantity")) or qty(info.get("itemQuantity")) != qty(row.get("itemQuantity")):
        raise ContractError("incomplete_order_quantity")
    cod = info.get("isCod")
    if cod not in ("0", "1", 0, 1):
        raise ContractError("unknown_cod")
    status = normalized_status({**info, **{k: row.get(k) for k in ("platformPackageStatus", "cancelOrder",
                                "returnOrder", "appPackageOperateStatus")}}, "all")
    ordered_at = timestamp(info.get("gmtOrderStart"))
    if ordered_at is None:
        raise ContractError("unknown_order_timestamp")
    return {"contract": "seller-erp-order-detail-v1", "platform": binding.platform,
            "shop_id": binding.easyboss_id, "marketplace_shop_id": binding.marketplace_id,
            "order_number": order_number, "easyboss_order_id": order_id, "package_id": package_id,
            "native_status": scalar(info, "platformOrderStatus", secrets), "status": status,
            "ordered_at": ordered_at, "modified_at": timestamp(info.get("gmtOrderModified")),
            "paid_at": timestamp(info.get("gmtPay")), "deadline": timestamp(row.get("gmtLastDelivery")),
            "cod": str(cod) == "1", "currency": "IDR",
            "provider_order_amount": amount(info.get("orderAmount")), "provider_pay_amount": amount(info.get("payAmount")),
            "provider_product_amount": amount(info.get("productAmount")),
            "courier": scalar(row, "logisticsCompany", secrets), "tracking_number": scalar(row, "logisticsNo", secrets),
            "items": items, "complete_single_package": True, "importable": False,
            "review_required": True, "writes_enabled": False}


def read_detail(broker, cookies, binding, order_number):
    identity(order_number)
    return detail_projection(xhr(broker, cookies, "search", order_number), binding, order_number,
                             tuple(c["value"] for c in cookies))
