"""Stage 2A fixed shipping contracts. Only server-validated choices enter writes."""
import json
import time
from hashlib import sha256
from seller.crypto import SecretError
from seller.easyboss import Denied, BrokerError
from seller.mcp_read import safe_value

OPTIONS = "/api/platform/shopee/order/package/getOpOrderPackageIdAndDeliveryOptionInfoMap"
SAVE = "/api/order/package/saveOpOrderPackagesDeliveryOption"
PROVIDERS = "/api/platform/lazada/order/waybill/getShipmentProviders"
METHODS = ("pickUp", "dropOff")
SHOPEE_NOT_READY = "Parameter pengiriman hanya tersedia saat paket siap dikirim; periksa status pesanan Shopee."

class ShippingInputError(Denied):
    """Fixed, actionable message safe for REST and MCP clients."""

def form_fields(data):
    """Flatten nested mappings/lists using qs-style bracket notation."""
    flat = {}
    def visit(key, value):
        if isinstance(value, dict):
            for k, v in value.items():
                visit(f"{key}[{k}]", v)
        elif isinstance(value, list):
            for i, v in enumerate(value):
                visit(f"{key}[{i}]", v)
        else:
            flat[key] = "" if value is None else str(value).lower() if isinstance(value, bool) else str(value)
    for key, value in data.items():
        visit(key, value)
    return flat

def invalid():
    raise ShippingInputError("Struktur opsi pengiriman EasyBoss tidak valid; periksa pesanan.")

def mapping(value):
    if not isinstance(value, dict):
        invalid()
    return value

def array(value):
    if not isinstance(value, list):
        invalid()
    return value

def identifier(value):
    if type(value) not in (str, int) or not str(value):
        invalid()
    return str(value)

def branch_ids(tree):
    """Accept the verified branch tree, recursively collecting explicit branchId fields."""
    ids = set()
    def walk(node):
        if isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            if "branchId" in node:
                ids.add(identifier(node["branchId"]))
            for v in node.values():
                if isinstance(v, (dict, list)):
                    walk(v)
    walk(tree)
    if tree and not ids:
        invalid()
    return sorted(ids)

class Options:
    def __init__(self, methods, slots, slugs, branches):
        self.methods, self.slots, self.slugs, self.branches = methods, slots, slugs, branches

    def public(self, cookies):
        secrets = [c["value"] for c in cookies]
        def clean(value):
            return safe_value(value, secrets)
        slots = [{"address_id": clean(a), "pickup_time_id": clean(identifier(s["pickupTimeId"])),
                  "time_text": clean(s.get("timeText")), "date": clean(s.get("date"))} for a, s in self.slots]
        return {"supported_methods": ["platform_default", *self.methods],
                "pickup_dropoff_selection_available": bool(self.methods),
                "pickup_slots": slots, "dropoff_slugs": [clean(x) for x in self.slugs],
                "dropoff_branch_ids": [clean(x) for x in self.branches]}

def shopee_options(result, pid):
    if result.get("errors"):
        raise ShippingInputError(SHOPEE_NOT_READY)
    entries = mapping(result.get("opOrderPackageIdAndDeliveryOptionInfoMap"))
    if set(entries) != {pid}:
        invalid()
    value = entries[pid]
    if value == []:
        return Options([], [], [], [])
    value = mapping(value)
    methods = [m for m in METHODS if m in value]
    slots, slugs, branches = [], [], []
    if "pickUp" in methods:
        pickup = mapping(mapping(value["pickUp"]).get("options"))
        for address in array(pickup.get("addressList", [])):
            address = mapping(address)
            aid = identifier(address.get("addressId"))
            for slot in array(address.get("timeSlotList", [])):
                slot = mapping(slot)
                identifier(slot.get("pickupTimeId"))
                slots.append((aid, slot))
    if "dropOff" in methods:
        drop = mapping(mapping(value["dropOff"]).get("options"))
        slugs = [identifier(mapping(x).get("slug")) for x in array(drop.get("slugList", []))]
        md5 = drop.get("branchMd5")
        if md5:
            trees = mapping(result.get("branchMd5AndBranchListMap"))
            if md5 not in trees:
                invalid()
            branches = branch_ids(trees[md5])
    if not methods:
        invalid()
    return Options(methods, slots, slugs, branches)

def shipping_plan(row, info, pid, target, read):
    platform = info["platform"]
    extras = (target.pickup_time_id, target.address_id, target.slug, target.branch_id, target.tracking_no)
    if platform != "shopee" and any(extras):
        raise ShippingInputError("Parameter slot, cabang, slug dan tracking hanya untuk Shopee.")
    if platform == "lazada":
        if target.method != "platform_default":
            raise ShippingInputError("Lazada memerlukan metode default dan provider tunggal.")
        items = mapping(row.get("items"))
        if not items:
            invalid()
        provider = read("providers", {"orderList": [{"opOrderId": identifier(info.get("opOrderId", row.get("opOrderId"))),
                                                      "opOrderItemIds": [identifier(k) for k in items]}]})
        if provider.get("isShippingAllocateTypeTFS") in (1, "1"):
            return None, {"shippingAllocateType": "TFS"}
        providers = mapping(provider.get("shippingAllocateTypeAndProviderInfoList", {})).get("NTFS", [])
        if not isinstance(providers, list) or len(providers) != 1 or not isinstance(providers[0], dict):
            raise ShippingInputError("Lazada belum siap atau perlu pilihan kurir manual (NTFS).")
        fields = {k: v for k, v in providers[0].items() if type(v) in (str, int, float, bool)}
        if not fields or any(k.startswith("opOrderPackage") or "[" in k or "]" in k for k in fields):
            invalid()
        return None, fields
    current = row.get("deliveryOption")
    # Seller default is drop-off; pickup requires an explicit selection.
    method = "dropOff" if target.method == "platform_default" else target.method
    if method not in METHODS:
        raise ShippingInputError("Pilih method pickUp atau dropOff terlebih dahulu.")
    needs_save = target.method != "platform_default" or current != method
    params = {}
    if platform == "shopee":
        options = shopee_options(read("options"), pid)
        if (options.methods and method not in options.methods) or (not options.methods and method != current):
            raise ShippingInputError("Metode tidak tersedia untuk paket Shopee ini.")
        if method == "pickUp":
            if target.slug or target.branch_id or target.tracking_no:
                raise ShippingInputError("Parameter drop-off tidak boleh digunakan untuk pickup.")
            if options.slots or target.pickup_time_id or target.address_id:
                matches = [s for a, s in options.slots if identifier(s["pickupTimeId"]) == target.pickup_time_id
                           and (target.address_id is None or a == target.address_id)]
                if len(matches) != 1:
                    raise ShippingInputError("Pilih pickup_time_id dan address_id yang valid dari opsi Shopee.")
                params["timeSlot"] = matches[0]
        else:
            if target.pickup_time_id or target.address_id:
                raise ShippingInputError("Slot pickup tidak boleh digunakan untuk drop-off.")
            for field, supplied, choices in (("slug", target.slug, options.slugs), ("branchId", target.branch_id, options.branches)):
                if choices or supplied:
                    if supplied not in choices:
                        raise ShippingInputError("Pilih slug atau branch_id yang diwajibkan dari opsi Shopee.")
                    params[field] = supplied
            if target.tracking_no:
                params["trackingNo"] = target.tracking_no
        needs_save = (needs_save if options.methods else current != method) or not row.get("logisticsNo") or bool(params)
    if not needs_save:
        return None, {}
    body = {"opOrderPackageIdAndDeliveryOptionMap": {pid: method}, "isSetDeliverToAllWaitProcess": 0}
    if params:
        body["opOrderPackageIdAndDeliveryOptionParamsMap"] = {pid: params}
    return body, {}

def validate_arranged(result, pid):
    ids = result.get("successOpOrderPackageIds")
    if (not isinstance(ids, list) or [str(x) for x in ids] != [pid]
            or type(result.get("failedCount")) is not int or result["failedCount"] != 0
            or result.get("errorMap") not in ({}, []) or result.get("skipOpOrderPackageIdIds") != []
            or result.get("error")):
        raise BrokerError("Hasil proses tidak terverifikasi; periksa status sebelum mengulang")

def intent_payload(actor, target, pid, plan):
    body = target.model_dump(exclude={"dry_run", "confirm", "intent_token"})
    digest = sha256(json.dumps([actor, body, pid, plan], sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"kind": "order-arrange", "digest": digest}

def issue_intent(box, actor, target, pid, plan):
    return box.seal({**intent_payload(actor, target, pid, plan), "expires": int(time.time()) + 300},
                    purpose="request", account_id=target.account_id)

def verify_intent(box, actor, target, pid, plan):
    try:
        value = box.open(target.intent_token or "", purpose="request", account_id=target.account_id)
    except SecretError:
        raise ShippingInputError("Token intent wajib; lakukan dry run terlebih dahulu.") from None
    if (not isinstance(value, dict) or type(value.get("expires")) is not int or value["expires"] < time.time()
            or {k: v for k, v in value.items() if k != "expires"} != intent_payload(actor, target, pid, plan)):
        raise ShippingInputError("Token intent kedaluwarsa atau pilihan berubah; ulangi dry run.")
